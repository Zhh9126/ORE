import unittest

from disk_recovery.postgres_relation import (
    RelationNameError, build_relation_manifest,
)


class PostgreSQLSparseGapTests(unittest.TestCase):
    def _main(self, manifest):
        return next(row for row in manifest["groups"] if row["fork"] == "main")

    def test_reports_compact_missing_ranges(self):
        row = self._main(build_relation_manifest(
            ["100", "100.3", "100.7"], max_missing_segments=20))
        self.assertEqual(row["missing_ranges"], [
            {"start": 1, "end": 2}, {"start": 4, "end": 6}])
        self.assertEqual(row["missing_segment_count"], 5)
        self.assertEqual(row["missing_segments"], [1, 2, 4, 5, 6])

    def test_large_sparse_suffix_does_not_expand_gap_set(self):
        row = self._main(build_relation_manifest(
            ["100", "100.4294967295"], max_missing_segments=3))
        self.assertEqual(row["missing_ranges"], [
            {"start": 1, "end": 4294967294}])
        self.assertEqual(row["missing_segment_count"], 4294967294)
        self.assertEqual(row["missing_segments"], [1, 2, 3])
        self.assertTrue(row["missing_segments_truncated"])
        self.assertFalse(row["restore_eligible"])

    def test_missing_segment_sample_can_be_disabled(self):
        row = self._main(build_relation_manifest(
            ["100", "100.4"], max_missing_segments=0))
        self.assertEqual(row["missing_segments"], [])
        self.assertTrue(row["missing_segments_truncated"])
        self.assertEqual(row["missing_ranges"], [{"start": 1, "end": 3}])

    def test_contiguous_chain_has_no_gap_ranges(self):
        row = self._main(build_relation_manifest(["100", "100.1", "100.2"]))
        self.assertEqual(row["missing_ranges"], [])
        self.assertEqual(row["missing_segment_count"], 0)
        self.assertFalse(row["missing_segments_truncated"])
        self.assertTrue(row["restore_eligible"])

    def test_gap_ranges_preserve_exact_cardinality(self):
        row = self._main(build_relation_manifest(
            ["100", "100.2", "100.5", "100.9"], max_missing_segments=2))
        total = sum(r["end"] - r["start"] + 1
                    for r in row["missing_ranges"])
        self.assertEqual(total, row["missing_segment_count"])
        self.assertEqual(row["missing_segments"], [1, 3])

    def test_rejects_invalid_gap_sample_limit(self):
        for limit in (-1, True, 1.5):
            with self.subTest(limit=limit), self.assertRaises(RelationNameError):
                build_relation_manifest(["100"], max_missing_segments=limit)

    def test_rejects_invalid_input_limit_and_none_input(self):
        with self.assertRaises(RelationNameError):
            build_relation_manifest(["100"], max_input_files=0)
        with self.assertRaisesRegex(RelationNameError, "filenames"):
            build_relation_manifest(None)

    def test_enforces_input_file_count_limit(self):
        with self.assertRaisesRegex(RelationNameError, "input file count"):
            build_relation_manifest(["100", "101", "102"], max_input_files=2)


if __name__ == "__main__":
    unittest.main()
