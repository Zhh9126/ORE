"""Tests for pgrec.redo: WAL redo generation (pg_walex capability set).

The UPDATE/DELETE slot-tracking is exercised with synthetic records
shaped exactly like the live PG16 ones (0x40 HOT_UPDATE with a
prefix-compressed new tuple, 8-byte xl_heap_delete).
"""
from __future__ import annotations

import os
import struct
import tempfile
import unittest

from pgrec.catalog import Column
from pgrec.redo import (TableSpec, collect_ops, parse_lsn, sql_literal,
                        write_sql_redo)
from pgrec.wal import WalRecord, _rebuild_tuple


SPEC = TableSpec((0, 100, 500), "public.t1",
                 [Column("id", 23, 4, 1),          # int4
                  Column("name", 25, -1, 2)])      # text


def _mk_insert(offnum: int, id_: int, name: bytes, xid: int = 5,
               lsn: int = 100) -> WalRecord:
    """Synthetic PG16 heap INSERT (info 0x00): main 3B, block data =
    [im2 u16][infomask u16][hoff u8=24][bits u8][body]."""
    body = struct.pack("<i", id_) + \
        bytes([((len(name) + 1) << 1) | 1]) + name
    chunk = struct.pack("<HHB", 2, 0x0002, 24) + b"\x00" + body
    rec = WalRecord(lsn, xid, 10, 0x00)
    rec.blocks = [{"id": 0, "rnode": (1663, 100, 500), "blkno": 0,
                   "fork": 0, "has_data": True, "data": chunk}]
    rec.main_data = struct.pack("<HB", offnum, 0)
    return rec


def _mk_delete(offnum: int, xid: int = 6, lsn: int = 200) -> WalRecord:
    """Synthetic PG16 heap DELETE (info 0x10): main 8B, offnum@4."""
    rec = WalRecord(lsn, xid, 10, 0x10)
    rec.blocks = [{"id": 0, "rnode": (1663, 100, 500), "blkno": 0,
                   "fork": 0, "has_data": False, "data": b""}]
    rec.main_data = struct.pack("<IHBB", 5, offnum, 0x10, 0)
    return rec


def _mk_hot_update(old_off: int, new_off: int, prefix: int, new_body: bytes,
                   xid: int = 6, lsn: int = 150) -> WalRecord:
    """Synthetic PG16 HOT_UPDATE (info 0x40): 16B main
    [old_xmax u32][old_off u16][infobits u8][flags u8=0x20][pad u32]
    [new_off u16], block data = [prefix_len u16][im2][infomask][hoff]
    [bits][delta body] (prefix bytes of the body come from the old row)."""
    body = new_body
    chunk = (struct.pack("<H", prefix) + struct.pack("<HHB", 2, 0x0002, 24) +
             b"\x00" + body)
    main = struct.pack("<IHBBIH", 5, old_off, 0, 0x20, 0, new_off)
    rec = WalRecord(lsn, xid, 10, 0x40)
    rec.blocks = [{"id": 0, "rnode": (1663, 100, 500), "blkno": 0,
                   "fork": 0, "has_data": True, "data": chunk}]
    rec.main_data = main
    return rec


def _img(id_: int, name: bytes) -> bytes:
    body = struct.pack("<i", id_) + bytes([len(name) + 1]) + name
    return b"\x00" * 18 + struct.pack("<HHB", 2, 0x0002, 23) + b"\x00" + body


class RedoTest(unittest.TestCase):
    def test_parse_lsn(self):
        self.assertEqual((0 << 32) | 0x28009BE8, parse_lsn("0/28009BE8"))
        self.assertEqual(12345, parse_lsn("12345"))
        self.assertIsNone(parse_lsn("garbage"))
        self.assertIsNone(parse_lsn(""))

    def test_sql_literal(self):
        self.assertEqual("NULL", sql_literal(None))
        self.assertEqual("'it''s'", sql_literal("it's"))
        self.assertEqual("true", sql_literal(True))
        self.assertEqual("'\\x41'::bytea", sql_literal(b"A"))

    def test_insert_then_delete_slot_tracking(self):
        recs = [_mk_insert(1, 1, b"zhang"), _mk_insert(2, 2, b"li"),
                _mk_delete(2)]
        ops = collect_ops(recs, {(0, 100, 500): SPEC})
        self.assertEqual(["INSERT", "INSERT", "DELETE"],
                         [o["op"] for o in ops])
        self.assertEqual({"id": 2, "name": "li"}, ops[2]["values"])

    def test_delete_unknown_slot(self):
        ops = collect_ops([_mk_delete(9)], {(0, 100, 500): SPEC})
        self.assertIsNone(ops[0]["values"])

    def test_update_prefix_reconstruction(self):
        # insert (1, 'zhang'); HOT update with prefix=4 (id unchanged):
        # the new body keeps the first 4 bytes of the old body and the
        # delta carries only the new name ('zhaX', varlena 0x09)
        ops = collect_ops([_mk_insert(1, 1, b"zhang"),
                           _mk_hot_update(1, 3, 4,
                                          b"\x0b\x7a\x68\x61\x58")],
                          {(0, 100, 500): SPEC})
        self.assertEqual("UPDATE", ops[1]["op"])
        self.assertEqual({"id": 1, "name": "zhaX"}, ops[1]["values"])
        # the WHERE locates the OLD row
        self.assertEqual({"id": 1, "name": "zhang"}, ops[1]["where"])

    def test_write_sql_redo_transactions(self):
        ops = [{"lsn": 100, "xid": 7, "qname": "public.t1",
                "op": "INSERT", "values": {"id": 1, "name": "a'b"}},
               {"lsn": 150, "xid": 7, "qname": "public.t1",
                "op": "UPDATE", "values": {"id": 1, "name": "b"},
                "where": {"id": 1, "name": "a'b"}},
               {"lsn": 200, "xid": 8, "qname": "public.t1",
                "op": "DELETE", "values": {"id": 1, "name": "b"}}]
        fd, path = tempfile.mkstemp(suffix=".sql")
        os.close(fd)
        try:
            n = write_sql_redo(path, ops, dbname="db1")
            with open(path, encoding="utf-8") as stream:
                sql = stream.read()
            self.assertEqual(3, n)
            self.assertIn("\\connect db1", sql)
            self.assertEqual(2, sql.count("BEGIN;"))
            self.assertEqual(2, sql.count("COMMIT;"))
            self.assertIn("INSERT INTO public.t1 (id, name) VALUES "
                          "(1, 'a''b');", sql)
            self.assertIn("UPDATE public.t1 SET id = 1, name = 'b' "
                          "WHERE id IS NOT DISTINCT FROM 1", sql)
            self.assertIn("DELETE FROM public.t1 WHERE id IS NOT DISTINCT "
                          "FROM 1", sql)
        finally:
            os.unlink(path)


if __name__ == "__main__":                             # pragma: no cover
    unittest.main()
