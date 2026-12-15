"""Tests for evidence-based disaster-recovery drill evaluation."""
import unittest

from core.dr import evaluate_dr_drill


def valid_record():
    return {
        "scenario": "site_loss",
        "database": "postgresql",
        "source_version": "16.4",
        "target_version": "16.4",
        "toolchain": "pg_basebackup + WAL archive replay",
        "recovery_method": "standby promotion after fencing",
        "failure_at": "2026-12-16T01:00:00Z",
        "last_durable_commit_at": "2026-12-16T00:59:55Z",
        "service_restored_at": "2026-12-16T01:02:00Z",
        "target_rpo_seconds": 10,
        "target_rto_seconds": 180,
        "backup_chain_verified": True,
        "data_integrity_verified": True,
        "application_verified": True,
        "requires_fencing": True,
        "fencing_verified": True,
        "evidence": [
            {"kind": "replay-log", "reference": "artifact://drill/wal-replay.log"},
            {"kind": "integrity-report", "reference": "artifact://drill/checksums.json"},
        ],
    }


class DisasterRecoveryDrillTests(unittest.TestCase):
    def test_passes_when_rpo_rto_and_all_evidence_pass(self):
        result = evaluate_dr_drill(valid_record())
        self.assertTrue(result["passed"])
        self.assertEqual(result["status"], "PASS")
        self.assertEqual(result["metrics"]["actual_rpo_seconds"], 5.0)
        self.assertEqual(result["metrics"]["actual_rto_seconds"], 120.0)
        self.assertEqual(result["evidence_count"], 2)

    def test_fails_when_rpo_target_is_exceeded(self):
        record = valid_record()
        record["last_durable_commit_at"] = "2026-12-16T00:59:00Z"
        result = evaluate_dr_drill(record)
        self.assertFalse(result["passed"])
        self.assertIn("rpo_target_exceeded", result["violations"])

    def test_fails_when_rto_target_is_exceeded(self):
        record = valid_record()
        record["service_restored_at"] = "2026-12-16T01:04:00Z"
        result = evaluate_dr_drill(record)
        self.assertIn("rto_target_exceeded", result["violations"])

    def test_fails_closed_when_integrity_check_is_missing(self):
        record = valid_record()
        del record["data_integrity_verified"]
        result = evaluate_dr_drill(record)
        self.assertFalse(result["passed"])
        self.assertIn("verification_not_passed:data_integrity_verified",
                      result["violations"])

    def test_requires_fencing_for_site_loss(self):
        record = valid_record()
        record["fencing_verified"] = False
        result = evaluate_dr_drill(record)
        self.assertIn("verification_not_passed:fencing_verified",
                      result["violations"])

    def test_site_loss_requires_fencing_even_without_explicit_flag(self):
        record = valid_record()
        record.pop("requires_fencing")
        record["fencing_verified"] = False
        result = evaluate_dr_drill(record)
        self.assertIn("verification_not_passed:fencing_verified",
                      result["violations"])

    def test_rejects_timezone_naive_timestamps(self):
        record = valid_record()
        record["failure_at"] = "2026-12-16T01:00:00"
        result = evaluate_dr_drill(record)
        self.assertIn("invalid_timestamp:failure_at", result["violations"])

    def test_rejects_missing_evidence_reference(self):
        record = valid_record()
        record["evidence"] = [{"kind": "log", "reference": ""}]
        result = evaluate_dr_drill(record)
        self.assertIn("invalid_evidence_reference", result["violations"])

    def test_rejects_commit_timestamp_after_failure(self):
        record = valid_record()
        record["last_durable_commit_at"] = "2026-12-16T01:00:01Z"
        result = evaluate_dr_drill(record)
        self.assertIn("last_durable_commit_after_failure",
                      result["violations"])


if __name__ == "__main__":
    unittest.main()
