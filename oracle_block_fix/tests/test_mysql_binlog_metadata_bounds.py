"""Strict MySQL binlog variable-width metadata must fail closed through CLI."""
import contextlib
import io
import struct
import tempfile
import unittest
import zlib
from pathlib import Path

from cli.commands import CliRunner
from mysqlrec import binlog as B


class BinlogMetadataBoundsCliTests(unittest.TestCase):
    def _run(self, kind, meta, raw):
        table = b"\x01" + bytes(7)
        fde = bytearray(98)
        fde[:2], fde[56], fde[-1] = b"\x04\0", 19, 1
        data = bytearray(B.MAGIC)

        def frame(code, body):
            size = 19 + len(body) + 4
            event = struct.pack("<IBIIIH", 100, code, 1, size, len(data)+size, 0)+body
            data.extend(event + struct.pack("<I", zlib.crc32(event)))

        def query(sql):
            return B.QUERY_EVENT, bytes(8)+b"\x02"+bytes(4)+b"db\0"+sql.encode("ascii")

        def tx(column_type, metadata, value):
            table_map = (table+b"\x02db\0\x01t\0\x01"+bytes([column_type])
                         +bytes([len(metadata)])+metadata+b"\0")
            row = table+b"\x02\0\x01\x01\0"+value
            return [query("BEGIN"), (B.TABLE_MAP_EVENT, table_map),
                    (B.DELETE_ROWS_EVENT, row), (B.XID_EVENT, struct.pack("<Q", 7))]

        frame(B.FORMAT_DESCRIPTION_EVENT, fde)
        for code, body in tx(kind, meta, raw):
            frame(code, body)
        # A healthy transaction after the malformed row proves the decoder
        # quarantines only the damaged transaction and resumes at BEGIN.
        for code, body in tx(B.TYPE_LONG, b"", struct.pack("<i", 73)):
            frame(code, body)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/"bin.000001"
            path.write_bytes(data)
            out = io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                rc = CliRunner(["myflash", str(path), "TABLE=t", "SCHEMA=db", "COLS=v"]).run()
            self.assertEqual(path.read_bytes(), data)
        self.assertEqual(rc, 0, out.getvalue())
        return out.getvalue()

    def test_blob_zero_length_prefix_width_is_rejected(self):
        out = self._run(B.TYPE_BLOB, b"\0", b"\x01x")
        self.assertIn("invalid BLOB/GEOMETRY length-prefix width", out)
        self.assertIn("VALUES (73);", out)
        self.assertEqual(out.count("INSERT INTO"), 1)

    def test_blob_width_above_four_is_rejected(self):
        out = self._run(B.TYPE_BLOB, b"\x05", b"\x01x")
        self.assertIn("invalid BLOB/GEOMETRY length-prefix width", out)
        self.assertIn("VALUES (73);", out)
        self.assertEqual(out.count("INSERT INTO"), 1)

    def test_geometry_invalid_prefix_width_is_rejected(self):
        out = self._run(B.TYPE_GEOMETRY, b"\x05", b"\x01x")
        self.assertIn("invalid BLOB/GEOMETRY length-prefix width", out)
        self.assertIn("VALUES (73);", out)
        self.assertEqual(out.count("INSERT INTO"), 1)

    def test_enum_storage_width_three_is_rejected(self):
        out = self._run(B.TYPE_STRING, bytes([B.TYPE_ENUM, 3]), b"\x01\0\0")
        self.assertIn("invalid ENUM storage width", out)
        self.assertIn("VALUES (73);", out)
        self.assertEqual(out.count("INSERT INTO"), 1)

    def test_set_storage_width_nine_is_rejected(self):
        out = self._run(B.TYPE_STRING, bytes([B.TYPE_SET, 9]), bytes(9))
        self.assertIn("invalid SET storage width", out)
        self.assertIn("VALUES (73);", out)
        self.assertEqual(out.count("INSERT INTO"), 1)

    def test_truncated_blob_length_prefix_and_payload_are_rejected(self):
        with self.subTest("prefix"):
            out = self._run(B.TYPE_BLOB, b"\x04", b"\x01")
            self.assertIn("truncated BLOB/GEOMETRY length prefix", out)
        with self.subTest("payload"):
            out = self._run(B.TYPE_BLOB, b"\x01", b"\x05xy")
            self.assertIn("truncated BLOB/GEOMETRY payload", out)


if __name__ == "__main__":
    unittest.main()
