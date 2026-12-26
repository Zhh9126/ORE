"""Real end-to-end tests for content carving (linux_recovery.carve).

Unlike tests/test_linux_recovery.py these cover the case that actually hurts in
production: a plain ``rm`` with **no** fd held open.  The kernel evicts and
truncates the inode on disk, so inode-based recovery finds nothing - only the
bytes survive, and they must be recovered by content.

Every file written to the test filesystem is a *real* file produced by a real
encoder (sqlite3 / zipfile / gzip / bz2 / tarfile / a valid PDF / a valid PNG /
a real Oracle datafile header), deleted through the real kernel, and verified
byte-for-byte (md5) after carving.
"""
from __future__ import annotations

import bz2
import gzip
import hashlib
import io
import os
import re
import shutil
import sqlite3
import struct
import subprocess
import tarfile
import tempfile
import unittest
import zipfile
import zlib
from pathlib import Path

from linux_recovery.carve import ContentCarver
from linux_recovery.ext4_undelete import Ext4Undelete

FIXTURES = Path(__file__).resolve().parent / "fixtures"
ORACLE_DBF = FIXTURES / "oracle8k.dbf"


def _run(cmd, **kw):
    return subprocess.run(cmd, capture_output=True, text=True, **kw)


def _md5(b: bytes) -> str:
    return hashlib.md5(b).hexdigest()


# ---------------------------------------------------------------------------
# real file factories
# ---------------------------------------------------------------------------
def _mk_png(w: int = 16, h: int = 16) -> bytes:
    def chunk(tag: bytes, data: bytes) -> bytes:
        return (struct.pack(">I", len(data)) + tag + data
                + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))

    rows = bytearray()
    for y in range(h):
        rows.append(0)                       # filter type 0
        for x in range(w):
            rows += bytes(((x * 37 + y * 11) % 256,
                           (x * 7 + y * 53) % 256,
                           (x ^ y) * 13 % 256))
    return (b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(bytes(rows)))
            + chunk(b"IEND", b""))


def _mk_pdf(text: str = "carve me") -> bytes:
    stream = ("BT /F1 24 Tf 72 700 Td (%s) Tj ET" % text).encode()
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
        b"/Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>",
        b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = []
    for i, obj in enumerate(objs, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % i + obj + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
    for off in offsets:
        out += b"%010d 00000 n \n" % off
    out += (b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n"
            % (len(objs) + 1, xref))
    return bytes(out)


def _mk_sqlite(path: str, rows: int = 400) -> None:
    con = sqlite3.connect(path)
    try:
        con.execute("CREATE TABLE t(id INTEGER PRIMARY KEY, name TEXT, blob BLOB)")
        con.executemany(
            "INSERT INTO t VALUES (?,?,?)",
            [(i, "row-%d" % i, os.urandom(64)) for i in range(rows)])
        con.commit()
        con.execute("VACUUM")          # make the header page count authoritative
    finally:
        con.close()


def _mk_zip() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("readme.txt", "accidental rm -rf recovery test\n" * 4000)
        z.writestr("sub/data.csv", "".join("%d,value-%d\n" % (i, i)
                                           for i in range(8000)))
    return buf.getvalue()


def _mk_tar() -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as t:
        for name, data in (("notes.txt", b"backup before upgrade\n" * 900),
                           ("sub/blob.bin", os.urandom(40000))):
            ti = tarfile.TarInfo(name)
            ti.size = len(data)
            ti.mtime = 0
            t.addfile(ti, io.BytesIO(data))
    return buf.getvalue()


def build_files(tmp: str) -> dict:
    """Create real files on disk; return {label: bytes}."""
    files = {
        "shot.png": _mk_png(),
        "report.pdf": _mk_pdf(),
        "arch.zip": _mk_zip(),
        "bundle.tar": _mk_tar(),
        "log.gz": gzip.compress(b"2026-09-10 recovered line\n" * 12000),
        "notes.bz2": bz2.compress(b"compressed evidence\n" * 3000),
    }
    db = os.path.join(tmp, "app.sqlite")
    _mk_sqlite(db)
    files["app.sqlite"] = open(db, "rb").read()
    if ORACLE_DBF.exists():
        files["users01.dbf"] = ORACLE_DBF.read_bytes()
    return files


# ---------------------------------------------------------------------------
# real ext4 image: write -> plain rm (no fd!) -> umount -> image
# ---------------------------------------------------------------------------
class FsImage:
    def __init__(self, size_mb: int = 128, block_size: int = 0):
        self.tmp = tempfile.mkdtemp(prefix="carve_fs_")
        self.img = os.path.join(self.tmp, "fs.img")
        self.mnt = os.path.join(self.tmp, "mnt")
        self.mounted = False
        self.dev = ""
        os.makedirs(self.mnt)
        _run(["dd", "if=/dev/zero", "of=%s" % self.img, "bs=1M",
              "count=%d" % size_mb, "status=none"])
        mkfs = ["mkfs.ext4", "-q", "-F"]
        if block_size:
            mkfs += ["-b", str(block_size)]
        if _run(mkfs + [self.img]).returncode != 0:
            raise unittest.SkipTest("mkfs.ext4 failed")
        self.dev = _run(["losetup", "-f", "--show", self.img]).stdout.strip()
        if not self.dev:
            raise unittest.SkipTest("losetup failed")
        if _run(["mount", self.dev, self.mnt]).returncode != 0:
            _run(["losetup", "-d", self.dev])
            raise unittest.SkipTest("mount failed")
        self.mounted = True

    def write(self, name: str, data: bytes) -> None:
        p = os.path.join(self.mnt, name)
        with open(p, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())

    def rm(self, name: str) -> None:
        os.unlink(os.path.join(self.mnt, name))

    def image(self) -> str:
        """Persist, unmount cleanly, then image the device."""
        _run(["sync"])
        _run(["umount", self.mnt])
        self.mounted = False
        snap = os.path.join(self.tmp, "snap.img")
        _run(["dd", "if=%s" % self.dev, "of=%s" % snap, "bs=4M", "status=none"])
        return snap

    def cleanup(self) -> None:
        if self.mounted:
            _run(["umount", self.mnt])
        if self.dev:
            _run(["losetup", "-d", self.dev])
        shutil.rmtree(self.tmp, ignore_errors=True)


class _Base(unittest.TestCase):
    files: dict = {}
    snap: str = ""
    outdir: str = ""
    live_md5: str = ""

    @classmethod
    def setUpClass(cls):
        if os.geteuid() != 0:
            raise unittest.SkipTest("needs root + loop devices")
        for c in ("dd", "mkfs.ext4", "mount", "losetup"):
            if not shutil.which(c):
                raise unittest.SkipTest("missing %s" % c)
        tmp = tempfile.mkdtemp(prefix="carve_src_")
        fs = FsImage()
        cls._fs = fs
        cls._tmp = tmp
        try:
            files = build_files(tmp)
            for name, data in files.items():
                fs.write(name, data)
            # one file stays alive: carving must NOT report it
            keep = "report.pdf"
            for name in files:
                if name != keep:
                    fs.rm(name)
            cls.files = {k: v for k, v in files.items() if k != keep}
            cls.live_md5 = _md5(files[keep])
            cls.snap = fs.image()
            cls.outdir = tempfile.mkdtemp(prefix="carve_out_")
            with Ext4Undelete(cls.snap) as u:
                cls.results = u.carve(cls.outdir)
        except BaseException:
            fs.cleanup()
            shutil.rmtree(tmp, ignore_errors=True)
            raise

    @classmethod
    def tearDownClass(cls):
        cls._fs.cleanup()
        shutil.rmtree(cls._tmp, ignore_errors=True)
        shutil.rmtree(cls.outdir, ignore_errors=True)

    def _carved_md5(self):
        out = {}
        for name in os.listdir(self.outdir):
            with open(os.path.join(self.outdir, name), "rb") as f:
                out[_md5(f.read())] = name
        return out


class TestCarveAfterRealRm(_Base):
    """Files deleted by a plain rm (inode truncated) must come back by content."""

    # tar archives are padded to the 10240-byte tar record; carving stops at the
    # logical end-of-archive, so compare without trailing zero padding.
    NORMALIZE = {"bundle.tar": lambda b: b.rstrip(b"\x00")}

    def test_inode_scan_finds_nothing(self):
        """Sanity: the scenario really is the 'metadata gone' one."""
        with Ext4Undelete(self.snap) as u:
            self.assertEqual([], u.find_unlinked_inodes())

    def test_every_deleted_file_recovered(self):
        got = self._carved_md5()
        for label, data in self.files.items():
            norm = self.NORMALIZE.get(label)
            if norm:
                hit = any(norm(open(os.path.join(self.outdir, n), "rb").read())
                          == norm(data) for n in os.listdir(self.outdir))
                self.assertTrue(hit, "tar content not recovered: %s" % label)
                continue
            self.assertIn(_md5(data), got, "not recovered: %s" % label)

    def test_recovered_bytes_are_exact(self):
        """Sizes must come from the format, not from a padded block run."""
        by_md5 = {_md5(v): k for k, v in self.files.items()}
        for r in self.results:
            label = by_md5.get(r.get("md5"))
            if label is None or label in self.NORMALIZE:
                continue
            self.assertEqual(r["size"], len(self.files[label]),
                             "wrong carved size for %s" % label)

    def test_confidence_and_source_reported(self):
        for r in self.results:
            self.assertIn("confidence", r)
            self.assertGreaterEqual(r["confidence"], 0.0)
            self.assertLessEqual(r["confidence"], 1.0)
            self.assertIn(r["end_source"], ("header", "footer", "run"))
            self.assertEqual("carve", r["source"])

    def test_live_file_not_carved(self):
        """Block-bitmap guidance: a file that still exists is not reported."""
        got = self._carved_md5()
        self.assertNotIn(self.live_md5, got,
                         "carved a file that is still linked on the filesystem")


class TestCarveSizers(unittest.TestCase):
    """Format-level size detection, no root / loop device needed."""

    def test_oracle_datafile_size(self):
        if not ORACLE_DBF.exists():
            self.skipTest("oracle fixture missing")
        expect = ORACLE_DBF.stat().st_size
        with ContentCarver(str(ORACLE_DBF)) as c:
            cands = c.candidates(types=["oracle"])
        self.assertTrue(cands, "oracle datafile header not recognised")
        top = max(cands, key=lambda c: c.confidence)
        self.assertEqual(0, top.offset)          # OS block 0 prepended
        self.assertEqual(expect, top.size)
        self.assertEqual("header", top.end_source)

    def test_sqlite_size(self):
        d = tempfile.mkdtemp(prefix="carve_sq_")
        try:
            p = os.path.join(d, "t.sqlite")
            _mk_sqlite(p)
            data = open(p, "rb").read()
            with ContentCarver(p) as c:
                cands = c.candidates(types=["sqlite"])
            self.assertTrue(cands, "sqlite header not recognised")
            self.assertEqual(len(data), cands[0].size)
        finally:
            shutil.rmtree(d, ignore_errors=True)

    def test_zip_size(self):
        d = tempfile.mkdtemp(prefix="carve_zip_")
        try:
            p = os.path.join(d, "a.zip")
            open(p, "wb").write(_mk_zip())
            size = os.path.getsize(p)
            with ContentCarver(p) as c:
                cands = c.candidates(types=["zip"])
            self.assertTrue(cands, "zip header not recognised")
            self.assertEqual(size, cands[0].size)
        finally:
            shutil.rmtree(d, ignore_errors=True)

    def test_gzip_size(self):
        d = tempfile.mkdtemp(prefix="carve_gz_")
        try:
            p = os.path.join(d, "a.gz")
            data = gzip.compress(b"hello carving\n" * 5000)
            open(p, "wb").write(data)
            with ContentCarver(p) as c:
                cands = c.candidates(types=["gzip"])
            self.assertTrue(cands, "gzip header not recognised")
            self.assertEqual(len(data), cands[0].size)
        finally:
            shutil.rmtree(d, ignore_errors=True)

    def test_png_size(self):
        d = tempfile.mkdtemp(prefix="carve_png_")
        try:
            p = os.path.join(d, "a.png")
            data = _mk_png()
            open(p, "wb").write(data)
            with ContentCarver(p) as c:
                cands = c.candidates(types=["png"])
            self.assertTrue(cands, "png header not recognised")
            self.assertEqual(len(data), cands[0].size)
        finally:
            shutil.rmtree(d, ignore_errors=True)


# ---------------------------------------------------------------------------
# fragmented files: block-level reassembly
# ---------------------------------------------------------------------------
BSZ = 8192
# 4K Oracle block / 4K ext4 block size for the real-filesystem fragmentation
# test (see _mk_big_dbf_4k for why they must match).
BSZ4 = 4096
RFILE_NO = 4                    # datafile number -> high bits of the rdba


class FakeExt4:
    """Just enough of an Ext4Undelete surface for the *real* Ext4FreeMap.

    This drives the real bitmap code and the real carver against a hand-made,
    perfectly known block layout, so the reassembly logic is testable without
    root and without a loop device.
    """

    def __init__(self, free_blocks, nblocks, block_size: int = BSZ):
        self.block_size = block_size
        self.s_first_data_block = 0
        self.s_blocks_per_group = 1024
        self.s_blocks_count = nblocks
        self.groups = 1
        self._free = set(free_blocks)

    def read_block(self, n: int) -> bytes:            # the block bitmap
        bits = bytearray(self.s_blocks_per_group // 8)
        for i in range(len(bits)):
            bits[i] = 0xFF                            # 1 = allocated
        for b in self._free:
            bits[b >> 3] &= ~(1 << (b & 7))           # 0 = free
        return bytes(bits)

    def _group_descriptor(self, g: int) -> dict:
        return {"block_bitmap": 0}


def _scatter(dbf: bytes, layout: dict) -> tuple:
    """Write the datafile's blocks at the filesystem blocks ``layout`` maps to.

    Returns ``(image_bytes, free_blocks)``; everything not in ``layout`` is
    filler standing in for somebody else's live data.
    """
    n = max(layout.values()) + 2
    img = bytearray(b"\xee" * (n * BSZ))
    for file_blk, fs_blk in layout.items():
        img[fs_blk * BSZ:(fs_blk + 1) * BSZ] = \
            dbf[file_blk * BSZ:(file_blk + 1) * BSZ]
    return bytes(img), sorted(layout.values())


class TestFragmentedReassembly(unittest.TestCase):
    """A fragmented datafile must be rebuilt from its scattered blocks."""

    @classmethod
    def setUpClass(cls):
        if not ORACLE_DBF.exists():
            raise unittest.SkipTest("oracle fixture missing")
        cls.dbf = ORACLE_DBF.read_bytes()
        cls.nblk = len(cls.dbf) // BSZ

    def _carve(self, layout):
        img, free = _scatter(self.dbf, layout)
        d = tempfile.mkdtemp(prefix="frag_")
        self.addCleanup(shutil.rmtree, d, True)
        p = os.path.join(d, "img.bin")
        with open(p, "wb") as f:
            f.write(img)
        out = os.path.join(d, "out")
        with ContentCarver(p, fs=FakeExt4(free, len(img) // BSZ)) as c:
            res = c.scan(out, types=["oracle"])
        self.assertEqual(1, len(res), "expected exactly one oracle candidate")
        return res[0], out

    def _bytes(self, outdir):
        names = os.listdir(outdir)
        self.assertTrue(names, "nothing carved")
        return open(os.path.join(outdir, names[0]), "rb").read()

    # -- file blocks 1..8 live at fs blocks 2,4,6,...,16 (one block apart) ---
    def test_scattered_file_is_reassembled(self):
        r, out = self._carve({i: 2 * i for i in range(1, self.nblk)})
        self.assertTrue(r["fragmented"], "should be reported as fragmented")
        self.assertEqual(self.nblk - 1, r["segments"])
        self.assertTrue(r["complete"])
        # block 0 (the OS header) was not part of the layout, so the recovered
        # file is the datafile without its dummy first block
        self.assertEqual(_md5(self.dbf[BSZ:]), _md5(self._bytes(out)))
        self.assertEqual(len(self.dbf) - BSZ, r["size"])

    # -- the dummy OS block is in the layout too, one block before the kcvfh -
    def test_scattered_file_with_os_block(self):
        layout = {0: 1, 1: 2}
        layout.update({i: 2 * i for i in range(2, self.nblk)})
        r, out = self._carve(layout)
        self.assertTrue(r["fragmented"])
        self.assertTrue(r["complete"])
        self.assertEqual(_md5(self.dbf), _md5(self._bytes(out)))
        self.assertEqual(len(self.dbf), r["size"])
        # the candidate starts at the dummy OS block, one block before the kcvfh
        self.assertEqual(BSZ, r["offset"])

    # -- blocks 4..8 were overwritten by a live file: honest partial recovery -
    def test_partial_recovery_is_reported(self):
        layout = {i: 2 * i for i in range(1, 4)}         # only blocks 1,2,3
        r, out = self._carve(layout)
        self.assertFalse(r["complete"], "must not claim a complete file")
        self.assertEqual(len(self.dbf) - BSZ, r["expected_size"])
        self.assertEqual(3 * BSZ, r["size"])
        self.assertEqual(_md5(self.dbf[BSZ:4 * BSZ]), _md5(self._bytes(out)))
        self.assertLess(r["confidence"], 0.9)

    # -- regression guard: a contiguous file is untouched by the new path ----
    def test_contiguous_file_unchanged(self):
        layout = {i: i for i in range(self.nblk)}
        r, out = self._carve(layout)
        self.assertFalse(r["fragmented"])
        self.assertEqual(1, r["segments"])
        self.assertEqual(0, r["offset"])
        self.assertEqual(len(self.dbf), r["size"])
        self.assertTrue(r["complete"])
        self.assertEqual(_md5(self.dbf), _md5(self._bytes(out)))


def _mk_big_dbf_4k(nblk: int) -> bytes:
    """A structurally valid 4K-block Oracle datafile.

    Block 0 is the dummy OS header, block 1 the kcvfh (carrying ``kccfhfsz`` /
    ``kccfhbsz`` so the sizer can compute the exact length) and every later
    block repeats the kcbh header with a sequential rdba, so the reassembler
    has real block numbering to work with.

    The block size (4K) is deliberately chosen to equal the filesystem block
    size used by :class:`TestCarveFragmentedOnRealExt4`: content-only carving
    can only reassemble a format block that lands entirely inside one ext4
    extent, and an extent boundary is fs-block aligned.  With equal sizes a
    fragmented file's blocks are still scattered across the device, but no
    single block is ever cut in two.
    """
    out = bytearray(nblk * BSZ4)
    # block 0: dummy OS header (rdba is garbage, as on a real datafile)
    out[0:8] = bytes([0x00, 0x82, 0x00, 0x00]) + struct.pack("<I", 0xFFC00000)
    # block 1: kcvfh - type 0x0B, frmt 0x82 (4K), rdba with block number 1
    kc = BSZ4
    out[kc:kc + 8] = (bytes([0x0B, 0x82, 0x00, 0x00])
                      + struct.pack("<I", (RFILE_NO << 22) | 1))
    out[kc + 32:kc + 40] = b"USERS01\x00"           # kccfhdbn / db name
    struct.pack_into("<I", out, kc + 44, nblk - 1)  # kccfhfsz (excl OS block)
    struct.pack_into("<I", out, kc + 48, BSZ4)      # kccfhbsz
    for i in range(2, nblk):
        o = i * BSZ4
        out[o:o + 4] = bytes([0x06, 0x82, 0x00, 0x00])
        struct.pack_into("<I", out, o + 4, (RFILE_NO << 22) | i)
        for j in range(BSZ4 - 8):
            out[o + 8 + j] = (i * 7 + j) % 251
    return bytes(out)


class TestCarveFragmentedOnRealExt4(unittest.TestCase):
    """Root-gated: a *really* fragmented datafile, deleted by a real rm.

    Fragmentation is forced by filling the filesystem and then punching
    alternating holes, and it is verified with filefrag before the file is
    deleted - if the layout did not fragment, the case is skipped rather than
    silently testing nothing.
    """

    @classmethod
    def setUpClass(cls):
        if os.geteuid() != 0:
            raise unittest.SkipTest("needs root + loop devices")
        for c in ("dd", "mkfs.ext4", "mount", "losetup", "filefrag"):
            if not shutil.which(c):
                raise unittest.SkipTest("missing %s" % c)
        cls.fs = FsImage(size_mb=128, block_size=BSZ4)
        cls._done = False
        try:
            cls.data = _mk_big_dbf_4k(6144)               # 24 MB
            chunk = 8 << 20
            filler = b"\xee" * chunk
            sv = os.statvfs(cls.fs.mnt)
            names = []
            while (len(names) < 40
                   and os.statvfs(cls.fs.mnt).f_bavail * sv.f_frsize
                   > chunk + (12 << 20)):
                names.append("f%02d.bin" % len(names))
                cls.fs.write(names[-1], filler)
            for i in range(0, len(names), 2):             # alternating holes
                cls.fs.rm(names[i])
            cls.fs.write("users01.dbf", cls.data)
            frag = _run(["filefrag", os.path.join(cls.fs.mnt, "users01.dbf")])
            m = re.search(r"(\d+) extents? found", frag.stdout)
            cls.extents = int(m.group(1)) if m else 0
            if cls.extents < 2:
                raise unittest.SkipTest("could not force fragmentation (%r)"
                                        % frag.stdout.strip())
            cls.fs.rm("users01.dbf")
            cls.snap = cls.fs.image()
            cls.outdir = tempfile.mkdtemp(prefix="frag_real_")
            with Ext4Undelete(cls.snap) as u:
                cls.results = u.carve(cls.outdir)
            cls._done = True
        finally:
            if not cls._done:
                cls.fs.cleanup()

    @classmethod
    def tearDownClass(cls):
        cls.fs.cleanup()
        shutil.rmtree(getattr(cls, "outdir", ""), ignore_errors=True)

    def test_file_was_really_fragmented(self):
        self.assertGreaterEqual(self.extents, 2,
                                "test did not actually fragment the file")

    def test_fragmented_datafile_reassembled(self):
        blobs = [open(os.path.join(self.outdir, n), "rb").read()
                 for n in os.listdir(self.outdir)]
        # a correct rebuild is either the whole datafile or, when the physical
        # predecessor of the kcvfh was somebody else's data, the datafile
        # without its dummy OS block 0
        self.assertTrue(any(b in (self.data, self.data[BSZ4:]) for b in blobs),
                        "fragmented datafile not reassembled (%d candidates, "
                        "%d extents)" % (len(blobs), self.extents))

    def test_reported_as_fragmented(self):
        frag = [r for r in self.results if r.get("fragmented")]
        self.assertTrue(frag, "no candidate was reported as fragmented")
        self.assertTrue(all(r["segments"] >= 2 for r in frag))


class TestDecompressionBombGuard(unittest.TestCase):
    """A gzip/bz2 magic false positive must not materialise gigabytes.

    Regression: _size_gzip/_size_bz2 used unbounded d.decompress(buf); a magic
    hit inside random or all-zero data inflated up to DEFAULT_MAX_SIZE of
    compressed input in one call and OOM-killed the whole carve run.
    """

    @staticmethod
    def _zero_gzip_stream(total: int) -> bytes:
        """A *valid* gzip member whose content is ``total`` zero bytes,
        built with bounded memory."""
        raw = zlib.compressobj(9, zlib.DEFLATED, -15)
        import io as _io
        body = _io.BytesIO()
        for _ in range(total // (8 << 20)):
            body.write(raw.compress(b"\x00" * (8 << 20)))
        body.write(raw.flush())
        head = b"\x1f\x8b\x08\x00\x00\x00\x00\x00\x02\x03"
        return head + body.getvalue()

    def test_gzip_bomb_is_bounded(self):
        import resource
        bomb = self._zero_gzip_stream(3 << 30)        # inflates to 3 GB
        d = tempfile.mkdtemp(prefix="carve_bomb_")
        try:
            p = os.path.join(d, "bomb.bin")
            with open(p, "wb") as f:
                f.write(b"\xee" * 4096)               # filler before the magic
                f.write(bomb)
                f.write(b"\xee" * 4096)
            rss0 = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
            with ContentCarver(p) as c:
                cands = c.candidates(types=["gzip"])
            rss1 = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
            # the bomb must be rejected, not walked to its 3 GB end
            self.assertEqual([], [c for c in cands
                                  if c.size > (1 << 30)])
            # and the process must have stayed small while deciding
            self.assertLess(rss1 - rss0, 400 << 10,   # < 400 MB growth
                            "decompression bomb materialised in RAM")
        finally:
            shutil.rmtree(d, ignore_errors=True)

    def test_real_gzip_still_sized(self):
        d = tempfile.mkdtemp(prefix="carve_gzb_")
        try:
            p = os.path.join(d, "a.gz")
            data = gzip.compress(b"2026-09-10 recovered line\n" * 12000)
            open(p, "wb").write(data)
            with ContentCarver(p) as c:
                cands = c.candidates(types=["gzip"])
            self.assertTrue(cands, "real gzip no longer sized")
            self.assertEqual(len(data), cands[0].size)
        finally:
            shutil.rmtree(d, ignore_errors=True)

    def test_mp4_found_in_zero_flood(self):
        """Regression: the old mp4 magic was 3 zero bytes - on a zero-heavy
        image it hit every position (OOM) and never matched a real mp4."""
        ftyp = (struct.pack(">I", 24) + b"ftyp" + b"isom"
                + struct.pack(">I", 0x200) + b"isomiso2avc1mp41")
        mp4 = ftyp + struct.pack(">I", 16) + b"mdat" + b"\x00" * 8
        d = tempfile.mkdtemp(prefix="carve_mp4_")
        try:
            p = os.path.join(d, "img.bin")
            with open(p, "wb") as f:
                f.write(b"\x00" * (2 << 20))
                f.write(mp4)
                f.write(b"\x00" * (2 << 20))
            with ContentCarver(p) as c:
                cands = c.candidates(types=["mp4"])
            self.assertEqual(1, len(cands), "mp4 not found in zero flood")
            self.assertEqual(2 << 20, cands[0].offset)
        finally:
            shutil.rmtree(d, ignore_errors=True)

    def test_innodb_page_found(self):
        """Regression: innodb magic anchored on the FIL page-type field."""
        page = bytearray(16384)
        struct.pack_into(">H", page, 24, 0x0008)
        d = tempfile.mkdtemp(prefix="carve_ibd_")
        try:
            p = os.path.join(d, "img.bin")
            with open(p, "wb") as f:
                f.write(b"\xee" * 4096)
                f.write(bytes(page))
                f.write(b"\xee" * 4096)
            with ContentCarver(p) as c:
                cands = c.candidates(types=["innodb"])
            self.assertTrue(cands, "innodb page not found")
            self.assertEqual(4096, cands[0].offset)
        finally:
            shutil.rmtree(d, ignore_errors=True)


if __name__ == "__main__":
    unittest.main(verbosity=2)
