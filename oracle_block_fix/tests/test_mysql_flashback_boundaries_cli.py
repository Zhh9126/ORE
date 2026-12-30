"""MySQL standalone flashback with synthetic CRC-protected binary logs."""
import contextlib
import io
from pathlib import Path
import struct
import tempfile
import unittest
import zlib

from mysqlrec import binlog as B
from mysqlrec.standalone import main


TABLE_ID = b"\x01" + bytes(7)
XID = B.XID_EVENT, struct.pack("<Q", 7)


def query(statement):
    return B.QUERY_EVENT, bytes(8) + b"\x02" + bytes(4) + b"db\0" + statement.encode()


def mapping(kind=B.TYPE_LONG, metadata=b"", *, names=b""):
    body = (TABLE_ID+b"\x02db\0\x01t\0\x01" + bytes([kind, len(metadata)]) +
            metadata+b"\0")
    if names:
        body += bytes([4, len(names)+1, len(names)]) + names
    return B.TABLE_MAP_EVENT, body


def delete(image):
    if isinstance(image, int):
        image = struct.pack("<i", image)
    return B.DELETE_ROWS_EVENT, TABLE_ID + b"\x02\0\x01\x01\0" + image


def binary_log(events):
    fde = bytearray(98)
    fde[:2], fde[56], fde[-1] = b"\x04\0", 19, 1
    data = bytearray(B.MAGIC)
    offsets = []
    for code, body in [(B.FORMAT_DESCRIPTION_EVENT, fde), *events]:
        size = 23+len(body)
        offsets.append(len(data))
        event = struct.pack("<IBIIIH", 100, code, 1, size, len(data)+size, 0) + body
        data.extend(event+struct.pack("<I", zlib.crc32(event)))
    return bytes(data), offsets[1:]


def transaction(value):
    return [query("BEGIN"), mapping(), delete(value), XID]


class FlashbackBoundariesCliTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.source = Path(folder.name) / "bin.000001"

    def flash(self, data, *options, columns="id"):
        self.source.write_bytes(data)
        output = io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
            code = main(["myflash", str(self.source), "COLS="+columns, *options])
        self.assertEqual(self.source.read_bytes(), data)
        return code, output.getvalue()

    def test_end_inside_commit_only_recovers_prior_transaction(self):
        data, offsets = binary_log(transaction(11) + transaction(22))
        for cutoff in (offsets[-1]+2, offsets[-1]+20):
            result, sql = self.flash(data, f"END={cutoff}")
            self.assertEqual(result, 0, sql)
            self.assertIn("VALUES (11);", sql)
            self.assertNotIn("VALUES (22);", sql)
            self.assertIn("end of input before a commit marker", sql)
        result, sql = self.flash(data, f"END={len(data)}")
        self.assertEqual(result, 0, sql)
        self.assertIn("VALUES (22);", sql)

    def test_chained_commit_needs_fresh_table_mapping(self):
        data, _ = binary_log([query("BEGIN"), mapping(), delete(11),
                              query("COMMIT AND CHAIN"), delete(22), XID, *transaction(33)])
        result, sql = self.flash(data)
        self.assertEqual(result, 0, sql)
        self.assertIn("VALUES (11);", sql)
        self.assertNotIn("VALUES (22);", sql)
        self.assertIn("without preceding table_map", sql)
        self.assertIn("VALUES (33);", sql)

    def test_file_end_markers_do_not_allow_later_xid_to_commit_pending_rows(self):
        for marker in ((B.STOP_EVENT, b""), (B.ROTATE_EVENT, struct.pack("<Q", 4)+b"bin.000002")):
            with self.subTest(marker=marker[0]):
                data, _ = binary_log([query("BEGIN"), mapping(), delete(11), marker, XID,
                                      *transaction(33)])
                result, sql = self.flash(data)
                self.assertEqual(result, 0, sql)
                self.assertNotIn("VALUES (11);", sql)
                self.assertIn("before a commit marker", sql)
                self.assertIn("VALUES (33);", sql)

    def test_text_with_backslashes_or_controls_is_independent_of_sql_mode(self):
        for mode in ("undo", "forward"):
            for value in (b"line\\path", b"line\\path\n\0\x1a"):
                with self.subTest(mode=mode, value=value):
                    data, _ = binary_log([query("BEGIN"), mapping(B.TYPE_VARCHAR, b"\x40\0"),
                                          delete(bytes([len(value)])+value), XID])
                    result, sql = self.flash(data, "MODE="+mode)
                    self.assertEqual(result, 0, sql)
                    self.assertIn(f"CONVERT(x'{value.hex()}' USING utf8mb4)", sql)

    def test_mismatched_explicit_layout_does_not_fall_back_to_table_map(self):
        data, _ = binary_log([query("BEGIN"), mapping(names=b"real_id"), delete(11), XID])
        result, sql = self.flash(data, columns="wrong_name,wrong_width")
        self.assertEqual(result, 0, sql)
        self.assertNotIn("VALUES (11);", sql)
        self.assertIn("COLS column count does not match row image", sql)
        result, sql = self.flash(data, columns="chosen_id")
        self.assertEqual(result, 0, sql)
        self.assertIn("(`chosen_id`) VALUES (11);", sql)

    def test_strict_mode_returns_failure_for_quarantine_but_keeps_verified_sql(self):
        data, _ = binary_log([*transaction(11), query("BEGIN"), delete(22), XID])
        dest = self.source.with_suffix(".sql")
        result, report = self.flash(data, "STRICT=1", f"OUT={dest}")
        self.assertEqual(result, 1, report)
        sql = dest.read_text()
        self.assertIn("VALUES (11);", sql)
        self.assertNotIn("VALUES (22);", sql)
        self.assertIn("without preceding table_map", report)
        rollback, _ = binary_log([query("BEGIN"), mapping(), delete(11), query("ROLLBACK")])
        result, report = self.flash(rollback, "STRICT=1")
        self.assertEqual(result, 0, report)
