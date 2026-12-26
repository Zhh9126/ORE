import unittest

from pgrec.wal import WalRecord
from pgrec.wal_transactions import (
    transaction_outcomes, collect_committed_ops,
    XACT_RMGR_ID, XLOG_XACT_COMMIT, XLOG_XACT_ABORT,
    XLOG_XACT_COMMIT_PREPARED,
)


class WalTransactionOutcomeTests(unittest.TestCase):
    def record(self, xid, rmid, op, lsn=0):
        r = WalRecord(lsn, xid, rmid, op)
        return r

    def test_commit_abort_and_prepared_are_distinct(self):
        records = [
            self.record(10, XACT_RMGR_ID, XLOG_XACT_COMMIT),
            self.record(11, XACT_RMGR_ID, XLOG_XACT_ABORT),
            self.record(12, XACT_RMGR_ID, XLOG_XACT_COMMIT_PREPARED),
        ]
        result = transaction_outcomes(records)
        self.assertEqual(result["committed_xids"], [10])
        self.assertEqual(result["aborted_xids"], [11])
        self.assertEqual(result["prepared_xids"], [12])

    def test_conflicting_outcome_is_excluded(self):
        records = [
            self.record(10, XACT_RMGR_ID, XLOG_XACT_COMMIT),
            self.record(10, XACT_RMGR_ID, XLOG_XACT_ABORT),
        ]
        result = transaction_outcomes(records)
        self.assertEqual(result["committed_xids"], [])
        self.assertEqual(result["conflicting_xids"], [10])

    def test_heap_row_xid_without_commit_is_not_admitted(self):
        heap = self.record(21, 10, 0x00)
        commit = self.record(22, XACT_RMGR_ID, XLOG_XACT_COMMIT)
        outcomes = transaction_outcomes([heap, commit])
        self.assertEqual(outcomes["committed_xids"], [22])

    def test_committed_filter_reports_excluded_records(self):
        # Empty table map is valid: the test asserts gating, not row decoding.
        heap = self.record(21, 10, 0x00)
        commit = self.record(22, XACT_RMGR_ID, XLOG_XACT_COMMIT)
        ops, report = collect_committed_ops([heap, commit], {})
        self.assertEqual(ops, [])
        self.assertEqual(report["eligible_record_count"], 1)
        self.assertEqual(report["excluded_record_count"], 1)
        self.assertEqual(report["recovery_scope"], "committed_xids_only")


if __name__ == "__main__":
    unittest.main()
