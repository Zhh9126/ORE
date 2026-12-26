"""End-to-end tests: CLI smoke for all command groups + Web API smoke."""
from __future__ import annotations

import contextlib
import io as _io
import json
import socket
import struct
import unittest
import urllib.parse
import urllib.request
from pathlib import Path

from cli.commands import CliRunner
from tests import (add_row, make_datafile, make_temp_dir, read_block_bytes,
                   write_block_bytes)


def run_cli(argv):
    """Run the CLI in-process; return (exit_code, stdout+stderr)."""
    out = _io.StringIO()
    err = _io.StringIO()
    with contextlib.redirect_stdout(out):
        with contextlib.redirect_stderr(err):
            code = CliRunner(argv).run()
    return code, out.getvalue() + err.getvalue()


def make_exp_file(path: Path) -> Path:
    buf = bytearray()
    buf += b"EXP:TABLE:"
    buf += b"EMP\x00"
    buf += struct.pack(">H", 2)
    buf += struct.pack(">H", 2)
    buf += struct.pack(">H", 4) + b"1001"
    buf += struct.pack(">H", 3) + b"ALI"
    buf += struct.pack(">H", 2)
    buf += struct.pack(">H", 4) + b"1002"
    buf += struct.pack(">H", 3) + b"BOB"
    buf += struct.pack(">H", 0)
    path.write_bytes(bytes(buf))
    return path


def free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


class CliSmokeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = make_temp_dir("obf_e2e_")
        self.file = make_datafile(self.tmp / "sample.dbf", nblocks=8)
        self.copy = self.tmp / "sample.copy.dbf"
        self.copy.write_bytes(self.file.read_bytes())

    # ------------------------------------------------------------- info group
    def test_version(self):
        code, out = run_cli(["--version"])
        self.assertEqual(code, 0)
        self.assertIn("oracle_block_fix", out)

    def test_help(self):
        code, out = run_cli(["help"])
        self.assertEqual(code, 0)
        self.assertIn("repair", out)

    def test_debug_hidden_by_default(self):
        code, out = run_cli(["help"])
        self.assertNotIn("damage1", out)

    def test_debug_visible_with_flag(self):
        code, out = run_cli(["--debug", "help"])
        self.assertEqual(code, 0)
        self.assertIn("damage1", out)

    def test_info(self):
        code, out = run_cli(["info", str(self.file)])
        self.assertEqual(code, 0)
        self.assertIn("ORCL", out)

    def test_info_block(self):
        code, out = run_cli(["info", str(self.file), "2"])
        self.assertEqual(code, 0)
        self.assertIn("Block 2", out)

    def test_hexdump(self):
        code, out = run_cli(["hexdump", str(self.file), "2"])
        self.assertEqual(code, 0)
        # block 2 starts at byte 2*8192 = 0x4000
        self.assertRegex(out, r"^0004000  ")

    def test_rdba(self):
        code, out = run_cli(["rdba", "0x00400005"])
        self.assertEqual(code, 0)
        self.assertIn("rfile=1", out)
        self.assertIn("block=5", out)

    def test_makerdba(self):
        code, out = run_cli(["makerdba", "1,5"])
        self.assertEqual(code, 0)
        self.assertIn("0x00400005", out)

    def test_parsenum(self):
        code, out = run_cli(["parsenum", "c202"])
        self.assertEqual(code, 0)
        self.assertIn("100.0", out)

    def test_guess(self):
        code, out = run_cli(["guess", str(self.file)])
        self.assertEqual(code, 0)
        self.assertIn("We guess the block size is : 8192 bytes", out)

    def test_dbv(self):
        code, out = run_cli(["dbv", str(self.file)])
        self.assertEqual(code, 0)
        self.assertIn("tailchk error: 0, checksum error: 0, rdba error: 0", out)

    # ------------------------------------------------------------ repair group
    def test_repair_block_no_args(self):
        code, out = run_cli(["repair", "block", str(self.file)])
        self.assertEqual(code, 0)
        self.assertIn("tailchk error:", out)

    def test_repair_block_ok(self):
        code, out = run_cli(["--force", "--yes", "repair", "block", str(self.file), "2"])
        self.assertEqual(code, 0)

    def test_repair_requires_force_on_original(self):
        data = bytearray(read_block_bytes(self.file, 3))
        data[-4:] = struct.pack(">I", 0xDEADBEEF)
        write_block_bytes(self.file, 3, bytes(data))
        code, out = run_cli(["--yes", "repair", "block", str(self.file), "3"])
        self.assertEqual(code, 3)  # protection refused
        self.assertIn("Refusing to modify", out)

    def test_repair_fix_copy(self):
        data = bytearray(read_block_bytes(self.copy, 3))
        data[-4:] = struct.pack(">I", 0xDEADBEEF)
        write_block_bytes(self.copy, 3, bytes(data))
        code, out = run_cli(["--yes", "repair", "block", str(self.copy), "3"])
        self.assertEqual(code, 0)
        code2, out2 = run_cli(["dbv", str(self.copy)])
        self.assertIn("tailchk error: 0", out2)

    def test_tailchk_requires_force(self):
        code, out = run_cli(["tailchk", str(self.file), "2"])
        self.assertEqual(code, 3)

    def test_tailchk_on_copy(self):
        code, out = run_cli(["tailchk", str(self.copy), "2"])
        self.assertEqual(code, 0)
        self.assertIn("Updating tailchk", out)

    def test_checksum_on_copy(self):
        code, out = run_cli(["checksum", str(self.copy), "2"])
        self.assertEqual(code, 0)
        self.assertIn("chkval", out)

    # ------------------------------------------------------------ modify group
    def test_modify_dbname_on_copy(self):
        code, out = run_cli(["modify", str(self.copy), "1", "dbname", "NEWDB"])
        self.assertEqual(code, 0)
        self.assertIn("dbname = NEWDB", out)

    def test_modify_requires_force_original(self):
        code, out = run_cli(["modify", str(self.file), "1", "dbname", "NEWDB"])
        self.assertEqual(code, 3)

    def test_cvn_dbname_tsname_tsn_fno_rfn(self):
        for cmd in ("cvn", "dbname", "tsname", "tsn", "fno", "rfn"):
            code, out = run_cli([cmd, "42" if cmd not in ("dbname", "tsname") else "X",
                                 str(self.copy)])
            self.assertEqual(code, 0, msg=cmd)

    # --------------------------------------------------------------- scn group
    def test_ckpscn(self):
        code, out = run_cli(["ckpscn", str(self.copy), "9876543210"])
        self.assertEqual(code, 0)
        self.assertIn("scn=9876543210", out)

    def test_crsscn_rlsscn(self):
        code, out = run_cli(["crsscn", str(self.copy), "12345"])
        self.assertEqual(code, 0)
        code, out = run_cli(["rlsscn", str(self.copy), "67890"])
        self.assertEqual(code, 0)

    def test_copyscn(self):
        code, out = run_cli(["copyscn", str(self.file), str(self.copy)])
        self.assertEqual(code, 0)
        self.assertIn("fuzz=8192", out)

    # ------------------------------------------------------------ file group
    def test_backup(self):
        code, out = run_cli(["backup", str(self.file), "2"])
        self.assertEqual(code, 0)
        self.assertIn("backup written", out)

    def test_copy_block(self):
        dst = self.tmp / "dst.copy.dbf"
        dst.write_bytes(b"\x00" * (8192 * 8))
        code, out = run_cli(["copy", str(self.file), "2", str(dst), "3"])
        self.assertEqual(code, 0)
        self.assertEqual(read_block_bytes(self.file, 2), read_block_bytes(dst, 3))

    def test_fill(self):
        target = self.tmp / "fill.dbf"
        code, out = run_cli(["fill", str(target), "16K"])
        self.assertEqual(code, 0)
        self.assertEqual(target.stat().st_size, 16 * 1024)

    def test_fitsize(self):
        code, out = run_cli(["--force", "fitsize", str(self.file)])
        self.assertEqual(code, 0)
        self.assertIn("kccfhfsz", out)

    def test_initfake(self):
        code, out = run_cli(["--force", "initfake", str(self.file),
                             "DBNAME=FAKE", "TSNAME=SYSTEM", "FNO=1", "RFN=1",
                             "TSN=0", "DBID=999"])
        self.assertEqual(code, 0)
        self.assertIn("fake header written", out)

    def test_fix_block0(self):
        code, out = run_cli(["--force", "fix", "block0",
                             "FILE=%s" % self.file, "BLKSIZE=8192"])
        self.assertEqual(code, 0)
        self.assertIn("OS header (block 0) rebuilt", out)

    def test_restorehdr(self):
        code, out = run_cli(["backup", str(self.file), "1", str(self.tmp / "hdr.bin")])
        self.assertEqual(code, 0)
        code, out = run_cli(["--force", "restorehdr", str(self.tmp / "hdr.bin"),
                             str(self.file)])
        self.assertEqual(code, 0)

    # ------------------------------------------------------ diagnostics group
    def test_dumpsys(self):
        code, out = run_cli(["dumpsys", str(self.file)])
        self.assertEqual(code, 0)
        self.assertIn("CREATE CONTROLFILE", out)
        self.assertIn('_system_trig_enabled', out)

    def test_dumpexp(self):
        exp = make_exp_file(self.tmp / "exp.dmp")
        outdir = self.tmp / "expout"
        code, out = run_cli(["dumpexp", str(exp), "OUTPUT=%s" % outdir])
        self.assertEqual(code, 0)
        self.assertIn("1 tables OK", out)
        csv_file = outdir / "EMP_1.csv"
        self.assertTrue(csv_file.exists())
        content = csv_file.read_text(encoding="utf-8")
        self.assertIn("ALI", content)

    def test_dumppump(self):
        exp = make_exp_file(self.tmp / "pump.dmp")
        outdir = self.tmp / "pumpout"
        code, out = run_cli(["dumppump", str(exp), "OUTPUT=%s" % outdir])
        self.assertEqual(code, 0)
        self.assertIn("1 tables OK", out)

    def test_dumppump_real_mpfiles(self):
        """A real Data Pump file (MPFILE:V) carries no charset fields.

        Regression: the CLI used to index res["charset"] unconditionally and
        died with KeyError, so the real-format path was never exercised.
        """
        pump = self.tmp / "real.dpd"
        pump.write_bytes(b"MPFILE:V03.01.00\n" + b"\x00" * 256)
        code, out = run_cli(["dumppump", str(pump)])
        self.assertEqual(code, 0)
        self.assertIn("real expdp dump", out)
        self.assertIn("03.01.00", out)
        self.assertIn("Data Pump format is proprietary", out)

    def test_scandev_and_recoverdev(self):
        scan_json = self.tmp / "scan.json"
        code, out = run_cli(["scandev", str(self.file), "BLKSIZE=8192",
                             "OUTPUT=%s" % scan_json])
        self.assertEqual(code, 0)
        self.assertIn("dup_blocks=", out)
        self.assertTrue(scan_json.exists())
        recovered = self.tmp / "recovered.dbf"
        code, out = run_cli(["recoverdev", str(scan_json), "DBNAME=ORCL",
                             "OUTPUT=%s" % recovered])
        self.assertEqual(code, 0)
        self.assertIn("Recovered:", out)
        self.assertTrue(recovered.exists())
        code, out = run_cli(["dbv", str(recovered)])
        self.assertEqual(code, 0)

    def test_scantab_undeltab(self):
        add_row(self.file, 3, 1001, "EMP", flag=0x2C, offset=512)
        add_row(self.file, 3, 1002, "DEPT", flag=0x3C, offset=640)
        code, out = run_cli(["scantab", str(self.file)])
        self.assertEqual(code, 0)
        self.assertIn("EMP", out)
        code, out = run_cli(["--force", "undeltab", str(self.file), "FORCE",
                             "DIR=%s" % (self.tmp / "undel")])
        self.assertEqual(code, 0)
        self.assertIn("recovered=1", out)

    def test_markcorrupt(self):
        code, out = run_cli(["--force", "markcorrupt", str(self.file), "3"])
        self.assertEqual(code, 0)
        code, out = run_cli(["dbv", str(self.file)])
        self.assertIn("tailchk error: 1", out)

    # -------------------------------------------------------------- debug group
    def test_damage1_debug(self):
        code, out = run_cli(["--debug", "damage1", str(self.file), "10"])
        self.assertEqual(code, 0)
        self.assertIn("damage1:", out)

    def test_damage2_debug(self):
        code, out = run_cli(["--debug", "damage2", str(self.file)])
        self.assertEqual(code, 0)

    def test_testmarkdel_debug(self):
        code, out = run_cli(["--debug", "testmarkdel", str(self.file)])
        self.assertEqual(code, 0)


class WebApiSmokeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = make_temp_dir("obf_web_")
        self.file = make_datafile(self.tmp / "web.dbf", nblocks=8)

    def _post(self, port, path, data=None, cookie=None):
        url = "http://127.0.0.1:%d%s" % (port, path)
        body = urllib.parse.urlencode(data or {}).encode("utf-8")
        req = urllib.request.Request(url, data=body, method="POST")
        if cookie:
            req.add_header("Cookie", cookie)
        with urllib.request.urlopen(req, timeout=10) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def _login(self, port):
        body = urllib.parse.urlencode(
            {"user": "admin", "password": "obf-recovery"}).encode("utf-8")
        req = urllib.request.Request(
            "http://127.0.0.1:%d/api/login" % port, data=body, method="POST")
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.headers.get("Set-Cookie", "").split(";")[0]

    def test_api_endpoints(self):
        from web.server import WebServer
        port = free_port()
        server = WebServer(host="127.0.0.1", port=port)
        server.start()
        cookie = self._login(port)

        def post(path, data=None):
            return self._post(port, path, data, cookie=cookie)

        try:
            r = post("/api/version")
            self.assertTrue(r["ok"])
            self.assertIn("version", r["data"])

            r = post("/api/listdir", {"path": str(self.tmp)})
            self.assertTrue(r["ok"])
            self.assertIn("entries", r["data"])

            r = post("/api/load", {"file": str(self.file), "block": "1"})
            self.assertTrue(r["ok"], r)
            self.assertEqual(r["data"]["bsz"], 8192)
            self.assertEqual(r["data"]["header"]["dbnx"], "ORCL")

            r = post("/api/repair", {"file": str(self.file), "action": "scanall"})
            self.assertTrue(r["ok"])
            self.assertIn("summary", r["data"])

            r = post("/api/backup", {"file": str(self.file), "block": "2"})
            self.assertTrue(r["ok"])
            self.assertIn("backup", r["data"])

            r = post("/api/repair", {"file": str(self.file),
                                                 "action": "fix", "blocks": "2",
                                                 "force": "1"})
            self.assertTrue(r["ok"])

            r = post("/api/modify", {"file": str(self.file), "block": "1",
                                                 "field": "dbname", "value": "WEBDB",
                                                 "force": "1"})
            self.assertTrue(r["ok"])

            r = post("/api/tailchk", {"file": str(self.file), "block": "2",
                                                  "force": "1"})
            self.assertTrue(r["ok"])

            r = post("/api/checksum", {"file": str(self.file), "block": "2",
                                                   "force": "1"})
            self.assertTrue(r["ok"])

            r = post("/api/fixblock0", {"file": str(self.file),
                                                    "BLKSIZE": "8192", "force": "1"})
            self.assertTrue(r["ok"])

            r = post("/api/scandev", {"paths": str(self.file),
                                                  "BLKSIZE": "8192",
                                                  "OUTPUT": str(self.tmp / "wscan.json")})
            self.assertTrue(r["ok"])

            r = post("/api/recoverdev",
                           {"scan_json": str(self.tmp / "wscan.json"),
                            "DBNAME": "WEBDB",
                            "OUTPUT": str(self.tmp / "wrecovered.dbf")})
            self.assertTrue(r["ok"])
            self.assertGreaterEqual(r["data"]["recovered_blocks"], 1)

            # copy: dst must exist
            dst = self.tmp / "wcopy.copy.dbf"
            dst.write_bytes(b"\x00" * (8192 * 8))
            r = post("/api/copy", {"src": str(self.file), "src_blk": "2",
                                               "dst": str(dst), "dst_blk": "3"})
            self.assertTrue(r["ok"])
        finally:
            server.stop()

    def test_index_served(self):
        from web.server import WebServer
        port = free_port()
        server = WebServer(host="127.0.0.1", port=port)
        server.start()
        try:
            with urllib.request.urlopen("http://127.0.0.1:%d/" % port, timeout=10) as resp:
                html = resp.read().decode("utf-8")
            self.assertIn("AIDBM", html)
            # no external CDN references
            self.assertNotIn("http://", html.replace("http://127.0.0.1", ""))
            self.assertNotIn("https://", html)
        finally:
            server.stop()


if __name__ == "__main__":
    unittest.main()
