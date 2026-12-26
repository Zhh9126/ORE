"""PostgreSQL 离线恢复真实性端到端：自动 initdb 起真 PG16 实例 ->
真实建表插数 -> 误删 -> 干净停库 -> **离线**读堆文件行恢复/页雕刻 ->
与 SQL 真值逐行比对。

链路（无 mock）：

    initdb + pg_ctl 起真实例（postgres 用户，initdb 拒绝 root）
        -> CREATE TABLE emp + INSERT 20 行（含中文）
        -> DELETE 3 行 commit
        -> pg_relation_filepath 定位堆文件 -> 干净停库
        -> decode_file（死元组恢复，17 live + 3 deleted）== 真值
        -> pgcarve 页雕刻 == 真值

说明：PG 恢复工具本无在线 SQL/WAL 重放入口（离线堆文件是唯一路径）；
DM/金仓本机未安装实例，真机 e2e 待有实例的机器补（现有测试均为合成标定）。
"""
from __future__ import annotations

import glob
import os
import shutil
import socket
import subprocess
import tempfile
import unittest

N_ROWS = 20
DELETED_IDS = (2, 4, 6)
COLS_SPEC = "id:int4,name:varchar(50),salary:numeric(10,2)"


def _find_pg_bin() -> str:
    for cand in ("/usr/local/pgsql/bin",) + tuple(
            glob.glob("/usr/lib/postgresql/*/bin")):
        if os.path.exists(os.path.join(cand, "initdb")):
            return cand
    return ""


def _user_exists(name: str) -> bool:
    p = subprocess.run(["id", name], capture_output=True)
    return p.returncode == 0


def _run_as_postgres(cmd: str, timeout: int = 180) -> str:
    """initdb/pg_ctl 拒绝 root：以 postgres 用户执行。"""
    p = subprocess.run(["su", "-s", "/bin/bash", "postgres", "-c", cmd],
                       capture_output=True, text=True, timeout=timeout)
    if p.returncode != 0:
        raise RuntimeError("PG cmd failed (%s): %s%s"
                           % (cmd[:80], p.stdout[-300:], p.stderr[-300:]))
    return p.stdout


def _free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


class PgHarness:
    """一次性真 PG16 实例（initdb -> start -> createdb -> 停库）。"""

    def __init__(self, tmp: str):
        self.bin = _find_pg_bin()
        self.tmp = tmp
        self.pgdata = os.path.join(tmp, "pgdata")
        self.sock = os.path.join(tmp, "s")
        os.makedirs(self.sock, exist_ok=True)
        self.port = _free_port()
        self.db = "recovery_db"
        self._started = False

    def up(self):
        subprocess.run(["chown", "-R", "postgres:postgres", self.tmp],
                       check=True)
        _run_as_postgres("%s/initdb -D %s -A trust -E UTF8 --no-locale"
                         % (self.bin, self.pgdata))
        _run_as_postgres(
            "%s/pg_ctl -D %s -l %s/pg.log -o \"-p %d -k %s "
            "-c listen_addresses=''\" -w start"
            % (self.bin, self.pgdata, self.tmp, self.port, self.sock))
        self._started = True
        self._psql("CREATE DATABASE %s" % self.db, db="postgres")

    def _psql(self, sql: str, db: str = "") -> str:
        p = subprocess.run(
            [os.path.join(self.bin, "psql"), "-h", self.sock,
             "-p", str(self.port), "-U", "postgres",
             "-d", db or self.db, "-v", "ON_ERROR_STOP=1", "-c", sql],
            capture_output=True, text=True, timeout=120)
        if p.returncode != 0:
            raise RuntimeError("psql failed: %s%s" % (p.stdout[-300:],
                                                      p.stderr[-300:]))
        return p.stdout

    def query(self, sql: str) -> list:
        import csv
        out = self._psql("COPY (%s) TO STDOUT WITH CSV" % sql)
        return [tuple(r) for r in csv.reader(out.splitlines())]

    def stop(self):
        if self._started:
            _run_as_postgres("%s/pg_ctl -D %s -m fast -w stop"
                             % (self.bin, self.pgdata))
            self._started = False

    def cleanup(self):
        try:
            self.stop()
        except Exception:  # noqa: BLE001
            pass


class TestPgOfflineE2E(unittest.TestCase):
    """真 PG16 实例 -> 离线堆文件行恢复/页雕刻 -> 真值比对。"""

    harness = None
    heap = ""
    truth_live = None       # {id: (name, salary)}
    truth_all = None

    @classmethod
    def setUpClass(cls):
        if not _find_pg_bin():
            raise unittest.SkipTest("pg binaries not found")
        if os.geteuid() == 0 and not _user_exists("postgres"):
            raise unittest.SkipTest("postgres user missing (initdb "
                                    "refuses root)")
        cls.tmp = tempfile.mkdtemp(prefix="pge2e_")
        cls.addClassCleanup(shutil.rmtree, cls.tmp, True)
        h = PgHarness(cls.tmp)
        try:
            h.up()
        except Exception as e:  # noqa: BLE001 - env problem, not a bug
            h.cleanup()
            raise unittest.SkipTest("PG instance unavailable: %s" % e)
        cls.harness = h
        cls.addClassCleanup(h.cleanup)

        h._psql("CREATE TABLE emp (id int PRIMARY KEY, name varchar(50), "
                "salary numeric(10,2));")
        rows = ", ".join(
            "(%d, '%s', %d.00)" % (
                i, ("数据恢复-%d" % i) if i % 5 == 0 else ("row_%d" % i),
                i * 100)
            for i in range(1, N_ROWS + 1))
        h._psql("INSERT INTO emp VALUES %s;" % rows)
        h._psql("DELETE FROM emp WHERE id IN (2, 4, 6);")
        # 真值：删除后的活跃行直接查库；被删行按插入规则还原
        cls.truth_live = {int(r[0]): (r[1], r[2]) for r in h.query(
            "SELECT id, name, salary FROM emp ORDER BY id")}
        cls.truth_all = dict(cls.truth_live)
        for i in DELETED_IDS:
            cls.truth_all[i] = (
                ("数据恢复-%d" % i) if i % 5 == 0 else ("row_%d" % i),
                "%d.00" % (i * 100))
        rel = h.query("SELECT pg_relation_filepath('emp')")[0][0]
        cls.heap = rel if rel.startswith("/") else os.path.join(
            h.pgdata, rel)
        h.stop()          # 干净停库 -> 文件一致，离线读取

    @staticmethod
    def _cols():
        from cli.handlers import _pg_columns_from_spec
        return _pg_columns_from_spec(COLS_SPEC)

    def test_decode_file_matches_truth(self):
        from pgrec.recover import decode_file
        res = decode_file(self.heap, self._cols(), include_deleted=True)
        got = {}
        states = {}
        for r in res["rows"]:
            got[int(r["values"][0])] = (str(r["values"][1]),
                                        str(r["values"][2]))
            states[int(r["values"][0])] = r["state"]
        self.assertEqual(self.truth_all, got,
                         "offline decode does not match SQL truth")
        for i in range(1, N_ROWS + 1):
            self.assertEqual(
                "deleted" if i in DELETED_IDS else "live", states[i],
                "wrong state for id %d" % i)

    def _carve_rows(self, align: int) -> dict:
        import csv
        from pgrec.carve import carve
        out = os.path.join(self.tmp, "carved_%d.csv" % align)
        carve(self.heap, self._cols(), out, align=align)
        got = {}
        with open(out, encoding="utf-8", newline="") as fh:
            for r in csv.DictReader(fh):
                got[int(r["id"])] = (r["name"], r["salary"])
        return got

    def test_pgcarve_matches_truth(self):
        got = self._carve_rows(512)
        self.assertEqual(self.truth_all, got,
                         "pgcarve does not match SQL truth")

    def test_pgcarve_byte_align_same_result(self):
        """align=1 字节级扫描对整齐堆文件结果必须一致（不多不少）。"""
        got = self._carve_rows(1)
        self.assertEqual(set(self.truth_all), set(got))


if __name__ == "__main__":
    unittest.main()
