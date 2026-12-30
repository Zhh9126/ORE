"""Strict input-contract tests for Page-Zip leaf repair candidates."""
import unittest

from mysqlrec.pagezip import PageZipError, leaf_candidates


def valid_page(size=1024):
    return bytes(size)


class LeafCandidateInputTests(unittest.TestCase):
    def candidate(self, raw=None, entry=None, space_id=9, index_id=1234):
        return list(leaf_candidates(
            valid_page() if raw is None else raw,
            {"page": 7, "records": 1} if entry is None else entry,
            space_id, index_id))

    def test_rejects_non_bytes_input(self):
        with self.assertRaisesRegex(PageZipError, "bytes-like"):
            self.candidate(raw="not a page")

    def test_rejects_unsupported_physical_page_geometry(self):
        for raw in (bytes(512), bytes(1536), bytes(131072)):
            with self.subTest(size=len(raw)), self.assertRaisesRegex(
                    PageZipError, "physical Page-Zip page size"):
                self.candidate(raw=raw)

    def test_requires_manifest_page_and_record_fields(self):
        for entry in ([], {}, {"page": 7}):
            with self.subTest(entry=entry), self.assertRaisesRegex(
                    PageZipError, "manifest"):
                self.candidate(entry=entry)

    def test_rejects_boolean_float_negative_and_out_of_range_counts(self):
        cases = [
            ({"page": True, "records": 1}, 9, 1234),
            ({"page": 7, "records": True}, 9, 1234),
            ({"page": 7, "records": -1}, 9, 1234),
            ({"page": 7, "records": 1.0}, 9, 1234),
            ({"page": 0x100000000, "records": 1}, 9, 1234),
            ({"page": 7, "records": 1}, -1, 1234),
            ({"page": 7, "records": 1}, 0x100000000, 1234),
            ({"page": 7, "records": 1}, 9, 1 << 64),
        ]
        for entry, space_id, index_id in cases:
            with self.subTest(entry=entry, space_id=space_id, index_id=index_id), \
                    self.assertRaisesRegex(PageZipError, "invalid Page-Zip repair"):
                self.candidate(entry=entry, space_id=space_id, index_id=index_id)

    def test_rejects_record_count_beyond_dense_directory_capacity(self):
        with self.assertRaisesRegex(PageZipError, "directory capacity"):
            self.candidate(entry={"page": 7, "records": 10000})

    def test_accepts_bytes_bytearray_and_memoryview(self):
        raw = valid_page()
        for value in (raw, bytearray(raw), memoryview(raw)):
            with self.subTest(input_type=type(value)):
                candidates = self.candidate(raw=value)
                self.assertTrue(candidates)
                self.assertEqual(candidates[0][0], "leaf_identity")
                self.assertEqual(len(candidates[0][1]), len(raw))

    def test_valid_candidate_generation_does_not_mutate_source(self):
        raw = bytearray(valid_page())
        before = bytes(raw)
        candidates = self.candidate(raw=raw)
        self.assertTrue(candidates)
        self.assertEqual(bytes(raw), before)
        self.assertIsInstance(candidates[0][1], bytearray)
        self.assertIsNot(candidates[0][1], raw)

    def test_candidate_identity_fields_are_bounded_and_written(self):
        candidates = self.candidate(
            raw=valid_page(), entry={"page": 0xFFFFFFFF, "records": 1},
            space_id=0xFFFFFFFF, index_id=0xFFFFFFFFFFFFFFFF)
        identity = candidates[0][1]
        self.assertEqual(int.from_bytes(identity[4:8], "big"), 0xFFFFFFFF)
        self.assertEqual(int.from_bytes(identity[34:38], "big"), 0xFFFFFFFF)
        self.assertEqual(int.from_bytes(identity[66:74], "big"), 0xFFFFFFFFFFFFFFFF)

    def test_rejects_non_dictionary_manifest_before_candidate_yield(self):
        generator = leaf_candidates(valid_page(), [], 9, 1234)
        with self.assertRaisesRegex(PageZipError, "manifest"):
            next(generator)



    def test_accepts_well_formed_manifest_and_keeps_candidate_contract(self):
        candidates = self.candidate()
        self.assertTrue(candidates)
        self.assertEqual(candidates[0][0], "leaf_identity")
        self.assertEqual(len(candidates[0][1]), 1024)


