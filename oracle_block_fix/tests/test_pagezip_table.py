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

    def test_reference_readback(self):
        ref = self.source.with_suffix(".jsonl")
        ref.write_bytes(b'{"id":1,"v":3}\n{"id":2,"v":3}\n')
        result = self.run_export(reference=ref)
        self.assertEqual(result["reference_rows_matched"], 2)
        self.assertTrue(result["source_digest_matched"])

    def test_reference_mismatch_never_publishes(self):
        ref = self.source.with_suffix(".jsonl")
        for tail, error in [(b"", "row 2, leaf 1"), (b'{"id":2,"v":4}\n', "row 2, leaf 1"),
                            (b'{"id":2,"v":3}\n{}\n', "extra rows")]:
            ref.write_bytes(b'{"id":1,"v":3}\n'+tail)
            with self.assertRaisesRegex(ValueError, error):
                self.run_export(reference=ref)
            self.assertFalse(self.output.exists())

    def test_log_and_chain(self):
        expected = hashlib.sha256(b'{"id":1,"v":3}\n{"id":2,"v":3}\n').hexdigest()
        report = self.run_export(expected=expected)
        self.assertEqual((report["updates"], report["leaves"]), (2, 2))
        db = sqlite3.connect(self.output)
        self.addCleanup(db.close)
        self.assertEqual(db.execute("SELECT leaf FROM recovered ORDER BY seq").fetchall(), [(2,), (1,)])
        with self.assertRaises(FileExistsError):
            self.run_export()

    def test_broken_backlink_requires_verified_rows(self):
        digest = hashlib.sha256(b'{"id":1,"v":3}\n{"id":2,"v":3}\n').hexdigest()
        with self.assertRaisesRegex(ValueError, "digest mismatch"):
            self.run_export(prev=7, expected="0"*64)
        self.assertFalse(self.output.exists())
        self.assertEqual(self.run_export(prev=7, expected=digest)["leaf_order"], "forward_only")

    def test_broken_next_uses_reverse_order(self):
        self.source.write_bytes(bytes(1024)+leaf(1,2,NULL,2)+leaf(2,NULL,7,1))
        ref = self.source.with_suffix(".jsonl")
        ref.write_bytes(b'{"id":1,"v":3}\n{"id":2,"v":3}\n')
        result = export(self.source, self.output, size=1024, space=0, index=1234,
                        columns="id:int4!,v:int2!", count=2, reference=ref)
        self.assertEqual(result["leaf_order"], "backward_only")

    def test_both_directions_damaged(self):
        # Physical order 1,2,3; logical order 3,1,2. Neither direction spans all pages.
        self.source.write_bytes(bytes(1024)+leaf(1,3,2,2)+leaf(2,9,NULL,3)+leaf(3,NULL,9,1))
        opts = dict(size=1024, space=0, index=1234, columns="id:int4!,v:int2!", count=3)
        with self.assertRaises(ValueError):
            export(self.source, self.output, **opts)
        with self.assertRaisesRegex(ValueError, "digest mismatch"):
            export(self.source, self.output, expected="0"*64, **opts)
        self.assertFalse(self.output.exists())
        expected = hashlib.sha256(b'{"id":1,"v":3}\n{"id":2,"v":3}\n{"id":3,"v":3}\n').hexdigest()
        result = export(self.source, self.output, expected=expected, **opts)
        self.assertEqual((result["leaf_order"], result["reconstructed_links"]), ("complementary",2))

    def test_missing_both_boundary_pointers(self):
        self.source.write_bytes(bytes(1024)+leaf(1,9,NULL,2)+leaf(2,NULL,9,1))
        opts = dict(size=1024, space=0, index=1234, columns="id:int4!,v:int2!", count=2)
        with self.assertRaises(ValueError):
            export(self.source, self.output, **opts)
        with self.assertRaisesRegex(ValueError,"digest mismatch"):
            export(self.source, self.output, expected="0"*64, **opts)
        self.assertFalse(self.output.exists())
        ref = self.source.with_suffix(".jsonl")
        ref.write_bytes(b'{"id":1,"v":3}\n{"id":2,"v":3}\n')
        report = export(self.source, self.output, reference=ref, **opts)
        self.assertEqual((report["leaf_order"],report["reconstructed_links"]),("integer_ranges",2))

    def test_no_guessing_missing_edges(self):
        from mysqlrec.pagezip_table import _complementary_order
        self.assertIsNone(_complementary_order({1:(NULL,9),2:(9,NULL)}))
        self.assertIsNone(_complementary_order({1:(2,2),2:(1,1),3:(NULL,NULL)}))
        with self.assertRaisesRegex(ValueError, "ambiguous"):
            _complementary_order({1:(NULL,2),2:(3,NULL),3:(NULL,2)})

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

    def test_binary_batch(self):
        from mysqlrec.pagezip_sql import emit
        data = leaf(1, NULL, NULL, 1)
        self.source.write_bytes(bytes(1024)+data)
        result = export(self.source, self.output, size=1024, space=0, index=1234,
                        columns="id:int4!,v:binary(2)!", count=1)
        out = self.output.with_suffix(".sql")
        expected = hashlib.sha256(b'{"id":1,"v":{"hex":"8003"}}\n').hexdigest()
        self.assertEqual(result["sha256"], expected)
        emit(self.output, out, table="restore_t", expected=expected)
        self.assertIn("VALUES (1,X'8003');", out.read_text())
        with self.assertRaises(FileExistsError):
            emit(self.output, out, table="restore_t", expected=expected)

    def test_insert_rejects_tampering(self):
        from mysqlrec.pagezip_sql import emit
        report = self.run_export()
        out = self.output.with_suffix(".sql")
        with self.assertRaises(ValueError):
            emit(self.output, out, table="bad;name", expected=report["sha256"])
        db = sqlite3.connect(self.output)
        db.execute("DELETE FROM recovered WHERE seq=2")
        db.commit()
        db.close()
        with self.assertRaises(ValueError):
            emit(self.output, out, table="t", expected=report["sha256"])
        self.assertFalse(out.exists())

    def test_binary_and_text_literals(self):
        from mysqlrec.innodb import parse_columns
        from mysqlrec.pagezip_sql import literal
        a,b,c = parse_columns("a:blob,b:varchar(30),c:uint2!")
        self.assertEqual(literal(a, {"hex": "00ff"}), "X'00ff'")
        self.assertEqual(literal(a, {"hex": ""}), "X''")
        self.assertEqual(literal(a, None), "NULL")
        self.assertEqual(literal(b, "'字"), "CONVERT(X'27e5ad97' USING utf8mb4)")
        for col, value in [(a, {"hex": "00';"}), (c, -1), (c, True), (c, None)]:
            with self.assertRaises(ValueError):
                literal(col, value)

    def test_sql_with_replayed_external_binary(self):
        import json
        from mysqlrec.pagezip_sql import emit
        data = bytearray(lob.image(log=b"\x04\xc0\x16key2\xff\x00\0"))
        struct.pack_into(">II", data, 7*1024+8, NULL, NULL)
        self.source.write_bytes(data)
        rows = [dict(id=int.from_bytes(key, "big")-2**31,
                     v={"hex": (prefix+b"onemiddleend").hex()})
                for key, prefix in [(b"key1", b"AB"), (b"key2", b"\xff\x00")]]
        expected = hashlib.sha256(b"".join(
            (json.dumps(row, separators=(",", ":"))+"\n").encode() for row in rows)).hexdigest()
        export(self.source, self.output, size=1024, space=0, index=1234, expected=expected,
               columns="id:int4!,v:blob!", count=2)
        out = self.output.with_suffix(".sql")
        emit(self.output, out, table="restored", expected=expected)
        self.assertIn("X'ff006f6e656d6964646c65656e64'", out.read_text())
        self.assertEqual(self.source.read_bytes(), data)
        # Execute the generated INSERTs unchanged on an independent SQL
        # engine. MySQL's session settings and transaction use its own dialect.
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.execute("CREATE TABLE restored (id INTEGER PRIMARY KEY, v BLOB)")
        statements = out.read_text().splitlines()
        self.assertEqual(statements[1], "START TRANSACTION;")
        self.assertEqual(statements[-1], "COMMIT;")
        with db:
            for statement in statements[2:-1]:
                db.execute(statement)
        self.assertEqual(db.execute("SELECT id, v FROM restored ORDER BY id").fetchall(),
                         [(row["id"], bytes.fromhex(row["v"]["hex"])) for row in rows])


class Discovery(unittest.TestCase):
    def check(self, duplicate=False, flags=2, expected=True):
        from mysqlrec.pagezip_table import discover_export
        with tempfile.TemporaryDirectory() as tmp:
            src, dst = Path(tmp)/"in.ibd", Path(tmp)/"out.db"
            head = bytearray(1024)
            struct.pack_into(">H",head,24,8)
            struct.pack_into(">I",head,54,flags)
            alt = leaf(2,NULL,NULL,1 if duplicate else 2)
            struct.pack_into(">Q",alt,66,5678)
            src.write_bytes(head+leaf(1,NULL,NULL,1)+alt)
            digest = hashlib.sha256(b'{"id":1,"v":3}\n').hexdigest()
            try:
                return discover_export(src,dst,columns="id:int4!,v:int2!",count=1,
                                       expected=digest if expected else None)
            except ValueError:
                self.assertFalse(dst.exists())
                raise

    def test_unique_index(self):
        self.assertEqual(self.check()["index"],1234)

    def test_ambiguous(self):
        with self.assertRaisesRegex(ValueError,"multiple"):
            self.check(duplicate=True)

    def test_bad_flags_or_absent_reference(self):
        for opts in (dict(flags=0),dict(expected=False)):
            with self.assertRaises(ValueError):
                self.check(**opts)
