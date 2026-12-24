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

    def compress(self, name, suffix, root=None):
        import gzip, bz2
        path = (root or self.secondary) / name
        target = path.with_suffix(suffix)
        target.write_bytes((gzip if suffix == ".gz" else bz2).compress(path.read_bytes()))
        path.unlink()
        return target

    def test_mixed_cli(self):
        import subprocess, sys, json
        first, second = self.hashes
        gz = self.compress(first, ".gz")
        bz = self.compress(second, ".bz2")
        (self.secondary / first).write_bytes(bytes(SIZE))
        spec = self.primary / "audit.json"
        spec.write_text(json.dumps(dict(start="0/F",stop="0/200000",timeline=1,
            segment_size=SIZE,system_id=42,hashes=self.hashes)))
        before = {p:p.read_bytes() for p in self.secondary.iterdir()}
        cmd = [sys.executable,"-m","pgrec.wal_archive",str(spec),str(self.secondary)]
        run = subprocess.run(cmd,cwd=Path(__file__).resolve().parents[1],capture_output=True)
        report = json.loads(run.stdout)
        self.assertEqual(run.returncode,0,report)
        self.assertEqual(report["records"],2)
        self.assertEqual([p["selected"] for p in report["segments"]],[str(gz),str(bz)])
        self.assertEqual(report["segments"][0]["attempts"][0]["status"],"digest_mismatch")
        self.assertEqual(before,{p:p.read_bytes() for p in self.secondary.iterdir()})
        bz.write_bytes(bz.read_bytes()[:-3])
        run = subprocess.run(cmd,cwd=Path(__file__).resolve().parents[1],capture_output=True)
        self.assertEqual(run.returncode,1)
        self.assertEqual(json.loads(run.stdout)["retry_ranges"],[dict(start=SIZE,stop=2*SIZE)])

    def test_duplicate_encodings(self):
        import gzip
        for name in self.hashes:
            p = self.secondary/name
            p.with_suffix(".gz").write_bytes(gzip.compress(p.read_bytes()))
        report, reader = self.audit(min_copies=2, start=19, stop=SIZE+5)
        self.assertIsNone(reader)
        self.assertEqual(report["retry_ranges"],[dict(start=19,stop=SIZE+5)])
        self.assertEqual(report["segments"][0]["copies"],1)
        self.populate_primary()
        self.compress(self.first,".bz2",self.primary)
        report, reader = self.audit(min_copies=2)
        self.assertEqual(len(reader.records),2)
        self.assertEqual(report["segments"][0]["copies"],2)

    def test_bad_compressed(self):
        import gzip, bz2
        for suffix,codec in [(".gz",gzip),(".bz2",bz2)]:
            path = self.compress(self.first,suffix)
            data = path.read_bytes()
            for payload in (data[:-4],codec.compress(bytes(SIZE+1)),codec.compress(bytes(SIZE))):
                path.write_bytes(payload)
                report, reader = self.audit()
                self.assertIsNone(reader)
                self.assertFalse(report["verified"])
            path.write_bytes(data)
            report, reader = self.audit()
            self.assertTrue(report["verified"])
            (self.secondary/self.first).write_bytes(codec.decompress(data))
            path.unlink()

    def test_bad_length_with_matching_digest(self):
        import struct
        path = self.secondary/self.first
        raw = bytearray(path.read_bytes())
        struct.pack_into("<I",raw,40,7)
        path.write_bytes(raw)
        self.hashes[self.first] = hashlib.sha256(raw).hexdigest()
        self.compress(self.first,".gz")
        report,reader = self.audit()
        self.assertFalse(report["verified"])
        self.assertIsNone(reader)
        self.assertIn("record length",report["error"])

    def test_corrupt_preferred_format(self):
        import gzip, bz2
        path = self.secondary/self.first
        raw = path.read_bytes()
        path.with_suffix(".gz").write_bytes(gzip.compress(raw)+b"trailing")
        path.with_suffix(".bz2").write_bytes(bz2.compress(raw))
        path.unlink()
        report,reader = self.audit()
        self.assertTrue(report["verified"])
        self.assertEqual(report["selected_formats"],{"bzip2":1,"raw":1})
        self.assertIn("invalid_compression",[a["status"] for a in report["segments"][0]["attempts"]])
