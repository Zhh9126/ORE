import unittest

from pgrec.wal import WalRecord
from pgrec.wal_transactions import (
    transaction_outcomes, collect_committed_ops,
    XACT_RMGR_ID, XLOG_XACT_COMMIT, XLOG_XACT_ABORT,
    XLOG_XACT_COMMIT_PREPARED, XLOG_XACT_ABORT_PREPARED,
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
            self.record(13, XACT_RMGR_ID, XLOG_XACT_ABORT_PREPARED),
        ]
        result = transaction_outcomes(records)
        self.assertEqual(result["committed_xids"], [10, 12])
        self.assertEqual(result["aborted_xids"], [11, 13])
        self.assertEqual(result["prepared_xids"], [])

    def test_prepared_transaction_is_resolved_by_commit_prepared(self):
        prepare = self.record(40, XACT_RMGR_ID, 0x50)
        commit = self.record(40, XACT_RMGR_ID, XLOG_XACT_COMMIT_PREPARED)
        result = transaction_outcomes([prepare, commit])
        self.assertEqual(result["committed_xids"], [40])
        self.assertEqual(result["prepared_xids"], [])

    def test_assignment_main_data_block_marker_is_stripped(self):
        import struct
        assignment = self.record(50, XACT_RMGR_ID, 0x40)
        payload = struct.pack("<II", 50, 1) + struct.pack("<I", 51)
        assignment.main_data = bytes((255, len(payload))) + payload
        commit = self.record(50, XACT_RMGR_ID, XLOG_XACT_COMMIT)
        result = transaction_outcomes([assignment, commit])
        self.assertEqual(result["committed_xids"], [50, 51])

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
        self.assertEqual(outcomes["unresolved_xids"], [21])

    def test_assigned_subtransaction_inherits_top_level_commit(self):
        import struct
        assignment = self.record(30, XACT_RMGR_ID, 0x40)
        assignment.main_data = struct.pack("<II", 30, 2) + struct.pack("<II", 31, 32)
        commit = self.record(30, XACT_RMGR_ID, XLOG_XACT_COMMIT)
        result = transaction_outcomes([assignment, commit])
        self.assertEqual(result["committed_xids"], [30, 31, 32])
        self.assertEqual(result["assigned_subxids"], [31, 32])

    def test_interleaved_xids_are_written_as_atomic_groups(self):
        import os
        import tempfile
        from pgrec.redo import write_sql_redo
        ops = [
            {"xid": 1, "lsn": 10, "qname": "public.t", "op": "INSERT", "values": {"id": 1}},
            {"xid": 2, "lsn": 11, "qname": "public.t", "op": "INSERT", "values": {"id": 2}},
            {"xid": 1, "lsn": 12, "qname": "public.t", "op": "INSERT", "values": {"id": 3}},
        ]
        with tempfile.TemporaryDirectory() as root:
            path = os.path.join(root, "redo.sql")
            count = write_sql_redo(path, ops)
            with open(path, encoding="utf-8") as fh:
                sql = fh.read()
        self.assertEqual(count, 3)
        self.assertEqual(sql.count("BEGIN;"), 2)
        self.assertEqual(sql.count("COMMIT;"), 2)
        tx1 = sql.split("-- xid=1", 1)[1].split("-- xid=2", 1)[0]
        self.assertIn("id) VALUES (1)", tx1)
        self.assertIn("id) VALUES (3)", tx1)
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
