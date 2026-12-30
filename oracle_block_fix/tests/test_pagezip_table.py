import hashlib
import sqlite3
import struct
import tempfile
import unittest
from pathlib import Path

from mysqlrec.pagezip_table import export, NULL
if __package__:
    from . import test_mysql_pagezip as fixture, test_pagezip_field as lob
else:
    import test_mysql_pagezip as fixture, test_pagezip_field as lob


def leaf(n, prev, nxt, key):
    page = bytearray(fixture.ClusteredTest().frame(
        slots=(125,), records=1, heap_top=144, stream=b"key1AA",
        modification_log=b"\x02"+struct.pack(">IH", 2**31+key, 32771)+b"\0"))
    struct.pack_into(">III", page, 4, n, prev, nxt)
    return page


class Table(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.source = Path(tmp.name)/"in.ibd"
        self.output = Path(tmp.name)/"out.db"

    def run_export(self, a=1, b=2, prev=2, **kw):
        self.source.write_bytes(bytes(1024)+leaf(1, prev, NULL, b)+leaf(2, NULL, 1, a))
        return export(self.source, self.output, size=1024, space=0, index=1234,
                      columns="id:int4!,v:int2!", count=2, **kw)

    def test_log_and_chain(self):
        expected = hashlib.sha256(b'{"id":1,"v":3}\n{"id":2,"v":3}\n').hexdigest()
        report = self.run_export(expected=expected)
        self.assertEqual((report["updates"], report["leaves"]), (2, 2))
        db = sqlite3.connect(self.output)
        self.addCleanup(db.close)
        self.assertEqual(db.execute("SELECT leaf FROM recovered ORDER BY seq").fetchall(), [(2,), (1,)])
        with self.assertRaises(FileExistsError):
            self.run_export()

    def test_reject_partial(self):
        for opts in (dict(prev=7), dict(b=1), dict(expected="0"*64)):
            with self.assertRaises((ValueError, sqlite3.IntegrityError)):
                self.run_export(**opts)
            self.assertFalse(self.output.exists())

    def test_external(self):
        data = bytearray(lob.image())
        struct.pack_into(">II", data, 7*1024+8, NULL, NULL)
        self.source.write_bytes(data)
        result = export(self.source, self.output, size=1024, space=0, index=1234,
                        columns="id:int4!,v:blob!", count=2)
        self.assertEqual(result["external"], 2)
        db = sqlite3.connect(self.output)
        self.addCleanup(db.close)
        self.assertEqual(db.execute("SELECT value FROM external_fields WHERE seq=2").fetchone()[0],
                         lob.VALUE)
