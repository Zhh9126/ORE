import unittest

from mysqlrec.binlog_transactions import build_committed_undo, group_transactions
from mysqlrec.binlog import GTID_LOG_EVENT, XID_EVENT, QUERY_EVENT


class Event:
    def __init__(self, code, *, kind="", rows=(), statement="", xid=None,
                 pos=0, timestamp=0, columns=("id",), table="`db`.`t`", schema="db",
                 decode_error=None, integrity_error=None, gtid=None, type_name=""):
        self.type_code = code
        self.kind = kind
        self.rows = list(rows)
        self.statement = statement
        self.xid = xid
        self.start_pos = pos
        self.timestamp = timestamp
        self.end_pos = pos + 10
        self.columns = list(columns)
        self.table = table
        self.schema = schema
        self.when = "2026-12-26 00:00:00"
        self.server_id = 1
        self.decode_error = decode_error
        self.integrity_error = integrity_error
        self.gtid = gtid
        self.type_name = type_name

    def is_row_event(self):
        return self.kind in ("insert", "update", "delete")


class MySQLTransactionRecoveryTests(unittest.TestCase):
    def test_only_xid_committed_transaction_is_admitted(self):
        events = [
            Event(GTID_LOG_EVENT, pos=4, gtid="sid:1"),
            Event(0x20, kind="delete", rows=[([7], None)], pos=20),
            Event(XID_EVENT, xid=100, pos=40),
            Event(GTID_LOG_EVENT, pos=60, gtid="sid:2"),
            Event(0x20, kind="delete", rows=[([8], None)], pos=80),
        ]
        result = group_transactions(events)
        self.assertEqual(len(result["committed"]), 1)
        self.assertEqual(result["committed"][0].xid, 100)
        self.assertEqual(len(result["rejected"]), 1)
        self.assertIn("end of input", result["rejected"][0].reason)

    def test_explicit_rollback_is_never_recovered(self):
        events = [
            Event(GTID_LOG_EVENT, pos=4),
            Event(0x20, kind="delete", rows=[([7], None)], pos=20),
            Event(QUERY_EVENT, statement="ROLLBACK", pos=40),
        ]
        result = group_transactions(events)
        self.assertEqual(result["committed"], [])
        self.assertEqual(result["rejected"][0].reason,
                         "transaction explicitly rolled back")

    def test_decode_error_quarantines_entire_transaction(self):
        events = [
            Event(GTID_LOG_EVENT, pos=4),
            Event(0x20, kind="delete", rows=[([7], None)], pos=20),
            Event(0x20, kind="delete", rows=[([8], None)], pos=30,
                  decode_error="bad row image"),
            Event(XID_EVENT, xid=1, pos=40),
        ]
        result = group_transactions(events)
        self.assertEqual(result["committed"], [])
        self.assertIn("integrity failure", result["rejected"][0].reason)

    def test_decode_error_blocks_rows_until_next_explicit_boundary(self):
        events = [
            Event(GTID_LOG_EVENT, pos=4, gtid="tx-bad"),
            Event(0x20, kind="delete", rows=[([7], None)], pos=20),
            Event(0x20, kind="delete", rows=[([8], None)], pos=30,
                  decode_error="truncated row image"),
            Event(XID_EVENT, xid=1, pos=40),
            Event(0x20, kind="delete", rows=[([9], None)], pos=50),
            Event(XID_EVENT, xid=2, pos=60),
            Event(GTID_LOG_EVENT, pos=70, gtid="tx-good"),
            Event(0x20, kind="delete", rows=[([10], None)], pos=80),
            Event(XID_EVENT, xid=3, pos=90),
        ]
        result = group_transactions(events)
        self.assertEqual([tx.xid for tx in result["committed"]], [3])
        self.assertEqual(len(result["rejected"]), 1)
        self.assertTrue(result["stream_warnings"])

    def test_crc_failure_quarantines_transaction(self):
        events = [
            Event(GTID_LOG_EVENT, pos=4, gtid="tx-crc"),
            Event(0x20, kind="delete", rows=[([7], None)], pos=20,
                  integrity_error="CRC mismatch at position 20"),
            Event(XID_EVENT, xid=9, pos=40),
        ]
        result = group_transactions(events)
        self.assertEqual(result["committed"], [])
        self.assertEqual(len(result["rejected"]), 1)
        self.assertIn("CRC mismatch", result["rejected"][0].reason)

    def test_recovery_window_filters_by_commit_time_not_row_time(self):
        events = [
            Event(GTID_LOG_EVENT, pos=4, timestamp=80, gtid="old"),
            Event(0x20, kind="delete", rows=[([1], None)], pos=20, timestamp=90),
            Event(XID_EVENT, xid=1, pos=40, timestamp=95),
            Event(GTID_LOG_EVENT, pos=60, timestamp=110, gtid="new"),
            Event(0x20, kind="delete", rows=[([2], None)], pos=80, timestamp=120),
            Event(XID_EVENT, xid=2, pos=100, timestamp=130),
        ]
        result = build_committed_undo(events, table="t", schema="db",
                                      since_timestamp=100)
        self.assertEqual(result["summary"]["executable_transactions"], 1)
        self.assertEqual(result["executable_transactions"][0]["xid"], 2)
        self.assertEqual(result["executable_transactions"][0]["commit_timestamp"], 130)

    def test_undo_is_strict_and_wrapped_per_transaction(self):
        events = [
            Event(GTID_LOG_EVENT, pos=4, gtid="tx1"),
            Event(0x20, kind="delete", rows=[([7], None)], pos=20),
            Event(XID_EVENT, xid=9, pos=40),
        ]
        result = build_committed_undo(events, table="t", schema="db")
        self.assertEqual(result["summary"]["executable_transactions"], 1)
        sql = "\n".join(result["sql"])
        self.assertIn("START TRANSACTION;", sql)
        self.assertIn("INSERT INTO", sql)
        self.assertNotIn("INSERT IGNORE", sql)
        self.assertTrue(result["isolated_target_required"])

    def test_minimal_row_image_is_quarantined_even_when_values_array_is_wide(self):
        event = Event(0x20, kind="delete", rows=[([7, None], None)], pos=20,
                      columns=("id", "name"))
        event.column_types = [3, 15]
        event.row_presence = [([True, False], [])]
        events = [Event(GTID_LOG_EVENT, pos=4), event,
                  Event(XID_EVENT, xid=11, pos=40)]
        result = build_committed_undo(events, table="t", schema="db")
        self.assertEqual(result["summary"]["executable_transactions"], 0)
        self.assertIn("partial before image",
                      result["rejected_transactions"][0]["reason"])

    def test_missing_column_identity_quarantines_transaction(self):
        events = [
            Event(GTID_LOG_EVENT, pos=4),
            Event(0x20, kind="delete", rows=[([7], None)], pos=20,
                  columns=()),
            Event(XID_EVENT, xid=9, pos=40),
        ]
        result = build_committed_undo(events, table="t", schema="db")
        self.assertEqual(result["summary"]["executable_transactions"], 0)
        self.assertEqual(result["summary"]["rejected_transactions"], 1)


if __name__ == "__main__":
    unittest.main()
