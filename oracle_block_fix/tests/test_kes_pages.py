"""Tests for the KingBase V9 page adaptation (KES V009R003C011 verified).

Cracked on the live 137 instance (2026-10-25): KES pages carry a 30-byte
block after pd_lsn (version nibble 5), MAXALIGN'd line-pointer array at
+56, and a NON-standard itemid layout:

    low  16 bits: lp_off | 0x8000 (bit15 = slot in use)
    high 16 bits: lp_len << 1 | flag(1 bit)

Deletion is NOT in the itemid - it is read from t_xmax as in PG.
"""
from __future__ import annotations

import struct
import unittest

from pgrec.pages import Page, PageError

KES_FLAGS = 0x0005          # CONTRECORD | BKP_REMOVABLE (typical full page)
DB_MAGIC_AREA = bytearray(30)


def _kes_page(tuples: list) -> bytes:
    """Build a KES v9 heap page: tuples is [(payload, deleted)]."""
    page = bytearray(8192)
    # pd_lsn(8) + 30-byte KES block: fields at +40.. flag/lower/upper/
    # special read from +40, version 5 at +48
    struct.pack_into("<H", page, 8, KES_FLAGS)
    struct.pack_into("<H", page, 40, 0)            # kflags
    # tuples grow from the page tail; line pointers from +56
    off = 8192
    items = []
    for payload, deleted in tuples:
        off -= len(payload)
        page[off:off + len(payload)] = payload
        items.append((off, len(payload)))
    lp_start = 56
    lower = lp_start + 4 * len(items)
    struct.pack_into("<H", page, 42, lower)        # lower
    struct.pack_into("<H", page, 44, off)          # upper
    struct.pack_into("<H", page, 46, 8192)         # special
    struct.pack_into("<H", page, 48, 0x2005)       # version 5 (+flags)
    for i, (toff, tlen) in enumerate(items):
        hi = (tlen << 1) | 0                       # len<<1 | flag
        lo = toff | 0x8000                         # off | in-use
        struct.pack_into("<I", page, lp_start + i * 4, (hi << 16) | lo)
    return bytes(page)


def _tuple(xmin: int, xmax: int, t_hoff: int, data: bytes) -> bytes:
    """Minimal PG-compatible heap tuple header (23B) + payload."""
    head = struct.pack("<I I I I H H B", xmin, xmax, 0, 0, 0, 0, t_hoff)
    return head + data


def _row(id_: int, name: bytes) -> bytes:
    data = struct.pack("<i", id_) + bytes([len(name) + 1]) + name
    return _tuple(xmin=100, xmax=0, t_hoff=23, data=data)


def _row_deleted(id_: int, name: bytes) -> bytes:
    data = struct.pack("<i", id_) + bytes([len(name) + 1]) + name
    return _tuple(xmin=100, xmax=200, t_hoff=23, data=data)


class KesPageTest(unittest.TestCase):
    def test_kes_itemid_layout_and_classification(self):
        page = _kes_page([(_row(1, b"zhangsan"), False),
                          (_row_deleted(2, b"lisi"), True),
                          (_row(3, b"wangwu"), False)])
        p = Page(page)
        self.assertEqual(30, p.shift)
        self.assertEqual(3, len(p.items))
        live = p.tuples(include_deleted=False)
        dead = p.tuples(include_deleted=True)
        self.assertEqual(2, len(live))
        self.assertEqual(3, len(dead))
        xs = sorted(t["tuple"].xmin for t in dead)
        self.assertEqual([100, 100, 100], xs)
        self.assertTrue(all(t["tuple"].deleted
                            for t in dead if t["tuple"].xmax))

    def test_lifo_item_order(self):
        # KES allocates line pointers LIFO: the first item points at the
        # LAST tuple slot (verified on the live instance)
        page = _kes_page([(_row(1, b"aa"), False), (_row(2, b"bb"), False)])
        p = Page(page)
        offs = [lp_off for lp_off, _, _ in p.items]
        self.assertEqual(sorted(offs, reverse=True), offs)

    def test_non_kes_page_still_standard(self):
        # a standard PG page (version 4) must not take the KES detour
        page = bytearray(8192)
        struct.pack_into("<H", page, 18, 4)            # pd_pagesize_version
        struct.pack_into("<H", page, 12, 24)           # lower
        struct.pack_into("<H", page, 14, 8192)         # upper
        struct.pack_into("<H", page, 16, 8192)         # special
        p = Page(bytes(page))
        self.assertEqual(0, p.shift)
        self.assertEqual(0, len(p.items))

    def test_garbage_rejected(self):
        with self.assertRaises(PageError):
            Page(b"\x00" * 8192)


if __name__ == "__main__":                             # pragma: no cover
    unittest.main()
