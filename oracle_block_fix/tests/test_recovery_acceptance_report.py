import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from disk_recovery.recovery_report import build_recovery_report, write_recovery_report


class RecoveryAcceptanceReportTests(unittest.TestCase):
    def test_report_verifies_outputs_and_aggregates_failures(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "recovered.bin"
            payload = b"database-page-data"
            path.write_bytes(payload)
            entries = [
                {"record": 7, "recovered": True, "output": str(path),
                 "size": len(payload)},
                {"record": 8, "recovered": False, "error": "extent mapping gap"},
            ]
            report = build_recovery_report("ntfs", "disk.img", entries,
                                           records_seen=9)
            self.assertEqual(report["records_seen"], 9)
            self.assertEqual(report["outputs_recovered"], 1)
            self.assertEqual(report["outputs_failed"], 1)
            self.assertEqual(report["files"][0]["sha256"],
                             hashlib.sha256(payload).hexdigest())
            self.assertTrue(report["files"][0]["integrity_verified"])
            self.assertEqual(report["errors"][0]["reason"], "extent mapping gap")

    def test_report_detects_output_size_mismatch(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "recovered.bin"
            path.write_bytes(b"short")
            report = build_recovery_report(
                "xfs", "disk.img",
                [{"recovered": True, "output": str(path), "size": 100}])
            self.assertEqual(report["outputs_failed"], 1)
            self.assertFalse(report["files"][0]["integrity_verified"])

    def test_report_is_atomically_persisted_as_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "reports" / "acceptance.json"
            report = build_recovery_report("mysql", "table.ibd", [], records_seen=0)
            write_recovery_report(path, report)
            self.assertEqual(json.loads(path.read_text())["format"],
                             "ore-recovery-acceptance-v1")
            self.assertFalse(path.with_name(path.name + ".tmp").exists())


if __name__ == "__main__":
    unittest.main()
