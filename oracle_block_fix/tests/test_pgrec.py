"""Tests for the pgrec PostgreSQL recovery engine (synthetic + real PG16)."""
from __future__ import annotations

import os
import struct
import unittest

from pgrec import types as T
from pgrec.catalog import Catalog
from pgrec.pages import Page, HeapTuple
from pgrec.recover import decode_file, RowDecoder
from pgrec.carve import carve


def _mk_heap_page(tuples: list) -> bytes:
    """Build a valid 8K heap page from (xmin, xmax, values_bytes) tuples."""
    page = bytearray(8192)
    struct.pack_into("<I I H H H H H H I", page, 0,
                     0, 1, 0, 0, 24, 8192, 8192, 0x2004, 0)
    upper = 8192
    items = []
    for i, (xmin, xmax, body) in enumerate(tuples):
        infomask2 = len(body) & 0  # natts set by caller via header below
        hdr = struct.pack("<I I I H H H B B B",
                          xmin, xmax, 0, 0, 0, 1, 5, 0x0002, 24)
        # simpler: header with natts=5, infomask HASVARWIDTH, hoff=24
        hoff = 24
        hbytes = struct.pack("<I I I H H H H H B",
                             xmin, xmax, 0, 0, 0, 1,
                             (5 & 0x07FF) | 0x0000, 0x0002, hoff)
        raw = hbytes + body
        upper -= len(raw)
        page[upper:upper + len(raw)] = raw
        items.append((upper, len(raw), 1))
    lower = 24 + 4 * len(items)
    for i, (off, ln, fl) in enumerate(items):
        raw = (off & 0x7FFF) | ((fl & 0x03) << 15) | ((ln & 0x7FFF) << 17)
        struct.pack_into("<I", page, 24 + i * 4, raw)
    struct.pack_into("<H H", page, 12, lower, upper)
    return bytes(page)


def _mk_varlena(s: bytes) -> bytes:
    if len(s) + 1 <= 127:
        return bytes([(len(s) + 1) << 1 | 0x01]) + s
    return struct.pack("<I", (len(s) + 4) << 2) + s


class TypesTest(unittest.TestCase):
    def test_numeric_short(self):
        # 9200.00: short header dscale=2, digits [9200, 0] (real PG16 bytes)
        d = struct.pack("<H H H", 0x8100, 0x23F0, 0x0000)
        self.assertEqual("9200.00", T.decode_numeric(d))
        # 8500.50: digits [8500, 5000]
        d = struct.pack("<H H H", 0x8100, 0x2134, 0x1388)
        self.assertEqual("8500.50", T.decode_numeric(d))

    def test_numeric_long_negative(self):
        # -123.45: ndigits=2 weight=0 sign=NEG dscale=2 digits=[123, 4500]
        d = struct.pack("<H h h H H H H", 0x0000, 2, 0, 0x4000, 2, 123, 4500)
        self.assertEqual("-123.45", T.decode_numeric(d))

    def test_time_family(self):
        ts = struct.pack("<q", 0)
        self.assertEqual("2000-01-01 00:00:00", T.decode_timestamp(ts))
        d = struct.pack("<i", 15)                    # 2000-01-16
        self.assertEqual("2000-01-16", T.decode_date(d))
        self.assertEqual("infinity", T.decode_date(struct.pack("<i", 0x7FFFFFFF)))

    def test_varlena_short(self):
        payload, consumed = T.varlena_read(bytes([0x0F]) + b"abcdef", 0)
        self.assertEqual(b"abcdef", payload)
        self.assertEqual(7, consumed)

    def test_pglz_roundtrip_like(self):
        # construct a pglz stream manually: 8 literals + a match of 22B
        lit = "超长简历内容ABC-".encode()            # 22B
        stream = bytes([0x00]) + lit[:8] + bytes([0x00]) + lit[8:16] + \
            bytes([0xC0]) + lit[16:22]
        # after 22 literals the encoder would emit match bytes; emulate:
        match = bytes([0x0F, 0x16, 0xFF])            # len 18+255, offset 22
        stream += match * 3
        out = T.pglz_decompress(stream, len(lit) * 4)
        self.assertIn(lit.decode() * 2, out.decode("utf-8", "replace"))


class PageTest(unittest.TestCase):
    def _body(self, name: bytes) -> bytes:
        # id int4 (1), name varlena (2..5 text) - 5 columns, none null
        vl = _mk_varlena(name)
        return struct.pack("<i", 1) + vl + b"\x00" * (20 - 4 - len(vl))

    def test_live_and_dead(self):
        p = bytearray(_mk_heap_page([(1000, 0, self._body(b"alice")),
                                     (1001, 1002, self._body(b"bob"))]))
        pg = Page(bytes(p))
        live = pg.tuples()
        self.assertEqual(1, len(live))
        self.assertEqual("alice", T._text(live[0]["tuple"].body()[4:9]))
        dead = pg.tuples(include_deleted=True)
        self.assertEqual(2, len(dead))
        self.assertTrue(dead[1]["tuple"].deleted)

    def test_brute_scan_finds_unlinked(self):
        p = bytearray(_mk_heap_page([(1000, 0, self._body(b"alice")),
                                     (1001, 1002, self._body(b"bob"))]))
        # corrupt the second line pointer to LP_DEAD -> lost via scan path
        raw = (0 & 0x7FFF) | ((3 & 0x03) << 15) | ((0 & 0x7FFF) << 17)
        struct.pack_into("<I", p, 24 + 4, raw)
        pg = Page(bytes(p))
        self.assertEqual(1, len(pg.tuples(include_deleted=True)))
        found = pg.brute_scan()
        self.assertTrue(any(b"bob" in x["tuple"].body()
                            for x in found))


class RecoverRealPgTest(unittest.TestCase):
    """End-to-end against the real PG16 instance at /tmp/pgrec_test."""

    PGDATA = "/tmp/pgrec_test"

    @classmethod
    def setUpClass(cls):
        if not os.path.isdir(os.path.join(cls.PGDATA, "base")):
            raise unittest.SkipTest("PG test instance not initialised")
        cls.db = [d for d in Catalog.list_databases(cls.PGDATA)
                  if d["name"] == "recovery_db"]
        if not cls.db:
            raise unittest.SkipTest("recovery_db not found")
        cls.cat = Catalog(cls.PGDATA, cls.db[0]["oid"])
        cls.cat.bootstrap()

    def test_tables_found(self):
        emp = [t for t in self.cat.tables.values() if t.name == "emp"]
        self.assertEqual(1, len(emp))
        self.assertEqual(["id", "name", "salary", "hired", "bio"],
                         [c.name for c in emp[0].columns])

    def test_dead_tuple_recovery(self):
        emp = self.cat.tables["emp" and [t.oid for t in
                                         self.cat.tables.values()
                                         if t.name == "emp"][0]]
        from pgrec.catalog import toast_file
        res = decode_file(emp.file(self.PGDATA, self.db[0]["oid"]),
                          emp.columns, include_deleted=True,
                          toast_path=toast_file(self.cat, self.PGDATA,
                                                self.db[0]["oid"], emp))
        states = {}
        for r in res["rows"]:
            states[r["values"][0]] = (r["state"], r["values"])
        self.assertEqual("live", states[1][0])
        self.assertEqual("deleted", states[2][0])
        self.assertEqual("李四", states[2][1][1])
        self.assertEqual("9200.00", states[2][1][2])
        # TOAST + pglz
        bio = states[6][1][4]
        self.assertIn("超长简历内容ABC-" * 2, bio)


if __name__ == "__main__":                             # pragma: no cover
    unittest.main()
