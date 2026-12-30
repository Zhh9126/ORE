import hashlib
from pathlib import Path
import tempfile
import unittest

from pgrec.timeline_restore import stage


class Timeline(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.src, self.out, self.mirror = [Path(d.name)/x for x in ("src","out","mirror")]
        for folder in (self.src, self.out, self.mirror):
            folder.mkdir()
        self.spec = dict(target=4, start=0, stop=2<<20, segment_size=1<<20, hashes={})
        self.put("00000004.history", b"1 0/80000 fork\n2 0/100000 next\n")
        self.put("00000002.history", b"1 0/80000 fork\n")
        for t, n in [(1,0),(2,0),(4,1)]:
            self.put("%08X%016X" % (t,n), bytes([t])*(1<<20))

    def put(self, name, body):
        (self.src/name).write_bytes(body)
        self.spec["hashes"][name] = hashlib.sha256(body).hexdigest()

    def test_forks_and_fallback(self):
        name = "%08X%016X" % (2,0)
        (self.src/name).rename(self.mirror/name)
        (self.src/name).write_bytes(b"bad")
        out = stage([self.src,self.mirror], self.out, **self.spec)
        self.assertEqual({x.name for x in out.iterdir()}, set(self.spec["hashes"]))
        self.assertEqual((out/name).read_bytes(), bytes([2])*(1<<20))

    def test_parent_mismatch(self):
        self.put("00000002.history", b"1 0/70000")
        with self.assertRaisesRegex(ValueError, "conflicting"):
            stage([self.src], self.out, **self.spec)
        self.assertFalse(list(self.out.iterdir()))

    def test_missing_child_segment(self):
        (self.src/("%08X%016X" % (4,1))).unlink()
        with self.assertRaisesRegex(ValueError, "no verified"):
            stage([self.src], self.out, **self.spec)
        self.assertFalse(list(self.out.iterdir()))

    def test_rejects_symlinked_wal_member(self):
        name = "%08X%016X" % (4, 1)
        (self.src/name).unlink()
        outside = self.out/"outside"
        outside.write_bytes(bytes([4])*(1<<20))
        (self.src/name).symlink_to(outside)
        with self.assertRaisesRegex(ValueError, "no verified copy"):
            stage([self.src], self.out, **self.spec)
        self.assertFalse(list(self.out.glob("ore-tli-*")))

    def test_rejects_wrong_sized_wal_segment(self):
        name = "%08X%016X" % (4, 1)
        (self.src/name).write_bytes(b"short")
        self.spec["hashes"][name] = hashlib.sha256(b"short").hexdigest()
        with self.assertRaisesRegex(ValueError, "no verified copy"):
            stage([self.src], self.out, **self.spec)
        self.assertFalse(list(self.out.glob("ore-tli-*")))

    def test_rejects_oversized_history(self):
        name = "00000004.history"
        self.put(name, b"#" + b"x"*(1<<20))
        with self.assertRaisesRegex(ValueError, "no verified copy"):
            stage([self.src], self.out, **self.spec)
        self.assertFalse(list(self.out.glob("ore-tli-*")))

    def test_rejects_symlinked_archive_root(self):
        alias = self.out/"archive-link"
        alias.symlink_to(self.src, target_is_directory=True)
        with self.assertRaisesRegex(ValueError, "non-symlink"):
            stage([alias], self.out, **self.spec)
        self.assertFalse(list(self.out.iterdir()))

    def test_rejects_duplicate_archive_roots(self):
        with self.assertRaisesRegex(ValueError, "distinct"):
            stage([self.src, self.src], self.out, **self.spec)
        self.assertFalse(list(self.out.iterdir()))

    def test_rejects_non_regular_archive_member(self):
        import os
        name = "%08X%016X" % (4, 1)
        (self.src/name).unlink()
        (self.src/name).mkdir()
        with self.assertRaisesRegex(ValueError, "no verified copy"):
            stage([self.src], self.out, **self.spec)
        self.assertFalse(list(self.out.glob("ore-tli-*")))

    def test_source_archive_remains_unchanged(self):
        name = "%08X%016X" % (4, 1)
        original = (self.src/name).read_bytes()
        staged = stage([self.src], self.out, **self.spec)
        self.assertEqual((self.src/name).read_bytes(), original)
        self.assertEqual((staged/name).read_bytes(), original)

    def test_missing_hash_is_fail_closed_without_output(self):
        name = "%08X%016X" % (4, 1)
        self.spec["hashes"].pop(name)
        with self.assertRaisesRegex(ValueError, "no verified copy"):
            stage([self.src], self.out, **self.spec)
        self.assertFalse(list(self.out.glob("ore-tli-*")))
