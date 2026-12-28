"""Verify typed MySQL before images through the existing flashback CLI."""

import contextlib
import io
import struct
import tempfile
import unittest
import zlib
from pathlib import Path

from cli.commands import CliRunner
from mysqlrec import binlog as B


class TypedFlashbackCliTests(unittest.TestCase):
    def flashback(self, *cases, mode=None, truncate=0, expected_rc=0):
        def tx(kind, meta, value, optional=b""):
            table_map = table + b"\x02db\0\x01t\0\x02" + bytes([kind, B.TYPE_LONG])
            table_map += bytes([len(meta)]) + meta + b"\0" + optional
            delete = table + b"\x02\0\x02\x03\0" + value + struct.pack("<i", 73)
            return [(B.QUERY_EVENT, bytes(8)+b"\x02"+bytes(4)+b"db\0BEGIN"),
                    (B.TABLE_MAP_EVENT, table_map), (B.DELETE_ROWS_EVENT, delete),
                    (B.XID_EVENT, struct.pack("<Q", 7))]

        table = b"\x01" + bytes(7)
        fde = bytearray(98)
        fde[:2], fde[56], fde[-1] = b"\x04\0", 19, 1
        binary = bytearray(B.MAGIC)
        events = [(B.FORMAT_DESCRIPTION_EVENT, fde)]
        for case in cases:
            events.extend(tx(*case))
        for code, body in events:
            size = 19 + len(body) + 4
            event = struct.pack("<IBIIIH", 100, code, 1, size, len(binary)+size, 0) + body
            binary += event + struct.pack("<I", zlib.crc32(event))
        if truncate:
            binary = binary[:-truncate]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "bin.000001"
            path.write_bytes(binary)
            original = bytes(binary)
            output, errors = io.StringIO(), io.StringIO()
            argv = ["myflash", str(path), "TABLE=t", "SCHEMA=db", "COLS=v,tail"]
            if mode:
                argv.append("MODE=" + mode)
            with contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors):
                rc = CliRunner(argv).run()
            self.assertEqual(path.read_bytes(), original)
        self.assertEqual(rc, expected_rc, errors.getvalue())
        return output.getvalue() + errors.getvalue()

    def test_truncated_tail_warns_and_keeps_only_prior_committed_transactions(self):
        result = self.flashback(
            (B.TYPE_LONG, b"", struct.pack("<i", 11)),
            (B.TYPE_LONG, b"", struct.pack("<i", 22)),
            mode="committed-undo", truncate=3, expected_rc=1)
        self.assertIn("VALUES (11, 73);", result)
        self.assertNotIn("VALUES (22, 73);", result)
        self.assertIn("incomplete binlog stream", result)
        self.assertIn("truncated event", result)

    def test_truncated_tail_blocks_ungated_forward_sql(self):
        result = self.flashback(
            (B.TYPE_LONG, b"", struct.pack("<i", 11)),
            mode="forward", truncate=3, expected_rc=1)
        self.assertNotIn("INSERT INTO", result)
        self.assertIn("refusing to emit SQL", result)

    def test_signed_legacy_time(self):
        result = self.flashback((B.TYPE_TIME, b"", (-10203).to_bytes(3, "little", signed=True)))
        self.assertIn("VALUES ('-01:02:03', 73);", result)

    def test_negative_packed_time_with_odd_fractional_precision(self):
        hms = (1 << 12) | (2 << 6) | 3
        value = ((0x800000-hms) * 65536 - 4500).to_bytes(5, "big")
        result = self.flashback((B.TYPE_TIME2, b"\x03", value))
        self.assertIn("VALUES ('-01:02:03.450', 73);", result)

    def test_partial_datetime_and_odd_fractional_precision(self):
        packed = (0x8000000000 | ((2024*13+3) << 22) | (12 << 12))
        value = packed.to_bytes(5, "big") + (1230).to_bytes(2, "big")
        result = self.flashback((B.TYPE_DATETIME2, b"\x03", value))
        self.assertIn("VALUES ('2024-03-00 12:00:00.123', 73);", result)

    def test_timestamp_zero_and_fractional_precision(self):
        result = self.flashback((B.TYPE_TIMESTAMP2, b"\x03", bytes(6)),
                                (B.TYPE_TIMESTAMP2, b"\x03", b"\x65\x53\xf1\x00\x04\xce"))
        self.assertIn("VALUES ('0000-00-00 00:00:00.000', 73);", result)
        self.assertRegex(result, r"VALUES \('\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}\.123', 73\);")

    def test_invalid_json_is_quarantined_and_hex_like_json_stays_literal(self):
        literal = "0x" + "m"*130
        valid = b"\x0c\x84\x01" + literal.encode()
        corrupt = b"\x04\x03"
        result = self.flashback((B.TYPE_JSON, b"\x01", bytes([len(corrupt)]) + corrupt),
                                (B.TYPE_JSON, b"\x01", bytes([len(valid)]) + valid))
        self.assertIn("VALUES ('\"" + literal + "\"', 73);", result)
        self.assertEqual(result.count("INSERT INTO"), 1)
        self.assertIn("invalid JSON literal", result)

    def test_wide_char_uses_length_from_packed_metadata(self):
        # MYSQL_TYPE_STRING metadata for CHAR with maximum byte width 400.
        result = self.flashback((B.TYPE_STRING, b"\xee\x90", b"\x04\0ABCD"))
        self.assertIn("VALUES ('ABCD', 73);", result)

    def test_nested_opaque_json_is_quarantined_without_losing_json_null(self):
        # Small array with one opaque value, at byte 7 of the container.
        nested = b"\x02\x01\x00\x0b\x00\x0f\x07\x00\xf6\x02\x01\x00"
        result = self.flashback((B.TYPE_JSON, b"\x01", bytes([len(nested)]) + nested),
                                (B.TYPE_JSON, b"\x01", b"\x02\x04\x00"))
        self.assertIn("opaque JSON value cannot be replayed losslessly", result)
        self.assertIn("VALUES ('null', 73);", result)
        self.assertEqual(result.count("INSERT INTO"), 1)

    def test_char_width_bound_rejects_a_damaged_row_and_keeps_the_next_transaction(self):
        result = self.flashback((B.TYPE_STRING, b"\xfe\x02", b"\x03ABC"),
                                (B.TYPE_STRING, b"\xfe\x02", b"\x02ok"))
        self.assertIn("invalid CHAR payload length", result)
        self.assertIn("VALUES ('ok', 73);", result)
        self.assertEqual(result.count("INSERT INTO"), 1)

    def test_zero_year_preserves_mysql_sentinel(self):
        result = self.flashback((B.TYPE_YEAR, b"", b"\0"), (B.TYPE_YEAR, b"", b"\x7c"))
        self.assertIn("VALUES (0, 73);", result)
        self.assertIn("VALUES (2024, 73);", result)

    def test_date_keeps_zero_components_and_rejects_invalid_month(self):
        def packed(year, month, day):
            return ((year << 9) | (month << 5) | day).to_bytes(3, "little")

        result = self.flashback((B.TYPE_DATE, b"", packed(0, 0, 0)),
                                (B.TYPE_DATE, b"", packed(2024, 3, 0)),
                                (B.TYPE_DATE, b"", packed(2024, 15, 1)))
        self.assertIn("VALUES ('0000-00-00', 73);", result)
        self.assertIn("VALUES ('2024-03-00', 73);", result)
        self.assertIn("invalid legacy DATE fields", result)
        self.assertEqual(result.count("INSERT INTO"), 2)

    def test_legacy_datetime_keeps_zero_date_and_rejects_invalid_clock(self):
        result = self.flashback((B.TYPE_DATETIME, b"", bytes(8)),
                                (B.TYPE_DATETIME, b"", struct.pack("<Q", 20240300125959)),
                                (B.TYPE_DATETIME, b"", struct.pack("<Q", 20240301250000)))
        self.assertIn("VALUES ('0000-00-00 00:00:00', 73);", result)
        self.assertIn("VALUES ('2024-03-00 12:59:59', 73);", result)
        self.assertIn("invalid legacy DATETIME fields", result)
        self.assertEqual(result.count("INSERT INTO"), 2)

    def test_legacy_timestamp_zero_is_not_unix_epoch(self):
        result = self.flashback((B.TYPE_TIMESTAMP, b"", bytes(4)),
                                (B.TYPE_TIMESTAMP, b"", struct.pack("<I", 0xffffffff)))
        self.assertIn("VALUES ('0000-00-00 00:00:00', 73);", result)
        self.assertIn("legacy TIMESTAMP outside MySQL range", result)
        self.assertEqual(result.count("INSERT INTO"), 1)

    def test_decimal_rejects_invalid_digit_group_and_keeps_scale(self):
        result = self.flashback((B.TYPE_NEWDECIMAL, b"\x03\x02", b"\x81\x64"),
                                (B.TYPE_NEWDECIMAL, b"\x03\x02", b"\x81\x14"))
        self.assertIn("invalid DECIMAL digit group", result)
        self.assertIn("VALUES ('1.20', 73);", result)
        self.assertEqual(result.count("INSERT INTO"), 1)

    def test_varchar_declared_limit_blocks_corrupt_row_for_both_prefix_widths(self):
        for size, width in ((2, 1), (256, 2)):
            with self.subTest(width=width):
                result = self.flashback(
                    (B.TYPE_VARCHAR, struct.pack("<H", size),
                     (size+1).to_bytes(width, "little") + b"x"*(size+1)),
                    (B.TYPE_VARCHAR, struct.pack("<H", size), (2).to_bytes(width, "little") + b"ok"))
                self.assertIn("invalid VARCHAR payload length", result)
                self.assertIn("VALUES ('ok', 73);", result)
                self.assertEqual(result.count("INSERT INTO"), 1)

    def test_default_latin1(self):
        result = self.flashback((B.TYPE_VARCHAR, b"\x08\0", b"\x02\xc3\xa9", bytes([2, 1, 8])))
        self.assertIn("VALUES ('Ã©', 73);", result)

    def test_charset_exception(self):
        result = self.flashback((B.TYPE_STRING, b"\xfe\x08", b"\x02\xd6\xd0", bytes([2, 3, 45, 0, 28])))
        self.assertIn("VALUES ('中', 73);", result)

    def test_binary_collation(self):
        result = self.flashback((B.TYPE_BLOB, b"\x01", b"\x02ok", bytes([3, 1, 63])))
        self.assertIn("VALUES (x'6f6b', 73);", result)

    def test_column_charset_utf16(self):
        result = self.flashback((B.TYPE_VARCHAR, b"\x08\0", b"\x02\x4e\x2d", bytes([3, 1, 54])))
        self.assertIn("VALUES ('中', 73);", result)

    def test_member_domains(self):
        for kind, tag, valid, invalid in [(B.TYPE_ENUM, 6, 2, 3), (B.TYPE_SET, 5, 3, 4)]:
            meta = bytes([kind, 1])
            domain = bytes([tag, 5, 2, 1, 65, 1, 66])
            result = self.flashback((B.TYPE_STRING, meta, bytes([invalid]), domain),
                                    (B.TYPE_STRING, meta, bytes([valid]), domain))
            self.assertIn("outside table_map domain", result)
            self.assertIn(f"VALUES ({valid}, 73);", result)
            self.assertNotIn(f"VALUES ({invalid}, 73);", result)

    def test_geometry_bytes(self):
        point = bytes(4) + struct.pack("<BIdd", 1, 1, 0, 0)
        result = self.flashback((B.TYPE_GEOMETRY, b"\x04", struct.pack("<I", len(point)) + point))
        self.assertIn(f"VALUES (x'{point.hex()}', 73);", result)

    def test_mixed_column_ordinals(self):
        kinds = [B.TYPE_LONG, B.TYPE_STRING, B.TYPE_VARCHAR, B.TYPE_LONG, B.TYPE_BLOB]
        codecs, domains = {}, {}
        B._column_metadata(2, bytes([8, 1, 63]), kinds, codecs, domains)
        self.assertEqual(codecs, {1: "latin1", 2: "binary", 4: "latin1"})
        with self.assertRaises(B.BinlogError):
            B._column_metadata(3, bytes([8, 63]), kinds, {}, {})
