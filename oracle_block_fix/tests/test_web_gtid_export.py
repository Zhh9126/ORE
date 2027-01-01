"""Binary binlog -> Web preview -> staged SQLite DML -> verified export."""
import hashlib
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from core.constants import ObfError
from web.api import ApiHandler
if __package__:
    from . import test_gtid_stage as s
else:
    import test_gtid_stage as s


class Cursor(s.Cursor):
    @property
    def description(self):
        return self.c.description

    def fetchmany(self, size):
        return self.c.fetchmany(size)


class Session(s.Session):
    def cursor(self):
        return Cursor(self)


class WebExport(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.log = self.root / "mysql-bin.000001"
        self.rows = s.event(s.b.DELETE_ROWS_EVENT, s.HEADER + s.ONE + s.TWO)
        self.api = ApiHandler.__new__(ApiHandler)
        self.source = dict(engine="mysql", id="a", host="prod", port=3306,
                           binlogdir=tmp.name)
        self.target = dict(engine="mysql", id="b", host="copy", port=3306,
                           service="d", user="review")
        self.driver = Mock()
        for item in (patch.dict(os.environ, AIDBM_RECOVERY_DIR=tmp.name),
                     patch.dict("sys.modules", pymysql=self.driver),
                     patch.object(self.api, "_instance", side_effect=lambda f:
                                  {"a": self.source, "b": self.target}[f["id"][0]])):
            item.start()
            self.addCleanup(item.stop)

    def preview(self, table=""):
        self.log.write_bytes(s.FDE + s.BEGIN + s.TABLE + self.rows + s.XID)
        form = {"id": ["a"], "log": [self.log.name], "table": [table]}
        data = self.api.handle_online_mysql_flash(form)
        if table:
            return data["gtids"]
        return dict(form, target_id=["b"], gtid=[data["gtids"][0]],
                    binlog_sha256=[data["binlog_sha256"]])

    def export(self, rows):
        self.driver.connect.return_value = session = Session(rows)
        result = self.api.handle_online_mysql_apply(self.preview())
        self.assertTrue(session.closed)
        self.assertEqual(self.driver.connect.call_args[1]["host"], "copy")
        path = Path(result["out"])
        meta = json.loads(path.read_text())["tables"]["`d`.`t`"]
        raw = (path.parent / meta["file"]).read_bytes()
        self.assertEqual(meta["sha256"], hashlib.sha256(raw).hexdigest())
        self.assertEqual(meta["rows"], len(raw.splitlines()))
        self.assertEqual(meta["columns"], ["id"])
        return sorted(map(json.loads, raw.splitlines()))

    def test_restore_and_preserve_survivor(self):
        self.assertEqual(self.export([3]), [[1], [2], [3]])

    def test_reverse_update_and_insert(self):
        self.rows = s.event(s.b.WRITE_ROWS_EVENT, s.HEADER + s.ONE)
        self.rows += s.event(s.b.UPDATE_ROWS_EVENT, s.HEADER + b"\1" + s.ONE + s.TWO)
        self.assertEqual(self.export([2]), [])

    def test_collision(self):
        self.driver.connect.return_value = session = Session([1])
        with self.assertRaisesRegex(ObfError, "occupied"):
            self.api.handle_online_mysql_apply(self.preview())
        self.assertTrue(session.rolled and session.closed)
        self.assertFalse(list(self.root.rglob("*.jsonl")))

    def test_legacy_filter_source_and_stale(self):
        self.assertEqual(self.preview("t"), [])
        form = self.preview()
        for extra in (dict(limit=["1"], sql_file=["x"]), dict(target_id=["a"]),
                      dict(log=["../x"])):
            with self.assertRaises(ObfError):
                self.api.handle_online_mysql_apply(dict(form, **extra))
        self.log.write_bytes(b"rotated")
        with self.assertRaisesRegex(ObfError, "binlog 已变化"):
            self.api.handle_online_mysql_apply(form)
        self.driver.connect.assert_not_called()

    def test_short_fetch_never_publishes(self):
        self.driver.connect.return_value = session = Session([3])
        with patch.object(Cursor, "fetchmany", return_value=[]):
            with self.assertRaisesRegex(ObfError, "readback"):
                self.api.handle_online_mysql_apply(self.preview())
        self.assertTrue(session.closed)
        self.assertFalse(list(self.root.rglob("snapshot")))
        self.assertFalse(list(self.root.rglob("binlog")))

    def test_route_and_ledger(self):
        self.driver.connect.return_value = Session(range(3, 1100))
        result = self.api.handle("/api/online/mysql/apply", self.preview())
        self.assertTrue(result["ok"], result["message"])
        data = result["data"]
        self.assertEqual(data["applied"], 0)
        self.assertEqual(data["rows"], 1099)
        self.assertTrue(data["recovery_id"])
        self.assertTrue(Path(data["out"]).is_file())

    def test_driver_error_redacted(self):
        self.driver.connect.side_effect = RuntimeError("sensitive")
        result = self.api.handle("/api/online/mysql/apply", self.preview())
        self.assertFalse(result["ok"])
        self.assertNotIn("sensitive", result["message"])
