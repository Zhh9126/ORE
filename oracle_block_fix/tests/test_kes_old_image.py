import struct
import unittest

from pgrec.catalog import Column
from pgrec.redo import TableSpec, collect_ops
from pgrec.wal import WalRecord
from pgrec.wal_transactions import collect_committed_ops
from pgrec.kes_segments import _Versions

NODE = (1663, 100, 500)
TABLES = {NODE: TableSpec(NODE, "public.test", [Column("id", 23, 4, 1)])}


def change(update=False, swapped=True, xmax=42, mask=0, next_slot=None, separate=False):
    rec = WalRecord(100, 42, 13, 0x20 if update else 0x10)
    rec.main_data = struct.pack("<IHBB", 42, 1, 0, 0)
    if update:
        rec.main_data += struct.pack("<IH", 0, 2)
    page = bytearray(8192)
    struct.pack_into("<5H", page, 40, 0, 64, 8000, 8192, 0x2005)
    for i in range(2):
        off = 8000 + i*32
        link = (next_slot or (2 if update else 1)) if not i else 2
        struct.pack_into("<IIIHHHHHBxi", page, off, 42 if update and i else 11, 0 if i else xmax,
                         0, 0, 7, link, 1, 0 if i else mask, 24, 88+i)
        parts = (28, off | 0x8000) if swapped else (off | 0x8000, 57)
        struct.pack_into("<HH", page, 56+i*4, *parts)
    rec.blocks = [dict(id=0, fork=0, rnode=NODE, blkno=7, fpi=bytes(page))]
    if separate:
        rec.blocks.append(dict(rec.blocks[0], id=1, blkno=6))
    return rec


class OldImage(unittest.TestCase):
    def test_delete_both_layouts(self):
        for swapped in (True, False):
            op, = collect_ops([change(swapped=swapped)], TABLES, kes=True)
            self.assertEqual(op["values"], {"id": 88})
            self.assertTrue(op["match_single"])

    def test_update(self):
        for separate in (False, True):
            op, = collect_ops([change(True, separate=separate)], TABLES, kes=True)
            self.assertEqual(op["where"], {"id": 88})
            self.assertEqual(op["values"], {"id": 89})

    def test_fpi_only_predecessor_is_retained_for_heap_repair(self):
        for separate,old_block in ((False,7),(True,6)):
            sink = _Versions([dict(rnode=NODE,block=old_block),
                              dict(rnode=NODE,block=7)])
            ops = collect_ops([change(True,separate=separate)], TABLES,
                              kes=True, kes_version_sink=sink)
            self.assertEqual(ops[0]["where"], {"id":88})
            saved = sink.rows[(100,42,NODE,old_block)]
            old, = [item for item in saved if item[1] == "UPDATE_OLD"]
            self.assertEqual(old[0][0], [1])
            self.assertEqual(old[2], 11)
            self.assertTrue(old[0][1][0])

    def test_fpi_only_delete_predecessor_is_retained_for_heap_repair(self):
        sink = _Versions([dict(rnode=NODE,block=7)])
        ops = collect_ops([change(False)], TABLES, kes=True,
                          kes_version_sink=sink)
        self.assertEqual(ops[0]["op"], "DELETE")
        old, = [item for item in sink.rows[(100,42,NODE,7)]
                if item[1] == "DELETE_OLD"]
        self.assertEqual(old[0][0], [1])
        self.assertEqual(old[2], 11)

    def test_unrelated_or_locked(self):
        for args in (dict(xmax=41), dict(mask=0x800), dict(mask=0x80),
                     dict(mask=0x1000), dict(next_slot=2)):
            op, = collect_ops([change(**args)], TABLES, kes=True)
            self.assertIsNone(op["values"])

    def test_wrong_update_chain(self):
        op, = collect_ops([change(True, next_slot=1)], TABLES, kes=True)
        self.assertIsNone(op["where"])

    def test_commit_gate(self):
        for code in (0, 32):
            finish = WalRecord(200, 42, 1, code)
            finish.main_data = bytes([255, 8])+bytes(8)
            ops, _ = collect_committed_ops([change(), finish], TABLES, kes=True)
            self.assertEqual(len(ops), int(code == 0))
