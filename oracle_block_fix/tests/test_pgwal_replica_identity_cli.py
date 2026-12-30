"""Exercise PostgreSQL heap redo with synthetic, CRC-verified WAL."""
import contextlib
import io
import struct
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from cli.commands import CliRunner
from pgrec.catalog import Column
from pgrec.redo import TableSpec
from pgrec.wal_integrity import crc32c
from test_wal_segments import segment

NODE = (1663, 40960, 40966)


def record(xid, opcode, main, *, slot_block=None, data=b"", manager=10):
    ref = (struct.pack("<BBHIIII", 0, 0x20 if data else 0, len(data), *NODE, slot_block)
           if slot_block is not None else b"")
    body = ref + bytes([255, len(main)]) + data + main
    return struct.pack("<IIQBBHI", 24+len(body), xid, 0, opcode, manager, 0, 0) + body


def payload(value):
    return struct.pack("<HHBi", 1, 0, 23, value)


def insert(xid, value, slot=1, flags=0):
    return record(xid, 0, struct.pack("<HB", slot, flags), slot_block=0, data=payload(value))


def delete(xid, slot, old=None):
    return record(xid, 0x10, struct.pack("<IHBB", 0, slot, 0, 2 if old is not None else 0)
                  + (payload(old) if old is not None else b""), slot_block=0)


def update(xid, value, old=None, *, flags=0):
    if old is not None:
        flags |= 4
    return record(xid, 0x20, struct.pack("<IHBBIH", 0, 1, 0, flags, 0, 2)
                  + (payload(old) if old is not None else b""), slot_block=0, data=payload(value))


def finish(xid):
    return record(xid, 0, bytes(8), manager=1)


class ReplicaIdentityCliTests(unittest.TestCase):
    def export(self, records, code=0):
        wal = segment(0)
        pos, prev = 40, 0
        for value in records:
            raw = bytearray(value)
            struct.pack_into("<Q", raw, 8, prev)
            struct.pack_into("<I", raw, 20, crc32c(raw[24:], raw[:20]))
            wal[pos:pos+len(raw)] = raw
            prev, pos = pos, pos + ((len(raw)+7) & ~7)
        tables = {NODE: TableSpec(NODE, "public.recovered", [Column("id", 23, 4, 1)])}
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src, out = root / "000000010000000000000000", root / "replay.sql"
            src.write_bytes(wal)
            output = io.StringIO()
            with patch("pgrec.redo.table_map_from_catalog", return_value=tables), \
                    contextlib.redirect_stdout(output):
                rc = CliRunner(["pgwal", str(src), "--pgdata", tmp, "--db", str(NODE[1]),
                                "--format", "sql", "--out", str(out)]).run()
            self.assertEqual(rc, code, output.getvalue())
            self.assertEqual(src.read_bytes(), wal)
            return out.read_text()

    def test_delete_uses_logged_full_old_image_without_cached_predecessor(self):
        sql = self.export([delete(31, 1, 101), finish(31)])
        self.assertIn("DELETE FROM public.recovered WHERE (tableoid, ctid) IN", sql)
        self.assertIn("WHERE id IS NOT DISTINCT FROM 101 LIMIT 1 FOR UPDATE);", sql)

    def test_update_uses_logged_full_old_image_and_native_slot_offset(self):
        sql = self.export([update(31, 303, 101), finish(31), delete(32, 2), finish(32)])
        self.assertIn("UPDATE public.recovered SET id = 303 WHERE (tableoid, ctid) IN", sql)
        self.assertIn("WHERE id IS NOT DISTINCT FROM 101 LIMIT 1 FOR UPDATE);", sql)
        self.assertIn("DELETE FROM public.recovered WHERE (tableoid, ctid) IN", sql)
        self.assertIn("WHERE id IS NOT DISTINCT FROM 303 LIMIT 1 FOR UPDATE);", sql)

    def test_retired_slot_is_not_used_as_live_identity_after_update(self):
        sql = self.export([insert(31, 101), finish(31), update(32, 303), finish(32),
                           delete(33, 1), finish(33)], code=1)
        self.assertIn("QUARANTINED xid=33", sql)
        self.assertIn("SET id = 303", sql)
        self.assertNotIn("DELETE FROM", sql)

    def test_truncate_cannot_be_silently_omitted_from_executable_transaction(self):
        truncate = record(31, 0x30, struct.pack("<IIB3xI", NODE[1], 1, 0, NODE[2]))
        sql = self.export([insert(31, 101), truncate, finish(31),
                           insert(32, 707, 3), finish(32)], code=1)
        self.assertIn("QUARANTINED xid=31", sql)
        self.assertNotIn("VALUES (101);", sql)
        self.assertIn("VALUES (707);", sql)

    def test_speculative_tuple_needs_matching_heap_confirmation(self):
        confirmed = record(32, 0x50, struct.pack("<H", 2), slot_block=0)
        wrong_slot = record(31, 0x50, struct.pack("<H", 5), slot_block=0)
        sql = self.export([insert(31, 101, flags=4), wrong_slot, finish(31),
                           insert(32, 707, 2, flags=4), confirmed, finish(32)], code=1)
        self.assertIn("QUARANTINED xid=31", sql)
        self.assertNotIn("VALUES (101);", sql)
        self.assertIn("VALUES (707);", sql)

    def test_malformed_old_tuple_is_quarantined_without_crashing_export(self):
        old = struct.pack("<HHB", 1, 0, 23) + b"\x07"
        damaged = record(31, 0x10, struct.pack("<IHBB", 0, 1, 0, 2) + old, slot_block=0)
        sql = self.export([damaged, finish(31), insert(32, 707), finish(32)], code=1)
        self.assertIn("QUARANTINED xid=31", sql)
        self.assertIn("VALUES (707);", sql)

    def test_cancelled_speculative_insert_emits_no_insert_or_delete(self):
        cancel = record(31, 0x10, struct.pack("<IHBB", 0, 1, 0, 8), slot_block=0)
        sql = self.export([insert(31, 101, flags=4), cancel, insert(31, 707), finish(31)])
        self.assertNotIn("VALUES (101);", sql)
        self.assertNotIn("DELETE FROM", sql)
        self.assertIn("VALUES (707);", sql)
