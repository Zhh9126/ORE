"""Real PostgreSQL 16.2 byte evidence for pgrec's value decoders.

The constants below are NOT synthetic.  They come from ``ora133`` (the local
host, PG16.2 / UTF8 / 8K pages): an isolated calibration table ``ore_pg_cal``
was filled with controlled values, CHECKPOINTed, and its heap file
``base/5/49152`` was copied out.  Column metadata came from a live
``pg_attribute JOIN pg_type`` query; raw datum bytes were read with
``pgrec.pages.Page`` + ``pgrec.recover.RowDecoder`` and compared to the SQL
truth returned by ``psql``.

Five real defects were found this way; every constant here pins the fix.
"""
from __future__ import annotations

import os
import struct
import unittest

from pgrec import types as T
from pgrec.catalog import Column
from pgrec.pages import HeapTuple, Page
from pgrec.recover import RowDecoder

# --- numeric: short header, positive and NEGATIVE weight -------------------
NUMERIC_POS = "0083d2042e16"          # 1234.567800
NUMERIC_NEG_SUB = "7ea36400"          # -0.000001 (weight=-2, digit=100)
NUMERIC_ZERO = "0083"                 # 0.000000

# --- char(n) / bpchar is varlena text, not hex -----------------------------
BPCHAR_AB = "61622020"                # 'ab  ' (blank padded to 4)

# --- inet: [family][bits][4 or 16 address bytes] ---------------------------
INET_CASES = [
    ("0218c0a8010a", "192.168.1.10/24"),
    ("034020010db8000000000000000000000001", "2001:db8::1/64"),
    ("02080a000001", "10.0.0.1/8"),
    ("038000000000000000000000000000000001", "::1"),
    ("02207f000001", "127.0.0.1"),
    ("030afe800000000000000000000000000001", "fe80::1/10"),
    ("020000000000", "0.0.0.0/0"),
    ("030000000000000000000000000000000000", "::/0"),
]

# --- jsonb: real JsonbContainer payloads ---------------------------------
JSONB_CASES = [
    ("0100002001000080030000006be580bc", '{"k": "值"}'),
    ("03000040080000900800001008000010"
     "200000000080010020000000008002002000000000800300", "[1, 2, 3]"),
    ("010000500500008068656c6c6f", '"hello"'),
    ("01000050080000902000000000802a00", "42"),
    ("030000200100008001000000010000000000003000000040"
     "0900001061626e002000000000800700",
     '{"a": true, "b": null, "n": 7}'),
    ("02000020010000800300000000000020150000507a617272"
     "020000400800009001000000200000000080010078",
     '{"z": false, "arr": [1, "x"]}'),
]

# (attnum, name, typid, typlen, align) from the live catalog
META = [
    ("id", 23, 4, "i"), ("n", 1700, -1, "i"),
    ("i2", 21, 2, "s"), ("i8", 20, 8, "d"),
    ("f4", 700, 4, "i"), ("f8", 701, 8, "d"),
    ("d", 1082, 4, "i"), ("tm", 1083, 8, "d"),
    ("ts", 1114, 8, "d"), ("tstz", 1184, 8, "d"),
    ("b", 16, 1, "c"), ("ba", 17, -1, "i"),
    ("txt", 25, -1, "i"), ("vc", 1043, -1, "i"),
    ("ch", 1042, -1, "i"), ("jb", 3802, -1, "i"),
    ("u", 2950, 16, "c"), ("ip", 869, -1, "i"),
    ("ip6", 869, -1, "i"), ("mac", 829, 6, "i"),
]
COLS = [Column(n, oid, ln, i + 1, align=a)
        for i, (n, oid, ln, a) in enumerate(META)]


class PgRealNumericTest(unittest.TestCase):
    def test_negative_weight_keeps_leading_zero_groups(self):
        # Old code dropped (-weight-1) zero base-10000 groups and produced
        # -0.010000 for the real -0.000001 bytes.
        self.assertEqual("-0.000001", T.decode_numeric(
            bytes.fromhex(NUMERIC_NEG_SUB)))

    def test_positive_and_zero_unchanged(self):
        self.assertEqual("1234.567800", T.decode_numeric(
            bytes.fromhex(NUMERIC_POS)))
        self.assertEqual("0.000000", T.decode_numeric(
            bytes.fromhex(NUMERIC_ZERO)))


class PgRealBpcharTest(unittest.TestCase):
    def test_char_n_is_text_not_hex(self):
        raw = bytes.fromhex(BPCHAR_AB)
        self.assertEqual(1042, T.T_BPCHAR)
        self.assertEqual("ab  ", T.decode_by_oid(T.T_BPCHAR, raw))
        self.assertEqual("bpchar", T.TYPE_NAMES[T.T_BPCHAR])


class PgRealInetTest(unittest.TestCase):
    def test_ipv4_ipv6_and_default_masks(self):
        for hx, want in INET_CASES:
            with self.subTest(hx=hx):
                self.assertEqual(want, T.decode_inet(bytes.fromhex(hx)))
                self.assertEqual(want, T.decode_by_oid(
                    T.T_INET, bytes.fromhex(hx)))

    def test_unknown_family_falls_back_to_hex(self):
        self.assertEqual("\\x0901aabb", T.decode_inet(
            bytes.fromhex("0901aabb")))


class PgRealJsonbTest(unittest.TestCase):
    def test_object_array_scalar_numeric_bool_null_nested(self):
        for hx, want in JSONB_CASES:
            with self.subTest(want=want):
                self.assertEqual(want, T.decode_jsonb(bytes.fromhex(hx)))

    def test_corrupt_container_returns_raw_hex_not_garbage(self):
        bad = "0100002001000080ff0000006be5"
        out = T.decode_jsonb(bytes.fromhex(bad))
        self.assertTrue(out.startswith("\\x"), out)
        self.assertNotIn("\ufffd", out)


class PgRealNullBitmapTest(unittest.TestCase):
    @staticmethod
    def _tuple(natts, bitmap, hoff, body):
        raw = bytearray(hoff + len(body))
        struct.pack_into("<I I I H H H H H", raw, 0,
                         1, 0, 0, 0, 0, 0, natts, 0x0001)
        raw[22] = hoff
        raw[23:23 + len(bitmap)] = bitmap
        raw[hoff:] = body
        return HeapTuple(bytes(raw), 0)

    def test_bitmap_is_read_at_offset_23_not_hoff_minus_nbytes(self):
        # Real row 4 of ore_pg_cal: only id/jb/ip/ip6 present, hoff=32 and
        # six zero padding bytes between the 3-byte bitmap and the body.
        t = self._tuple(20, bytes.fromhex("018006"), 32,
                        b"\x04\x00\x00\x00")
        self.assertEqual("018006", t.null_bitmap().hex())
        self.assertFalse(t.is_null(0))       # id
        self.assertTrue(t.is_null(1))        # numeric column is NULL
        self.assertFalse(t.is_null(15))      # jsonb
        self.assertFalse(t.is_null(17))      # inet
        self.assertFalse(t.is_null(18))      # inet6
        self.assertTrue(t.is_null(19))       # macaddr


@unittest.skipUnless(os.environ.get("ORE_PG16_CAL_HEAP"),
                     "set ORE_PG16_CAL_HEAP to the real PG16 calibration heap")
class PgRealHeapEndToEndTest(unittest.TestCase):
    """Full chain: real heap page -> Page/RowDecoder -> SQL truth."""

    def test_six_rows_decode_to_sql_truth(self):
        with open(os.environ["ORE_PG16_CAL_HEAP"], "rb") as fh:
            page = Page(fh.read())
        dec = RowDecoder(COLS)
        rows = [dec.decode(item["tuple"])
                for item in page.tuples(include_deleted=True)]
        self.assertEqual(6, len(rows))
        self.assertEqual([1, 2, 3, 4, 5, 6], [r[0] for r in rows])
        self.assertEqual(["1234.567800", "-0.000001", "0.000000"],
                         [r[1] for r in rows[:3]])
        self.assertEqual(["ab  ", "xy  ", "zz  "],
                         [r[14] for r in rows[:3]])
        self.assertEqual(['{"k": "值"}', "[1, 2, 3]", '"hello"',
                          "42", '{"a": true, "b": null, "n": 7}',
                          '{"z": false, "arr": [1, "x"]}'],
                         [r[15] for r in rows])
        self.assertEqual(["192.168.1.10/24", "10.0.0.1/8",
                          "127.0.0.1", "0.0.0.0/0"],
                         [r[17] for r in rows[:4]])
        self.assertEqual(["2001:db8::1/64", "::1", "fe80::1/10", "::/0"],
                         [r[18] for r in rows[:4]])
        # NULL columns of the later rows must not swallow the present ones
        self.assertIsNone(rows[4][1])
        self.assertIsNone(rows[4][17])


if __name__ == "__main__":
    unittest.main()
