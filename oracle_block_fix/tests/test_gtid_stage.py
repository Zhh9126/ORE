"""Real sqlite DML with a small adapter for MySQL session/metadata syntax."""
import sqlite3
import tempfile
import unittest
from pathlib import Path

from mysqlrec.gtid_stage import Conflict, stage
from mysqlrec import binlog as b
if __package__:
    from .test_gtid_undo import event, TARGET, FDE, BEGIN, HEADER, ONE, TWO, XID
else:
    from test_gtid_undo import event, TARGET, FDE, BEGIN, HEADER, ONE, TWO, XID

TABLE = event(b.TABLE_MAP_EVENT, bytes(8) + b"\1d\0\1t\0\1\3\0\0\4\3\2id")


class Session:
    def __init__(self, rows):
        self.db = sqlite3.connect(":memory:")
        self.db.execute("create table src(id integer primary key)")
        self.db.executemany("insert into src values (?)", [(i,) for i in rows])
        self.db.commit()
        self.rolled = self.closed = False
        self.fields = [("id", "int", "int", "PRI", None, "", "InnoDB")]

    def cursor(self):
        return Cursor(self)

    def rollback(self):
        self.db.rollback()
        self.rolled = True

    def commit(self):
        self.db.commit()

    def close(self):
        self.closed = True
        self.db.close()


class Cursor:
    def __init__(self, session):
        self.session = session
        self.c = session.db.cursor()

    def execute(self, sql, args=()):
        if sql.startswith("SET TRANSACTION"):
            return
        if sql.startswith("START TRANSACTION"):
            sql = "BEGIN"
        if sql.startswith("SELECT c.COLUMN_NAME"):
            self.metadata = True
            return
        self.metadata = False
        sql = sql.replace(" LIKE `d`.`t`", "(id integer primary key)")
        self.c.execute(sql.replace("`d`.`t`", "src").replace("%s", "?"), args)
        self.rowcount = self.c.rowcount

    def fetchall(self):
        return self.session.fields if self.metadata else self.c.fetchall()

    def close(self):
        self.c.close()


class StageTest(unittest.TestCase):
    def run_stage(self, session, events):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "log"
            path.write_bytes(FDE + BEGIN + TABLE + events + XID)
            with stage(path, TARGET, lambda: session) as (db, tables):
                def ids(table):
                    return db.db.execute("SELECT * FROM " + table + " ORDER BY id").fetchall()
                return ids("src"), ids(tables["`d`.`t`"])

    def test_restore_delete(self):
        session = Session([])
        self.assertEqual(self.run_stage(session, event(b.DELETE_ROWS_EVENT, HEADER + ONE + TWO)),
                         ([], [(1,), (2,)]))
        self.assertTrue(session.closed)

    def test_change_key(self):
        rows = event(b.UPDATE_ROWS_EVENT, HEADER + b"\1" + ONE + TWO)
        self.assertEqual(self.run_stage(Session([2]), rows), ([(2,)], [(1,)]))

    def test_reverse_chain(self):
        rows = event(b.WRITE_ROWS_EVENT, HEADER + ONE)
        rows += event(b.UPDATE_ROWS_EVENT, HEADER + b"\1" + ONE + TWO)
        self.assertEqual(self.run_stage(Session([2]), rows), ([(2,)], []))

    def test_late_collision(self):
        session = Session([1])
        with self.assertRaisesRegex(Conflict, "occupied"):
            self.run_stage(session, event(b.DELETE_ROWS_EVENT, HEADER + ONE + TWO))
        self.assertTrue(session.rolled and session.closed)

    def test_missing_post_image(self):
        with self.assertRaisesRegex(Conflict, "post-image"):
            self.run_stage(Session([]), event(b.WRITE_ROWS_EVENT, HEADER + ONE))

    def test_schema(self):
        session = Session([])
        session.fields = []
        with self.assertRaisesRegex(Conflict, "metadata"):
            self.run_stage(session, event(b.DELETE_ROWS_EVENT, HEADER + ONE))
