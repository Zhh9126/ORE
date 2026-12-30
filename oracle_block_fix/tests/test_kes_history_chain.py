import struct
import unittest

from pgrec.redo import collect_ops, incomplete_redo_xids
from pgrec.wal import WalRecord
from pgrec.wal_transactions import collect_committed_ops
from test_kes_old_image import change, TABLES


def deletion(value=89, creator=42, page=True):
    rec = change()
    rec.lsn = 180
    rec.xid = 43
    rec.main_data = struct.pack("<IHBB", 43, 2, 0, 0)
    block = rec.blocks[0]
    raw = bytearray(block.pop("fpi"))
    struct.pack_into("<II", raw, 8032, creator, 43)
    struct.pack_into("<i", raw, 8056, value)
    if page:
        block["fpi"] = bytes(raw)
    return rec


def finish(lsn, xid, abort=False):
    rec = WalRecord(lsn, xid, 1, 32 if abort else 0)
    rec.main_data = bytes([255, 8])+bytes(8)
    return rec


class History(unittest.TestCase):
    def test_cross_page_then_delete(self):
        for with_image in (True, False):
            ops, _ = collect_committed_ops([change(True, separate=True), finish(150, 42),
                                            deletion(page=with_image), finish(220, 43)],
                                           TABLES, kes=True)
            update, delete = ops
            self.assertEqual((update["old_block"], update["new_block"]), (6, 7))
            self.assertEqual(delete["old_slot"], update["new_slot"])
            self.assertEqual(delete["predecessor_lsn"], update["lsn"])
            self.assertEqual(delete["values"], {"id": 89})
            self.assertTrue(delete["match_single"])

    def test_cache_cannot_hide_conflict(self):
        for rec in (deletion(value=90), deletion(creator=41)):
            ops = collect_ops([change(True), rec], TABLES, kes=True)
            self.assertEqual(incomplete_redo_xids(ops), {43})
            self.assertIsNone(ops[-1]["values"])

    def test_aborted_update_does_not_seed_history(self):
        ops, _ = collect_committed_ops([change(True), finish(150, 42, True),
                                        deletion(page=False), finish(220, 43)], TABLES, kes=True)
        self.assertEqual(incomplete_redo_xids(ops), {43})

    def test_wrong_successor_transaction_or_ctid(self):
        for offset in (8032, 8046, 8048):
            rec = change(True)
            raw = bytearray(rec.blocks[0]["fpi"])
            raw[offset] ^= 1
            rec.blocks[0]["fpi"] = bytes(raw)
            row, = collect_ops([rec], TABLES, kes=True)
            self.assertIsNone(row["values"])
            self.assertIn("quarantine_reason", row)

    def test_wal_image_conflict(self):
        rec = change(True)
        rec.blocks[0]["data"] = struct.pack("<HHBxi", 1, 0, 24, 90)
        self.assertEqual(incomplete_redo_xids(collect_ops([rec], TABLES, kes=True)), {42})

    def test_cross_page_hot_and_duplicate_old_blocks(self):
        for hot in (True, False):
            rec = change(True, separate=True)
            if hot:
                rec.op = 0x40
            else:
                rec.blocks.append(rec.blocks[1])
            self.assertEqual(incomplete_redo_xids(collect_ops([rec], TABLES, kes=True)), {42})

    def test_second_update_uses_previous_successor(self):
        rec = change(True, separate=True)
        rec.lsn = 180
        rec.xid = 43
        rec.main_data = struct.pack("<IHBBIH", 43, 2, 0, 0, 0, 2)
        rec.blocks[1] = dict(rec.blocks[1], blkno=7, fpi=None)
        rec.blocks[0]["blkno"] = 8
        raw = bytearray(rec.blocks[0]["fpi"])
        struct.pack_into("<I", raw, 8032, 43)
        struct.pack_into("<H", raw, 8046, 8)
        struct.pack_into("<i", raw, 8056, 90)
        rec.blocks[0]["fpi"] = bytes(raw)
        first, second = collect_ops([change(True, separate=True), rec], TABLES, kes=True)
        self.assertEqual(second["predecessor_lsn"], first["lsn"])
        self.assertEqual(second["where"], {"id": 89})
        self.assertEqual(second["values"], {"id": 90})
