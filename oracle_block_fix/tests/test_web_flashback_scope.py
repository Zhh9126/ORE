"""Exercise the managed-instance Web generator without a live server."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from core.constants import ObfError
from mysqlrec.binlog import GTID_LOG_EVENT, QUERY_EVENT, XID_EVENT
from web.api import ApiHandler

if __package__:
    from .test_mysql_transaction_recovery import Event
else:
    from test_mysql_transaction_recovery import Event


class ManagedFlashback(unittest.TestCase):
    def generate(self, events, error=None):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        (root / 'bin.1').touch()
        api = ApiHandler.__new__(ApiHandler)
        with patch.object(api, '_instance', return_value={'binlogdir': str(root)}), \
                patch('mysqlrec.binlog.BinlogReader') as reader, \
                patch('core.recovery_store.new_run_dir', return_value=str(root)):
            reader.return_value.events.return_value = iter(events)
            reader.return_value.framing_error = error
            return api.handle_online_mysql_flash({'log': ['bin.1'], 'table': ['t'], 'schema': ['db']})

    def test_rollback_and_open_tail(self):
        report = self.generate([
            Event(GTID_LOG_EVENT, pos=4), Event(32, kind='delete', rows=[([7], None)], pos=20),
            Event(XID_EVENT, xid=1, pos=40),
            Event(GTID_LOG_EVENT, pos=60), Event(32, kind='delete', rows=[([8], None)], pos=80),
            Event(QUERY_EVENT, statement='ROLLBACK', pos=100),
            Event(GTID_LOG_EVENT, pos=120), Event(32, kind='delete', rows=[([9], None)], pos=140)])
        inserts = [s for s in Path(report['out']).read_text(encoding='utf8').splitlines()
                   if s.startswith('INSERT')]
        self.assertEqual(report["total"], 1)
        self.assertEqual(len(inserts), 1)
        self.assertIn('(7)', inserts[0])
        self.assertEqual(report['summary']['rejected_transactions'], 2)

    def test_damaged_frame_not_published(self):
        with self.assertRaises(ObfError):
            self.generate([Event(GTID_LOG_EVENT, pos=4),
                           Event(32, kind='delete', rows=[([7], None)], pos=20),
                           Event(XID_EVENT, xid=1, pos=40)], 'broken frame')

    def test_partial_image_not_published(self):
        row = Event(32, kind='delete', rows=[([None], None)], pos=20)
        row.row_presence = [([False], None)]
        with self.assertRaises(ObfError):
            self.generate([Event(GTID_LOG_EVENT, pos=4), row, Event(XID_EVENT, xid=1, pos=40)])
