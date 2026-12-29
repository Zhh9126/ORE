import struct
import tempfile
import unittest
import zlib
from pathlib import Path
from uuid import UUID

from mysqlrec import binlog as b
from mysqlrec.gtid_undo import extract

SID = UUID(int=123)
TARGET = str(SID) + ":9"


def event(code, body):
    header = struct.pack("<IBIIIH", 1, code, 1, 23 + len(body), 0, 0)
    return header + body + struct.pack("<I", zlib.crc32(header + body))


def query(sql):
    return event(b.QUERY_EVENT, bytes(14) + sql)


FDE = b.MAGIC + event(b.FORMAT_DESCRIPTION_EVENT,
                      b"\x04" + bytes(55) + b"\x13" + bytes(40) + b"\x01")
BEGIN = event(b.GTID_LOG_EVENT, b"\0" + SID.bytes + struct.pack("<Q", 9)) + query(b"BEGIN")
TABLE = event(b.TABLE_MAP_EVENT, bytes(8) + b"\1d\0\1t\0\1\3\0\0")
HEADER = bytes(8) + b"\2\0\1\1"
ONE = b"\0" + struct.pack("<i", 1)
TWO = b"\0" + struct.pack("<i", 2)
DELETE = event(b.DELETE_ROWS_EVENT, HEADER + ONE + TWO)
XID = event(b.XID_EVENT, struct.pack("<Q", 42))
TX = BEGIN + TABLE + DELETE + XID


class UndoTest(unittest.TestCase):
    def read(self, raw, target=TARGET):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "mysql.000001"
            path.write_bytes(FDE + raw)
            return extract(path, target)

    def test_reverse_order(self):
        result = self.read(TX)
        self.assertEqual(result["xid"], 42)
        self.assertEqual(result["end"], len(FDE + TX))
        self.assertEqual([r["replacement"] for r in result["undo"]], [[2], [1]])

    def test_mixed(self):
        rows = event(b.WRITE_ROWS_EVENT, HEADER + ONE)
        rows += event(b.UPDATE_ROWS_EVENT, HEADER + b"\1" + ONE + TWO)
        undo = self.read(BEGIN + TABLE + rows + query(b"COMMIT"))["undo"]
        self.assertEqual([(r["action"], r["expected"], r["replacement"]) for r in undo],
                         [("update", [2], [1]), ("delete", [1], None)])

    def test_reject(self):
        for raw in [TX + TX, TX[:-1], TX[:-len(XID)], TX + b"x",
                    BEGIN + TABLE + DELETE + query(b"ROLLBACK"),
                    BEGIN + TABLE + DELETE + query(b"DELETE FROM t") + XID,
                    TX[:-1] + bytes([TX[-1] ^ 1])]:
            with self.subTest(size=len(raw)), self.assertRaises(b.BinlogError):
                self.read(raw)

    def test_select(self):
        other = event(b.GTID_LOG_EVENT, b"\0" + SID.bytes + struct.pack("<Q", 8))
        prefix = other + query(b"BEGIN") + TABLE + DELETE + XID
        self.assertEqual(self.read(prefix + TX)["start"], len(FDE + prefix))
        with self.assertRaises(b.BinlogError):
            self.read(prefix)

    def test_minimal(self):
        table = event(b.TABLE_MAP_EVENT, bytes(8) + b"\1d\0\1t\0\2\3\3\0\0")
        rows = event(b.DELETE_ROWS_EVENT, HEADER[:-2] + b"\2\1" + ONE)
        with self.assertRaisesRegex(b.BinlogError, "incomplete row"):
            self.read(BEGIN + table + rows + XID)

    def test_binary_and_null(self):
        table = event(b.TABLE_MAP_EVENT, bytes(8) + b"\1d\0\1t\0\1\xfc\1\1\1")
        rows = event(b.DELETE_ROWS_EVENT, HEADER + b"\0\2\xff\xfe\1")
        undo = self.read(BEGIN + table + rows + XID)["undo"]
        self.assertEqual([r["replacement"] for r in undo], [[None], [{"hex": "fffe"}]])
