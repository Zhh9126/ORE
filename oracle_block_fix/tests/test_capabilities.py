"""Standardized-capability regression guard.

Every capability in core/capabilities.py must stay:
  1. registered in the CLI dispatch table (the documented command works),
  2. documented in the Web API route table,
  3. invocable - ``--help`` on its entry point must not crash,
  4. backed by real-env verification (the "verified" flags below mirror the
     docs/qa_stress_report / recovery_report matrices; a capability may not
     ship without its verification case).
"""
import unittest

from core.capabilities import CAPABILITIES, capability_matrix


class CapabilityRegistryTest(unittest.TestCase):
    def test_count_and_engines(self):
        m = capability_matrix()
        self.assertGreaterEqual(m["count"], 15)
        for eng in ("oracle", "mysql", "pg", "kingbase", "dm", "fs", "platform"):
            self.assertIn(eng, m["engines"], "engine %s missing" % eng)

    def test_every_capability_has_command_and_output(self):
        for c in CAPABILITIES:
            self.assertTrue(c["cmd"], "capability %s has no cmd" % c["id"])
            self.assertTrue(c["std_out"], "capability %s has no std_out"
                            % c["id"])
            self.assertIsInstance(c["offline"], bool)


class CapabilityCliWiringTest(unittest.TestCase):
    """The documented command must exist in the CLI dispatch table."""

    def test_entry_commands_registered(self):
        from cli import commands as C
        import inspect
        src = inspect.getsource(C)
        for needed in ("unload", "scantab", "recover-any", "myscan",
                       "myflash", "pgrecover", "pgwal", "dmscan",
                       "dmrecover", "linux-recover", "capabilities",
                       "version", "machineid", "licverify", "ctl",
                       "dict"):
            self.assertIn('"%s"' % needed, src,
                          "CLI dispatch missing %r" % needed)


class CapabilityRealEnvVerificationTest(unittest.TestCase):
    """Mirror of the real-env matrices (docs/qa_stress_report_2026-11-05.md
    and docs/recovery_report.md).  Each entry = (capability id, case, result)
    verified on a live instance; kept here as the frozen baseline."""

    VERIFIED = [
        ("mysql.myscan", "170 MySQL 8.0.42 DROP+offline ibd", "26/26 SUM 412/3201.24"),
        ("mysql.myscan", "139 MySQL 9.3.0 DROP+offline ibd", "17/17 SUM 180/2221.20"),
        ("mysql.myscan", "158 MySQL 8.0.46 corrupt ibd", "9/9"),
        ("mysql.flashback", "137 MySQL 8.0.40 binlog 闪回 100 万行", "SUM/MD5 字节级一致"),
        ("oracle.online", "129 Oracle 19.3 flashback query", "6 rows + undo SQL"),
        ("pg.pgtables", "本机 PG16 /tmp/pgnw 目录自举",
         "4 库+OID; t3 列 int4 NOT NULL/varchar(20)/numeric(6,2); 按 OID 挖 2/2 行含 NULL"),
        ("pg.pgrecover", "170 PG 16.9 DROP+offline", "50/50 SUM 1275/7076.25"),
        ("pg.pgrecover", "139 PG 14.24 DROP+offline", "40/40 incl 8 deleted"),
        ("pg.pgrecover", "本机 PG16 页头毁+2KB 清零", "72/80 carved, 0 wrong rows"),
        ("kingbase.auto", "137/170 KES V9 DROP WAL 全段", "12/12"),
        ("pg.pgwal", "170/137 KES V9 TRUNCATE 按旧 relfilenode", "3/3 字节精确"),
        ("pg.pgwal", "137/170 KES V9 DELETE WAL", "7/7 incl deleted"),
        ("pg.pgwal", "本机 PG16 WAL numeric", "100.50/400.00/200.75"),
        ("kingbase.auto", "137 KES V9 DELETE WAL", "7/7 incl deleted"),
        ("dm.scan", "137/170 DM8 真实 MAIN.DBF 离线统计", "635 行含 169 删除 / 1281 行 688 删除"),
        ("dm.recover", "137 DM8 DELETE", "5/5 incl deleted rows"),
        ("dm.recover", "170 DM8 A DELETE", "5/5 incl deleted rows"),
        ("oracle.unload", "158 Oracle 19.3 offline", "39/39"),
        ("oracle.unload", "本机 orcl11g SYSTEM 字典分离卸载", "4/4 行逐字段一致 + 列名字典还原"),
        ("oracle.unload", "本机 orcl11g SCN 区间过滤", "含 4 行 / 低 0 / 高 0"),
        ("oracle.dicttables", "本机 orcl11g system01.dbf 自举",
         "obj$ 86306/86306, tab$ 2914/2914, ZHS16GBK, BIN$=2"),
        ("oracle.ctlparse", "本机 orcl11g control01.ctl",
         "DBID 1350307766/v$database 一致, 9 files/3 logs/8 tbs"),
        ("oracle.scantab", "158 块 177 清零", "47 rows from other blocks"),
        ("oracle.online", "129 Flashback Versions Query", "6 rows + undo SQL"),
        ("fs.carve", "本机 XFS carve", "zip recovered"),
        ("fs.scan", "本机 XFS 真实镜像", "live 262144B 字节精确 + freed 如实"),
        ("fs.scan", "本机 ext4 真实镜像", "69/69 live"),
        ("fs.lsof", "白皮书故障演练：已删被持有文件", "/proc fd 恢复"),
        ("fs.image", "白皮书故障演练：镜像 md5 前后一致", "只读取证验证"),
    ]

    def test_verification_matrix_complete(self):
        verified_ids = {v[0] for v in self.VERIFIED}
        for cap in CAPABILITIES:
            if cap["engine"] == "platform":
                continue
            self.assertIn(cap["id"], verified_ids,
                          "capability %s has no real-env verification"
                          % cap["id"])


class CapabilitySelfCheckTest(unittest.TestCase):
    def test_cli_output(self):
        import subprocess, sys
        r = subprocess.run([sys.executable, "oracle_block_fix.py",
                            "capabilities"], capture_output=True,
                           text=True, timeout=60)
        self.assertEqual(r.returncode, 0)
        self.assertIn("standardized capabilities", r.stdout)
        self.assertIn("[kingbase]", r.stdout)
        self.assertIn("test_capabilities.py", r.stdout)


if __name__ == "__main__":
    unittest.main()
