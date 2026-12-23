import hashlib
import tempfile
import unittest
from pathlib import Path

import test_wal_segments as fixtures
from pgrec.wal_archive import inspect_archive

SIZE = fixtures.SIZE


class ArchiveTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.primary = Path(tmp.name)
        self.secondary = self.primary / "mirror"
        self.secondary.mkdir()
        self.hashes = {}
        for i, data in enumerate(fixtures.SegmentTests().verified_pair()):
            name = f"0000000100000000{i:08X}"
            (self.secondary / name).write_bytes(data)
            self.hashes[name] = hashlib.sha256(data).hexdigest()
        self.first = next(iter(self.hashes))

    def audit(self, **changes):
        spec = dict(start="0/F", stop="0/200000", segment_size=SIZE,
                    timeline=1, system_id=42, hashes=self.hashes)
        return inspect_archive([self.primary, self.secondary], **{**spec, **changes})

    def test_corrupt_primary_and_missing_second(self):
        (self.primary / self.first).write_bytes(bytes(SIZE))
        report, reader = self.audit()
        self.assertTrue(report["verified"])
        self.assertEqual(len(reader.records), 2)
        self.assertEqual([e["attempts"][0]["status"] for e in report["segments"]],
                         ["digest_mismatch", "missing"])

    def test_boundary(self):
        report, reader = self.audit(start="0/FFFFFFFF", stop="1/1")
        self.assertIsNone(reader)
        self.assertEqual([s["name"] for s in report["segments"]],
                         ["000000010000000000000FFF", "000000010000000100000000"])
        self.assertEqual(report["gaps"], [dict(start=2**32-SIZE, stop=2**32+SIZE)])

    def test_disjoint_gaps(self):
        del self.hashes[self.first]
        report, reader = self.audit(stop=3*SIZE)
        self.assertIsNone(reader)
        self.assertEqual(report["gaps"], [dict(start=0, stop=SIZE),
                                          dict(start=2*SIZE, stop=3*SIZE)])

    def test_wrong_cluster(self):
        report, reader = self.audit(system_id=43)
        self.assertIsNone(reader)
        self.assertIn("wal_identity_mismatch", report["error"])

    def test_invalid_ranges(self):
        for stop in ("0/F", "FFFFFFFFF/0", True, 2**50):
            with self.assertRaises(ValueError):
                self.audit(stop=stop)

    def test_truncated_and_symlink(self):
        (self.primary / self.first).symlink_to(self.secondary / self.first)
        (self.secondary / self.first).write_bytes(b"x")
        report, reader = self.audit()
        self.assertIsNone(reader)
        self.assertEqual([a["status"] for a in report["segments"][0]["attempts"]],
                         ["not_regular", "wrong_length"])
