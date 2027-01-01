import struct
import tempfile
import unittest
from pathlib import Path

from pgrec.catalog import Column
from pgrec.redo import TableSpec, incomplete_redo_xids
from pgrec.wal import WalRecord
from pgrec.wal_transactions import collect_committed_ops
from test_kes_pages import _kes_page
from test_kes_old_image import NODE


def chunk(seq, content):
    data = struct.pack("<III", 71, seq, (len(content)+4)<<2) + content
    return struct.pack("<III6sHHBx", 11, 0, 0, bytes(6), 3, 2, 24) + data


class ToastWAL(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)/"905"
        self.path.write_bytes(_kes_page([(chunk(0, b"a"*60), False)]))
        self.tail = self.path.with_suffix(".1")
        self.tail.write_bytes(_kes_page([(chunk(1, b"xyz"), False)], swap_itemid=True))

    def recover(self, oid=8014, relation=700, delete=False, packed=False, abort=False):
        spec = TableSpec(NODE, "public.docs", [Column("v", oid, -1, 1)],
                         toast_path=self.path, toast_oid=700)
        pointer = struct.pack("<BBIIII", 1, 18, 67, 63, 71, relation)
        row = struct.pack("<IIIHHHHHBx", 11 if delete else 42, 42 if delete else 0,
                          0, 0, 7, 1, 1, 6, 24) + pointer
        rec = WalRecord(100, 42, 13, 16 if delete else 0)
        rec.main_data = struct.pack("<IHBB", 42, 1, 0, 0) if delete else b"\1\0\0"
        block = dict(id=0, fork=0, rnode=NODE, blkno=7)
        if packed:
            block["data"] = row[18:]
        else:
            block["fpi"] = _kes_page([(row, False)])
        rec.blocks = [block]
        end = WalRecord(200, 42, 1, 32 if abort else 0)
        end.main_data = bytes([255, 8])+bytes(8)
        return collect_committed_ops([rec, end], {NODE: spec}, kes=True)[0]

    def test_split_clob_and_nclob(self):
        for oid in (8014, 8015):
            for packed in (False, True):
                row, = self.recover(oid, packed=packed)
                self.assertEqual(row["values"], {"v": "a"*60+"xyz"})

    def test_deleted_blob(self):
        row, = self.recover(8013, delete=True)
        self.assertEqual(row["values"]["v"], "\\x"+(b"a"*60+b"xyz").hex())

    def test_wrong_relation(self):
        self.assertEqual(incomplete_redo_xids(self.recover(relation=905)), {42})

    def test_gap(self):
        self.tail.unlink()
        self.assertEqual(incomplete_redo_xids(self.recover()), {42})

    def test_conflicting_chunks(self):
        self.tail.write_bytes(_kes_page([(chunk(0,b"b"*60), False),(chunk(1,b"xyz"),False)]))
        self.assertEqual(incomplete_redo_xids(self.recover()), {42})

    def test_invalid_utf8(self):
        self.tail.write_bytes(_kes_page([(chunk(1,b"xy\xff"),False)]))
        self.assertEqual(incomplete_redo_xids(self.recover()), {42})

    def test_abort(self):
        self.assertEqual(self.recover(abort=True), [])

    def test_identical_duplicate_wal_chunks_do_not_consume_unique_budget(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        from pgrec.redo import _CommittedToast
        spec = TableSpec(NODE, "public.docs", [Column("v", 8014, -1, 1)],
                         toast_oid=700, toast_node=(1663, 100, 905))
        wal = _CommittedToast({NODE: spec}, {42: 42}, {42: 1000})
        rec = SimpleNamespace(lsn=100, xid=42, rmid=13, op=0)
        block = dict(rnode=(1663, 100, 905))
        payload = b"a" * (1 << 20)
        row = dict(values=dict(value_id=71, seq=0, data="\\\\x" + payload.hex()))
        with patch("pgrec.redo.collect_ops", return_value=[row]):
            for _ in range(65):
                self.assertTrue(wal.feed(rec, block))
        scope = (42, (0, 100, 905))
        self.assertEqual(wal.used, len(payload))
        self.assertNotIn(scope, wal.invalid)
        self.assertEqual(wal.parts[(scope, 71)][0], payload)
