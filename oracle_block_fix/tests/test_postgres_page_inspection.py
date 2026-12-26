import struct
import unittest

from disk_recovery.postgres_relation import (
    RelationNameError, build_relation_manifest, inspect_relation_file,
    parse_relation_filename,
)


def page(block_size=8192, version=4, lower=24, upper=100, special=8192):
    data = bytearray(block_size)
    struct.pack_into("<QHHHHHHI", data, 0, 0x0000000100000002, 7, 0,
                     lower, upper, special, block_size | version, 123)
    return bytes(data)


class PostgreSQLRelationNameTests(unittest.TestCase):
    def test_main_fork_and_segments(self):
        first = parse_relation_filename("16384")
        second = parse_relation_filename("16384.2")
        self.assertEqual((first["relfilenode"], first["fork"], first["segment"]),
                         (16384, "main", 0))
        self.assertEqual(second["segment"], 2)
        self.assertEqual(second["kind"], "relation-segment")

    def test_fork_suffixes(self):
        for suffix, fork in (("_fsm", "fsm"), ("_vm", "vm"), ("_init", "init")):
            self.assertEqual(parse_relation_filename("42" + suffix)["fork"], fork)

    def test_invalid_or_path_names_rejected(self):
        for name in ("0", "42.0", "42.1.extra", "base/123", "../123",
                     "123_fsm.0", "global", "PG_VERSION"):
            with self.subTest(name=name), self.assertRaises(RelationNameError):
                parse_relation_filename(name)

    def test_segment_offsets_and_gap_detection(self):
        manifest = build_relation_manifest(
            ["100", "100.1", "100.3", "100_fsm", "bad-name"],
            segment_size=16 * 1024, block_size=8192)
        main = next(x for x in manifest["groups"] if x["fork"] == "main")
        self.assertEqual([x["logical_offset"] for x in main["segments"]],
                         [0, 16 * 1024, 3 * 16 * 1024])
        self.assertEqual(main["missing_segments"], [2])
        self.assertFalse(main["restore_eligible"])
        self.assertEqual(len(manifest["rejected"]), 1)
        self.assertFalse(manifest["restore_authorized"])

    def test_duplicate_segments_are_not_restore_eligible(self):
        manifest = build_relation_manifest(["77", "77", "77.1"])
        main = manifest["groups"][0]
        self.assertTrue(any(row["duplicate"] for row in main["segments"]))
        self.assertFalse(main["restore_eligible"])

    def test_block_size_must_be_power_of_two_in_supported_range(self):
        for size in (0, 512, 1000, 65536, True):
            with self.subTest(size=size), self.assertRaises(RelationNameError):
                parse_relation_filename("12", block_size=size)

    def test_relfilenode_and_segment_overflow_rejected(self):
        for name in ("4294967296", "12.4294967296"):
            with self.subTest(name=name), self.assertRaises(RelationNameError):
                parse_relation_filename(name)

    def test_auxiliary_forks_are_separate_groups(self):
        manifest = build_relation_manifest(["88", "88_fsm", "88_vm", "88_init"])
        self.assertEqual({x["fork"] for x in manifest["groups"]},
                         {"main", "fsm", "vm", "init"})

    def test_valid_page_header_and_lsn_fields(self):
        result = inspect_relation_file("100", page())
        self.assertTrue(result["page_headers_valid"])
        self.assertEqual(result["valid_page_count"], 1)
        self.assertEqual(result["page_headers"][0]["lsn"], 0x0000000100000002)
        self.assertFalse(result["checksum_verified"])
        self.assertFalse(result["restore_authorized"])

    def test_invalid_page_boundaries_reported(self):
        result = inspect_relation_file("100", page(lower=9000, upper=100, special=8192))
        self.assertFalse(result["page_headers_valid"])
        self.assertEqual(result["invalid_pages"][0]["reason"], "invalid-page-boundaries")

    def test_page_size_and_version_mismatch_reported(self):
        wrong_size = bytearray(page())
        struct.pack_into("<H", wrong_size, 18, 4096 | 4)
        result = inspect_relation_file("100", wrong_size)
        self.assertEqual(result["invalid_pages"][0]["reason"], "page-size-mismatch")
        result = inspect_relation_file("100", page(), expected_page_version=5)
        self.assertEqual(result["invalid_pages"][0]["reason"], "page-version-mismatch")

    def test_file_geometry_and_zero_page_checks(self):
        with self.assertRaises(RelationNameError):
            inspect_relation_file("100", b"")
        with self.assertRaises(RelationNameError):
            inspect_relation_file("100", b"x" * 8193)
        with self.assertRaises(RelationNameError):
            inspect_relation_file("100", page() + b"x")
        result = inspect_relation_file("100", bytes(8192))
        self.assertEqual(result["invalid_pages"][0]["reason"], "zero-filled-page")

    def test_multiple_pages_count_and_invalid_indexes(self):
        data = page() + bytes(8192) + page()
        result = inspect_relation_file("100", data)
        self.assertEqual(result["page_count"], 3)
        self.assertEqual(result["valid_page_count"], 2)
        self.assertEqual(result["invalid_pages"], [{"page": 1, "reason": "zero-filled-page"}])


if __name__ == "__main__":
    unittest.main()
