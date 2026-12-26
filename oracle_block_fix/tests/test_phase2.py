"""Phase-2 tests: version profiles, extent scan / unload segment, ASM."""
from __future__ import annotations

import struct
import unittest

from core import constants as C
from core.blockio import BlockIO
from core.oracle import OracleBlock
from recovery.asm import AsmDisk, AsmScanner
from recovery.extent import ExtentScanner, SegmentHeader
from recovery.unloader import Unloader

from tests import make_datafile, make_temp_dir
from tests.test_rowdata import build_table_block, put_block


# ---------------------------------------------------------------------------
# builders
# ---------------------------------------------------------------------------
def build_segment_block(blocksize: int = 8192, endian: str = ">",
                        seg_type: int = 1, extents=None, block_no: int = 10,
                        rfile: int = 1, map_offset: int = 72,
                        order: str = "len_dba") -> bytes:
    """Synthetic segment header (type 0x0d) with an extent map."""
    extents = extents or []
    data = bytearray(blocksize)
    rdba = (rfile << 22) | block_no
    data[0] = 0x0D                                 # kcbh type: segment header
    data[1] = 2                                    # kcbh frmt
    struct.pack_into(endian + "I", data, 4, rdba)
    struct.pack_into(endian + "I", data, 8, 100)
    data[14] = 1
    struct.pack_into(endian + "I", data, 20, len(extents))   # ext_num (hwm)
    struct.pack_into(endian + "I", data, 24, len(extents))   # ext_used
    struct.pack_into(endian + "I", data, 32, seg_type)
    if extents:
        last_dba = max(dba for dba, _ in extents)
        struct.pack_into(endian + "I", data, 40, last_dba)
    off = map_offset
    for dba, ln in extents:
        if order == "len_dba":
            struct.pack_into(endian + "I", data, off, ln)
            struct.pack_into(endian + "I", data, off + 4, dba)
        else:
            struct.pack_into(endian + "I", data, off, dba)
            struct.pack_into(endian + "I", data, off + 4, ln)
        off += 8
    ob = OracleBlock(bytes(data), blocksize, endian)
    ob.fix_tailchk()
    ob.fix_checksum()
    return ob.data


def build_asm_disk(path, ausize: int = 1 << 20, naus: int = 3,
                   with_meta: bool = True, datafile: bytes = b""):
    """Synthetic ASM disk image: disk header + optional metadata/datafile AUs."""
    path.write_bytes(b"")                            # ensure parent exists
    data = bytearray(ausize * naus)
    data[0:4] = b"\x00\x00\x00\x00"                  # blknum = 0
    data[4] = 1                                      # type = DISKHEAD
    struct.pack_into(">I", data, 0x0C, 3)            # version
    struct.pack_into(">I", data, 0x10, 0x0C200000)   # compat (12.2)
    struct.pack_into(">I", data, 0x14, 1)            # dsknum
    struct.pack_into(">I", data, 0x18, 2)            # grptyp = normal
    struct.pack_into(">I", data, 0x1C, 1)            # hdrsts = member
    data[0x20:0x20 + 5] = b"DISK1"
    data[0x40:0x40 + 4] = b"DATA"
    data[0x60:0x60 + 3] = b"FG1"
    struct.pack_into(">I", data, 0x90, 512)          # secsize
    struct.pack_into(">I", data, 0x94, 4096)         # blksize
    struct.pack_into(">I", data, 0x98, ausize)
    struct.pack_into(">I", data, 0x9C, 4096)         # mfact
    struct.pack_into(">I", data, 0xA0, naus)         # dsksize in AUs
    struct.pack_into(">I", data, 0xB0, 0)            # freespc
    if with_meta:
        blk = 1 * (ausize // 4096)
        off = ausize
        struct.pack_into(">I", data, off, blk)
        data[off + 4] = 4                            # KFBTYP_FILEDIR
    if datafile:
        data[2 * ausize:2 * ausize + len(datafile)] = datafile
    path.write_bytes(bytes(data))
    return path


# ---------------------------------------------------------------------------
# version adaptation layer
# ---------------------------------------------------------------------------
class TestVersionProfiles(unittest.TestCase):
    def test_profiles(self):
        self.assertEqual(C.resolve_version_profile("11g")["cvn"], 0x0B000000)
        self.assertEqual(C.resolve_version_profile("19c")["cvn"], 0x0C200000)
        self.assertEqual(C.resolve_version_profile("9i")["cvn"], 0x09000000)
        with self.assertRaises(C.ArgError):
            C.resolve_version_profile("7.3")

    def test_version_from_cvn(self):
        self.assertEqual(C.version_from_cvn(0x09000000), "9i")
        self.assertEqual(C.version_from_cvn(0x0A000000), "10g")
        self.assertEqual(C.version_from_cvn(0x0B000000), "11g")
        self.assertEqual(C.version_from_cvn(0x0C000000), "12c+")
        self.assertIn("12.2+", C.version_from_cvn(0x0C200000))
        self.assertEqual(C.version_from_cvn(0), "unknown")

    def test_initfake_vers_cli(self):
        d = make_temp_dir()
        try:
            src = make_datafile(d / "v.dbf.copy")
            code, text = self._run(["initfake", str(src), "VERS=19c"])
            self.assertEqual(code, C.EXIT_OK, text)
            self.assertIn("cvn=0x0C200000", text)
            io = BlockIO(src)
            io.open()
            try:
                from core.header import DatafileHeader
                hdr = DatafileHeader(io.read_block(1))
                self.assertEqual(hdr.cvn, 0x0C200000)
                self.assertEqual(hdr.swv, 0x0C200000)
            finally:
                io.close()
        finally:
            import shutil
            shutil.rmtree(d, ignore_errors=True)

    def test_initfake_bad_vers_is_arg_error(self):
        d = make_temp_dir()
        try:
            src = make_datafile(d / "v2.dbf.copy")
            code, _ = self._run(["initfake", str(src), "VERS=7.3"])
            self.assertEqual(code, C.EXIT_ARG)
        finally:
            import shutil
            shutil.rmtree(d, ignore_errors=True)

    @staticmethod
    def _run(argv):
        import contextlib
        import io as _io
        from cli.commands import CliRunner
        out = _io.StringIO()
        with contextlib.redirect_stdout(out):
            with contextlib.redirect_stderr(out):
                code = CliRunner(argv).run()
        return code, out.getvalue()


# ---------------------------------------------------------------------------
# extent scan / segment header
# ---------------------------------------------------------------------------
class TestSegmentHeader(unittest.TestCase):
    def test_parse_len_dba_map(self):
        extents = [(0x00400010, 128), (0x00400090, 128), (0x00400110, 64)]
        sh = SegmentHeader(build_segment_block(extents=extents),
                           8192, ">", valid_files=(1,), max_blocks=1000)
        self.assertTrue(sh.valid, sh.reason)
        self.assertEqual(sh.seg_type, 1)
        self.assertEqual(len(sh.extents), 3)
        self.assertEqual(sh.extents[0]["dba"], 0x00400010)
        self.assertEqual(sh.extents[2]["length"], 64)
        bnos = sh.extent_blocks()
        self.assertEqual(len(bnos), 128 + 128 + 64)
        self.assertEqual(bnos[0], 0x10)
        self.assertEqual(bnos[-1], 0x110 + 63)

    def test_parse_dba_len_order(self):
        extents = [(0x00400020, 8), (0x00400028, 8)]
        sh = SegmentHeader(
            build_segment_block(extents=extents, map_offset=68,
                                order="dba_len"),
            8192, ">", valid_files=(1,), max_blocks=1000)
        self.assertTrue(sh.valid, sh.reason)
        self.assertEqual(len(sh.extents), 2)
        self.assertEqual(sh.extents[1]["dba"], 0x00400028)

    def test_little_endian(self):
        extents = [(0x00400030, 16)]
        sh = SegmentHeader(build_segment_block(endian="<", extents=extents),
                           8192, "<", valid_files=(1,), max_blocks=1000)
        self.assertTrue(sh.valid, sh.reason)

    def test_rejects_non_segment(self):
        data = bytearray(8192)
        data[1] = 0x02
        sh = SegmentHeader(bytes(data), 8192, ">", valid_files=(1,),
                           max_blocks=1000)
        self.assertFalse(sh.valid)

    def test_rejects_out_of_file_dba(self):
        extents = [(0x00900010, 128)]              # file 9 not accepted
        sh = SegmentHeader(build_segment_block(extents=extents),
                           8192, ">", valid_files=(1,), max_blocks=1000)
        self.assertFalse(sh.valid)


class TestExtentScanAndUnload(unittest.TestCase):
    def setUp(self):
        self.dir = make_temp_dir()
        self.file = make_datafile(self.dir / "e.dbf.copy", nblocks=8)
        extents = [((1 << 22) | 4, 2)]             # blocks 4-5
        put_block(self.file, 3,
                  build_segment_block(extents=extents, block_no=3))
        put_block(self.file, 4,
                  build_table_block(sid=777, table_rows=[
                      [[b"\xc3\x02\x18\x2e", b"TRUNC1"]],
                  ], block_no=4))
        put_block(self.file, 5,
                  build_table_block(sid=777, table_rows=[
                      [[b"\xc2\x02", b"TRUNC2"]],
                  ], block_no=5))

    def tearDown(self):
        import shutil
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_extent_scan_finds_segment(self):
        io = BlockIO(self.file)
        io.open()
        try:
            res = ExtentScanner(io).scan()
            self.assertEqual(res["count"], 1)
            seg = res["segments"][0]
            self.assertEqual(seg["blk"], 3)
            self.assertEqual(seg["blocks"], [4, 5])
        finally:
            io.close()

    def test_unload_segment_recovers_rows(self):
        io = BlockIO(self.file)
        io.open()
        try:
            sh = ExtentScanner(io).parse_segment(3)
            self.assertTrue(sh.valid)
            u = Unloader(io)
            res = u.unload_block_list(sh.extent_blocks(),
                                      output=str(self.dir / "seg.csv"))
            self.assertEqual(res["rows"], 2)
            text = (self.dir / "seg.csv").read_text(encoding="utf-8")
            self.assertIn("TRUNC1", text)
            self.assertIn("TRUNC2", text)
        finally:
            io.close()

    def test_unload_segment_cli(self):
        code, text = self._run(["unload", "segment", str(self.file),
                                "SEGHD=3",
                                "OUTPUT=%s" % (self.dir / "seg2.csv")])
        self.assertEqual(code, C.EXIT_OK, text)
        self.assertIn("TRUNC1",
                      (self.dir / "seg2.csv").read_text(encoding="utf-8"))

    def test_extent_scan_cli(self):
        code, text = self._run(["extent", "scan", str(self.file)])
        self.assertEqual(code, C.EXIT_OK, text)
        self.assertIn("1 segment header(s) found", text)

    def test_extent_list_cli(self):
        code, text = self._run(["extent", "list", str(self.file), "SEGHD=3"])
        self.assertEqual(code, C.EXIT_OK, text)
        self.assertIn("ext#0 dba=0x00400004", text)
        self.assertIn("length=2", text)

    def test_unload_segment_requires_seghd(self):
        code, _ = self._run(["unload", "segment", str(self.file)])
        self.assertEqual(code, C.EXIT_ARG)

    @staticmethod
    def _run(argv):
        import contextlib
        import io as _io
        from cli.commands import CliRunner
        out = _io.StringIO()
        with contextlib.redirect_stdout(out):
            with contextlib.redirect_stderr(out):
                code = CliRunner(argv).run()
        return code, out.getvalue()


# ---------------------------------------------------------------------------
# ASM read-only
# ---------------------------------------------------------------------------
class TestAsmDisk(unittest.TestCase):
    def test_parse_valid_header(self):
        d = make_temp_dir()
        try:
            path = build_asm_disk(d / "asm.img")
            disk = AsmDisk(path.read_bytes()[:4096], path.stat().st_size)
            self.assertTrue(disk.valid, disk.reason)
            f = disk.fields
            self.assertEqual(f["dskname"], "DISK1")
            self.assertEqual(f["grpname"], "DATA")
            self.assertEqual(f["fgname"], "FG1")
            self.assertEqual(f["ausize"], 1 << 20)
            self.assertEqual(f["dsknum"], 1)
            dd = disk.to_dict()
            self.assertEqual(dd["grptyp_str"], "normal")
            self.assertEqual(dd["hdrsts_str"], "member")
            self.assertIn("12.2+", dd["version_str"])
            self.assertEqual(disk.num_aus(), 3)
        finally:
            import shutil
            shutil.rmtree(d, ignore_errors=True)

    def test_rejects_garbage(self):
        self.assertFalse(AsmDisk(b"\x00" * 4096, 4096).valid)
        self.assertFalse(AsmDisk(b"\xff" * 4096, 4096).valid)


class TestAsmScanAndExtract(unittest.TestCase):
    def setUp(self):
        self.dir = make_temp_dir()
        self.df = make_datafile(self.dir / "inner.dbf", nblocks=8)
        self.img = build_asm_disk(self.dir / "asm.img",
                                  datafile=self.df.read_bytes())

    def tearDown(self):
        import shutil
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_scan_classifies_au(self):
        res = AsmScanner().scan(str(self.img))
        self.assertEqual(res["aus_scanned"], 3)
        # AU0 = the disk header itself, AU1 = file directory
        self.assertEqual(res["metadata_aus"], 2)
        self.assertEqual(len(res["datafile_headers"]), 1)
        h = res["datafile_headers"][0]
        self.assertEqual(h["au"], 2)
        self.assertEqual(h["dbname"], "ORCL")
        self.assertEqual(h["bsz"], 8192)

    def test_scan_cli(self):
        code, text = self._run(["asm", "scan", str(self.img)])
        self.assertEqual(code, C.EXIT_OK, text)
        self.assertIn("metadata=2", text)
        self.assertIn("au=2 dbname=ORCL", text)

    def test_disk_cli(self):
        code, text = self._run(["asm", "disk", str(self.img)])
        self.assertEqual(code, C.EXIT_OK, text)
        self.assertIn("dskname=DISK1", text)
        self.assertIn("grpname=DATA", text)

    def test_extract_cli_roundtrip(self):
        out = self.dir / "carved.au"
        code, text = self._run(["asm", "extract", str(self.img),
                                "AUSTART=2", "AUCOUNT=1",
                                "OUTPUT=%s" % out])
        self.assertEqual(code, C.EXIT_OK, text)
        self.assertEqual(out.stat().st_size, 1 << 20)
        # carved AU must equal the original image slice
        self.assertEqual(out.read_bytes(),
                         self.img.read_bytes()[2 << 20:3 << 20])

    def test_extract_out_of_bounds(self):
        code, _ = self._run(["asm", "extract", str(self.img),
                             "AUSTART=2", "AUCOUNT=9",
                             "OUTPUT=%s" % (self.dir / "bad.au")])
        self.assertEqual(code, C.EXIT_ARG)

    @staticmethod
    def _run(argv):
        import contextlib
        import io as _io
        from cli.commands import CliRunner
        out = _io.StringIO()
        with contextlib.redirect_stdout(out):
            with contextlib.redirect_stderr(out):
                code = CliRunner(argv).run()
        return code, out.getvalue()


if __name__ == "__main__":
    unittest.main()
