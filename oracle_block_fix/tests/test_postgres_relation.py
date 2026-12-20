import unittest

from disk_recovery.postgres_relation import (
    RelationNameError, build_relation_manifest, parse_relation_filename,
)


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

    def test_block_and_segment_geometry_validation(self):
        with self.assertRaises(RelationNameError):
            parse_relation_filename("12", block_size=0)
        with self.assertRaises(RelationNameError):
            build_relation_manifest(["12"], block_size=8192, segment_size=10000)

    def test_auxiliary_forks_are_separate_groups(self):
        manifest = build_relation_manifest(["88", "88_fsm", "88_vm", "88_init"])
        self.assertEqual({x["fork"] for x in manifest["groups"]},
                         {"main", "fsm", "vm", "init"})


if __name__ == "__main__":
    unittest.main()
