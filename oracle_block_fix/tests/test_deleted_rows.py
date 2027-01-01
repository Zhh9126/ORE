import argparse
import hashlib
import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

from recovery import deleted_rows as dr


class DeletedRows(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.out = self.root / '候选 rows.jsonl'
        self.old = self.root / 'old'
        self.new = self.root / 'new'
        self.old.write_bytes(b'{"id":1,"v":null}\n{"id":2,"v":3.14159265358979323846}\n')
        self.new.write_bytes(b'{"id":1,"v":"changed"}\n{"id":3,"v":"added"}\n')
        self.parser = argparse.ArgumentParser()
        dr.register(self.parser)

    def argv(self, engine='mysql'):
        return [engine, str(self.out), '--pk', 'id', '--before', str(self.old),
                '--after', str(self.new), '--before-count', '2', '--after-count', '2']

    def args(self, **kw):
        a = self.parser.parse_args(self.argv())
        vars(a).update(kw)
        return a

    def test_cli_all_engines(self):
        for engine in dr.ENGINES:
            with self.subTest(engine=engine):
                r = subprocess.run([sys.executable, 'oracle_block_fix.py', 'recover-deleted',
                                    *self.argv(engine)], capture_output=True, cwd=Path(__file__).resolve().parents[1])
                self.assertEqual(r.returncode, 0, r.stderr)
                report = json.loads(r.stdout)
                self.assertEqual([report[k] for k in ('candidates', 'changed', 'added')], [1, 1, 1])
                self.assertEqual(self.out.read_bytes(), self.old.read_bytes().splitlines(True)[1])
                self.assertEqual(report['sha256'], hashlib.sha256(self.out.read_bytes()).hexdigest())
                self.out.unlink()

    def test_composite_and_empty_after(self):
        self.old.write_bytes(b'{"id":1,"v":"a"}\n{"id":1,"v":"b"}\n')
        self.new.write_bytes(b'')
        with self.assertRaisesRegex(ValueError, 'count mismatch'):
            dr.recover(self.args(pk='id,v'))
        self.assertFalse(self.out.exists())
        self.assertEqual(dr.recover(self.args(pk='id,v', after_count=0))['candidates'], 2)
        self.assertEqual(self.out.read_bytes(), self.old.read_bytes())

    def test_invalid_evidence(self):
        for line in ('{"id":1,"v":0}', '{"id":null,"v":0}', '{"id":"2","v":0}',
                     '{"id":true,"v":0}', '{"id":2,"id":3,"v":0}', '{"id":2}', '{'):
            with self.subTest(line=line):
                self.new.write_text('{"id":1,"v":0}\n' + line, encoding='utf8')
                with self.assertRaises(ValueError):
                    dr.recover(self.args())
                self.assertFalse(self.out.exists())

    def test_no_clobber(self):
        with self.assertRaises(ValueError):
            dr.recover(self.args(output=str(self.old)))
        self.assertEqual(len(self.old.read_bytes().splitlines()), 2)

    def test_live_dbapi_two_snapshots(self):
        # SQLite exercises two actual read-only connections, not vendor ODBC compatibility.
        queries = []
        for name, ids in [('old_db', (1, 2)), ('new_db', (2, 3))]:
            with closing(sqlite3.connect(str(self.root / name))) as db:
                db.execute('CREATE TABLE t(id INTEGER PRIMARY KEY, v BLOB)')
                db.executemany('INSERT INTO t VALUES (?,?)', [(i, b'\x00\xff') for i in ids])
                db.commit()

        def connect(name):
            db = sqlite3.connect((self.root / name).as_uri() + '?mode=ro', uri=True)
            db.set_trace_callback(queries.append)
            return db

        for engine in dr.ENGINES:
            with self.subTest(engine=engine):
                a = self.args(engine=engine, before=None, after=None, table='main.t',
                              before_dsn='old_db', dsn='new_db')
                report = dr.recover(a, connect)
                self.assertEqual(report['unchanged'], 1)
                self.assertEqual(json.loads(self.out.read_bytes()), {'id': 1, 'v': {'$binary_base64': 'AP8='}})
                self.out.unlink()
        self.assertEqual(len(queries), 14)
        self.assertTrue(all(q.startswith('SELECT ') for q in queries))

    def test_dialects_and_rejections(self):
        self.assertEqual(dr.query('oracle', 'HR.T', 42), 'SELECT * FROM "HR"."T" AS OF SCN 42')
        ts = '2026-12-01T01:02:03.1234567'
        self.assertEqual(dr.query('mssql', 'dbo.T', as_of=ts),
                         "SELECT * FROM [dbo].[T] FOR SYSTEM_TIME AS OF '" + ts + "'")
        for kw in [dict(scn=-1), dict(as_of=ts), dict(engine='mssql', as_of=ts+"';"),
                   dict(table='a.b;drop'), dict(dsn='a;PWD=test')]:
            a = self.args(after=None, table='a.b', dsn='live')
            vars(a).update(kw)
            with self.assertRaises(ValueError):
                dr.recover(a, lambda _: self.fail('unexpected connection'))

    def test_integral_decimal_key(self):
        self.new.write_text(json.dumps(dict(id=dr._value(Decimal('1.00')), v=None)), encoding='utf8')
        result = dr.recover(self.args(after_count=1))
        self.assertEqual((result['candidates'], result['unchanged']), (1, 1))

    def test_driver_failure_redacted(self):
        def broken(name):
            raise RuntimeError('secret')
        with self.assertRaisesRegex(ValueError, '^ODBC read failed'):
            dr.recover(self.args(after=None, dsn='live', table='a.b'), broken)
        self.assertFalse(self.out.exists())

    def test_publish_race(self):
        import os
        def race(src, dest):
            Path(dest).write_bytes(b'keep')
            raise FileExistsError()
        with patch.object(dr.os, 'rename' if os.name == 'nt' else 'link', race):
            with self.assertRaises(FileExistsError):
                dr.recover(self.args())
        self.assertEqual(self.out.read_bytes(), b'keep')

    def test_mixed_file_and_current(self):
        def connect(name):
            db = sqlite3.connect(':memory:')
            db.execute('CREATE TABLE t(id INTEGER, v TEXT)')
            db.execute('INSERT INTO t VALUES (1,NULL)')
            return db
        result = dr.recover(self.args(after=None, dsn='current', table='main.t', after_count=1), connect)
        self.assertEqual(result['unchanged'], 1)
        self.assertEqual(result['candidates'], 1)

    def test_reviewed_subset_preserves_post_event_changes(self):
        self.old.write_bytes(self.old.read_bytes() + b'{"id":4,"v":"legitimate delete"}\n')
        review = self.root / 'review.jsonl'
        review.write_bytes(b'{"v":3.14159265358979323846,"id":2}\n')
        expected = self.new.read_bytes() + self.old.read_bytes().splitlines(True)[1]
        for engine in dr.ENGINES:
            with self.subTest(engine=engine):
                a = self.args(engine=engine, before_count=3, restore_reviewed=str(review))
                result = dr.recover(a)
                self.assertEqual(self.out.read_bytes(), expected)
                self.assertEqual([result[k] for k in ('restored', 'excluded', 'snapshot_rows')], [1, 1, 3])
                self.assertFalse(result['applied'])
                self.assertEqual(result['sha256'], hashlib.sha256(expected).hexdigest())
                self.out.unlink()

    def test_review_rejects_conflict_tampering_duplicates_and_empty(self):
        review = self.root / 'review.jsonl'
        ok = self.old.read_bytes().splitlines(True)[1]
        for bad in [b'', ok + ok, ok + b'{"id":1,"v":null}', b'{"id":9,"v":null}',
                    b'{"id":2,"v":3.14159265358979323847}', b'{"id":2}', b'{"id":"2","v":3}']:
            with self.subTest(bad=bad):
                review.write_bytes(bad)
                with self.assertRaises(ValueError):
                    dr.recover(self.args(restore_reviewed=str(review)))
                self.assertFalse(self.out.exists())

    def test_review_after_complete_deletion_with_composite_key(self):
        self.old.write_bytes(b'{"id":1,"v":"a"}\n{"id":1,"v":"b"}\n')
        self.new.write_bytes(b'')
        result = dr.recover(self.args(after_count=0, pk='id,v', restore_reviewed=str(self.old)))
        self.assertEqual(result['restored'], 2)
        self.assertEqual(self.out.read_bytes(), self.old.read_bytes())
