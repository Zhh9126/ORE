import struct
import unittest

from pgrec.redo import collect_ops, incomplete_redo_xids
from pgrec.wal import WalRecord
from pgrec.wal_transactions import collect_committed_ops
from test_kes_old_image import TABLES, change


def insert(swapped=False, single=False, init=False):
    block = change(swapped=swapped).blocks[0]
    raw = bytearray(block["fpi"])
    for i in range(2):
        struct.pack_into("<II", raw, 8000+i*32, 42, 0)
    block["fpi"] = bytes(raw)
    rec = WalRecord(100, 42, 13 if single else 12,
                    0 if single else (0xd0 if init else 0x50))
    rec.main_data = (struct.pack("<HB", 2, 0) if single else
                     struct.pack("<HH", 0, 2) + (b"" if init else struct.pack("<HH", 2, 1)))
    rec.blocks = [block]
    return rec


class InsertImages(unittest.TestCase):
    def test_both_security_page_layouts(self):
        for swapped in (False, True):
            rows = collect_ops([insert(swapped)], TABLES, kes=True)
            self.assertEqual([(r["source_slot"], r["values"]["id"]) for r in rows],
                             [(2, 89), (1, 88)])

    def test_init_page_order(self):
        rows = collect_ops([insert(init=True)], TABLES, kes=True)
        self.assertEqual([r["values"]["id"] for r in rows], [88, 89])

    def test_single_dual_evidence(self):
        rec = insert(single=True)
        block = rec.blocks[0]
        block["data"] = block["fpi"][8050:8060]
        row, = collect_ops([rec], TABLES, kes=True)
        self.assertEqual(row["values"], {"id": 89})
        block["data"] = block["data"][:-1]+b"x"
        self.assertEqual(incomplete_redo_xids(collect_ops([rec], TABLES, kes=True)), {42})

    def test_batch_rejects_invalid_second_member_without_partial_rows(self):
        for offset, fmt, value in [(8000,"I",41), (8004,"I",42), (8014,"H",8),
                                   (8016,"H",2), (8020,"H",4), (8020,"H",512),
                                   (56,"H",0x8000+8032)]:
            with self.subTest(offset=offset, value=value):
                rec = insert()
                raw = bytearray(rec.blocks[0]["fpi"])
                struct.pack_into("<"+fmt, raw, offset, value)
                rec.blocks[0]["fpi"] = bytes(raw)
                row, = collect_ops([rec], TABLES, kes=True)
                self.assertIsNone(row["values"])
                self.assertIn("quarantine_reason", row)

    def test_commit_and_abort(self):
        for code, count in [(0, 2), (32, 0)]:
            finish = WalRecord(200, 42, 1, code)
            finish.main_data = bytes([255, 8])+bytes(8)
            rows, _ = collect_committed_ops([insert(), finish], TABLES, kes=True)
            self.assertEqual(len(rows), count)

    def test_duplicate_offsets(self):
        rec = insert()
        rec.main_data = struct.pack("<4H", 0, 2, 1, 1)
        self.assertEqual(incomplete_redo_xids(collect_ops([rec], TABLES, kes=True)), {42})

    def test_conflict_quarantines_whole_committed_transaction(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from pgrec.redo import write_sql_redo
        bad = insert(single=True)
        bad.lsn = 120
        bad.blocks[0]["data"] = b"bad"
        finish = WalRecord(200, 42, 1, 0)
        finish.main_data = bytes([255, 8])+bytes(8)
        rows, _ = collect_committed_ops([insert(), bad, finish], TABLES, kes=True)
        self.assertEqual(len(rows), 3)
        with TemporaryDirectory() as tmp:
            dest = Path(tmp)/"redo.sql"
            self.assertEqual(write_sql_redo(str(dest), rows), 0)
            self.assertNotIn("INSERT INTO", dest.read_text())

    def test_batch_dual_evidence(self):
        rec = insert()
        block = rec.blocks[0]
        block["data"] = b"".join(struct.pack("<H", 5) + block["fpi"][p:p+10]
                                 for p in (8050, 8018))
        self.assertEqual(len(collect_ops([rec], TABLES, kes=True)), 2)
        block["data"] += b"x"
        row, = collect_ops([rec], TABLES, kes=True)
        self.assertIsNone(row["values"])
