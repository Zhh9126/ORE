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
