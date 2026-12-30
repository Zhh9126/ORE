import sqlite3
import struct
import tempfile
import unittest
from pathlib import Path

from pgrec.wal import WalError, WalRecord
from pgrec.wal_integrity import crc32c
from pgrec.wal_row_replay import ReplayConflict, stage_records, stage_segments
if __package__:
    from .test_pg_redo import SPEC, _mk_insert, _mk_hot_update, _mk_delete
else:
    from test_pg_redo import SPEC, _mk_insert, _mk_hot_update, _mk_delete


def finish(xid, lsn, abort=False, child=None):
    rec = WalRecord(lsn, xid, 1, 0x20 if abort else 0)
    payload = bytes(8)
    if child:
        rec.info |= 128
        payload += struct.pack("<III", 2, 1, child)
    rec.main_data = bytes([255, len(payload)]) + payload
    rec.end_lsn = lsn + 8
    return rec


def segment():
    image = bytearray(1 << 20)
    for off in range(0, len(image), 8192):
        struct.pack_into("<HHIQI", image, off, 0xD113, 2 if not off else 0, 1, off, 0)
    struct.pack_into("<QII", image, 24, 77, len(image), 8192)
    rec = _mk_insert(1, 7, b"alice")
    data = rec.blocks[0]["data"]
    ref = struct.pack("<BBHIIII", 0, 32, len(data), 1663, 100, 500, 0)
    pos, prev = 40, 0
    for rm, body in [(10, ref + bytes([255, 3]) + data + rec.main_data),
                     (1, finish(5, 0).main_data)]:
        hdr = struct.pack("<IIQBBH", 24 + len(body), 5, prev, 0, rm, 0)
        raw = hdr + struct.pack("<I", crc32c(body, hdr)) + body
        image[pos:pos+len(raw)] = raw
        prev, pos = pos, pos + ((len(raw)+7) & ~7)
    return image


class StageTests(unittest.TestCase):
    def args(self, rows=()):
        node = SPEC.rnode
        return {node: SPEC}, {node: rows}, {node: ("id",)}, lambda: sqlite3.connect(":memory:")

    def read(self, ctx):
        with ctx as (db, names, report):
            return db.execute("SELECT * FROM " + names[SPEC.rnode] + " ORDER BY c0").fetchall(), report

    def test_verified_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "000000010000000000000000"
            raw = segment()
            path.write_bytes(raw)
            rows, report = self.read(stage_segments([str(path)], *self.args()))
            self.assertEqual(rows, [(7, "alice")])
            self.assertEqual(report["verified_operations"], 1)
            self.assertEqual(path.read_bytes(), raw)
            raw[81] ^= 1
            path.write_bytes(raw)
            with self.assertRaises(WalError):
                self.read(stage_segments([str(path)], *self.args()))

    def test_end_and_abort(self):
        records = [_mk_insert(1, 1, b"a"), finish(5, 110),
                   _mk_insert(2, 2, b"b", 6, 125), finish(6, 140, True)]
        for end, expected in [(117, []), (118, [(1, "a")]), (0, [(1, "a")])]:
            self.assertEqual(self.read(stage_records(records, *self.args(), end_lsn=end))[0], expected)

    def test_commit_order_and_child(self):
        records = [_mk_insert(1, 1, b"a", 7), _mk_insert(2, 2, b"b", 6, 110),
                   finish(6, 120), finish(5, 130, child=7)]
        rows, report = self.read(stage_records(records, *self.args()))
        self.assertEqual(rows, [(1, "a"), (2, "b")])
        self.assertEqual(report["applied_xids"], [6, 5])

    def test_hot_and_delete(self):
        records = [_mk_insert(1, 1, b"zhang"), finish(5, 110),
                   _mk_hot_update(1, 3, 4, b"\x0bzhaX"), finish(6, 170)]
        self.assertEqual(self.read(stage_records(records, *self.args()))[0], [(1, "zhaX")])
        records += [_mk_delete(3, xid=7), finish(7, 220)]
        self.assertEqual(self.read(stage_records(records, *self.args()))[0], [])

    def test_late_collision_rolls_back(self):
        statements = []
        db = sqlite3.connect(":memory:")
        db.set_trace_callback(statements.append)
        records = [_mk_insert(1, 1, b"a"), _mk_insert(2, 2, b"b", 5, 110), finish(5, 120)]
        with self.assertRaises(sqlite3.IntegrityError):
            self.read(stage_records(records, *self.args([(2, "existing")])[:3], lambda: db))
        self.assertIn("ROLLBACK", statements)

    def test_missing_old_image(self):
        with self.assertRaises(ReplayConflict):
            self.read(stage_records([_mk_delete(1), finish(6, 220)], *self.args()))

    def test_manifest_identity(self):
        import hashlib
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "000000010000000000000000"
            raw = segment()
            path.write_bytes(raw)
            manifest = dict(system_id=77, timeline=1, start=0, stop=len(raw),
                            segment_size=len(raw), sha256=[hashlib.sha256(raw).hexdigest()])
            ctx = stage_segments([str(path)], *self.args(), manifest=manifest)
            self.assertEqual(self.read(ctx)[0], [(7, "alice")])
            manifest["system_id"] = 78
            with self.assertRaises(WalError):
                stage_segments([str(path)], *self.args(), manifest=manifest)

    def test_missing_relation(self):
        row = _mk_insert(1, 1, b"a")
        row.blocks.clear()
        with self.assertRaisesRegex(ReplayConflict, "relation identity"):
            self.read(stage_records([row, finish(5, 110)], *self.args()))
