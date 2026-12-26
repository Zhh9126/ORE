"""MySQL binlog 真实性端到端测试：连真实 MySQL 8.0 实例 -> 产生真实 binlog ->
``BinlogReader`` 挖掘 -> ``mysqlrec.flashback`` 生成 undo/forward SQL ->
回放回实例 -> 与真值逐行比对。

链路（无 mock，全部走真实实例与真实 binlog 文件）：

    基线 10 行
        -> UPDATE 3 行 / DELETE 2 行 / INSERT 2 行     (真值 after)
        -> FLUSH BINARY LOGS 拷出 binlog 段
        -> 挖掘 + 回放 undo   -> 必须回到基线
        -> 挖掘 + 回放 forward-> 必须回到 after（undo/forward 互逆闭环）

回放与真值的每一行都做严格比对（包含 UPDATE 前像/后像的正确性）。
"""
from __future__ import annotations

import os
import shutil
import tempfile
import unittest

try:                       # package import (python -m unittest tests.xxx)
    from .test_mysql_recovery import MysqlHarness
except ImportError:        # discover -s tests (top-level = tests/)
    from test_mysql_recovery import MysqlHarness

DB = "bintest"
TBL = "t"


def _rows_as_set(mh, table=TBL, cols="id,name,amt"):
    return {tuple(r) for r in
            mh.query_rows("SELECT %s FROM %s.%s ORDER BY id"
                          % (cols, DB, table))}


class TestBinlogE2E(unittest.TestCase):
    """连真实实例 -> 挖 binlog -> 回放 -> 比对真值。"""

    def setUp(self):
        try:
            self.mh = MysqlHarness(log_bin=True)
        except unittest.SkipTest:
            self.skipTest("MySQL unavailable")
        self.out = tempfile.mkdtemp(prefix="bine2e_")
        self.mh.sql("CREATE DATABASE IF NOT EXISTS %s" % DB)
        self.mh.sql("DROP TABLE IF EXISTS %s.%s" % (DB, TBL))
        self.mh.sql("CREATE TABLE %s.%s (id INT PRIMARY KEY, "
                    "name VARCHAR(50), amt INT)" % (DB, TBL))

    def tearDown(self):
        self.mh._shutdown()
        shutil.rmtree(self.mh.tmp, ignore_errors=True)
        shutil.rmtree(self.out, ignore_errors=True)

    def _make_incident(self):
        """基线 + 真实误操作；返回 (基线, after) 真值集合。"""
        for i in range(1, 11):
            self.mh.sql("INSERT INTO %s.%s VALUES (%d, 'name%d', %d)"
                        % (DB, TBL, i, i, 100 + i))
        self.mh.sql("FLUSH BINARY LOGS")     # 之后的误操作隔离进新段
        baseline = _rows_as_set(self.mh)
        # ---- 真实误操作 ----
        self.mh.sql("UPDATE %s.%s SET amt = amt + 1000 WHERE id IN (3, 5, 7)"
                    % (DB, TBL))
        self.mh.sql("DELETE FROM %s.%s WHERE id <= 2" % (DB, TBL))
        self.mh.sql("INSERT INTO %s.%s VALUES (11, 'name11', 111), "
                    "(12, 'name12', 112)" % (DB, TBL))
        after = _rows_as_set(self.mh)
        self.assertNotEqual(baseline, after, "incident did not change data?")
        return baseline, after

    def _mine_binlog(self):
        """拷出事件所在 binlog 段，返回 (本地文件路径, row 事件列表)。"""
        import shutil as _sh
        src = self.mh.latest_binlog()
        bl = os.path.join(self.out, os.path.basename(src))
        _sh.copy(src, bl)
        from mysqlrec.binlog import BinlogReader
        reader = BinlogReader(bl)
        reader.open()
        try:
            evs = [e for e in reader.events() if e.is_row_event()]
        finally:
            reader.close()
        self.assertTrue(evs, "no row events mined from %s" % bl)
        return bl, evs

    def test_undo_restores_baseline_and_forward_matches_truth(self):
        from mysqlrec.flashback import forward_sql, stats, undo_sql

        baseline, after = self._make_incident()
        _bl, evs = self._mine_binlog()

        st = stats(evs, TBL)
        self.assertEqual(st["update"], 3, "expected 3 UPDATE rows, got %r" % st)
        self.assertEqual(st["delete"], 2, "expected 2 DELETE rows")
        self.assertEqual(st["insert"], 2, "expected 2 INSERT rows")

        # ---- undo 回放：after -> 基线 ----
        undo = undo_sql(evs, table=TBL, schema=DB)
        stmts = [s for s in undo if not s.startswith("--")]
        self.assertTrue(stmts, "undo SQL empty")
        for s in stmts:
            self.mh.sql("USE %s;\n%s" % (DB, s))
        restored = _rows_as_set(self.mh)
        self.assertEqual(restored, baseline,
                         "undo replay did not restore the baseline;\n"
                         "restored=%r\nexpected=%r" % (restored, baseline))

        # ---- forward 回放：基线 -> after（互逆闭环）----
        fwd = forward_sql(evs, table=TBL, schema=DB)
        fstmts = [s for s in fwd if not s.startswith("--")]
        for s in fstmts:
            self.mh.sql("USE %s;\n%s" % (DB, s))
        replayed = _rows_as_set(self.mh)
        self.assertEqual(replayed, after,
                         "forward replay did not reproduce truth;\n"
                         "replayed=%r\nexpected=%r" % (replayed, after))

    def test_deleted_rows_recovered_from_binlog(self):
        """被 DELETE 掉的行必须能从 binlog 的 before image 完整找回来。"""
        from mysqlrec.flashback import undo_sql
        baseline, _after = self._make_incident()
        _bl, evs = self._mine_binlog()
        undo = undo_sql([e for e in evs if e.kind == "delete"],
                        table=TBL, schema=DB)
        stmts = [s for s in undo if not s.startswith("--")]
        self.assertEqual(len([s for s in stmts if s.startswith("INSERT")]), 2,
                         "expected 2 re-insert statements for deleted rows")
        for s in stmts:
            self.mh.sql("USE %s;\n%s" % (DB, s))
        got = _rows_as_set(self.mh)
        self.assertTrue(baseline & got,
                        "re-inserted rows do not match the baseline")
        # 恢复回来的 2 行必须与基线中 id 1/2 的行完全一致
        expect = {r for r in baseline if r[0] in ("1", "2")}
        self.assertTrue(expect.issubset(got),
                        "deleted rows not byte-identical to truth: %r vs %r"
                        % (expect, got))

    def test_unicode_and_null_values_roundtrip(self):
        """中文/NULL/特殊字符的行经 binlog 挖掘 + undo 回放后必须原样恢复。"""
        from mysqlrec.flashback import undo_sql
        self.mh.sql("DROP TABLE IF EXISTS %s.%s" % (DB, TBL))
        self.mh.sql("CREATE TABLE %s.%s (id INT PRIMARY KEY, "
                    "note VARCHAR(100) CHARACTER SET utf8mb4, flag INT)"
                    % (DB, TBL))
        rows = [("1", "中文测试-数据恢复", "10"),
                ("2", "line\\break", "20"),
                ("3", "NULL-LESS", None or "\\N"),
                ("4", "quote'and\"dq", "40")]
        self.mh.sql("FLUSH BINARY LOGS")
        for r in rows:
            self.mh.sql("INSERT INTO %s.%s VALUES (%s, %s, %s)"
                        % (DB, TBL, r[0],
                           "'%s'" % r[1].replace("\\", "\\\\")
                           .replace("'", "\\'") if r[1] != "\\N" else "NULL",
                           "NULL" if r[2] == "\\N" else r[2]))
        baseline = _rows_as_set(self.mh, cols="id,note,flag")
        self.mh.sql("DELETE FROM %s.%s" % (DB, TBL))
        self.assertEqual(_rows_as_set(self.mh, cols="id,note,flag"), set())
        _bl, evs = self._mine_binlog()
        # 只 undo DELETE 事件（undo 全部事件会连基线 INSERT 一并回滚，
        # 正确语义下会回到空表——这里验证的是误删行的找回）
        undo = undo_sql([e for e in evs if e.kind == "delete"],
                        table=TBL, schema=DB)
        stmts = [s for s in undo if not s.startswith("--")]
        self.assertTrue(stmts, "undo SQL for DELETE events is empty")
        for s in stmts:
            self.mh.sql("USE %s;\n%s" % (DB, s))
        self.assertEqual(_rows_as_set(self.mh, cols="id,note,flag"), baseline,
                         "unicode/NULL rows not restored exactly")


if __name__ == "__main__":
    unittest.main()
