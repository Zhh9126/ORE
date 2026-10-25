"""Oracle 离线路径真实性端到端：连真 11g 实例产生真实数据 -> 热备拷出
数据文件 -> **离线**块扫描行卸载 -> 与 SQL 查询真值逐行比对。

链路（无 mock）：

    CREATE TABLE + INSERT 20 行（含中文，GBK 库）
        -> ALTER SYSTEM CHECKPOINT + BEGIN/END BACKUP 热备拷 .dbf
        -> Unloader 离线卸载（OBJ= data_object_id 过滤，无需字典）
        -> CSV 行 == SELECT 真值
        -> DELETE 3 行再拷 -> DELETED=1 卸回 20 行（含死元组）

在线路径（flashback）见 test_oracle_online_e2e.py；本文件是离线物理路径。
"""
from __future__ import annotations

import os
import shutil
import tempfile
import time
import unittest

os.environ.setdefault("NLS_LANG", "AMERICAN_AMERICA.ZHS16GBK")

ORA_USER = "sys"
ORA_PWD = "Oracle@123"
ORA_DSN = "//127.0.0.1:1521/orcl11g"
TS_NAME = "ORE_OFF_TS"
TBL = "ORE_OFF_E2E"
N_ROWS = 20
DELETED_IDS = (2, 4, 6)


def _sqlplus():
    from recovery.ora_online import _sqlplus_cmd
    return _sqlplus_cmd(ORA_USER, ORA_PWD, ORA_DSN, True)


def _run(cmd, connline, script, timeout=120):
    from recovery.ora_online import _run_sqlplus
    return _run_sqlplus(cmd, connline + "\n" + script, timeout=timeout)


def _scalar(out: str) -> str:
    for ln in out.splitlines():
        ln = ln.strip()
        if ln:
            return ln
    return ""


class TestOracleOfflineE2E(unittest.TestCase):
    """真 11g 数据文件 -> 离线块扫描行卸载 -> 真值比对。"""

    @classmethod
    def setUpClass(cls):
        try:
            cls._cmd, cls._connline = _sqlplus()
            _run(cls._cmd, cls._connline,
                 "SET PAGESIZE 0\nSELECT 1 FROM dual;\nEXIT\n", timeout=30)
        except Exception:  # noqa: BLE001 - instance not reachable
            raise unittest.SkipTest("sqlplus/orcl11g unreachable")
        # 确保专用小表空间（拷贝快；持久保留供复用）
        out = _run(cls._cmd, cls._connline, """
SET PAGESIZE 0 FEEDBACK OFF HEADING OFF TRIMSPOOL ON LINESIZE 200
SELECT COUNT(*) FROM dba_tablespaces WHERE tablespace_name = '%(t)s';
EXIT
""" % {"t": TS_NAME})
        if _scalar(out) != "1":
            df = "/u01/app/oracle/oradata/orcl11g/ore_off_ts01.dbf"
            _run(cls._cmd, cls._connline, """
SET PAGESIZE 0 FEEDBACK OFF HEADING OFF
CREATE TABLESPACE %(t)s DATAFILE '%(df)s' SIZE 32M
  AUTOEXTEND ON NEXT 8M MAXSIZE UNLIMITED ONLINE;
EXIT
""" % {"t": TS_NAME, "df": df}, timeout=120)

    def setUp(self):
        self.out = tempfile.mkdtemp(prefix="oraoff_")
        self._run("""
SET PAGESIZE 0 FEEDBACK OFF HEADING OFF
BEGIN EXECUTE IMMEDIATE 'DROP TABLE %(t)s PURGE'; EXCEPTION WHEN OTHERS THEN NULL; END;
/
CREATE TABLE %(t)s (
  id   NUMBER,
  name VARCHAR2(50),
  amt  NUMBER
) TABLESPACE %(ts)s NOLOGGING;
INSERT INTO %(t)s SELECT ROWNUM,
  CASE WHEN MOD(ROWNUM, 5) = 0 THEN '数据恢复-' || ROWNUM
       ELSE 'row_' || ROWNUM END,
  ROWNUM * 10
FROM dual CONNECT BY LEVEL <= %(n)d;
COMMIT;
ALTER SYSTEM CHECKPOINT;
EXIT
""" % {"t": TBL, "ts": TS_NAME, "n": N_ROWS})

    def tearDown(self):
        try:
            self._run("SET PAGESIZE 0 FEEDBACK OFF HEADING OFF\n"
                      "DROP TABLE %s PURGE;\nEXIT\n" % TBL)
        except Exception:  # noqa: BLE001 - cleanup best-effort
            pass
        shutil.rmtree(self.out, ignore_errors=True)

    def _run(self, script):
        return _run(self._cmd, self._connline, script)

    def _hotcopy_datafile(self) -> str:
        """拷出表所在数据文件。实例非归档模式（BEGIN BACKUP 不可用），
        改用 ALTER SYSTEM SUSPEND 挂起全部 I/O 保证拷贝一致性。"""
        out = self._run("""
SET PAGESIZE 0 FEEDBACK OFF HEADING OFF TRIMSPOOL ON LINESIZE 400
SELECT file_name FROM dba_data_files
 WHERE tablespace_name = '%(ts)s';
EXIT
""" % {"ts": TS_NAME})
        src = _scalar(out)
        self.assertTrue(src.lower().endswith(".dbf"), "datafile: %r" % src)
        dst = os.path.join(self.out, "hotcopy01.dbf")
        self._run("SET PAGESIZE 0 FEEDBACK OFF\n"
                  "ALTER SYSTEM CHECKPOINT;\n"
                  "ALTER SYSTEM SUSPEND;\nEXIT\n")
        try:
            with open(src, "rb") as fsrc, open(dst, "wb") as fdst:
                shutil.copyfileobj(fsrc, fdst, 1 << 20)
        finally:
            self._run("SET PAGESIZE 0 FEEDBACK OFF\n"
                      "ALTER SYSTEM RESUME;\nEXIT\n")
        return dst

    def _data_object_id(self) -> int:
        out = self._run("""
SET PAGESIZE 0 FEEDBACK OFF HEADING OFF TRIMSPOOL ON LINESIZE 60
SELECT data_object_id FROM dba_objects
 WHERE owner = 'SYS' AND object_name = '%(t)s';
EXIT
""" % {"t": TBL})
        return int(_scalar(out))

    def _unload(self, dbf: str, include_deleted: bool = False):
        from cli.handlers import open_io
        from recovery.unloader import Unloader
        io = open_io(dbf)
        try:
            u = Unloader(io)
            return u.unload_blocks(
                2, 0, objd=self._data_object_id(),
                output=os.path.join(self.out, "rows.csv"), fmt="csv",
                include_deleted=include_deleted, table_label=TBL)
        finally:
            io.close()

    @staticmethod
    def _read_rows(csv_path: str) -> set:
        import csv
        out = set()
        with open(csv_path, encoding="utf-8", newline="") as fh:
            for r in csv.reader(fh):
                if r and r[0].upper() == "ROWID":
                    continue              # 表头
                # 首列为 ROWID（卸载器自带），真值比对只看行数据
                if r and len(r[0]) == 18 and r[0].isalnum():
                    r = r[1:]
                if r:
                    out.add(tuple(r))
        return out

    def _expect(self, ids) -> set:
        exp = set()
        for i in ids:
            name = ("数据恢复-%d" % i) if i % 5 == 0 else ("row_%d" % i)
            exp.add((str(i), name, str(i * 10)))
        return exp

    def test_offline_unload_matches_truth(self):
        dbf = self._hotcopy_datafile()
        res = self._unload(dbf)
        self.assertEqual(N_ROWS, res["rows"],
                         "offline unload row count: %r" % res)
        got = self._read_rows(res["output"])
        self.assertEqual(self._expect(range(1, N_ROWS + 1)), got,
                         "offline unload does not match SQL truth")

    def test_deleted_rows_salvaged_offline(self):
        self._run("""
SET PAGESIZE 0 FEEDBACK OFF
DELETE FROM %(t)s WHERE id IN (2, 4, 6);
COMMIT;
ALTER SYSTEM CHECKPOINT;
EXIT
""" % {"t": TBL})
        dbf = self._hotcopy_datafile()
        live = self._unload(dbf)
        self.assertEqual(N_ROWS - len(DELETED_IDS), live["rows"])
        allr = self._unload(dbf, include_deleted=True)
        self.assertEqual(N_ROWS, allr["rows"],
                         "deleted rows not salvageable offline: %r" % allr)
        got = self._read_rows(allr["output"])
        self.assertEqual(self._expect(range(1, N_ROWS + 1)), got,
                         "live+deleted unload does not match full truth")


if __name__ == "__main__":
    unittest.main()
