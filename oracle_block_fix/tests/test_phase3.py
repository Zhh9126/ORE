"""Phase-3 tests: rebuildhdr, encrypted-block skip, real dmp parser,
web Recover panel / new endpoints, logging setup."""
from __future__ import annotations

import json
import logging
import struct
import unittest

from core import constants as C
from core.blockio import BlockIO
from recovery.expparse import RealDumpParser
from recovery.recoverdev import RecoverDev, block_entropy

from tests import make_datafile, make_temp_dir
from tests.test_phase2 import build_asm_disk


# ---------------------------------------------------------------------------
# rebuildhdr
# ---------------------------------------------------------------------------
class TestRebuildHdr(unittest.TestCase):
    def _run(self, argv):
        import contextlib
        import io as _io
        from cli.commands import CliRunner
        out = _io.StringIO()
        with contextlib.redirect_stdout(out):
            with contextlib.redirect_stderr(out):
                code = CliRunner(argv).run()
        return code, out.getvalue()

    def test_rebuildhdr_full_header(self):
        d = make_temp_dir()
        try:
            src = make_datafile(d / "r.dbf.copy", dbname="ORCL")
            code, text = self._run([
                "rebuildhdr", str(src), "VERS=19c", "DBNAME=TESTDB",
                "TSNAME=USERS", "FNO=7", "TSN=4", "DBID=0x11223344",
                "CSC=999999", "--force",
            ])
            self.assertEqual(code, C.EXIT_OK, text)
            self.assertIn("cvn=0x0C200000", text)
            self.assertIn("header valid: yes", text)
            io = BlockIO(src)
            io.open()
            try:
                from core.header import DatafileHeader
                hdr = DatafileHeader(io.read_block(1))
                self.assertTrue(hdr.is_valid_header())
                self.assertEqual(hdr.cvn, 0x0C200000)
                self.assertEqual(hdr.dbnx, "TESTDB")
                self.assertEqual(hdr.tnm, "USERS")
                self.assertEqual(hdr.fno, 7)
                self.assertEqual(hdr.csc, 999999)
                self.assertTrue(io.read_block(1).check_checksum())
                self.assertTrue(io.read_block(1).check_tailchk())
            finally:
                io.close()
        finally:
            import shutil
            shutil.rmtree(d, ignore_errors=True)

    def test_rebuildhdr_auto_harvests_fno(self):
        d = make_temp_dir()
        try:
            # make_datafile writes data blocks with rfile=1 -> AUTO must find 1
            src = make_datafile(d / "a.dbf.copy", nblocks=6)
            code, text = self._run(["rebuildhdr", str(src), "VERS=11g",
                                    "AUTO=yes", "--force"])
            self.assertEqual(code, C.EXIT_OK, text)
            self.assertIn("AUTO", text)
            self.assertIn("header valid: yes", text)
            io = BlockIO(src)
            io.open()
            try:
                from core.header import DatafileHeader
                hdr = DatafileHeader(io.read_block(1))
                self.assertEqual(hdr.cvn, 0x0B000000)
                self.assertEqual(hdr.fno, 1)
                self.assertEqual(hdr.rfn, 1)
            finally:
                io.close()
        finally:
            import shutil
            shutil.rmtree(d, ignore_errors=True)

    def test_rebuildhdr_needs_force(self):
        d = make_temp_dir()
        try:
            src = make_datafile(d / "x.dbf")     # original file name -> refuse
            code, _ = self._run(["rebuildhdr", str(src)])
            self.assertEqual(code, C.EXIT_PROTECT)
        finally:
            import shutil
            shutil.rmtree(d, ignore_errors=True)


# ---------------------------------------------------------------------------
# encrypted-block skip (partial ransomware rebuild)
# ---------------------------------------------------------------------------
class TestSkipEncrypted(unittest.TestCase):
    def _make_scan(self, src, scan_json, blocks=8):
        doc = {
            "params": {"blksize": 8192},
            "fragments": [{"path": str(src), "offset": 0,
                           "start_bno": 0, "end_bno": blocks - 1,
                           "id": 1, "dbname": "ORCL"}],
        }
        with open(scan_json, "w", encoding="utf-8") as f:
            json.dump(doc, f)

    def test_entropy_of_random_block_is_high(self):
        import os
        self.assertGreater(block_entropy(os.urandom(8192)), 7.8)
        self.assertLess(block_entropy(make_datafile(
            make_temp_dir() / "e.dbf").read_bytes()[:8192]), 6.0)

    def test_rebuild_skips_encrypted_blocks(self):
        import os
        d = make_temp_dir()
        try:
            src = make_datafile(d / "s.dbf", nblocks=8)
            # ransomware: zero out structure of one block with random noise
            with open(src, "r+b") as f:
                f.seek(4 * 8192)
                f.write(os.urandom(8192))
            scan_json = str(d / "scan.json")
            self._make_scan(src, scan_json)

            out_plain = str(d / "plain.dbf")
            r1 = RecoverDev(scan_json, output=out_plain).rebuild()
            self.assertEqual(r1["recovered_blocks"], 8)
            self.assertEqual(r1["skipped_encrypted"], 0)

            out_skip = str(d / "skip.dbf")
            r2 = RecoverDev(scan_json, output=out_skip,
                            skip_encrypted=True).rebuild()
            self.assertEqual(r2["skipped_encrypted"], 1)
            self.assertEqual(r2["recovered_blocks"], 7)
            # skipped block must be zero-filled in the output
            with open(out_skip, "rb") as f:
                f.seek(4 * 8192)
                self.assertEqual(f.read(64), b"\x00" * 64)
        finally:
            import shutil
            shutil.rmtree(d, ignore_errors=True)


# ---------------------------------------------------------------------------
# real dmp parser
# ---------------------------------------------------------------------------
def make_exp_file(path, version="11.02.00", charset_id=873):
    # real classic exp layout: "EXPORT:V" + version digits + u16 BE charset id
    body = b"EXPORT:V" + version.encode("latin-1")
    body += struct.pack(">H", charset_id)
    body += b"20260902:15:00:00:00"
    body += b"\x00" * 64
    body += b'CREATE TABLE "SCOTT"."EMP" (\n  "EMPNO" NUMBER\n)\n'
    body += b"\x00" * 32
    body += b"CREATE TABLE DEPT (\n  \"DEPTNO\" NUMBER\n)\n"
    body += b"\x00" * 1024
    path.write_bytes(body)
    return path


class TestRealDumpParser(unittest.TestCase):
    def test_exp_header_and_tables(self):
        d = make_temp_dir()
        try:
            p = make_exp_file(d / "exp.dmp")
            res = RealDumpParser(str(p)).parse()
            self.assertEqual(res["kind"], "exp")
            self.assertEqual(res["version"], "11.02.00")
            self.assertEqual(res["charset_id"], 873)
            self.assertEqual(res["charset"], "AL32UTF8")
            names = [t["name"] for t in res["tables"]]
            self.assertEqual(names, ["SCOTT.EMP", "DEPT"])
        finally:
            import shutil
            shutil.rmtree(d, ignore_errors=True)

    def test_expdp_recognized(self):
        d = make_temp_dir()
        try:
            p = d / "pump.dmp"
            p.write_bytes(b"MPFILE:V03.01.00\n" + b"\x00" * 256)
            res = RealDumpParser(str(p)).parse()
            self.assertEqual(res["kind"], "expdp")
            self.assertEqual(res["version"], "03.01.00")
            self.assertIn("opaque", res["note"])
        finally:
            import shutil
            shutil.rmtree(d, ignore_errors=True)

    def test_non_dump_raises(self):
        d = make_temp_dir()
        try:
            p = d / "other.bin"
            p.write_bytes(b"not a dump at all")
            with self.assertRaises(C.ObfIOError):
                RealDumpParser(str(p)).parse()
        finally:
            import shutil
            shutil.rmtree(d, ignore_errors=True)

    def test_dumpexp_cli_routes_real_format(self):
        import contextlib
        import io as _io
        from cli.commands import CliRunner
        d = make_temp_dir()
        try:
            p = make_exp_file(d / "exp.dmp")
            out = _io.StringIO()
            with contextlib.redirect_stdout(out):
                code = CliRunner(["dumpexp", str(p)]).run()
            self.assertEqual(code, C.EXIT_OK)
            self.assertIn("real exp dump", out.getvalue())
            self.assertIn("SCOTT", out.getvalue())
        finally:
            import shutil
            shutil.rmtree(d, ignore_errors=True)

    def test_legacy_container_still_works(self):
        import contextlib
        import io as _io
        from cli.commands import CliRunner
        d = make_temp_dir()
        try:
            p = d / "legacy.dmp"
            buf = b"EXP:TABLE:" + b"MYTAB\x00"
            buf += struct.pack(">H", 1)
            buf += struct.pack(">H", 1) + struct.pack(">H", 3) + b"abc"
            buf += struct.pack(">H", 0)
            p.write_bytes(buf)
            out = _io.StringIO()
            with contextlib.redirect_stdout(out):
                code = CliRunner(["dumpexp", str(p), "OUTPUT=%s" % d]).run()
            self.assertEqual(code, C.EXIT_OK)
            self.assertIn("dumpexp done: 1 tables OK", out.getvalue())
        finally:
            import shutil
            shutil.rmtree(d, ignore_errors=True)


# ---------------------------------------------------------------------------
# web: Recover panel + new endpoints
# ---------------------------------------------------------------------------
class TestWebPhase3(unittest.TestCase):
    def setUp(self):
        self.dir = make_temp_dir()
        self.file = make_datafile(self.dir / "w.dbf")
        self.img = build_asm_disk(self.dir / "asm.img")
        from web.api import ApiHandler
        self.api = ApiHandler()

    def tearDown(self):
        import shutil
        shutil.rmtree(self.dir, ignore_errors=True)

    def _post(self, route, **params):
        form = {k: [v] for k, v in params.items()}
        return self.api.handle(route, form)

    def test_html_has_recover_panel(self):
        """The single-page UI must expose the recovery capabilities.

        v1.6 rewrote the UI around a declarative PANELS array plus a job
        queue for long tasks, replacing one markup block per panel.
        """
        from web.static_index import HTML_INDEX
        self.assertIn("PANELS", HTML_INDEX)
        for pid in ("unload", "extent", "asm", "dict", "mdig", "mtables",
                    "octl", "odig", "pgstream", "dmtables", "kbstream",
                    "lcarve"):
            self.assertIn("id:'%s'" % pid, HTML_INDEX,
                          "missing panel %r in UI config" % pid)
        self.assertIn("/api/job/submit", HTML_INDEX)
        self.assertIn("/api/repair", HTML_INDEX)

    def test_api_extent_scan(self):
        j = self._post("/api/extent", file=str(self.file), action="scan")
        self.assertTrue(j["ok"], j["message"])
        self.assertIn("count", j["data"])

    def test_api_asm_disk(self):
        j = self._post("/api/asm", path=str(self.img), action="disk")
        self.assertTrue(j["ok"], j["message"])
        self.assertEqual(j["data"]["dskname"], "DISK1")

    def test_api_rebuildhdr(self):
        src = make_datafile(self.dir / "rb.dbf.copy")
        j = self._post("/api/rebuildhdr", file=str(src), VERS="19c",
                       DBNAME="WEBDB", force="1")
        self.assertTrue(j["ok"], j["message"])
        self.assertEqual(j["data"]["cvn"], 0x0C200000)
        self.assertTrue(j["data"]["valid"])

    def test_api_unload_segment_mode(self):
        from tests.test_phase2 import build_segment_block
        from tests.test_rowdata import build_table_block, put_block
        put_block(self.file, 3, build_segment_block(
            extents=[((1 << 22) | 4, 1)], block_no=3))
        put_block(self.file, 4, build_table_block(
            sid=42, table_rows=[[[b"\xc1\x03", b"WEB"]]], block_no=4))
        j = self._post("/api/unload", file=str(self.file), mode="segment",
                       SEGHD="3", OBJ="42")
        self.assertTrue(j["ok"], j["message"])
        self.assertEqual(j["data"]["rows"], 1)


# ---------------------------------------------------------------------------
# logging
# ---------------------------------------------------------------------------
class TestLogging(unittest.TestCase):
    def test_setup_logging_default_is_warning(self):
        C.setup_logging(False)
        self.assertEqual(C.LOG.getEffectiveLevel(), logging.WARNING)

    def test_setup_logging_verbose_is_debug(self):
        C.setup_logging(True)
        self.assertEqual(C.LOG.getEffectiveLevel(), logging.DEBUG)
        C.setup_logging(False)


if __name__ == "__main__":
    unittest.main()
