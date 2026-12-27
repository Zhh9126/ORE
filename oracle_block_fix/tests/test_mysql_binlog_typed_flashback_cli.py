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
    def flashback(self, *cases):
        def tx(kind, meta, value):
            table_map = table + b"\x02db\0\x01t\0\x02" + bytes([kind, B.TYPE_LONG])
            table_map += bytes([len(meta)]) + meta + b"\0"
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
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "bin.000001"
            path.write_bytes(binary)
            output, errors = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors):
                rc = CliRunner(["myflash", str(path), "TABLE=t", "SCHEMA=db", "COLS=v,tail"]).run()
            self.assertEqual(path.read_bytes(), binary)
        self.assertEqual(rc, 0, errors.getvalue())
        return output.getvalue()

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
