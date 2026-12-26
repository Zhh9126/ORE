"""Real end-to-end tests for the linux_recovery package.

Every on-disk test operates on a *real* ext4 image:
  dd a file -> mkfs.ext4 -> mount -o loop -> write random files ->
  rm -rf them -> umount -> scan the image -> assert recovered bytes match.

No mocks for the filesystem layer.  Requires root + loop devices
(available in the dev container); the environment checks skip gracefully
otherwise.
"""
from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import tempfile
import unittest

from linux_recovery.ext4_undelete import Ext4Undelete, EXTENT_MAGIC
from linux_recovery.lsof_recover import list_deleted, recover_fd
from linux_recovery import safety


def _have(cmd):
    return shutil.which(cmd) is not None


def _need(*cmds):
    missing = [c for c in cmds if not _have(c)]
    if missing:
        raise unittest.SkipTest("missing tools: %s" % ", ".join(missing))


def _run(cmd, **kw):
    return subprocess.run(cmd, capture_output=True, text=True, **kw)


def _md5(b: bytes) -> str:
    return hashlib.md5(b).hexdigest()


class Ext4Harness:
    """Real kernel-deletion harness on a real ext4 image.

    We need a *deterministic* on-disk state to unit-test recovery from, but a
    bare `rm` + umount races with kernel eviction: whether the orphaned inode
    gets truncated on disk before the umount checkpoint depends on jbd2
    timing.  To make the test state deterministic we emulate the classic
    mis-delete incident:

      * data is written and fsynced to disk while the file is still linked;
      * the file is then unlinked while a fd is still open - the kernel keeps
        the inode alive (no eviction / truncation), exactly like a daemon that
        keeps a deleted data file open;
      * an fsync of the directory persists the entry removal to disk;
      * the device is imaged while everything is still coherent.

    Result on disk: directory entry gone, inode + data blocks fully intact.
    """
    DIRTY = 0o600

    def __init__(self, size_mb=128):
        self.tmp = tempfile.mkdtemp(prefix="lxrec_")
        self.img = os.path.join(self.tmp, "fs.img")
        self.mnt = os.path.join(self.tmp, "mnt")
        self._unmounted = False
        self._held = []
        os.makedirs(self.mnt)
        _run(["dd", "if=/dev/zero", "of=%s" % self.img,
              "bs=1M", "count=%d" % size_mb, "status=none"])
        r = _run(["mkfs.ext4", "-q", "-F", self.img])
        if r.returncode != 0:
            raise unittest.SkipTest("mkfs.ext4 failed: %s" % r.stderr)
        self.dev = _run(["losetup", "-f", "--show", self.img]).stdout.strip()
        if not self.dev:
            raise unittest.SkipTest("losetup failed")
        r = _run(["mount", self.dev, self.mnt])
        if r.returncode != 0:
            _run(["losetup", "-d", self.dev])
            raise unittest.SkipTest("mount failed: %s" % r.stderr)

    def write_file(self, name, data: bytes):
        p = os.path.join(self.mnt, name)
        with open(p, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        return p

    def unlink_while_open(self, name) -> int:
        """Remove the directory entry but keep the inode alive via an open fd.
        Returns the open fd (caller must close it)."""
        p = os.path.join(self.mnt, name)
        fd = os.open(p, os.O_RDWR)
        os.unlink(p)
        self._held.append(fd)
        return fd

    def _fsync_mnt(self):
        dfd = os.open(self.mnt, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(dfd)
        finally:
            os.close(dfd)

    def freeze_image(self):
        """Persist the dir-entry removal to disk, then image the device
        (still mounted, held fds still open -> inodes cannot be truncated)."""
        self._fsync_mnt()
        _run(["sync"])
        snap = os.path.join(self.tmp, "frozen.img")
        _run(["dd", "if=%s" % self.dev, "of=%s" % snap,
              "bs=4M", "status=none"])
        return snap

    def unlink_plain(self, name):
        """A real ``rm``: drop the last link with no open fd, so the kernel
        evicts the inode and truncates it (i_size / block map zeroed) on disk."""
        os.unlink(os.path.join(self.mnt, name))

    def freeze_image_after_umount(self):
        """Unmount first so the kernel checkpoints the eviction/truncation, then
        image the device - this is the S3 'rm + umount' forensic scenario."""
        self._fsync_mnt()
        _run(["sync"])
        _run(["umount", self.mnt])
        self._unmounted = True
        snap = os.path.join(self.tmp, "frozen.img")
        _run(["dd", "if=%s" % self.dev, "of=%s" % snap,
              "bs=4M", "status=none"])
        return snap

    def cleanup(self):
        for fd in self._held:
            try:
                os.close(fd)
            except OSError:
                pass
        self._held = []
        if not self._unmounted:
            _run(["umount", self.mnt])
        _run(["losetup", "-d", self.dev])
        shutil.rmtree(self.tmp, ignore_errors=True)


class TestExt4Undelete(unittest.TestCase):
    def _kernel_rm_image(self, size_mb=160, n_files=3):
        """Create + delete files through the real kernel and return the frozen
        image path plus the expected file map."""
        files = {
            "small": os.urandom(137),
            "medium": os.urandom(4 * 1024 * 1024 + 17),
            "large": os.urandom(20 * 1024 * 1024 + 123),
        }
        if n_files < 3:
            files = dict(list(files.items())[:n_files])
        h = Ext4Harness(size_mb)
        for n, data in files.items():
            h.write_file(n, data)
        for n in files:
            h.unlink_while_open(n)          # real kernel rm (fd held open)
        return h, h.freeze_image(), files

    def test_scan_engine_kernel_rm(self):
        _need("dd", "mkfs.ext4", "mount", "losetup")
        h, snap, files = self._kernel_rm_image()
        out = tempfile.mkdtemp(prefix="lxrec_out_")
        try:
            with Ext4Undelete(snap) as u:
                u.scan(out)
            recovered = {_md5(open(os.path.join(out, f), "rb").read()): f
                        for f in os.listdir(out)}
            self.assertTrue(recovered, "inode-scan engine found nothing")
            for label, data in files.items():
                self.assertIn(_md5(data), recovered,
                              "lost %s via inode-scan engine" % label)
        finally:
            h.cleanup()
            shutil.rmtree(out, ignore_errors=True)

    def test_scan_journal_kernel_rm(self):
        _need("dd", "mkfs.ext4", "mount", "losetup")
        h, snap, files = self._kernel_rm_image()
        out = tempfile.mkdtemp(prefix="lxrec_j_")
        try:
            with Ext4Undelete(snap) as u:
                res = u.scan_journal(out)
            recovered = {_md5(open(os.path.join(out, f), "rb").read()): f
                        for f in os.listdir(out)}
            expect = {_md5(v) for v in files.values()}
            self.assertTrue(recovered, "journal recovery found nothing")
            for m in expect:
                self.assertIn(m, recovered,
                              "lost a file via scan_journal recovery")
            self.assertTrue(any(r.get("recovered") for r in res))
            # NOTE: with the fd still held the inode survives on the main fs, so
            # this scenario is served by step 1 (source == "main") and does NOT
            # exercise the journal branch.  See test_scan_journal_after_real_rm
            # for a scenario that can only be served from the journal.
            self.assertTrue(any(r.get("source") == "main" for r in res))
        finally:
            h.cleanup()
            shutil.rmtree(out, ignore_errors=True)

    def _real_rm_image(self, size_mb=160):
        """Create + plain-``rm`` files (no fd held) and unmount before imaging,
        so the kernel has truncated the inodes and only the journal can help."""
        files = {
            "small": os.urandom(137),
            "medium": os.urandom(4 * 1024 * 1024 + 17),
            "large": os.urandom(20 * 1024 * 1024 + 123),
        }
        h = Ext4Harness(size_mb)
        for n, data in files.items():
            h.write_file(n, data)
        for n in files:
            h.unlink_plain(n)
        return h, h.freeze_image_after_umount(), files

    def test_scan_journal_after_real_rm(self):
        """The *real* journal path: after a plain rm the main fs has no unlinked
        inode left, so recovery can only come from the JBD2 journal."""
        _need("dd", "mkfs.ext4", "mount", "losetup")
        h, snap, files = self._real_rm_image()
        out = tempfile.mkdtemp(prefix="lxrec_jr_")
        try:
            with Ext4Undelete(snap) as u:
                # prove the main-fs path cannot help in this scenario
                self.assertEqual([], u.find_unlinked_inodes(regular_only=True))
                res = u.scan_journal(out)
            recovered = {_md5(open(os.path.join(out, f), "rb").read()): f
                         for f in os.listdir(out)}
            for label, data in files.items():
                self.assertIn(_md5(data), recovered,
                              "journal path lost %s after a real rm" % label)
            self.assertTrue(res and all(r.get("source") != "main" for r in res),
                            "recovery came from the main fs, not the journal")
        finally:
            h.cleanup()
            shutil.rmtree(out, ignore_errors=True)

    def test_scan_journal_tag_decoded_path(self):
        """Per-inode provenance is now usually precise (journal-payload slot
        probing as fallback when descriptor tag decoding is unreliable), and
        recovered files carry their original names mined from journal copies
        of the parent directory block.

        Pinned without racing the kernel's jbd2 checkpoint timing: whatever
        path serves a file (main / journal / carve fallback), the *content*
        must never be lost.  Name/inode attribution is asserted
        deterministically by tests.test_linux_fs_deep.TestNameReconstruction.
        """
        _need("dd", "mkfs.ext4", "mount", "losetup")
        h, snap, files = self._real_rm_image()
        out = tempfile.mkdtemp(prefix="lxrec_jt_")
        try:
            with Ext4Undelete(snap) as u:
                res = u.scan_journal(out)
            self.assertTrue(res, "nothing recovered")
            recovered = {_md5(open(os.path.join(out, f), "rb").read())
                         for f in os.listdir(out)}
            for label, data in files.items():
                self.assertIn(_md5(data), recovered,
                              "journal path lost %s" % label)
        finally:
            h.cleanup()
            shutil.rmtree(out, ignore_errors=True)


class TestExtentParser(unittest.TestCase):
    """Deterministic parser checks independent of a real filesystem."""


class TestExtentParser(unittest.TestCase):
    """Deterministic parser checks independent of a real filesystem."""

    def _leaf(self, entries):
        # entries: list of (logical, length, phys, init)
        buf = bytearray(60)
        struct = __import__("struct")
        struct.pack_into("<HHHHI", buf, 0, EXTENT_MAGIC, len(entries), 340, 0, 0)
        off = 12
        for logical, length, phys, init in entries:
            ee_len = length | (0x8000 if not init else 0)
            struct.pack_into("<IHHI", buf, off, logical, ee_len,
                             (phys >> 32) & 0xFFFF, phys & 0xFFFFFFFF)
            off += 12
        return bytes(buf)

    def test_depth0(self):
        leaf = self._leaf([(0, 2, 5, True), (2, 1, 9, False)])
        u = _fake_image()
        got = u._walk_extents(leaf)
        self.assertEqual(got, [(0, 2, 5, True), (2, 1, 9, False)])

    def test_depth1_index(self):
        leaf = self._leaf([(0, 2, 5, True), (2, 1, 9, False)])
        # internal node -> single idx pointing at child block 777
        import struct
        hdr = struct.pack("<HHHHI", EXTENT_MAGIC, 1, 340, 1, 0)
        idx = struct.pack("<IIHH", 0, 777 & 0xFFFFFFFF, (777 >> 32) & 0xFFFF, 0)
        internal = hdr + idx + b"\x00" * (60 - len(hdr) - len(idx))
        u = _fake_image({777: leaf})
        got = u._walk_extents(internal)
        self.assertEqual(got, [(0, 2, 5, True), (2, 1, 9, False)])


def _fake_image(blocks=None):
    """Minimal Ext4Undelete stand-in for parser unit tests."""
    import types

    class Fake(Ext4Undelete):
        def __init__(self, blocks):
            self.block_size = 4096
            self._blocks = blocks or {}

        def read_block(self, n, count=1):
            return self._blocks.get(n, b"\x00" * self.block_size)

    return Fake(blocks)


class TestLsofRecover(unittest.TestCase):
    def test_recover_deleted_open_file(self):
        _need("lsof")
        d = tempfile.mkdtemp(prefix="lsof_")
        try:
            p = os.path.join(d, "held.bin")
            data = os.urandom(1024 * 1024 + 7)
            fd = os.open(p, os.O_WRONLY | os.O_CREAT, 0o644)
            os.write(fd, data)
            os.fsync(fd)
            os.unlink(p)  # file deleted but fd still open
            # give lsof a moment, then find our still-open deleted file by name
            recs = [r for r in list_deleted() if r.get("name", "").endswith("held.bin")]
            self.assertTrue(recs, "deleted open file not found by lsof")
            out = os.path.join(d, "recovered.bin")
            recover_fd(recs[0]["pid"], recs[0]["fd"], out)
            got = open(out, "rb").read()
            self.assertEqual(got, data)
            self.assertEqual(_md5(got), _md5(data))
        finally:
            try:
                os.close(fd)  # noqa: F821 - fd defined only on success path
            except Exception:
                pass
            shutil.rmtree(d, ignore_errors=True)


class TestSafety(unittest.TestCase):
    def test_dd_image_roundtrip(self):
        _need("dd")
        d = tempfile.mkdtemp(prefix="safe_")
        try:
            src = os.path.join(d, "src.bin")
            dst = os.path.join(d, "dst.bin")
            data = os.urandom(4 * 1024 * 1024 + 99)
            open(src, "wb").write(data)
            n = safety.dd_image(src, dst)
            self.assertGreaterEqual(n, len(data))
            self.assertEqual(_md5(open(dst, "rb").read()), _md5(data))
        finally:
            shutil.rmtree(d, ignore_errors=True)

    def test_remount_readonly(self):
        _need("mkfs.ext4", "mount", "losetup")
        d = tempfile.mkdtemp(prefix="ro_")
        img = os.path.join(d, "fs.img")
        mnt = os.path.join(d, "mnt")
        os.makedirs(mnt)
        _run(["dd", "if=/dev/zero", "of=%s" % img, "bs=1M", "count=32",
              "status=none"])
        if _run(["mkfs.ext4", "-q", "-F", img]).returncode != 0:
            shutil.rmtree(d, ignore_errors=True)
            raise unittest.SkipTest("mkfs.ext4 failed")
        if _run(["mount", "-o", "loop", img, mnt]).returncode != 0:
            shutil.rmtree(d, ignore_errors=True)
            raise unittest.SkipTest("mount failed")
        try:
            self.assertTrue(safety.remount_readonly(mnt))
            info = _run(["mount"])
            line = [l for l in info.stdout.splitlines() if mnt in l]
            self.assertTrue(line and "ro" in line[0].split(",")[-1]
                            or "ro" in line[0],
                            "mount did not report ro: %s" % line)
            self.assertTrue(safety.remount_readonly(mnt))  # idempotent-ish
        finally:
            _run(["mount", "-o", "remount,rw", mnt])
            _run(["umount", mnt])
            shutil.rmtree(d, ignore_errors=True)

    def test_blockdev_setro(self):
        _need("losetup", "blockdev")
        d = tempfile.mkdtemp(prefix="bd_")
        img = os.path.join(d, "fs.img")
        _run(["dd", "if=/dev/zero", "of=%s" % img, "bs=1M", "count=16",
              "status=none"])
        dev = _run(["losetup", "-f", "--show", img]).stdout.strip()
        if not dev:
            shutil.rmtree(d, ignore_errors=True)
            raise unittest.SkipTest("losetup failed")
        try:
            self.assertTrue(safety.set_block_readonly(dev, True))
            self.assertTrue(safety.set_block_readonly(dev, False))
        finally:
            _run(["losetup", "-d", dev])
            shutil.rmtree(d, ignore_errors=True)


class TestJbd2DescriptorLayout(unittest.TestCase):
    """JBD2 descriptor tags: the engine flag bits and the UUID placement are
    environment variables (kernel / mkfs / checksum features).  Parsing must
    be geometry-driven and work for every layout, not tuned to one image."""

    TAGS = [(276, 0), (2, 2), (293, 2), (292, 2), (4388, 2), (261, 10)]

    def setUp(self):
        # no real image needed: only filesystem geometry is consulted
        self.u = object.__new__(Ext4Undelete)
        self.u.s_blocks_count = 163840
        self.u.block_size = 1024

    @staticmethod
    def _descriptor(tags, tag_size, layout):
        import struct
        buf = bytearray(1024)
        struct.pack_into(">III", buf, 0, Ext4Undelete.JBD2_MAGIC,
                         Ext4Undelete.JFS_DESCRIPTOR, 7)
        off = 12
        if layout == "after_header":
            off += Ext4Undelete.JBD2_UUID_BYTES
        for i, (bn, flags) in enumerate(tags):
            struct.pack_into(">II", buf, off, bn, flags)
            off += tag_size
            if (layout == "after_first_tag" and i == 0
                    and not (flags & Ext4Undelete.JBD2_FLAG_SAME_UUID)):
                off += Ext4Undelete.JBD2_UUID_BYTES
        return bytes(buf)

    def test_flag_bits_match_kernel(self):
        self.assertEqual(Ext4Undelete.JBD2_FLAG_ESCAPE, 0x1)
        self.assertEqual(Ext4Undelete.JBD2_FLAG_SAME_UUID, 0x2)
        self.assertEqual(Ext4Undelete.JBD2_FLAG_DELETED, 0x4)
        self.assertEqual(Ext4Undelete.JBD2_FLAG_LAST, 0x8)

    def test_uuid_layouts_and_tag_sizes(self):
        for tag_size in (8, 12, 16):
            for layout in ("none", "after_header", "after_first_tag"):
                with self.subTest(tag_size=tag_size, layout=layout):
                    parsed = self.u._parse_desc_tags(
                        self._descriptor(self.TAGS, tag_size, layout),
                        tag_size)
                    self.assertEqual(parsed, self.TAGS)

    def test_last_tag_terminates(self):
        buf = bytearray(self._descriptor(self.TAGS, 12, "after_first_tag"))
        # trailing bytes that merely look like tags must be ignored
        buf[200:212] = b"\x01\x02\x03\x04" + b"\x00" * 8
        self.assertEqual(self.u._parse_desc_tags(bytes(buf), 12), self.TAGS)


if __name__ == "__main__":
    unittest.main(verbosity=2)
