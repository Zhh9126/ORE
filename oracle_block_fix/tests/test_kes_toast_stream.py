import struct
import tempfile
import unittest
from pathlib import Path

from pgrec.catalog import Column
from pgrec.redo import TableSpec, incomplete_redo_xids
from pgrec.wal import WalRecord
from pgrec.wal_transactions import collect_committed_ops
from test_kes_old_image import NODE
from test_kes_pages import _kes_page
from test_kes_toast_wal import chunk


def piece(seq, data, lsn=50, xid=42, node=905, image=False):
    rec = WalRecord(lsn, xid, 13, 0)
    rec.main_data = b"\1\0\0"
    block = dict(id=0, fork=0, rnode=(1663,100,node), blkno=7)
    raw = bytearray(chunk(seq, data))
    if image:
        struct.pack_into("<I", raw, 0, xid)
        struct.pack_into("<HHH", raw, 12, 0, 7, 1)
        block["fpi"] = _kes_page([(raw, False)])
    else:
        block["data"] = bytes(raw[18:])
    rec.blocks = [block]
    return rec


class Stream(unittest.TestCase):
    def decode(self, chunks, path=None, abort=False):
        spec = TableSpec(NODE, "public.docs", [Column("v",8014,-1,1)],
                         toast_oid=700, toast_node=(0,100,905), toast_path=path)
        rec = WalRecord(100,42,13,0)
        rec.main_data = b"\1\0\0"
        payload = struct.pack("<HHBxBBIIII",1,6,24,1,18,10,6,71,700)
        rec.blocks = [dict(id=0,fork=0,rnode=NODE,blkno=4,data=payload)]
        end = WalRecord(200,42,1,32 if abort else 0)
        end.main_data = bytes([255,8])+bytes(8)
        rows, _ = collect_committed_ops([rec,*chunks,end], {NODE:spec}, kes=True)
        return rows

    def test_wal_only(self):
        rows = self.decode([piece(1,b"def",60),piece(0,b"abc",image=True)])
        self.assertEqual([r["values"] for r in rows], [{"v":"abcdef"}])

    def test_no_future_or_foreign_chunks(self):
        for other in (piece(1,b"def",110),piece(1,b"def",xid=43),piece(1,b"def",node=906)):
            self.assertEqual(incomplete_redo_xids(self.decode([piece(0,b"abc"),other])),{42})

    def test_snapshot_gap(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"905"
            path.write_bytes(_kes_page([(chunk(0,b"abc"),False)]))
            self.assertEqual(self.decode([piece(1,b"def")],path)[0]["values"], {"v":"abcdef"})
            self.assertEqual(incomplete_redo_xids(self.decode([piece(0,b"xyz"),piece(1,b"def",60)],path)),{42})

    def test_conflicting_sequence(self):
        rows = self.decode([piece(0,b"abcdef"),piece(0,b"ABCDEF",60)])
        self.assertEqual(incomplete_redo_xids(rows),{42})

    def test_abort(self):
        self.assertEqual(self.decode([piece(0,b"abcdef")],abort=True),[])

    def test_gap(self):
        self.assertEqual(incomplete_redo_xids(self.decode([piece(1,b"abcdef")])),{42})

    def test_missing_toast_segment_is_reported_with_chunk_gap(self):
        from pgrec.recover import ToastStore
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"905"
            path.write_bytes(_kes_page([(chunk(0,b"abc"),False)]))
            Path(str(path)+".2").write_bytes(_kes_page([(chunk(2,b"ghi"),False)]))
            store = ToastStore(str(path), 700)
            self.assertEqual(store.segment_gaps, [1])
            with self.assertRaisesRegex(Exception, "missing chunk sequence"):
                store.fetch(13, 9, 71, 700)
