"""Oracle 在线恢复真实性端到端：连本机真实 11g 实例 -> 真实误删 ->
``recover-any`` 在线路径（Flashback Versions Query）-> 回放 undo SQL ->
与真值逐行比对。

链路（无 mock，全部走真实实例）：

    保证验证表已存在且存活超过 SCN<->TIME 映射窗口（首次约 6 分钟）
        -> DELETE 3 行 commit                        （真实误删）
        -> flashback_undelete 挖 undo 生成 undo_insert.sql
        -> sqlplus 回放                               （恢复误删行）
        -> SELECT 全表 == baseline                    （严格比对）

真实事故中表早已存在数月，误删只是刚刚发生——本测试复刻该模型。若验证表
不存在则创建并等待映射窗口（一次性成本，表持久保留供后续运行复用）。

前置条件：sqlplus 可且 oracle://sys@//127.0.0.1:1521/orcl11g 可连接，
否则 skipTest。
"""
from __future__ import annotations

import os
import shutil
import tempfile
import time
import unittest

ORA_USER = "sys"
ORA_PWD = "Oracle@123"
ORA_DSN = "//127.0.0.1:1521/orcl11g"
TBL = "ORE_E2E_DEL"          # SYS schema 下的持久验证表（数据测试后清理）
# 11g 的 SMON_SCN_TIME 映射窗口：建表后 ~5 分钟内 AS OF 快照不可寻址
MAPPING_HORIZON_S = 340

BASE_ROWS = [
    (1, "alpha", 100), (2, "beta", 200), (3, "gamma", 300),
    (4, "delta", 400), (5, "epsilon", 500), (6, "zeta", 600),
    (7, "eta", 700), (8, "theta", 800), (9, "iota", 900),
    (10, "kappa", 1000),
]
DELETED_IDS = (2, 4, 6)


def _sqlplus():
    from recovery.ora_online import _sqlplus_cmd
    return _sqlplus_cmd(ORA_USER, ORA_PWD, ORA_DSN, True)


def _run(cmd, connline, script, timeout=120):
    from recovery.ora_online import _run_sqlplus
    return _run_sqlplus(cmd, connline + "\n" + script, timeout=timeout)


def _ensure_incident_table(cmd, connline) -> None:
    """验证表必须存在且存活超过映射窗口（真实事故模型：表早已存在）。"""
    try:
        out = _run(cmd, connline, """
SET PAGESIZE 0 FEEDBACK OFF HEADING OFF TRIMSPOOL ON LINESIZE 200
SELECT TO_CHAR(created, 'YYYY-MM-DD HH24:MI:SS')
  FROM all_objects
 WHERE object_name = '%(t)s' AND object_type = 'TABLE';
EXIT
""" % {"t": TBL})
    except RuntimeError:
        out = ""
    created = ""
    for ln in out.splitlines():
        ln = ln.strip()
        if len(ln) == 19 and ln[4] == "-":
            created = ln
            break
    if not created:
        print("[e2e] creating persistent incident table %s ..." % TBL)
        _run(cmd, connline, """
SET PAGESIZE 0 FEEDBACK OFF HEADING OFF
CREATE TABLE %(t)s (id NUMBER PRIMARY KEY, name VARCHAR2(50), amt NUMBER);
EXIT
""" % {"t": TBL}, timeout=60)
        created = time.strftime("%Y-%m-%d %H:%M:%S")
    age = time.time() - time.mktime(time.strptime(created,
                                                  "%Y-%m-%d %H:%M:%S"))
    wait = MAPPING_HORIZON_S - age
    if wait > 0:
        print("[e2e] SCN<->TIME mapping horizon: waiting %ds so AS OF "
              "snapshots become addressable (one-time) ..." % int(wait + 5))
        time.sleep(wait + 5)


class TestOracleOnlineE2E(unittest.TestCase):
    """SYS 连接 -> 真实误删 -> flashback 在线恢复 -> 比对真值。"""

    @classmethod
    def setUpClass(cls):
        try:
            cls._cmd, cls._connline = _sqlplus()
            _run(cls._cmd, cls._connline,
                 "SET PAGESIZE 0\nSELECT 1 FROM dual;\nEXIT\n", timeout=30)
        except Exception:  # noqa: BLE001 - instance not reachable
            raise unittest.SkipTest("sqlplus/orcl11g unreachable")
        _ensure_incident_table(cls._cmd, cls._connline)

    def setUp(self):
        self.out = tempfile.mkdtemp(prefix="orae2e_")
        # 每个用例从干净基线开始
        self._run("""
SET PAGESIZE 0 FEEDBACK OFF HEADING OFF
DELETE FROM %(t)s;
INSERT INTO %(t)s VALUES (1,'alpha',100);
INSERT INTO %(t)s VALUES (2,'beta',200);
INSERT INTO %(t)s VALUES (3,'gamma',300);
INSERT INTO %(t)s VALUES (4,'delta',400);
INSERT INTO %(t)s VALUES (5,'epsilon',500);
INSERT INTO %(t)s VALUES (6,'zeta',600);
INSERT INTO %(t)s VALUES (7,'eta',700);
INSERT INTO %(t)s VALUES (8,'theta',800);
INSERT INTO %(t)s VALUES (9,'iota',900);
INSERT INTO %(t)s VALUES (10,'kappa',1000);
COMMIT;""" % {"t": TBL})

    def tearDown(self):
        try:
            self._run("SET PAGESIZE 0 FEEDBACK OFF HEADING OFF\n"
                      "DELETE FROM %s;\nCOMMIT;\nEXIT\n" % TBL)
        except Exception:  # noqa: BLE001 - cleanup best-effort
            pass
        shutil.rmtree(self.out, ignore_errors=True)

    def _run(self, script):
        return _run(self._cmd, self._connline, script)

    def _query_rows(self) -> set:
        spool = os.path.join(self.out, "truth.txt")
        self._run("""
SET PAGESIZE 0 FEEDBACK OFF HEADING OFF TRIMSPOOL ON LINESIZE 200
SPOOL %(s)s
SELECT id || '#' || name || '#' || amt FROM %(t)s ORDER BY id;
SPOOL OFF
EXIT
""" % {"s": spool, "t": TBL})
        got = set()
        if os.path.exists(spool):
            for ln in open(spool, encoding="utf-8", errors="replace"):
                ln = ln.strip()
                if ln and "#" in ln and not ln.endswith("selected"):
                    got.add(tuple(ln.split("#")))
        return got

    def _expect_set(self) -> set:
        return {("%d" % i, n, "%d" % a) for i, n, a in BASE_ROWS}

    def test_deleted_rows_recovered_online(self):
        # ---- 真实误删 ----
        self._run("""
SET PAGESIZE 0 FEEDBACK OFF
DELETE FROM %(t)s WHERE id IN (2, 4, 6);
COMMIT;
EXIT
""" % {"t": TBL})
        got = self._query_rows()
        self.assertEqual(len(got), 7, "precondition failed: %r" % got)

        # ---- recover-any 在线路径：flashback 挖 undo ----
        from types import SimpleNamespace
        from recovery.ora_online import flashback_undelete
        conn = SimpleNamespace(user="", password="", oracle_dsn="",
                               table="", schema="")
        deadline = time.time() + 240
        while True:
            res = flashback_undelete(
                conn, self.out, minutes=30, table="SYS." + TBL,
                user=ORA_USER, password=ORA_PWD, dsn=ORA_DSN,
                as_sysdba=True, timeout=120)
            if res["rows"] >= len(DELETED_IDS):
                break
            if time.time() >= deadline:
                self.fail("flashback found %d/%d deleted rows (note=%r)"
                          % (res["rows"], len(DELETED_IDS),
                             res.get("note", "")))
            time.sleep(30)
        # undo_rows.csv 必须包含本次误删的 3 行
        import csv as _csv
        with open(res["undo_rows"], encoding="utf-8") as fh:
            rows = list(_csv.reader(fh))
        got_ids = {r[0] for r in rows[1:] if r}
        self.assertTrue(set(str(i) for i in DELETED_IDS) <= got_ids,
                        "deleted ids %r missing from undo rows %r"
                        % (DELETED_IDS, sorted(got_ids)))
        self.assertTrue(os.path.exists(res["undo_sql"]))

        # ---- 回放 undo SQL（UNDO 窗口内可能含历史运行残留的删除行，
        #      重放遇到 PK 冲突无害；仅容忍 ORA-00001，其他 ORA- 视为失败）----
        with open(res["undo_sql"], encoding="utf-8") as fh:
            undo = fh.read()
        try:
            self._run("SET PAGESIZE 0 FEEDBACK OFF\n"
                      "WHENEVER SQLERROR CONTINUE\n"
                      + undo + "\nCOMMIT;\nEXIT\n")
        except RuntimeError as e:
            if "ORA-00001" not in str(e):
                raise

        # ---- 与真值严格比对 ----
        restored = self._query_rows()
        self.assertEqual(restored, self._expect_set(),
                         "online recovery did not restore the exact truth;\n"
                         "got=%r" % sorted(restored))

    def test_probe_reports_online_database(self):
        """recover-any 的 probe 应识别出在线 Oracle 实例（统一调度入口）。"""
        from recovery.orchestrator import probe
        from cli.handlers import _parse_recovery_target
        tgt = _parse_recovery_target(
            "oracle://%s:%s@127.0.0.1:1521/orcl11g" % (ORA_USER, ORA_PWD))
        pr = probe(tgt)
        self.assertTrue(pr.reachable, "probe failed: %r" % pr.errors)
        self.assertTrue(pr.db_online)
        self.assertEqual(pr.db_kind, "oracle")


if __name__ == "__main__":
    unittest.main()
