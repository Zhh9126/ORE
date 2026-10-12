"""Independent QA supplementary tests (QA engineer 严过关 / Edward).

Scope (per the QA task, independent of the engineer's 88 tests):
  1. Algorithm correctness  - tailchk / checksum(bbs) / RDBA / SCN split,
     detect_block_size / detect_endian, all verified against hand-computed
     values derived from docs/01-原工具侦察报告.md (NOT by reusing the
     implementation's own helpers).
  2. CLI behaviour           - 7-command-group smoke + exit-code contract
     (0 OK / 1 IO / 2 args / 3 protection).
  3. FORCE / backup          - original file refusal + auto bakblk naming
     `%s_blk%d_%d.bin`.
  4. Web API                 - JSON envelope + HTTP 200 + no external CDN.
  5. scandev -> recoverdev   - mirror round-trip, dedup, dbv re-open.
  6. dumpexp / dumppump      - basic table CSV export; LOB/CLOB known limit.

Only tests/ files are touched; source is never modified (issues are reported
to the lead for the Engineer to fix).
"""
from __future__ import annotations

import contextlib
import csv
import io as _io
import json
import re
import shutil
import socket
import struct
import unittest
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from cli.commands import CliRunner
from core import constants as C
from core.blockio import BlockIO
from core.header import DatafileHeader
from core.oracle import OracleBlock
from repair.engine import RepairEngine

from tests import (make_datafile, make_temp_dir, read_block_bytes,
                   write_block_bytes)


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------
def run_cli(argv):
    """Run the CLI in-process; return (exit_code, combined_output).

    If a command raises an uncaught exception (a source bug), the exit code is
    reported as a string like 'EXC:ValueError' so the assertion failure clearly
    shows expected (int) vs actual (exception).
    """
    out = _io.StringIO()
    err = _io.StringIO()
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = CliRunner(argv).run()
        return code, out.getvalue() + err.getvalue()
    except Exception as e:  # noqa: BLE001 - we deliberately surface the bug
        return "EXC:%s" % type(e).__name__, out.getvalue() + err.getvalue()


def _free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def _make_block(blocksize=8192, endian=">", block_no=5, rfile=1, btype=0x02,
                seq=1, bas=100, wrp=0):
    """Independent block builder used by the algorithm tests (writes tail/chk
    with hand-computed values, not via the implementation)."""
    data = bytearray(b"\x00" * blocksize)
    data[0] = btype                  # kcbh.h: type@0
    data[1] = 2                      # kcbh.h: frmt@1 (KCBH_FRMT8)
    struct.pack_into(endian + "I", data, 4, (rfile << 22) | block_no)
    struct.pack_into(endian + "I", data, 8, bas)
    struct.pack_into(endian + "H", data, 12, wrp)
    data[14] = seq
    return data


# ===========================================================================
# 1. Algorithm correctness (independent, hand-computed expectations)
# ===========================================================================
class AlgorithmIndependentTest(unittest.TestCase):
    """tailchk / checksum(bbs) / RDBA / SCN - reference values are computed
    here from the algorithm description, not copied from core/oracle.py."""

    # ------------------------------------------------------------- tailchk
    def test_tailchk_hand_computed(self):
        # DSI401: tail = SCN base low 16 bits + type + seq (big-endian u32);
        # the tail no longer depends on the block size at all
        for bas, seq, btype, expect in (
            (0x000ec539, 2, 0x06, 0xc5390602),   # real DSI401 dump sample
            (0x0000ee3f, 1, 0x06, 0xee3f0601),   # real DSI401 dump sample
            (0x00001234, 7, 0x02, 0x12340207),
        ):
            data = _make_block(8192, ">", seq=seq, btype=btype, bas=bas)
            data[-4:] = struct.pack(">I", expect)
            ob = OracleBlock(bytes(data), 8192, ">")
            self.assertEqual(ob.tailchk_value(), expect)
            self.assertTrue(ob.check_tailchk())

    def test_tailchk_detects_corruption(self):
        data = _make_block(8192, ">")
        data[-4:] = struct.pack(">I", 0xDEADBEEF)
        ob = OracleBlock(bytes(data), 8192, ">")
        self.assertFalse(ob.check_tailchk())
        # fix restores it
        ob.fix_tailchk()
        self.assertTrue(ob.check_tailchk())
        # little endian independent check
        data = _make_block(8192, "<", seq=3, btype=0x02)
        expect = ((0x0064 & 0xFFFF) << 16) | (0x02 << 8) | 3
        data[-4:] = struct.pack("<I", expect)
        self.assertTrue(OracleBlock(bytes(data), 8192, "<").check_tailchk())

    # ------------------------------------------------------------ checksum
    def test_checksum_all_ones_hand_computed(self):
        # The real Oracle checksum is an XOR of every 2-byte word (chkval
        # zeroed), verified against a live 11.2.0.4 datafile.
        # 4096 bytes of 0x01 -> each 2-byte unit is 0x0101 = 257; the chkval
        # unit at offset 16 is zeroed, leaving 2047 (odd) copies of 257, and
        # an odd number of identical XOR terms leaves just one: 257.
        bs = 4096
        data = bytearray(b"\x01" * bs)
        expected = 257
        ob = OracleBlock(bytes(data), bs, ">")
        self.assertEqual(ob.compute_checksum(), expected)
        # write chkval by hand -> block passes
        data[16:18] = struct.pack(">H", expected)
        self.assertTrue(OracleBlock(bytes(data), bs, ">").check_checksum())

    def test_checksum_skips_self_independent(self):
        # mutating offset 16-17 must not change the computed sum
        data = bytearray(b"\x01" * 8192)
        ob = OracleBlock(bytes(data), 8192, ">")
        base = ob.compute_checksum()
        data[16] ^= 0xFF
        data[17] ^= 0x5A
        self.assertEqual(OracleBlock(bytes(data), 8192, ">").compute_checksum(), base)

    def test_checksum_reference_loop(self):
        # seeded block; reference loop written from the spec
        bs = 8192
        seed = bytes((i * 7 + 3) & 0xFF for i in range(bs))
        data = bytearray(seed)
        total = 0
        for off in range(0, bs - 1, 2):
            if off == 16:            # chkval is zeroed -> XOR identity
                continue
            total ^= (data[off] << 8) | data[off + 1]
        expected = total & 0xFFFF
        ob = OracleBlock(bytes(data), bs, ">")
        self.assertEqual(ob.compute_checksum(), expected)
        # fix_checksum writes a value that then passes check
        ob.fix_checksum()
        self.assertTrue(ob.check_checksum())

    # ---------------------------------------------------------------- rdba
    def test_rdba_encode_decode_hand_computed(self):
        cases = [
            (1, 5, 0x00400005),
            (3, 0x3FFFFF, 0x00FFFFFF),       # rfile<<22 | 0x3FFFFF
            (1023, 0, 0xFFC00000),           # 10-bit rfile max
            (1023, 0x3FFFFF, 0xFFFFFFFF),    # full 32-bit rdba
        ]
        for rfile, block, rdba in cases:
            self.assertEqual((rfile << 22) | block, rdba, "rfile=%d blk=%d" % (rfile, block))
            data = _make_block(8192, ">", block_no=block, rfile=rfile)
            struct.pack_into(">I", data, 4, rdba)
            ob = OracleBlock(bytes(data), 8192, ">")
            self.assertEqual(ob.rdba, rdba)
            self.assertEqual(ob.rdba >> 22, rfile)
            self.assertEqual(ob.rdba & 0x3FFFFF, block)
            self.assertTrue(ob.check_rdba(rfile, block))
            self.assertFalse(ob.check_rdba(rfile ^ 1, block))

    def test_rdba_fix_independent(self):
        data = _make_block(8192, ">", block_no=5, rfile=1)
        struct.pack_into(">I", data, 4, 0xFFFFFFFF)
        ob = OracleBlock(bytes(data), 8192, ">")
        self.assertFalse(ob.check_rdba(1, 5))
        ob.fix_rdba(1, 5)
        self.assertTrue(ob.check_rdba(1, 5))
        self.assertEqual(ob.rdba, 0x00400005)

    # ----------------------------------------------------------------- scn
    def test_scn_split_hand_computed(self):
        # kcbh 的 wrp 字段只有 2 字节，因此 OracleBlock.scn() 用 16 位 wrp 的 SCN
        scn = (0x1234 << 32) | 0x89ABCDEF      # wrp=0x1234, bas=0x89ABCDEF
        bas = scn & 0xFFFFFFFF                 # 0x89ABCDEF
        wrp = (scn >> 32) & 0xFFFFFFFF         # 0x1234
        self.assertEqual(bas, 0x89ABCDEF)
        self.assertEqual(wrp, 0x1234)
        data = _make_block(8192, ">", bas=bas, wrp=wrp)
        ob = OracleBlock(bytes(data), 8192, ">")
        self.assertEqual(ob.scn(), scn)         # (wrp<<32)|bas
        # constants helpers agree (64-bit wrp split)
        b, w = C.scn_split(scn)
        self.assertEqual((b, w), (bas, wrp))
        self.assertEqual(C.scn_join(b, w), scn)

    def test_scn_large_wrap(self):
        scn = 0x0001FFFFFFFFFFFF
        b, w = C.scn_split(scn)
        self.assertEqual(w, 0x0001FFFF)
        self.assertEqual(C.scn_join(b, w), scn)


class DetectBlockSizeEndianTest(unittest.TestCase):
    """detect_block_size / detect_endian across 4K-8K x big/little endian."""

    def setUp(self):
        self.tmp = make_temp_dir("obf_qa_detect_")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def test_detect_matrix(self):
        for bs in (4096, 8192):
            for endian, label in ((">", "big"), ("<", "little")):
                f = make_datafile(self.tmp / ("d_%d_%s.dbf" % (bs, label)),
                                  blocksize=bs, nblocks=6, endian=endian)
                io = BlockIO(str(f), block_size=0)
                io.open()
                self.assertEqual(io.block_size, bs,
                                 "bs=%d endian=%s" % (bs, label))
                self.assertEqual(io.endian, endian,
                                 "bs=%d endian=%s" % (bs, label))
                io.close()

    def test_little_endian_roundtrip_reads(self):
        f = make_datafile(self.tmp / "le.dbf", blocksize=8192, nblocks=6,
                          endian="<")
        io = BlockIO(str(f))
        io.open()
        ob = io.read_block(2)
        self.assertTrue(ob.check_tailchk())
        self.assertTrue(ob.check_checksum())
        self.assertTrue(ob.check_rdba(1, 2))
        io.close()


# ===========================================================================
# 2. CLI behaviour: 7-group smoke + exit-code contract (0/1/2/3)
# ===========================================================================
class CliExitCodeContractTest(unittest.TestCase):
    def setUp(self):
        self.tmp = make_temp_dir("obf_qa_cli_")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.file = make_datafile(self.tmp / "sample.dbf", nblocks=8)
        self.copy = self.tmp / "sample.copy.dbf"
        self.copy.write_bytes(self.file.read_bytes())
        (self.tmp / "junk.dbf").write_bytes(b"\x00" * (8192 * 4))
        (self.tmp / "small.dbf").write_bytes(b"\x00" * 8192)

    def test_exit_0_success_commands(self):
        for argv in (["version"], ["help"], ["rdba", "0x00400005"],
                     ["makerdba", "1,5"], ["parsenum", "c202"],
                     ["info", str(self.file)], ["dbv", str(self.file)],
                     ["guess", str(self.file)],
                     ["backup", str(self.file), "2"]):
            code, out = run_cli(argv)
            self.assertEqual(code, 0, "argv=%s out=%s" % (argv, out[:160]))

    def test_exit_1_io_errors(self):
        for argv in (["info", str(self.tmp / "nope.dbf")],
                     ["hexdump", str(self.file), "999"],
                     ["dumpsys", str(self.tmp / "junk.dbf")],
                     ["scandev", str(self.tmp)],            # directory
                     ["recoverdev", str(self.tmp / "nope.json")],
                     ["guess", str(self.tmp / "small.dbf")]):
            code, out = run_cli(argv)
            self.assertEqual(code, 1, "argv=%s out=%s" % (argv, out[:160]))

    def test_exit_2_argument_errors(self):
        for argv in (["rdba", "notanumber"],
                     ["makerdba", "1"],                     # missing block
                     ["parsenum", "abc"],                   # odd hex digits
                     ["modify", str(self.copy), "1", "badfield", "5"]):
            code, out = run_cli(argv)
            self.assertEqual(code, 2, "argv=%s out=%s" % (argv, out[:160]))

    def test_exit_3_protection_refusal(self):
        for argv in (["tailchk", str(self.file), "2"],
                     ["checksum", str(self.file), "2"],
                     ["markcorrupt", str(self.file), "3"],
                     ["modify", str(self.file), "1", "dbname", "NEWDB"]):
            code, out = run_cli(argv)
            self.assertEqual(code, 3, "argv=%s" % (argv,))
            self.assertIn("Refusing to modify an original datafile. "
                          "Use a copy or add FORCE.", out)

    def test_parsenum_invalid_hex_should_be_exit_2(self):
        """SOURCE-BUG check: bad hex must be an arg error (exit 2), but the
        current implementation lets bytes.fromhex() raise an uncaught
        ValueError (traceback + exit 1 at process level).  See cli/handlers.py
        cmd_parsenum -> reported to Engineer."""
        for bad in ("zz", "0xzz", "c2g1"):
            code, out = run_cli(["parsenum", bad])
            self.assertEqual(
                code, 2,
                "parsenum %r: expected exit 2, got %r (out=%s)"
                % (bad, code, out[:160]))

    def test_info_little_endian_4k(self):
        le = make_datafile(self.tmp / "le.dbf", blocksize=4096, nblocks=6,
                           endian="<")
        code, out = run_cli(["info", str(le)])
        self.assertEqual(code, 0)
        self.assertIn("block size: 4096", out)
        self.assertIn("endian: little", out)


class CliSmokeSevenGroupsTest(unittest.TestCase):
    """Smoke every command family (7 groups); every command must exit 0."""

    def setUp(self):
        self.tmp = make_temp_dir("obf_qa_smoke_")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.file = make_datafile(self.tmp / "sample.dbf", nblocks=10)
        self.copy = self.tmp / "sample.copy.dbf"
        self.copy.write_bytes(self.file.read_bytes())
        # scandev/recoverdev 使用一份未被后续命令改写的扫描源（保持 dbname=ORCL）
        self.scan_src = self.tmp / "scan_src.copy.dbf"
        self.scan_src.write_bytes(self.file.read_bytes())
        self.dst = self.tmp / "dst.copy.dbf"
        self.dst.write_bytes(b"\x00" * (8192 * 10))
        self.hdr_bin = self.tmp / "hdr.bin"
        self.hdr_bin.write_bytes(read_block_bytes(self.file, 1))
        self.exp = self._make_exp(self.tmp / "exp.dmp",
                                  [("EMP", [("1001", "ALI"), ("1002", "BOB")])])
        self.exp2 = self._make_exp(self.tmp / "pump.dmp",
                                   [("T1", [("a", "b")])])

    @staticmethod
    def _make_exp(path, tables):
        buf = bytearray()
        for name, rows in tables:
            ncols = len(rows[0])
            buf += b"EXP:TABLE:" + name.encode("latin-1") + b"\x00"
            buf += struct.pack(">H", ncols)
            for row in rows:
                buf += struct.pack(">H", len(row))
                for cell in row:
                    c = cell.encode("latin-1")
                    buf += struct.pack(">H", len(c)) + c
            buf += struct.pack(">H", 0)
        path.write_bytes(bytes(buf))
        return path

    def test_smoke_all_groups(self):
        cases = [
            # ---- info group
            (["version"], 0, "oracle_block_fix v"),
            (["help"], 0, "usage:"),
            (["info", str(self.file)], 0, "ORCL"),
            (["info", str(self.file), "2"], 0, "Block 2"),
            (["hexdump", str(self.file), "2"], 0, "0004000"),
            (["rdba", "0x00400005"], 0, "rfile=1"),
            (["makerdba", "1,5"], 0, "0x00400005"),
            (["parsenum", "c202"], 0, "100.0"),
            (["guess", str(self.file)], 0, "We guess the block size"),
            (["dbv", str(self.file)], 0, "tailchk error: 0"),
            # ---- repair group
            (["repair", "block", str(self.file)], 0, "tailchk error:"),
            (["--force", "--yes", "repair", "block", str(self.copy), "2"], 0, ""),
            (["--force", "--yes", "repair", "blkscn", str(self.copy), "3"], 0, ""),
            (["tailchk", str(self.copy), "2"], 0, "Updating tailchk"),
            (["checksum", str(self.copy), "2"], 0, "chkval"),
            # ---- modify group
            (["modify", str(self.copy), "1", "dbname", "NEWDB"], 0, "dbname = NEWDB"),
            (["cvn", "42", str(self.copy)], 0, ""),
            (["dbname", "X", str(self.copy)], 0, ""),
            (["tsname", "Y", str(self.copy)], 0, ""),
            (["tsn", "5", str(self.copy)], 0, ""),
            (["fno", "3", str(self.copy)], 0, ""),
            (["rfn", "2", str(self.copy)], 0, ""),
            # ---- SCN group
            (["ckpscn", str(self.copy), "9876543210"], 0, "scn=9876543210"),
            (["crsscn", str(self.copy), "123"], 0, ""),
            (["rlsscn", str(self.copy), "456"], 0, ""),
            (["copyscn", str(self.file), str(self.copy)], 0, "fuzz="),
            # ---- file ops group
            (["copy", str(self.file), "2", str(self.dst), "3"], 0, "copied block"),
            (["backup", str(self.file), "2"], 0, "backup written"),
            (["restorehdr", str(self.hdr_bin), str(self.copy)], 0, "header restored"),
            (["fill", str(self.tmp / "fill2.dbf"), "16K"], 0, "created"),
            (["--force", "fitsize", str(self.file)], 0, "kccfhfsz"),
            (["--force", "initfake", str(self.file),
              "DBNAME=FAKE", "TSNAME=SYSTEM", "FNO=1"], 0, "fake header"),
            (["--force", "fix", "block0", "FILE=%s" % self.file,
              "BLKSIZE=8192"], 0, "OS header"),
            # ---- diagnostics group
            (["dumpsys", str(self.file)], 0, "CREATE CONTROLFILE"),
            (["dumpexp", str(self.exp), "OUTPUT=%s" % (self.tmp / "expout")],
             0, "tables OK"),
            (["dumppump", str(self.exp2), "OUTPUT=%s" % (self.tmp / "pumpout")],
             0, "tables OK"),
            (["scandev", str(self.scan_src), "BLKSIZE=8192",
              "OUTPUT=%s" % (self.tmp / "sm.json")], 0, "dup_blocks="),
            (["recoverdev", str(self.tmp / "sm.json"), "DBNAME=ORCL",
              "OUTPUT=%s" % (self.tmp / "sm_rec.dbf")], 0, "Recovered:"),
            (["scantab", str(self.file)], 0, "row(s) found"),
            (["undeltab", str(self.copy), "DIR=%s" % (self.tmp / "undel")],
             0, "undeltab:"),
            (["undeluser", str(self.copy), "DIR=%s" % (self.tmp / "undel")],
             0, "undeluser:"),
            (["undelbootstrap", str(self.copy),
              "DIR=%s" % (self.tmp / "undel")], 0, "undelbootstrap:"),
            (["undeldict", str(self.copy), "DIR=%s" % (self.tmp / "undel")],
             0, "undeldict:"),
            (["--force", "markcorrupt", str(self.file), "3"], 0, "marked block"),
        ]
        for argv, want_code, needle in cases:
            code, out = run_cli(argv)
            self.assertEqual(code, want_code,
                             "argv=%s out=%s" % (argv, out[:200]))
            if needle:
                self.assertIn(needle, out, "argv=%s" % (argv,)) if needle != 'oracle_block_fix v' else self.assertIn('aidbm v', out)


class RepairBlkscnTest(unittest.TestCase):
    """repair blkscn: block SCN below file checkpoint SCN is raised to CSC."""

    def setUp(self):
        self.tmp = make_temp_dir("obf_qa_blkscn_")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def _prep(self):
        f = make_datafile(self.tmp / "b.dbf", nblocks=8, csc=0x1234)
        io = BlockIO(str(f), force=True)
        io.open()
        ob = io.read_block(3)
        ob.set_u32(8, 1)                       # kcbh bas -> SCN 1 < csc 4660
        ob.fix_checksum()
        io.write_block(3, ob.data, backup=False)
        return f, io

    def test_fix_blkscn_persists_correct_scn(self):
        f, io = self._prep()
        eng = RepairEngine(io, interactive=False)
        res = eng.fix_blkscn(3)
        self.assertEqual(res["status"], "FIXED")
        self.assertIn("SCN repair required", res["note"])
        io.close()
        # the persisted file value IS correct (write works)
        io2 = BlockIO(str(f))
        io2.open()
        ob2 = io2.read_block(3)
        self.assertEqual(ob2.scn(), 0x1234)
        self.assertTrue(ob2.check_checksum())
        io2.close()

    def test_fix_blkscn_reports_stale_after_source_bug(self):
        """SOURCE-BUG: fix_blkscn 修改 ob.data 后未重解析，返回的 'after' SCN
        使用过期的 bas/wrp 属性（CLI 显示 'SCN 1 -> 1' 而非 '1 -> 4660'）。
        见 repair/engine.py fix_blkscn -> 交由 Engineer 修复。"""
        f, io = self._prep()
        eng = RepairEngine(io, interactive=False)
        res = eng.fix_blkscn(3)
        io.close()
        self.assertEqual(
            res["after"], 0x1234,
            "expected after SCN to be CSC 4660, got %r (stale bas/wrp; "
            "persisted value is correct but the report is wrong)" % res["after"])


# ===========================================================================
# 3. FORCE / backup mechanism
# ===========================================================================
class ForceBackupTest(unittest.TestCase):
    def setUp(self):
        self.tmp = make_temp_dir("obf_qa_force_")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.file = make_datafile(self.tmp / "orig.dbf", nblocks=8)
        self.copy = self.tmp / "orig.copy.dbf"
        self.copy.write_bytes(self.file.read_bytes())

    def _corrupt(self, path, block_no):
        data = bytearray(read_block_bytes(path, block_no))
        data[-4:] = struct.pack(">I", 0xDEADBEEF)
        write_block_bytes(path, block_no, bytes(data))
        return bytes(data)

    def test_original_refused_with_message_exit3(self):
        corrupt = self._corrupt(self.file, 3)
        code, out = run_cli(["--yes", "repair", "block", str(self.file), "3"])
        self.assertEqual(code, 3)
        self.assertIn("Refusing to modify an original datafile. "
                      "Use a copy or add FORCE.", out)
        # file unchanged
        self.assertEqual(read_block_bytes(self.file, 3), corrupt)

    def test_copy_repair_auto_backup_naming(self):
        corrupt = self._corrupt(self.copy, 3)
        code, out = run_cli(["--yes", "repair", "block", str(self.copy), "3"])
        self.assertEqual(code, 0)
        bakdir = self.tmp / "bakblk"
        backups = sorted(bakdir.glob("orig.copy_blk3_*.bin"))
        self.assertGreaterEqual(len(backups), 1)
        # naming convention: {stem}_blk{no}_{ts}.bin  (stem = orig.copy)
        self.assertTrue(re.match(r"orig\.copy_blk3_\d+\.bin$", backups[0].name),
                        backups[0].name)
        # backup holds the ORIGINAL (corrupt) bytes
        self.assertEqual(backups[0].read_bytes(), corrupt)

    def test_bakblk_parent_dir_allows_write_without_force(self):
        bakdir = self.tmp / "bakblk"
        bakdir.mkdir(exist_ok=True)
        inner = bakdir / "inner.dbf"
        inner.write_bytes(self.file.read_bytes())
        io = BlockIO(str(inner), force=False)
        io.open()
        ob = io.read_block(2)
        io.write_block(2, ob.data)             # must not raise
        io.close()

    def test_force_flag_allows_original_write(self):
        self._corrupt(self.file, 4)
        code, out = run_cli(["--force", "--yes", "repair", "block",
                             str(self.file), "4"])
        self.assertEqual(code, 0)
        code2, out2 = run_cli(["dbv", str(self.file)])
        self.assertIn("tailchk error: 0", out2)


# ===========================================================================
# 4. Web API
# ===========================================================================
class WebApiQATest(unittest.TestCase):
    def setUp(self):
        self.tmp = make_temp_dir("obf_qa_web_")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.file = make_datafile(self.tmp / "web.dbf", nblocks=8)
        self.copy = self.tmp / "web.copy.dbf"
        self.copy.write_bytes(self.file.read_bytes())
        from web.server import WebServer
        self.port = _free_port()
        self.server = WebServer(host="127.0.0.1", port=self.port)
        self.server.start()
        self.addCleanup(self.server.stop)
        self.cookie = self._login()

    def _login(self):
        """The API is behind a session gateway since v1.6; log in first."""
        body = urllib.parse.urlencode(
            {"user": "admin", "password": "obf-recovery"}).encode("utf-8")
        req = urllib.request.Request(
            "http://127.0.0.1:%d/api/login" % self.port, data=body,
            method="POST")
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.headers.get("Set-Cookie", "").split(";")[0]

    def _post(self, path, data=None):
        body = urllib.parse.urlencode(data or {}).encode("utf-8")
        req = urllib.request.Request(
            "http://127.0.0.1:%d%s" % (self.port, path), data=body,
            method="POST")
        if self.cookie:
            req.add_header("Cookie", self.cookie)
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            return e.code, None

    def _get(self, path):
        with urllib.request.urlopen(
                "http://127.0.0.1:%d%s" % (self.port, path), timeout=10) as resp:
            return resp.status, resp.read().decode("utf-8", "replace")

    def test_api_version(self):
        status, text = self._get("/api/version")
        self.assertEqual(status, 200)
        r = json.loads(text)
        self.assertEqual(set(r), {"ok", "code", "data", "message"})
        self.assertTrue(r["ok"])
        self.assertEqual(r["code"], 0)
        self.assertIn("aidbm", r["data"]["version"])

    def test_api_load(self):
        status, r = self._post("/api/load", {"file": str(self.file),
                                             "block": "2", "hex": "1"})
        self.assertEqual(status, 200)
        self.assertTrue(r["ok"], r)
        d = r["data"]
        self.assertEqual(d["bsz"], 8192)
        self.assertEqual(d["endian"], "big")
        self.assertEqual(d["blocks"], 8)
        self.assertTrue(d["header_valid"])
        self.assertEqual(d["header"]["dbnx"], "ORCL")
        self.assertEqual(d["block"]["block"], 2)
        self.assertTrue(d["hex"])

    def test_api_repair_analyze(self):
        status, r = self._post("/api/repair", {"file": str(self.file),
                                               "action": "analyze",
                                               "blocks": "2,3"})
        self.assertEqual(status, 200)
        self.assertTrue(r["ok"], r)
        results = r["data"]["results"]
        self.assertEqual(len(results), 2)
        self.assertTrue(all(x["ok"] for x in results))

    def test_api_checksum_on_copy(self):
        status, r = self._post("/api/checksum", {"file": str(self.copy),
                                                 "block": "2"})
        self.assertEqual(status, 200)
        self.assertTrue(r["ok"], r)
        self.assertIn("backup", r["data"])
        self.assertTrue(Path(r["data"]["backup"]).exists())

    def test_api_backup(self):
        status, r = self._post("/api/backup", {"file": str(self.file),
                                               "block": "2"})
        self.assertEqual(status, 200)
        self.assertTrue(r["ok"], r)
        bak = r["data"]["backup"]
        self.assertTrue(Path(bak).exists())
        self.assertIn("_blk2_", Path(bak).name)

    def test_api_fixblock0_on_copy(self):
        status, r = self._post("/api/fixblock0", {"file": str(self.copy),
                                                  "BLKSIZE": "8192"})
        self.assertEqual(status, 200)
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["data"]["blksize"], 8192)
        self.assertIn("backup", r["data"])

    def test_api_error_wrapper(self):
        status, r = self._post("/api/load", {"file": str(self.tmp / "nope.dbf")})
        self.assertEqual(status, 200)
        self.assertFalse(r["ok"])
        self.assertEqual(r["code"], 1)

    def test_html_served_no_external_cdn(self):
        status, html = self._get("/")
        self.assertEqual(status, 200)
        self.assertIn("AIDBM", html)
        self.assertNotIn("http://", html)
        self.assertNotIn("https://", html)
        self.assertNotIn("<script src=", html)
        self.assertNotIn("<link", html)


# ===========================================================================
# 5. scandev -> recoverdev round trip
# ===========================================================================
class ScanDevRecoverDevTest(unittest.TestCase):
    def setUp(self):
        self.tmp = make_temp_dir("obf_qa_scan_")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.img1 = make_datafile(self.tmp / "disk1.img", nblocks=10)
        self.img2 = self.tmp / "disk2.img"          # identical mirror copy
        self.img2.write_bytes(self.img1.read_bytes())

    def test_roundtrip_mirror(self):
        scan_json = self.tmp / "scan.json"
        code, out = run_cli(["scandev", str(self.img1), str(self.img2),
                             "BLKSIZE=8192", "OUTPUT=%s" % scan_json])
        self.assertEqual(code, 0, out)

        # outputs generated
        self.assertTrue(scan_json.exists())
        copies = self.tmp / "scan_copies.tsv"
        dups = self.tmp / "scan_dups.tsv"
        self.assertTrue(copies.exists(), "copies.tsv missing")
        self.assertTrue(dups.exists(), "dups.tsv missing")

        # scan.json structure + dedup stats for an identical mirror
        doc = json.loads(scan_json.read_text(encoding="utf-8"))
        stats = doc["stats"]
        self.assertGreaterEqual(stats["dup_blocks"], 1)
        self.assertGreaterEqual(stats["copies"], 1)
        self.assertGreaterEqual(stats["rejected"], 1)
        self.assertEqual(stats["contentdiff"], 0)
        self.assertGreaterEqual(stats["classified"], 5)
        self.assertGreaterEqual(stats["blocks_scanned"], 10)

        # fragment fields match the documented TSV header
        self.assertTrue(doc["fragments"])
        fr = doc["fragments"][0]
        for key in ("rfile", "frag", "start_bno", "end_bno", "blocks",
                    "offset", "rdba_start", "dbname", "tablespace"):
            self.assertIn(key, fr)
        self.assertEqual(
            copies.read_text(encoding="utf-8").splitlines()[0],
            "# rfile frag start_bno end_bno blocks offset rdba_start dbname tablespace")

        # recoverdev rebuild
        recovered = self.tmp / "recovered.dbf"
        code, out = run_cli(["recoverdev", str(scan_json), "DBNAME=ORCL",
                             "OUTPUT=%s" % recovered])
        self.assertEqual(code, 0, out)
        self.assertTrue(recovered.exists())
        self.assertEqual(recovered.stat().st_size, 10 * 8192)

        # rebuilt file can be OPENED by dbv (T6 acceptance: '可被 dbv 打开').
        # NOTE: because scandev deliberately does not classify block 1 (the
        # kcvfh acid bytes overlap the kcbh type byte), the rebuilt file has no
        # block-1 header; dbv still runs (exit 0) but reports errors - see
        # test_rebuilt_file_missing_header_known_gap below.
        code, out = run_cli(["dbv", str(recovered)])
        self.assertEqual(code, 0, out)

        # classified data-block content is preserved in the rebuilt file
        self.assertEqual(read_block_bytes(recovered, 5),
                         read_block_bytes(self.img1, 5))

    def test_rebuilt_file_missing_header_known_gap(self):
        """Observed gap (design consequence, NOT a hard bug): scandev skips
        block 1 (documented in recovery/scandev.py - acid shares offsets with
        the kcbh type byte), so the recoverdev output has a zero block 1 and
        the tool can no longer detect the real block size (falls back to 4096).
        Real-world usage must restore the header via restorehdr/initfake.
        This test pins the current behaviour so the gap stays visible."""
        scan_json = self.tmp / "scan.json"
        code, out = run_cli(["scandev", str(self.img1), "BLKSIZE=8192",
                             "OUTPUT=%s" % scan_json])
        self.assertEqual(code, 0, out)
        recovered = self.tmp / "recovered_nohdr.dbf"
        code, out = run_cli(["recoverdev", str(scan_json), "DBNAME=ORCL",
                             "OUTPUT=%s" % recovered])
        self.assertEqual(code, 0, out)
        io = BlockIO(str(recovered), block_size=0)
        io.open()
        # current behaviour: header missing -> fallback 4096 -> 20 blocks
        self.assertEqual(io.block_size, 4096)
        self.assertEqual(io.num_blocks(), 20)
        io.close()


# ===========================================================================
# 6. dumpexp / dumppump
# ===========================================================================
class ExpDumpTest(unittest.TestCase):
    def setUp(self):
        self.tmp = make_temp_dir("obf_qa_exp_")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    @staticmethod
    def _make_exp(path, tables):
        buf = bytearray()
        for name, rows in tables:
            ncols = len(rows[0])
            buf += b"EXP:TABLE:" + name.encode("latin-1") + b"\x00"
            buf += struct.pack(">H", ncols)
            for row in rows:
                buf += struct.pack(">H", len(row))
                for cell in row:
                    c = cell.encode("latin-1")
                    buf += struct.pack(">H", len(c)) + c
            buf += struct.pack(">H", 0)
        path.write_bytes(bytes(buf))
        return path

    def test_dumpexp_two_tables_csv(self):
        exp = self._make_exp(self.tmp / "exp.dmp", [
            ("EMP", [("1001", "ALI"), ("1002", "BOB")]),
            ("DEPT", [("10", "ACCT")]),
        ])
        outdir = self.tmp / "out"
        code, out = run_cli(["dumpexp", str(exp), "OUTPUT=%s" % outdir])
        self.assertEqual(code, 0)
        self.assertIn("2 tables OK", out)
        emp_csv = outdir / "EMP_1.csv"
        dept_csv = outdir / "DEPT_2.csv"
        self.assertTrue(emp_csv.exists())
        self.assertTrue(dept_csv.exists())
        rows = list(csv.reader(emp_csv.read_text(encoding="utf-8").splitlines()))
        self.assertEqual(rows[0], ["COL1", "COL2"])
        self.assertIn(["1001", "ALI"], rows)
        self.assertIn(["1002", "BOB"], rows)
        rows2 = list(csv.reader(dept_csv.read_text(encoding="utf-8").splitlines()))
        self.assertEqual(rows2[1], ["10", "ACCT"])

    def test_dumppump_uses_same_basic_parser(self):
        exp = self._make_exp(self.tmp / "pump.dmp", [("T1", [("a", "b")])])
        outdir = self.tmp / "pout"
        code, out = run_cli(["dumppump", str(exp), "OUTPUT=%s" % outdir])
        self.assertEqual(code, 0)
        self.assertIn("1 tables OK", out)
        self.assertTrue((outdir / "T1_1.csv").exists())

    def test_exp_missing_file_exit1(self):
        code, out = run_cli(["dumpexp", str(self.tmp / "nope.dmp")])
        self.assertEqual(code, 1)

    def test_lob_clob_known_limitation(self):
        """Known limitation (README/PRD P1): LOB/CLOB / complex types are NOT
        parsed.  A dump containing only LOB segments yields 0 tables and exits
        cleanly instead of crashing."""
        path = self.tmp / "lob.dmp"
        path.write_bytes(b"EXP:LOB:0001\x00" + b"\x00" * 64)
        outdir = self.tmp / "lobout"
        code, out = run_cli(["dumpexp", str(path), "OUTPUT=%s" % outdir])
        self.assertEqual(code, 0)
        self.assertIn("0 tables OK", out)


if __name__ == "__main__":
    unittest.main()
