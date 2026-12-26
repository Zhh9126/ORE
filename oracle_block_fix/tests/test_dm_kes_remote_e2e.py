"""达梦 DM8 / 金仓 KES V9 真实实例端到端（192.168.220.137）。

**DM 离线全链**（真值比对）：
    ssh 137 -> disql 造数（20 行 + DELETE 3 行 + checkpoint）
        -> 拷真实 MAIN.DBF 回本地
        -> dmrec.scan_file 行恢复
        -> live 17 行逐行 == 真值；被删 3 行按 (name, note, amt) 匹配
           且 _deleted=True（被删行主键槽位被 undo 指针顶掉，页内无真值，
           恢复 id 需 undo 链解析——诚实边界）

**KES TDE 检测**（真实例配置）：
    scp 137 的 initdb.conf（--encrypt-algorithm=sm4）-> 构造最小 pgdata
        -> kb_encryption() 报告 sm4
        -> pgrecover 拒绝并给出"整库透明加密，物理恢复不可行"的明确提示

凭据/主机可用环境变量覆盖；SSH 不可达时 skip。
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
import unittest

HOST = os.environ.get("ORE_DM_HOST", "192.168.220.137")
DM_SQL_USER = os.environ.get("ORE_DM_USER", "SYSDBA")
DM_SQL_PWD = os.environ.get("ORE_DM_PWD", "Ceshi@5235")
DM_SQL_PORT = os.environ.get("ORE_DM_PORT", "5236")
DM_MAIN_DBF = os.environ.get("ORE_DM_DBF", "/dm/data/PROD/MAIN.DBF")
KES_PGDATA = os.environ.get("ORE_KES_PGDATA",
                            "/opt/Kingbase/ES/V9/data")

N_ROWS = 20
DELETED_IDS = (2, 4, 6)
DM_COLS = "id:int4,name:varchar,amt:decimal(10,2),note:varchar"


def _ssh(cmd: str, timeout: int = 120) -> str:
    p = subprocess.run(
        ["ssh", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=no",
         "root@%s" % HOST, cmd],
        capture_output=True, text=True, timeout=timeout)
    if p.returncode != 0 and "Connection refused" in (p.stderr or ""):
        raise RuntimeError("ssh unreachable")
    return p.stdout


def _ssh_ok() -> bool:
    try:
        out = _ssh("echo ok", timeout=20)
        return "ok" in out
    except Exception:  # noqa: BLE001
        return False


def _scp(remote: str, local: str) -> None:
    subprocess.run(["scp", "-o", "BatchMode=yes",
                    "-o", "StrictHostKeyChecking=no",
                    "root@%s:%s" % (HOST, remote), local],
                   check=True, timeout=300)


def _push(local: str, remote: str) -> None:
    subprocess.run(["scp", "-o", "BatchMode=yes",
                    "-o", "StrictHostKeyChecking=no",
                    local, "root@%s:%s" % (HOST, remote)],
                   check=True, timeout=120)


def _dm_sql(statements: str) -> None:
    """disql /nolog < file（密码含 @ 的连接写在一行 conn 里）。"""
    body = ["conn %s/\"%s\"@127.0.0.1:%s" % (DM_SQL_USER, DM_SQL_PWD,
                                             DM_SQL_PORT)]
    body += statements.strip().splitlines() + ["exit"]
    tmp = tempfile.NamedTemporaryFile("w", suffix=".sql", delete=False)
    try:
        tmp.write("\n".join(body) + "\n")
        tmp.close()
        _push(tmp.name, "/tmp/ore_dm_e2e.sql")
        _ssh("/dm/dbms/bin/disql /nolog < /tmp/ore_dm_e2e.sql", timeout=180)
    finally:
        os.unlink(tmp.name)


class TestDmOfflineTruthE2E(unittest.TestCase):
    """DM8 真实例造数 -> 真实数据文件 -> dmrec 行恢复 == 真值。"""

    @classmethod
    def setUpClass(cls):
        if not _ssh_ok():
            raise unittest.SkipTest("ssh %s unreachable" % HOST)
        cls.tmp = tempfile.mkdtemp(prefix="dme2e_")
        cls.addClassCleanup(shutil.rmtree, cls.tmp, True)
        try:
            # 造数：20 行 -> checkpoint -> 拷 live 前？直接：
            # 插 20 行 -> checkpoint -> 删 3 行 -> checkpoint -> 停服务刷盘
            # -> 拷 -> 起服务。单文件同时含 17 live + 3 deleted。
            inserts = "\n".join(
                "insert into aidbm_e2e values (%d, 'name_%d', %d.50, "
                "'note_%d');" % (i, i, i * 10 + (5 if i % 2 else 0), i)
                for i in range(1, N_ROWS + 1))
            _dm_sql("""
drop table aidbm_e2e;
create table aidbm_e2e (id int primary key, name varchar(50),
  amt decimal(10,2), note varchar(50));
%s
commit;
checkpoint;
delete from aidbm_e2e where id in (2, 4, 6);
commit;
checkpoint;
exit""" % inserts)
            # 停服务确保脏页落盘，拷贝到远端暂存，回传，再启动
            _ssh("systemctl stop DmServicePROD.service; sleep 2; "
                 "cp %s /root/ore_dm_e2e_main.dbf; "
                 "systemctl start DmServicePROD.service; sleep 3"
                 % DM_MAIN_DBF, timeout=180)
            cls.dbf = os.path.join(cls.tmp, "main_e2e.dbf")
            _scp("/root/ore_dm_e2e_main.dbf", cls.dbf)
            _ssh("rm -f /root/ore_dm_e2e_main.dbf")
        except Exception as e:  # noqa: BLE001
            raise unittest.SkipTest("DM env unavailable: %s" % e)

    @staticmethod
    def _norm(v: str) -> str:
        """数值归一化（DM 输出 21 vs 真值 21.00）。"""
        try:
            f = float(v)
        except (TypeError, ValueError):
            return str(v)
        return ("%f" % f).rstrip("0").rstrip(".")

    def test_live_rows_match_truth_and_deleted_flagged(self):
        from dmrec.carve import scan_file
        from cli.handlers import _dm_cols
        res = scan_file(self.dbf, _dm_cols(DM_COLS), layout="real",
                        charset="gbk")
        live, deleted = {}, {}
        for r in res["rows"]:
            v = r["values"]
            if len(v) < 4 or not str(v[1]).startswith("name_"):
                continue          # 同文件其他历史表（D1 多段）
            try:
                rid = int(str(v[0]))
            except ValueError:
                rid = -1
            entry = (str(v[1]), self._norm(str(v[2])), str(v[3]))
            (deleted if r["deleted"] else live)[entry[0]] = (rid, entry)

        # live：17 行逐行 == 真值（amt = i*10+5（奇）/ i*10（偶），均 .50）
        self.assertEqual(
            {i for i in range(1, N_ROWS + 1) if i not in DELETED_IDS},
            {int(k.split("_")[1]) for k in live}, "live ids mismatch")
        for name_key, (rid, (name, amt, note)) in live.items():
            i = int(name_key.split("_")[1])
            self.assertEqual(("name_%d" % i,
                              self._norm("%d.50" % (i * 10 +
                                                    (5 if i % 2 else 0))),
                              "note_%d" % i), (name, amt, note),
                             "live row %d mismatch" % i)
        # deleted：3 行按 (name, note, amt) 匹配；id 槽位被 undo 指针顶掉
        # （页内无真值），只断言标记与剩余列
        self.assertEqual({"name_%d" % i for i in DELETED_IDS},
                         set(deleted), "deleted rows not identified")
        for i in DELETED_IDS:
            rid, (name, amt, note) = deleted["name_%d" % i]
            self.assertTrue(rid != i,
                            "unexpected: deleted id intact? %d" % i)
            self.assertEqual(self._norm("%d.50" % (i * 10 +
                                                    (5 if i % 2 else 0))),
                             amt, "deleted amt mismatch")
            self.assertEqual("note_%d" % i, note)


class TestKesTdeDetectionE2E(unittest.TestCase):
    """KES V9 真实例（SM4 整库加密）-> 检测 + 明确拒绝。"""

    @classmethod
    def setUpClass(cls):
        if not _ssh_ok():
            raise unittest.SkipTest("ssh %s unreachable" % HOST)
        cls.tmp = tempfile.mkdtemp(prefix="kbe2e_")
        cls.addClassCleanup(shutil.rmtree, cls.tmp, True)
        try:
            _scp("%s/initdb.conf" % KES_PGDATA,
                 os.path.join(cls.tmp, "initdb.conf"))
            # 最小 pgdata 骨架：让 detect_kingbase 认出 KES
            open(os.path.join(cls.tmp, "kingbase.conf"), "w").close()
        except Exception as e:  # noqa: BLE001
            raise unittest.SkipTest("KES env unavailable: %s" % e)

    def test_kb_encryption_reports_sm4(self):
        from pgrec.kingbase import kb_encryption
        self.assertEqual("sm4", kb_encryption(self.tmp))

    def test_pgrecover_refuses_tde_instance(self):
        """pgrecover 必须明确拒绝 TDE 实例（而不是吐乱码行）。"""
        from cli.commands import CliRunner
        import io as _io
        import contextlib
        out, err = _io.StringIO(), _io.StringIO()
        with contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err):
            code = CliRunner([
                "pgrecover", "--pgdata", self.tmp,
                "--cols", "id:int4,name:varchar"]).run()
        self.assertNotEqual(0, code, "pgrecover accepted a TDE instance")
        self.assertIn("sm4", out.getvalue())
        self.assertIn("NOT possible", out.getvalue())

    def test_plain_pgdata_not_flagged(self):
        """非加密目录不得误报。"""
        import tempfile as tf
        from pgrec.kingbase import kb_encryption
        d = tf.mkdtemp(prefix="kbplain_")
        self.addCleanup(shutil.rmtree, d, True)
        self.assertEqual("", kb_encryption(d))


if __name__ == "__main__":
    unittest.main()
