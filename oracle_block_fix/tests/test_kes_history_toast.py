import struct
import unittest
from pgrec.catalog import Column
from pgrec.redo import TableSpec, incomplete_redo_xids
from pgrec.wal import WalRecord
from pgrec.wal_transactions import collect_committed_ops
from test_kes_old_image import NODE
from test_kes_pages import _kes_page
from test_kes_toast_stream import piece


def finish(xid, lsn, abort=False):
    r = WalRecord(lsn,xid,1,32 if abort else 0)
    r.main_data = bytes([255,8])+bytes(8)
    return r


def history(commit=80, abort=False, creator=41, update=False, omit=False, late=False):
    spec = TableSpec(NODE,"public.docs",[Column("v",8014,-1,1)],
                     toast_oid=700,toast_node=(0,100,905))
    def version(xmin, xmax, slot):
        ptr = struct.pack("<BBIIII",1,18,10,6,71,700)
        return struct.pack("<IIIHHHHHBx",xmin,xmax,0,0,7,slot,1,6,24)+ptr
    rec = WalRecord(140,42,13,32 if update else 16)
    rec.main_data = struct.pack("<IHBB",42,1,0,0)
    rows = [(version(creator,42,2 if update else 1),False)]
    if update:
        rec.main_data += struct.pack("<IH",0,2)
        rows.append((version(42,0,2),False))
    rec.blocks = [dict(id=0,fork=0,rnode=NODE,blkno=7,fpi=_kes_page(rows))]
    records = [piece(0,b"old",40,41),finish(41,commit,abort),
               piece(0,b"newval",110,42),rec,finish(42,200)]
    if late:
        records.append(piece(2,b"late",90,41))
    if not omit:
        records.append(piece(1,b"val",50,41))
    return collect_committed_ops(records,{NODE:spec},kes=True,xid=42)[0]


class HistoryToast(unittest.TestCase):
    def test_delete(self):
        self.assertEqual(history()[0]["values"], {"v":"oldval"})

    def test_update(self):
        row, = history(update=True)
        self.assertEqual(row["where"], {"v":"oldval"})
        self.assertEqual(row["values"], {"v":"newval"})

    def test_no_future_commit(self):
        self.assertEqual(incomplete_redo_xids(history(commit=160)), {42})

    def test_aborted_or_unseen_creator(self):
        for options in (dict(abort=True),dict(creator=44)):
            self.assertEqual(incomplete_redo_xids(history(**options)), {42})

    def test_incomplete_creator(self):
        self.assertEqual(incomplete_redo_xids(history(omit=True)), {42})

    def test_disputed_creator_cannot_supply_history(self):
        for update in (True, False):
            self.assertEqual(incomplete_redo_xids(history(late=True, update=update)), {42})
