"""纯块扫描恢复深度测试——全程不挂载、不用真实数据库实例。

覆盖的场景都是实战核心："文件没了，只剩介质上的块"。所有镜像均为
程序化合成的原始 blob（无文件系统元数据、无目录项），直接走块扫描：

1. InnoDB 表空间散落在原始 blob 里 -> 按 FIL_PAGE_OFFSET 分片重装 ->
   字节一致 + 行级卸载；
2. Oracle 16K 数据文件散落在 blob 里 -> 按 rdba 重装 -> 字节一致；
3. 校验和损坏但结构完好的 InnoDB 页 -> 不再被直接丢弃，行仍可抢救；
4. 非扇区对齐的 PG 堆页 -> 字节级预过滤扫描找回 + 页号修正回归；
5. scandev BLKSIZE=0 自动探测 + recoverdev 重建文件带回文件头
   （关闭历史上"重建文件无 block-1 头、块大小退化 4096"的已知缺口）。
"""
from __future__ import annotations

import hashlib
import os
import shutil
import struct
import sys
import tempfile
import unittest
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from linux_recovery.carve import ContentCarver          # noqa: E402
from mysqlrec.carve import carve as mycarve, iter_pages, recover_rows  # noqa: E402
from mysqlrec.innodb import page_report, write_checksum  # noqa: E402
from mysqlrec.innodb import parse_columns               # noqa: E402
from pgrec.carve import carve as pgcarve                # noqa: E402
from tests import make_datafile, read_block_bytes        # noqa: E402

PS = 16384            # InnoDB / Oracle 16K page size
JUNK_SEED = 0xC0FFEE


def _junk(n: int, seed: int = JUNK_SEED) -> bytes:
    """Deterministic pseudo-random filler (no accidental signatures)."""
    out = bytearray()
    while len(out) < n:
        seed = (seed * 6364136223846793005 + 1442695040888963407) \
            & ((1 << 64) - 1)
        out += struct.pack("<Q", seed)
    return bytes(out[:n])


def _scatter(pieces: list, blob_size: int, align: int = PS) -> bytes:
    """Place pages at spread-out aligned offsets inside a junk blob."""
    blob = bytearray(_junk(blob_size))
    step = blob_size // (len(pieces) + 1)
    step -= step % align
    for i, piece in enumerate(pieces):
        off = (i + 1) * step
        blob[off:off + len(piece)] = piece
    return bytes(blob)


def _fsp_hdr(page_size: int = PS, n_pages: int = 6, seed: int = 1) -> bytes:
    """InnoDB page 0 (FSP_HDR): type 0x0008, FSP_SIZE @46, flags @54.

    Body is junk-filled: an all-zero body would trip the zero-block
    heuristics of the reassembler (position-independent splicing)."""
    pg = bytearray(_junk(page_size, seed))
    struct.pack_into(">I", pg, 4, 0)              # FIL_PAGE_OFFSET = 0
    struct.pack_into(">H", pg, 24, 0x0008)        # FSP_HDR
    struct.pack_into(">I", pg, 46, n_pages)       # FSP_SIZE (pages)
    struct.pack_into(">I", pg, 54, 0)             # flags: code 0 -> 16K
    return bytes(pg)


def _index_page(page_no: int, index_id: int = 170, space_id: int = 10
                ) -> bytes:
    pg = bytearray(_junk(PS, 0x1000 + page_no))
    struct.pack_into(">I", pg, 4, page_no)
    struct.pack_into(">I", pg, 34, space_id)
    struct.pack_into(">H", pg, 24, 0x45BF)        # FIL_PAGE_INDEX
    struct.pack_into(">H", pg, 64, 0)             # leaf
    struct.pack_into(">Q", pg, 66, index_id)
    return bytes(pg)


class RawBlobInnoDBTest(unittest.TestCase):
    """散落在原始 blob 中的 InnoDB 表空间：分片重装 -> 字节一致。"""

    def test_fragmented_tablespace_reassembled_by_page_number(self):
        pages = [_fsp_hdr(n_pages=6)] + \
                [_index_page(n) for n in range(1, 6)]
        original = b"".join(pages)
        blob = _scatter(pages, blob_size=2 << 20)
        tmp = tempfile.mkdtemp(prefix="bscan_")
        try:
            src = os.path.join(tmp, "blob.img")
            with open(src, "wb") as fh:
                fh.write(blob)
            cv = ContentCarver(src)
            res = cv.scan(os.path.join(tmp, "out"), types=["innodb"])
            hits = [r for r in res if r.get("recovered")
                    and r.get("size") == len(original)]
            self.assertTrue(hits, "no complete innodb reassembly: %r" % res)
            got = open(hits[0]["output"], "rb").read()
            self.assertEqual(hashlib.md5(got).hexdigest(),
                             hashlib.md5(original).hexdigest(),
                             "reassembled tablespace is not byte-identical")
            # 重装文件可继续行级卸载（同一引擎链路）
            c = mycarve(hits[0]["output"], page_size=PS, step=512)
            self.assertEqual({170}, set(c.index_ids()))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_partial_reassembly_kept_on_raw_blob(self):
        """blob 中丢一页：前缀重装必须保留（而不是回退成连续乱读）。"""
        pages = [_fsp_hdr(n_pages=5)] + \
                [_index_page(n) for n in range(1, 5)]
        prefix = b"".join(pages[:-1])            # 前 4 页完好，page 4 丢失
        blob = _scatter(pages[:-1], blob_size=2 << 20)
        tmp = tempfile.mkdtemp(prefix="bscan_")
        try:
            src = os.path.join(tmp, "blob.img")
            with open(src, "wb") as fh:
                fh.write(blob)
            cv = ContentCarver(src)
            res = cv.scan(os.path.join(tmp, "out"), types=["innodb"])
            hits = [r for r in res if r.get("recovered")
                    and r.get("fragmented")]
            self.assertTrue(hits,
                            "partial reassembly was discarded: %r" % res)
            got = open(hits[0]["output"], "rb").read()
            self.assertEqual(got[:len(prefix)], prefix,
                             "recovered prefix is not byte-identical")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class RawBlobOracleTest(unittest.TestCase):
    """散落在原始 blob 中的 Oracle 16K 数据文件：rdba 重装 -> 字节一致。

    使用真实 kcvfh 布局（KCVFH_ORACLE：type@0=0x0B、frmt@1=0xC2(16K)、
    dbnx@32、fsz@44、bsz@48），块 1..N 连号。
    """

    BSZ = PS
    FRMT = 0xC2                            # kcbh.frmt: 16K block

    def _kcvfh(self, nblocks: int) -> bytes:
        b = bytearray(self.BSZ)
        b[0] = 0x0B                        # kcbh type: file header
        b[1] = self.FRMT
        struct.pack_into("<I", b, 4, (1 << 22) | 1)   # rdba rfile=1 blk=1
        struct.pack_into("<I", b, 8, 100)             # bas
        b[14] = 1                                     # seq
        b[32:40] = b"ORCLTST".ljust(8, b"\x00")       # kccfhdbnx
        struct.pack_into("<I", b, 44, nblocks)        # kccfhfsz
        struct.pack_into("<I", b, 48, self.BSZ)       # kccfhbsz
        struct.pack_into("<H", b, 52, 1)              # kcvfhrfn
        return bytes(b)

    def _data_block(self, blk_no: int) -> bytes:
        b = bytearray(_junk(self.BSZ, 0x2000 + blk_no))
        b[0] = 0x02                       # kcbh type: trans data
        b[1] = self.FRMT
        b[2] = b[3] = 0                   # kcbh spare word must be zero
        struct.pack_into("<I", b, 4, (1 << 22) | blk_no)
        struct.pack_into("<I", b, 8, 100)
        b[14] = 1
        struct.pack_into("<I", b, 20, 0x11111111 + blk_no)
        return bytes(b)

    def test_fragmented_datafile_reassembled_by_rdba(self):
        nblocks = 8
        blocks = [self._kcvfh(nblocks)] + \
                 [self._data_block(n) for n in range(2, nblocks + 1)]
        body = b"".join(blocks)           # blocks 1..N
        blob = _scatter(blocks, blob_size=2 << 20)
        tmp = tempfile.mkdtemp(prefix="bscan_")
        try:
            src = os.path.join(tmp, "blob.img")
            with open(src, "wb") as fh:
                fh.write(blob)
            cv = ContentCarver(src)
            res = cv.scan(os.path.join(tmp, "out"), types=["oracle"])
            hits = [r for r in res if r.get("recovered")
                    and r.get("size") == len(body)]
            self.assertTrue(hits, "no oracle reassembly: %r" % res)
            got = open(hits[0]["output"], "rb").read()
            self.assertEqual(hashlib.md5(got).hexdigest(),
                             hashlib.md5(body).hexdigest(),
                             "reassembled datafile is not byte-identical")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class DamagedInnoDBPagesTest(unittest.TestCase):
    """校验和损坏但 FIL 头完好的页：以前直接丢弃，现在保留并可抢救行。"""

    @staticmethod
    def _page_with_row(page_no: int = 3) -> bytes:
        pg = bytearray(PS)
        struct.pack_into(">H", pg, 24, 0x45BF)
        struct.pack_into(">H", pg, 54, 1)          # PAGE_N_RECS
        struct.pack_into(">H", pg, 64, 0)          # leaf
        struct.pack_into(">Q", pg, 66, 170)
        struct.pack_into(">I", pg, 4, page_no)
        origin = 127
        pg[94:97] = ((1 << 16) | (0 << 3) | 2).to_bytes(3, "big")
        pg[97:99] = (origin - 99).to_bytes(2, "big", signed=True)
        pg[99:107] = b"infimum\0"
        pg[107:110] = ((1 << 16) | (1 << 3) | 3).to_bytes(3, "big")
        pg[110:112] = (0).to_bytes(2, "big", signed=True)
        pg[112:120] = b"supremum"
        pg[120] = 3
        pg[121] = 0
        field = (2 << 3) | 0
        pg[origin - 5:origin - 2] = field.to_bytes(3, "big")
        pg[origin - 2:origin] = (112 - origin).to_bytes(2, "big",
                                                        signed=True)
        body = bytes([0x80, 0x00, 0x00, 0x01]) + bytes(13) + b"abc"
        pg[origin:origin + len(body)] = body
        write_checksum(pg, PS)
        return bytes(pg)

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="bscan_")
        good = self._page_with_row(page_no=3)
        bad = bytearray(self._page_with_row(page_no=7))
        bad[0] ^= 0xFF                              # 破坏校验和（头仍完好）
        blob = _junk(PS) + good + bytes(bad) + _junk(PS)
        self.src = os.path.join(self.tmp, "blob.ibd")
        with open(self.src, "wb") as fh:
            fh.write(blob)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_damaged_page_still_found_and_marked(self):
        pages = {off: rep for off, _p, rep in
                 iter_pages(self.src, page_size=PS, step=512)}
        damaged = [rep for rep in pages.values() if rep.get("damaged")]
        self.assertEqual(1, len(damaged), "damaged page lost: %r" % pages)
        self.assertFalse(damaged[0]["ok"])
        self.assertEqual(170, damaged[0]["index_id"])

    def test_strict_mode_still_skips_damaged(self):
        pages = list(iter_pages(self.src, page_size=PS, step=512,
                                include_damaged=False))
        self.assertTrue(all(not rep.get("damaged") for _o, _p, rep in pages))

    def test_rows_salvaged_from_damaged_page(self):
        res = mycarve(self.src, page_size=PS, step=512)
        rows = recover_rows(res, parse_columns("id:int4!,name:varchar(20)"),
                            pk_count=1, include_damaged=True)
        ids = {r["id"] for r in rows}
        self.assertIn(1, ids, "rows from the damaged page were not salvaged")
        self.assertTrue(any(r.get("_damaged") for r in rows),
                        "damaged provenance not recorded")
        # 默认严格模式（库内其他调用方）不受影响：ok 页照常出 1 行
        strict = recover_rows(mycarve(self.src, page_size=PS, step=512),
                              parse_columns("id:int4!,name:varchar(20)"),
                              pk_count=1)
        self.assertEqual([1], sorted({r["id"] for r in strict
                                      if not r.get("_damaged")}))


class PgCarveDeepTest(unittest.TestCase):
    """PG 堆页雕刻：非对齐页找回 + 页号/异常防护回归。"""

    @staticmethod
    def _heap_page(xmin: int, name: bytes) -> bytes:
        import struct as st
        vl = bytes([(len(name) + 1) << 1 | 0x01]) + name
        body = st.pack("<i", 1) + vl
        page = bytearray(8192)
        st.pack_into("<I I H H H H H H I", page, 0,
                     0, 1, 0, 0, 24, 8192, 8192, 0x2004, 0)
        upper = 8192
        hdr = st.pack("<I I I H H H H H B",
                      xmin, 0, 0, 0, 0, 1,
                      (2 & 0x07FF), 0x0002, 24)
        raw = hdr + b"\x00" * (24 - len(hdr)) + body   # data starts at hoff=24
        upper -= len(raw)
        page[upper:upper + len(raw)] = raw
        st.pack_into("<I", page, 24,
                     (upper & 0x7FFF) | (1 << 15) | (len(raw) & 0x7FFF) << 17)
        st.pack_into("<H H", page, 12, 24 + 4, upper)
        return bytes(page)

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="bscan_")
        p0 = self._heap_page(1000, b"alice")
        p1 = self._heap_page(1001, b"bob")
        p2 = self._heap_page(1002, b"carol")
        # 页 1 放到非 512 对齐的偏移（模拟重装/搬移后的错位）
        blob = bytearray(_junk(64 << 10))
        blob[0:8192] = p0
        blob[8192 + 361:8192 + 361 + 8192] = p1
        blob[32768:32768 + 8192] = p2
        self.src = os.path.join(self.tmp, "blob.pg")
        with open(self.src, "wb") as fh:
            fh.write(bytes(blob))
        self.columns = _pg_cols()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_grid_scan_misses_misaligned_page(self):
        res = pgcarve(self.src, self.columns, "", align=512)
        self.assertEqual(2, res["pages_hit"],
                         "grid scan should only see aligned pages")

    def test_byte_scan_recovers_misaligned_pages(self):
        import csv
        out = os.path.join(self.tmp, "rows.csv")
        res = pgcarve(self.src, self.columns, out, align=1)
        self.assertEqual(3, res["pages_hit"], res)
        with open(out, encoding="utf-8") as fh:
            rows = list(csv.DictReader(fh))
        names = {r.get("name") or r.get("2") for r in rows}
        self.assertTrue({"alice", "bob", "carol"} <= names,
                        "rows missing after byte-level scan: %r" % rows)

    def test_page_numbering_uses_block_index(self):
        """页号必须是块号（offset//8192），不能随 step 漂移。"""
        import csv
        out = os.path.join(self.tmp, "rows.csv")
        res = pgcarve(self.src, self.columns, out, align=512)
        self.assertEqual(2, res["pages_hit"])
        with open(out, encoding="utf-8") as fh:
            rows = list(csv.DictReader(fh))
        pages = {int(r["_page"]) for r in rows}
        self.assertTrue(pages <= {0, 4}, "bad page numbering: %r" % pages)

    @staticmethod
    def _kes_page(name: bytes, shift: int = 30) -> bytes:
        """KingBase V9 security page: standard header prefixed by a KES block."""
        import struct as st
        pg = bytearray(8192)
        hdr = (24 + shift + 3) & ~3
        klower = hdr + 4
        kupper = 8000
        st.pack_into("<H H H H H", pg, 10 + shift,
                     0, klower, kupper, 8192, 0x2004)
        vl = bytes([(len(name) + 1) << 1 | 0x01]) + name
        tup = st.pack("<I I I H H H H H B", 1000, 0, 0, 0, 0, 1,
                      2, 0x0002, 24)
        tup += b"\x00" * (24 - len(tup)) + st.pack("<i", 1) + vl
        pg[8000:8000 + len(tup)] = tup
        lo = (8000 & 0x7FFF) | 0x8000
        hi = len(tup) << 1
        st.pack_into("<I", pg, hdr, lo | (hi << 16))
        return bytes(pg)

    def test_raw_evidence_kes_shifted_page(self):
        """171 KES V9: a 30-byte header prefix must not reject the page."""
        import csv
        from pgrec.carve import _plausible_page
        page = self._kes_page(b"kesrow")
        path = os.path.join(self.tmp, "kes.pg")
        with open(path, "wb") as fh:
            fh.write(page)
        self.assertTrue(_plausible_page(page))
        out = os.path.join(self.tmp, "kes_raw.csv")
        res = pgcarve(path, None, out, align=512)
        self.assertEqual(1, res["pages_hit"])
        self.assertEqual(1, res["rows"])
        with open(out, encoding="utf-8", newline="") as fh:
            rows = list(csv.DictReader(fh))
        self.assertIn("kesrow", rows[0]["_text"])

    def test_raw_evidence_without_cols(self):
        """No catalog, no COLS: preserve tuple bytes instead of refusing."""
        import csv
        from pgrec.carve import RAW_COLUMNS
        out = os.path.join(self.tmp, "raw.csv")
        res = pgcarve(self.src, None, out, align=512)
        self.assertTrue(res["raw"])
        self.assertEqual(2, res["rows"])
        with open(out, encoding="utf-8", newline="") as fh:
            reader = csv.DictReader(fh)
            self.assertEqual(list(RAW_COLUMNS), reader.fieldnames)
            rows = list(reader)
        texts = " ".join(r["_text"] for r in rows)
        self.assertIn("alice", texts)
        self.assertIn("carol", texts)
        for r in rows:
            self.assertTrue(r["_hex"])
            self.assertEqual("2", r["_natts"])

    def test_cli_pgcarve_raw_mode(self):
        """CLI no longer aborts when --cols is absent."""
        import contextlib
        import io
        from cli.commands import CliRunner
        out = os.path.join(self.tmp, "raw_cli.csv")
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
            code = CliRunner(["pgcarve", self.src, "--out", out]).run()
        self.assertEqual(0, code, buf.getvalue())
        self.assertIn("raw tuple evidence", buf.getvalue())
        self.assertTrue(os.path.exists(out))


def _pg_cols():
    """id int4 + name text 的 RowDecoder 列。"""
    from pgrec.catalog import Column
    return [Column("id", 23, 4, 1),
            Column("name", 25, -1, 2)]


class ScandevHeaderTest(unittest.TestCase):
    """scandev BLKSIZE=0 自动探测 + recoverdev 重建文件带回文件头。"""

    def test_auto_blksize_and_header_restored(self):
        tmp = tempfile.mkdtemp(prefix="bscan_")
        try:
            from recovery.scandev import BlockScanner
            from recovery.recoverdev import RecoverDev
            orig = make_datafile(os.path.join(tmp, "orig.dbf"),
                                 blocksize=16384, nblocks=8)
            scan_json = os.path.join(tmp, "scan.json")
            scanner = BlockScanner(blksize=0)
            stats = scanner.scan([str(orig)], output=scan_json)
            self.assertEqual(16384, scanner.blksize,
                             "blksize not auto-detected")
            self.assertTrue(stats["classified"] > 0)
            import json
            doc = json.load(open(scan_json))
            self.assertTrue(doc.get("file_headers"),
                            "file header not captured")
            self.assertEqual(16384, doc["file_headers"][0]["blksize"])
            rebuilt = os.path.join(tmp, "rebuilt.dbf")
            res = RecoverDev(scan_json, output=rebuilt).rebuild()
            self.assertTrue(res["header_restored"])
            self.assertEqual(read_block_bytes(orig, 1, 16384),
                             read_block_bytes(rebuilt, 1, 16384),
                             "rebuilt file header differs from source")
            # 重建文件自带块大小（历史上退化为 4096 的缺口）
            from core.blockio import BlockIO
            io = BlockIO(rebuilt, block_size=0)
            io.open()
            self.assertEqual(16384, io.block_size)
            io.close()
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
