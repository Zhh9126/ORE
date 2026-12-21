import tempfile
import unittest
from pathlib import Path

from windows_recovery.ntfs_directory import build_directory_tree, write_directory_graph


class NtfsDirectoryGraphTests(unittest.TestCase):
    def records(self):
        return [
            {"directory": True, "metadata": {"file_reference": 5,
             "sequence_number": 1, "file_names": []}},
            {"directory": True, "metadata": {"file_reference": 10,
             "sequence_number": 3, "file_names": [
                 {"name": "db", "namespace": 1, "parent_reference": (1 << 48) | 5}]}},
            {"directory": False, "metadata": {"file_reference": 20,
             "sequence_number": 7, "file_names": [
                 {"name": "data.ibd", "namespace": 1, "parent_reference": (3 << 48) | 10},
                 {"name": "alias.ibd", "namespace": 3, "parent_reference": (1 << 48) | 5}]}},
        ]

    def test_reconstructs_directory_edges_and_hard_links(self):
        result = build_directory_tree(self.records())
        self.assertTrue(result["complete"])
        self.assertEqual(len(result["links"]), 3)
        self.assertEqual(result["hard_link_records"], [{"record": 20, "link_count": 2}])

    def test_reports_missing_parent_and_stale_sequence(self):
        records = self.records()
        records[2]["metadata"]["file_names"].append(
            {"name": "lost", "namespace": 1, "parent_reference": (9 << 48) | 99})
        records[2]["metadata"]["file_names"].append(
            {"name": "stale", "namespace": 1, "parent_reference": (8 << 48) | 10})
        result = build_directory_tree(records)
        reasons = {item["reason"] for item in result["unresolved"]}
        self.assertEqual(reasons, {"parent-missing", "parent-sequence-mismatch"})
        self.assertFalse(result["complete"])

    def test_detects_directory_cycles(self):
        records = self.records()
        records[0]["metadata"]["file_names"] = [{"name": ".", "namespace": 1, "parent_reference": (1 << 48) | 5}]
        result = build_directory_tree(records)
        self.assertTrue(result["directory_cycles"])
        self.assertFalse(result["complete"])

    def test_atomically_writes_graph_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "nested" / "tree.json"
            result = write_directory_graph(path, build_directory_tree(self.records()))
            self.assertTrue(path.is_file())
            self.assertTrue(result["complete"])
            self.assertFalse(path.with_name(path.name + ".tmp").exists())


if __name__ == "__main__":
    unittest.main()
