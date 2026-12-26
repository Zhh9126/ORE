import unittest

from mysqlrec.binlog_transactions import build_committed_undo, group_transactions
from mysqlrec.binlog import GTID_LOG_EVENT, XID_EVENT, QUERY_EVENT


class Event:
    def __init__(self, code, *, kind="", rows=(), statement="", xid=None,
                 pos=0, columns=("id",), table="`db`.`t`", schema="db",
                 decode_error=None, gtid=None, type_name=""):
        self.type_code = code
        self.kind = kind
        self.rows = list(rows)
        self.statement = statement
        self.xid = xid
        self.start_pos = pos
        self.end_pos = pos + 10
        self.columns = list(columns)
        self.table = table
        self.schema = schema
        self.when = "2026-12-26 00:00:00"
        self.server_id = 1
        self.decode_error = decode_error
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
        self.assertIn("decode failure", result["rejected"][0].reason)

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
