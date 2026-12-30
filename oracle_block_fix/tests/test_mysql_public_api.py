"""Contract tests for the public MySQL recovery Python facade."""
import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from mysqlrec import api


class FakeScanner:
    def view_page_zip_records(self, page, **kwargs):
        return {"page_number": page, "kwargs": kwargs}


class MySQLPublicAPITests(unittest.TestCase):
    def test_pagezip_api_delegates_without_mutating_source(self):
        scanner = FakeScanner()
        result = api.recover_pagezip_page(scanner, 7, index_is_clustered=True)
        self.assertEqual(result["page_number"], 7)
        self.assertTrue(result["kwargs"]["index_is_clustered"])

    def test_pagezip_api_rejects_boolean_page_number(self):
        with self.assertRaisesRegex(ValueError, "page_number"):
            api.recover_pagezip_page(FakeScanner(), True, index_is_clustered=True)

    def test_lob_api_returns_digest_and_trace(self):
        value = b"recovered-lob"
        with patch("mysqlrec.lob.read_lob_checked", return_value=value) as read:
            result = api.recover_external_lob(
                object(), bytes(20), zip_space=9, trusted_pages={})
        self.assertEqual(result["value"], value)
        self.assertEqual(result["length"], len(value))
        self.assertEqual(result["sha256"], hashlib.sha256(value).hexdigest())
        self.assertEqual(result["pages"], [])
        self.assertFalse(result["source_mutation"])
        self.assertEqual(read.call_args.kwargs["zip_space"], 9)

    def test_binlog_api_marks_versioned_report(self):
        with patch("mysqlrec.binlog_transactions.build_committed_undo",
                   return_value={"sql": [], "summary": {"executable_transactions": 0}}):
            report = api.build_binlog_recovery([], table="t", schema="db")
        self.assertEqual(report["api_version"], api.API_VERSION)

    def test_verify_api_returns_versioned_consistency_report(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        source, target = Path(folder.name)/"s.jsonl", Path(folder.name)/"t.jsonl"
        source.write_text('{"id":1}\n', encoding="utf-8")
        target.write_text('{"id":1}\n', encoding="utf-8")
        report = api.verify_recovery_exports(str(source), str(target), ["id"])
        self.assertTrue(report["equal"])
        self.assertEqual(report["api_version"], api.API_VERSION)


if __name__ == "__main__":
    unittest.main()
