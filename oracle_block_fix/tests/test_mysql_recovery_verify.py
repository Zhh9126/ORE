"""Post-recovery MySQL row consistency verifier tests."""
import json
import tempfile
import unittest
from pathlib import Path

from mysqlrec.verify import verify_jsonl


class MySQLRecoveryVerifierTests(unittest.TestCase):
    def files(self, source, target):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        a, b = Path(folder.name) / "source.jsonl", Path(folder.name) / "target.jsonl"
        a.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in source),
                     encoding="utf-8")
        b.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in target),
                     encoding="utf-8")
        return str(a), str(b)

    def test_equal_rows_are_order_independent(self):
        a, b = self.files([{"id": 1, "name": "甲"}, {"id": 2, "name": "乙"}],
                          [{"id": 2, "name": "乙"}, {"id": 1, "name": "甲"}])
        report = verify_jsonl(a, b, ["id"])
        self.assertTrue(report["equal"])
        self.assertEqual(report["source"]["sha256"], report["target"]["sha256"])

    def test_missing_extra_and_changed_rows_are_separated(self):
        a, b = self.files([{"id": 1, "v": "a"}, {"id": 2, "v": "b"}, {"id": 3, "v": "c"}],
                          [{"id": 1, "v": "changed"}, {"id": 4, "v": "extra"}])
        report = verify_jsonl(a, b, ["id"])
        self.assertFalse(report["equal"])
        self.assertEqual(report["missing_in_target"], 2)
        self.assertEqual(report["extra_in_target"], 1)
        self.assertEqual(report["row_mismatch"], 1)

    def test_duplicate_primary_key_is_rejected(self):
        a, b = self.files([{"id": 1}, {"id": 1}], [{"id": 1}])
        with self.assertRaisesRegex(ValueError, "duplicate primary key"):
            verify_jsonl(a, b, ["id"])

    def test_null_or_missing_primary_key_is_rejected(self):
        for row in ({"id": None}, {"v": 1}):
            a, b = self.files([row], [{"id": 1}])
            with self.subTest(row=row), self.assertRaises(ValueError):
                verify_jsonl(a, b, ["id"])

    def test_schema_mismatch_is_rejected(self):
        a, b = self.files([{"id": 1, "v": "a"}], [{"id": 1, "other": "a"}])
        with self.assertRaisesRegex(ValueError, "schema"):
            verify_jsonl(a, b, ["id"])

    def test_duplicate_json_keys_and_nan_are_rejected(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        a, b = Path(folder.name) / "a.jsonl", Path(folder.name) / "b.jsonl"
        a.write_text('{"id":1,"id":2}\n', encoding="utf-8")
        b.write_text('{"id":1}\n', encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "duplicate JSON object key"):
            verify_jsonl(str(a), str(b), ["id"])
        a.write_text('{"id":NaN}\n', encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "non-finite"):
            verify_jsonl(str(a), str(b), ["id"])

    def test_binary_base64_is_compared_by_decoded_bytes(self):
        a, b = self.files([{"id": 1, "blob": {"$binary_base64": "YQ=="}}],
                          [{"id": 1, "blob": {"$binary_base64": "YQ=="}}])
        self.assertTrue(verify_jsonl(a, b, ["id"])["equal"])
        Path(b).write_text('{"id":1,"blob":{"$binary_base64":"%%%"}}\n', encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "Base64"):
            verify_jsonl(a, b, ["id"])

    def test_binary_primary_key_is_supported_and_validated(self):
        a, b = self.files([{"id": {"$binary_base64": "AQI="}, "v": "a"}],
                          [{"id": {"$binary_base64": "AQI="}, "v": "a"}])
        self.assertTrue(verify_jsonl(a, b, ["id"])["equal"])
        Path(b).write_text('{"id":{"$binary_base64":"%%%"}, "v":"a"}\n', encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "Base64"):
            verify_jsonl(a, b, ["id"])

    def test_primary_key_must_be_scalar(self):
        a, b = self.files([{"id": [1, 2]}], [{"id": [1, 2]}])
        with self.assertRaisesRegex(ValueError, "must be scalar"):
            verify_jsonl(a, b, ["id"])

    def test_source_and_target_must_be_distinct_files(self):
        a, _ = self.files([{"id": 1}], [{"id": 1}])
        with self.assertRaisesRegex(ValueError, "different files"):
            verify_jsonl(a, a, ["id"])

    def test_sample_limit_is_bounded(self):
        a, b = self.files([{"id": i} for i in range(4)], [])
        report = verify_jsonl(a, b, ["id"], max_samples=2)
        self.assertEqual(report["missing_in_target"], 4)
        self.assertEqual(len(report["mismatches"]), 2)


if __name__ == "__main__":
    unittest.main()
