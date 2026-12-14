"""Tests for pgrec.walcat: WAL catalog auto-registration (pgder capability).

The pg_class chunk shape is byte-identical to the live PG16 capture
(wal_zero.cfg segment): tuple[18:] with oid/relname/... fixed fields.
"""
from __future__ import annotations

import struct
import unittest

from pgrec.walcat import (WalCatalog, deform_chunk, PG_CLASS_SCHEMA,
                          _deform_attribute_chunk)


def _pg_class_chunk(oid: int, name: bytes, nsp: int, filenode: int,
                    natts: int, kind: bytes) -> bytes:
    """Build a pg_class tuple chunk exactly as PG14+ logs it (tuple[18:]):
    [im2 u16][infomask u16][hoff u8][t_bits 5B (33 attrs)][body]."""
    body = struct.pack("<I", oid) + name.ljust(64, b"\x00")
    body += struct.pack("<i", nsp)                    # relnamespace
    body += b"\x00" * 4                               # reltype
    body += b"\x00" * 4                               # reloftype
    body += struct.pack("<i", 10)                     # relowner
    body += b"\x00" * 4                               # relam
    body += struct.pack("<I", filenode)               # relfilenode
    body += struct.pack("<i", 0)                      # reltablespace
    body += struct.pack("<i", 0)                      # relpages
    body += b"\x00\x00\x00\x00"                       # reltuples float4 -1
    body += struct.pack("<i", 0)                      # relallvisible
    body += struct.pack("<I", 0)                      # reltoastrelid
    body += b"\x00"                                   # relhasindex
    body += b"\x00"                                   # relisshared
    body += b"p"                                      # relpersistence
    body += kind                                      # relkind
    body += struct.pack("<h", natts)                  # relnatts
    im2 = 33                                          # pg_class natts
    hoff = 32
    bits = b"\xff\xff\xff\x3f" + b"\x00" * 5          # all 33 attrs non-null
    return struct.pack("<HHB", im2, 0x0801, hoff) + bits + body


class DeformTest(unittest.TestCase):
    def test_pg_class_chunk_deform(self):
        chunk = _pg_class_chunk(32817, b"emp", 2200, 32817, 4, b"r")
        row = deform_chunk(chunk, PG_CLASS_SCHEMA, 18)
        self.assertIsNotNone(row)
        self.assertEqual(32817, row["oid"])
        self.assertEqual("emp", row["relname"])
        self.assertEqual(2200, row["relnamespace"])
        self.assertEqual(32817, row["relfilenode"])
        self.assertEqual(4, row["relnatts"])
        self.assertEqual("r", chr(row["relkind"])
                         if isinstance(row["relkind"], int)
                         else row["relkind"])

    def test_truncated_attribute_header_rejected(self):
        for lead in (0, 12, 16, 18):
            for size in range(23 - lead):
                self.assertIsNone(_deform_attribute_chunk(bytes(size), lead))

    def test_null_bitmap_cannot_overlap_body(self):
        chunk = struct.pack("<HHB", 1600, 1, 24) + bytes(220)
        self.assertIsNone(deform_chunk(chunk, PG_CLASS_SCHEMA, 18))
        self.assertIsNone(_deform_attribute_chunk(chunk, 18))

    def test_invalid_attribute_header_offset(self):
        for hoff in (0, 22, 255):
            chunk = struct.pack("<HHB", 20, 0, hoff) + bytes(100)
            self.assertIsNone(_deform_attribute_chunk(chunk, 18))

    def test_garbage_rejected(self):
        self.assertIsNone(deform_chunk(b"\x00" * 40, PG_CLASS_SCHEMA, 18))
        self.assertIsNone(deform_chunk(b"", PG_CLASS_SCHEMA, 18))


class TrackerTest(unittest.TestCase):
    class _Rec:
        def __init__(self, rmid, op, blocks, lsn=100, xid=5):
            self.rmid = rmid
            self.op = op
            self.blocks = blocks
            self.lsn = lsn
            self.xid = xid

    def test_feed_heap_class_registration(self):
        from pgrec.wal import RM_HEAP_ID
        cat = WalCatalog()
        chunk = _pg_class_chunk(40001, b"t1", 2200, 40001, 2, b"r")
        rec = self._Rec(RM_HEAP_ID, 0x00,
                        [{"id": 0, "rnode": (1663, 100, 1259), "blkno": 0,
                          "fork": 0, "has_data": True, "data": chunk}])
        cat.feed(rec)
        self.assertEqual(1, len(cat.rels))
        rel = cat.rels[(100, 40001)]
        self.assertEqual("t1", rel["name"])
        self.assertEqual(40001, rel["filenode"])
        self.assertTrue(any("register t1" in e for e in cat.events))

    def test_garbage_class_row_not_registered(self):
        from pgrec.wal import RM_HEAP_ID
        cat = WalCatalog()
        chunk = _pg_class_chunk(40001, b"t1", 2200, 40001, 2, b"r")
        # corrupt the relname itself (chunk offset 18 = body offset 4)
        chunk = chunk[:18] + b"\x01\x02" + chunk[20:]
        rec = self._Rec(RM_HEAP_ID, 0x00,
                        [{"id": 0, "rnode": (1663, 100, 1259), "blkno": 0,
                          "fork": 0, "has_data": True, "data": chunk}])
        cat.feed(rec)
        self.assertEqual(0, len(cat.rels))

    def test_non_user_kind_skipped(self):
        from pgrec.wal import RM_HEAP_ID
        cat = WalCatalog()
        chunk = _pg_class_chunk(40001, b"idx", 2200, 40001, 1, b"i")
        rec = self._Rec(RM_HEAP_ID, 0x00,
                        [{"id": 0, "rnode": (1663, 100, 1259), "blkno": 0,
                          "fork": 0, "has_data": True, "data": chunk}])
        cat.feed(rec)
        # index relations ARE tracked (kind i) but not materialized as
        # user tables
        self.assertEqual(1, len(cat.rels))
        self.assertEqual([], cat.table_specs())


if __name__ == "__main__":                             # pragma: no cover
    unittest.main()
