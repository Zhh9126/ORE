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
            data = bytes([t])*(1<<20)
            if t == 2:
                data = b"\x01"*0x80000 + data[0x80000:]
            self.put("%08X%016X" % (t,n), data)

    def put(self, name, body):
        (self.src/name).write_bytes(body)
        self.spec["hashes"][name] = hashlib.sha256(body).hexdigest()

    def test_forks_and_fallback(self):
        name = "%08X%016X" % (2,0)
        (self.src/name).rename(self.mirror/name)
        (self.src/name).write_bytes(b"bad")
        out = stage([self.src,self.mirror], self.out, **self.spec)
        self.assertEqual({x.name for x in out.iterdir()}, set(self.spec["hashes"]))
        self.assertEqual((out/name).read_bytes(), (self.mirror/name).read_bytes())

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
        self.assertEqual(list(self.out.iterdir()), [alias])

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
        with self.assertRaisesRegex(ValueError, "missing trusted digest"):
            stage([self.src], self.out, **self.spec)
        self.assertFalse(list(self.out.glob("ore-tli-*")))

    def test_mixed_compressed_mirrors(self):
        import bz2
        import gzip
        import lzma
        for i, name in enumerate(self.spec["hashes"]):
            ext, encode = [(".gz", gzip.compress), (".bz2", bz2.compress),
                           (".xz", lzma.compress)][i % 3]
            path = self.src/name
            (self.mirror/(name+ext)).write_bytes(encode(path.read_bytes()))
            path.unlink()
        out = stage([self.src, self.mirror], self.out, **self.spec)
        self.assertEqual({p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                          for p in out.iterdir()}, self.spec["hashes"])

    def test_corrupt_compressed_primary_falls_back(self):
        import gzip
        name = "00000004.history"
        (self.src/name).rename(self.mirror/name)
        (self.src/(name+".gz")).write_bytes(gzip.compress(b"bad")[:-2])
        out = stage([self.src, self.mirror], self.out, **self.spec)
        self.assertEqual((out/name).read_bytes(), (self.mirror/name).read_bytes())

    def test_decoded_wal_length_even_with_matching_hash(self):
        import gzip
        name = "%08X%016X" % (4, 1)
        (self.src/name).unlink()
        for n in [(1<<20)-1, (1<<20)+1]:
            body = bytes(n)
            (self.src/(name+".gz")).write_bytes(gzip.compress(body))
            self.spec["hashes"][name] = hashlib.sha256(body).hexdigest()
            with self.assertRaisesRegex(ValueError, "no verified copy"):
                stage([self.src], self.out, **self.spec)
            self.assertFalse(list(self.out.iterdir()))

    def test_compressed_history_limit_and_trailer(self):
        import gzip
        name = "00000004.history"
        data = (self.src/name).read_bytes()
        (self.src/name).unlink()
        for body, tail in [(data, b"junk"), (data, gzip.compress(b"")),
                           (data + b"#" + bytes(1<<20), b"")]:
            (self.src/(name+".gz")).write_bytes(gzip.compress(body) + tail)
            self.spec["hashes"][name] = hashlib.sha256(body).hexdigest()
            with self.assertRaisesRegex(ValueError, "no verified copy"):
                stage([self.src], self.out, **self.spec)
            self.assertFalse(list(self.out.iterdir()))

    def test_fork_conflict_despite_trusted_individual_hashes(self):
        name = "%08X%016X" % (2, 0)
        data = bytearray((self.src/name).read_bytes())
        data[0x7ffff] ^= 1
        self.put(name, data)
        with self.assertRaisesRegex(ValueError, "conflicting fork prefix"):
            stage([self.src], self.out, **self.spec)
        self.assertFalse(list(self.out.iterdir()))

    def test_resume_without_ancestor(self):
        first = self.src/("%08X%016X" % (1, 0))
        last = self.src/("%08X%016X" % (4, 1))
        last.rename(self.mirror/last.name)
        with self.assertRaisesRegex(ValueError, "no verified copy"):
            stage([self.src], self.out, resume=True, **self.spec)
        first.unlink()
        out = stage([self.src, self.mirror], self.out, resume=True, **self.spec)
        self.assertEqual((out/first.name).read_bytes(), bytes([1])*(1<<20))

    def test_checkpoint_corruption_repaired_from_archive(self):
        name = "%08X%016X" % (2, 0)
        old = stage([self.src], self.out, resume=True, **self.spec)
        cache = next(self.out.glob(".ore-resume-*"))
        (cache/name).write_bytes(bytes(1<<20))
        self.assertEqual((old/name).read_bytes(), (self.src/name).read_bytes())
        new = stage([self.src], self.out, resume=True, **self.spec)
        self.assertEqual((cache/name).read_bytes(), (new/name).read_bytes())

    def test_checkpoint_corruption_without_source(self):
        name = "00000004.history"
        stage([self.src], self.out, resume=True, **self.spec)
        (self.src/name).unlink()
        (next(self.out.glob(".ore-resume-*"))/name).write_bytes(b"1 0/1")
        with self.assertRaisesRegex(ValueError, "no verified copy"):
            stage([self.src], self.out, resume=True, **self.spec)

    def test_changed_range_gets_separate_checkpoint(self):
        stage([self.src], self.out, resume=True, **self.spec)
        self.spec["stop"] -= 1
        (self.src/"00000004.history").unlink()
        with self.assertRaisesRegex(ValueError, "no verified copy"):
            stage([self.src], self.out, resume=True, **self.spec)

    def test_checkpoint_symlink_refused(self):
        stage([self.src], self.out, resume=True, **self.spec)
        cache = next(self.out.glob(".ore-resume-*"))
        cache.rename(self.out/"prior")
        cache.symlink_to(self.mirror, target_is_directory=True)
        with self.assertRaisesRegex(ValueError, "unsafe recovery checkpoint"):
            stage([self.src], self.out, resume=True, **self.spec)
        self.assertFalse(list(self.mirror.iterdir()))
