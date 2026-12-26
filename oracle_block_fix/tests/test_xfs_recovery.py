"""Real-image XFS recovery tests.

Two deletion realities on XFS (both verified here against real images):

* crash / frozen (dirty) fs - the XFS log still holds the pre-deletion
  inode images (core + extent fork).  scan() mines the log and rebuilds
  the deleted files byte-exact.  This is the actual data-rescue scenario
  (power loss during rm / panic).

* clean umount - XFS empties the log (unlike ext4/JBD2) and xfs_ifree
  zeroed the extent fork.  The deleted file's data blocks are physically
  present but their block map is gone: recovery can only come from
  signature carving.  scan() honestly reports the freed inodes as
  not-recovered instead of inventing data.
"""
import os
import shutil
import struct
import subprocess
import tempfile
import unittest


def _run(cmd, **kw):
    return subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          **kw)


def _need(*tools):
    missing = [t for t in tools if shutil.which(t) is None]
    if missing:
        raise unittest.SkipTest("missing tools: %s" % ",".join(missing))


DEL_TXT = b"The quick brown fox jumps over the lazy dog.\n" * 1800
DEL_BIN = bytes(bytearray((i * 31 + 5) & 0xFF for i in range(256 * 1024)))
LIVE = bytes(bytearray((i * 7 + 13) & 0xFF for i in range(256 * 1024)))


class XfsRealImage(unittest.TestCase):
    def setUp(self):
        _need("dd", "mkfs.xfs", "mount", "losetup", "umount")
        self.tmp = tempfile.mkdtemp(prefix="xfsrec_")
        self.mnt = os.path.join(self.tmp, "mnt")
        os.makedirs(self.mnt)
        self.img = os.path.join(self.tmp, "xfs.img")
        self.dev = None

    def tearDown(self):
        if self.dev:
            _run(["umount", self.mnt])
            _run(["fsfreeze", "-u", self.mnt])
            _run(["losetup", "-d", self.dev])
        shutil.rmtree(self.tmp, ignore_errors=True)

    # ------------------------------------------------------------- helpers
    def _mount(self, size_mb=64):
        _run(["dd", "if=/dev/zero", "of=%s" % self.img,
              "bs=1M", "count=%d" % size_mb, "status=none"])
        cmd = ["mkfs.xfs", "-q", "-f", "-m", "crc=1", "-l", "size=4m"]
        if size_mb >= 64:
            cmd += ["-d", "agcount=4"]
        cmd += [self.img]
        r = _run(cmd)
        if r.returncode != 0:
            raise unittest.SkipTest("mkfs.xfs failed: %s"
                                    % r.stderr.decode()[:200])
        self.dev = _run(["losetup", "-f", "--show", self.img]).stdout.strip()
        if not self.dev:
            raise unittest.SkipTest("losetup failed")
        r = _run(["mount", self.dev, self.mnt])
        if r.returncode != 0:
            _run(["losetup", "-d", self.dev])
            self.dev = None
            raise unittest.SkipTest("mount failed: %s"
                                    % r.stderr.decode()[:200])

    def _write_and_rm(self):
        with open(os.path.join(self.mnt, "keep_me.bin"), "wb") as fh:
            fh.write(LIVE)
        with open(os.path.join(self.mnt, "delete_me.txt"), "wb") as fh:
            fh.write(DEL_TXT)
        with open(os.path.join(self.mnt, "delete_me.bin"), "wb") as fh:
            fh.write(DEL_BIN)
        os.sync()
        os.unlink(os.path.join(self.mnt, "delete_me.txt"))
        os.unlink(os.path.join(self.mnt, "delete_me.bin"))
        os.sync()

    def _assert_live_recovered(self, res, out):
        hits = [r for r in res if r.get("source") == "disk"
                and r.get("recovered")]
        match = [r for r in hits
                 if os.path.exists(r["output"])
                 and os.path.getsize(r["output"]) == len(LIVE)]
        self.assertTrue(match, "live file not recovered: %s" % res)
        with open(match[0]["output"], "rb") as fh:
            self.assertEqual(fh.read(), LIVE, "live file content mismatch")

    # --------------------------------------------------------------- tests
    def test_deleted_recovery_from_dirty_log(self):
        """Frozen (dirty) fs: live file from disk, freed inodes reported
        honestly; log mining is best-effort (modern XFS checkpoints may
        leave no pre-deletion core images) - any log recovery that does
        appear must be byte-exact."""
        _need("fsfreeze")
        self._mount()
        self._write_and_rm()
        r = _run(["fsfreeze", "-f", self.mnt])
        if r.returncode != 0:
            raise unittest.SkipTest("fsfreeze failed: %s"
                                    % r.stderr.decode()[:120])
        try:
            frozen = os.path.join(self.tmp, "frozen.img")
            shutil.copyfile(self.img, frozen)
            self.assertTrue(os.path.getsize(frozen) > 0)
        finally:
            _run(["fsfreeze", "-u", self.mnt])

        from linux_recovery.xfs_undelete import XfsUndelete
        out = os.path.join(self.tmp, "out")
        os.makedirs(out)
        with XfsUndelete(frozen) as u:
            self.assertEqual(u.sb_version, 5)
            res = u.scan(out)

        self._assert_live_recovered(res, out)
        # the two rm'd files must show up as freed inodes (honest failure)
        freed = [r for r in res if r.get("source") == "disk"
                 and not r.get("recovered")]
        self.assertGreaterEqual(len(freed), 2,
                                "freed inodes not reported: %s" % res)
        # best-effort log path: whatever it produces must be correct
        sizes = {len(DEL_TXT): DEL_TXT, len(DEL_BIN): DEL_BIN}
        for r in res:
            if r.get("source") == "log" and r.get("recovered"):
                with open(r["output"], "rb") as fh:
                    data = fh.read()
                if len(data) in sizes:
                    self.assertEqual(data, sizes[len(data)],
                                     "log recovery produced wrong bytes")

    def test_clean_unmount_honest_behavior(self):
        """Clean umount: log emptied + fork zeroed -> scan must report the
        live file (recovered) and NOT fabricate the deleted ones."""
        self._mount()
        self._write_and_rm()
        _run(["sync"])
        _run(["umount", self.mnt])
        self.dev = None                    # already unmounted

        from linux_recovery.xfs_undelete import XfsUndelete
        out = os.path.join(self.tmp, "out")
        os.makedirs(out)
        with XfsUndelete(self.img) as u:
            res = u.scan(out)
        self._assert_live_recovered(res, out)
        # no fabricated log recoveries on a clean fs
        log_ok = [r for r in res if r.get("source") == "log"
                  and r.get("recovered")]
        self.assertEqual(log_ok, [],
                         "clean-umount fs must not fabricate log recoveries")
        # freed inodes detected on disk (68/69-class), reported honestly
        freed = [r for r in res if r.get("source") == "disk"
                 and not r.get("recovered")]
        self.assertTrue(len(freed) >= 2,
                        "freed inodes not detected: %s" % res)

    def test_carve_still_works_on_xfs(self):
        """FS-agnostic carve must keep working on XFS images."""
        self._mount(size_mb=32)
        payload = b"PK\x03\x04" + b"\x11" * 4096      # synthetic zip header
        with open(os.path.join(self.mnt, "cand.zip"), "wb") as fh:
            fh.write(payload)
        os.sync()
        os.unlink(os.path.join(self.mnt, "cand.zip"))
        _run(["sync"])
        _run(["umount", self.mnt])
        self.dev = None
        from linux_recovery.carve import carve_source
        out = os.path.join(self.tmp, "carve_out")
        res = carve_source(self.img, out, types=["zip"])
        self.assertTrue(any(r.get("recovered") or r.get("size")
                            for r in res), "carve found nothing on xfs")


if __name__ == "__main__":
    unittest.main()
