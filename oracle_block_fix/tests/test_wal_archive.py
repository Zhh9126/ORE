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

    def populate_primary(self):
        for name in self.hashes:
            (self.primary / name).write_bytes((self.secondary / name).read_bytes())

    def test_two_copies_single_replay(self):
        self.populate_primary()
        report, reader = self.audit(min_copies=2)
        self.assertEqual(len(reader.records), 2)
        self.assertEqual([s["copies"] for s in report["segments"]], [2, 2])
        self.assertEqual(report["segments"][0]["selected"], str(self.primary / self.first))

    def test_hidden_corruption(self):
        self.populate_primary()
        (self.secondary / self.first).write_bytes(bytes(SIZE))
        self.assertEqual(len(self.audit()[0]["segments"][0]["attempts"]), 1)
        report, reader = self.audit(min_copies=1)
        self.assertIsNotNone(reader)
        self.assertEqual(report["roots"][1]["counts"], {"digest_mismatch": 1, "match": 1})

    def test_hardlinks_do_not_count_twice(self):
        for name in self.hashes:
            (self.primary / name).hardlink_to(self.secondary / name)
        report, reader = self.audit(min_copies=2)
        self.assertIsNone(reader)
        self.assertEqual(report["roots"][1]["counts"], {"duplicate": 2})
        self.assertEqual(report["under_replicated"], [dict(start=0, stop=2*SIZE)])
        self.assertEqual(report["gaps"], [])

    def test_gap_separate_from_shortage(self):
        report, reader = self.audit(min_copies=2, stop=3*SIZE)
        self.assertIsNone(reader)
        self.assertEqual(report["under_replicated"], [dict(start=0, stop=2*SIZE)])
        self.assertEqual(report["gaps"], [dict(start=2*SIZE, stop=3*SIZE)])

    def test_missing_digest_never_counts(self):
        del self.hashes[self.first]
        report, _ = self.audit(min_copies=2)
        self.assertEqual(report["segments"][0]["copies"], 0)
        self.assertEqual(report["roots"][0]["counts"], {"missing": 1})

    def test_bad_threshold(self):
        for value in (True, 0, -1, 3, "2", 1.5):
            with self.assertRaisesRegex(ValueError, "invalid_min_copies"):
                self.audit(min_copies=value)

    def test_audit_budget(self):
        with self.assertRaisesRegex(ValueError, "split_replica_audit"):
            self.audit(min_copies=1, stop=32769*SIZE)
