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


def history(commit=80, abort=False, creator=41, update=False, omit=False, late=False, path=None):
    spec = TableSpec(NODE,"public.docs",[Column("v",8014,-1,1)],
                     toast_path=path,toast_oid=700,toast_node=(0,100,905))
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
    def test_wal_proves_asymmetric_snapshot_chunks(self):
        import tempfile
        from pathlib import Path
        from test_kes_toast_wal import chunk
        def part(xmax,seq,value):
            return (struct.pack("<II",41,xmax)+chunk(seq,value)[8:],False)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)/"905"
            for xmax in (0,42):
                common = [part(0,1,b"val"),part(42,1,b"val")]
                path.write_bytes(_kes_page(common+[part(xmax,0,b"old")]))
                self.assertEqual(history(omit=True,path=path)[0]["values"],{"v":"oldval"})
                path.write_bytes(_kes_page(common+[part(xmax,0,b"BAD")]))
                self.assertEqual(incomplete_redo_xids(history(omit=True,path=path)),{42})
                path.write_bytes(_kes_page([part(xmax,1,b"val"),part(42-xmax,0,b"old")]))
                self.assertEqual(incomplete_redo_xids(history(omit=True,path=path)),{42})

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

    def test_dead_snapshot_supplies_missing_wal_chunk(self):
        import tempfile
        from pathlib import Path
        from test_kes_toast_wal import chunk
        def part(xmin,xmax,payload):
            return (struct.pack("<II",xmin,xmax)+chunk(1,payload)[8:],False)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)/"905"
            for swapped in (False,True):
                path.write_bytes(_kes_page([part(41,42,b"val"),part(49,0,b"BAD")],
                                           swap_itemid=swapped))
                self.assertEqual(history(omit=True,path=path)[0]["values"], {"v":"oldval"})
                path.write_bytes(_kes_page([part(41,42,b"val")],swap_itemid=swapped))
                self.assertEqual(incomplete_redo_xids(history(omit=True,path=path,abort=True)),{42})
                for foreign in (part(41,43,b"val"),part(49,42,b"val"),part(49,0,b"BAD")):
                    path.write_bytes(_kes_page([foreign],swap_itemid=swapped))
                    self.assertEqual(incomplete_redo_xids(history(omit=True,path=path)),{42})

    def test_dead_snapshot_conflicts_with_wal(self):
        import tempfile
        from pathlib import Path
        from test_kes_toast_wal import chunk
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)/"905"
            raw = struct.pack("<II",41,42)+chunk(1,b"BAD")[8:]
            path.write_bytes(_kes_page([(raw,False)]))
            self.assertEqual(incomplete_redo_xids(history(path=path)),{42})

    def test_corresponding_live_and_deleted_versions(self):
        from pgrec.recover import ToastStore, _missing_indices
        import hashlib
        self.assertEqual(_missing_indices([0, 2**31]), list(range(1,65)))
        store = ToastStore(None, 700, history=True)
        part = (None, 0, 3, hashlib.sha256(b"val").digest())
        store.chunks = {(71,41,x): {0: part} for x in (0,42)}
        def read():
            return store.fetch(7,3,71,700,version=(41,42),wal_chunks={0:b"val"})
        self.assertEqual(read(), b"val")
        store.chunks[71,41,0][0] = (None,0,3,b"bad")
        with self.assertRaisesRegex(Exception, "ambiguous historical"):
            read()
