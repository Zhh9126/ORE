"""Executable calibration of the DM row physical layout (task: 标定).

Pins the four areas of the row - length word / metadata bitmap /
fixed-variable areas / 19-byte transaction tail - field by field, so any
regression in the layout understanding fails loudly.
"""
from __future__ import annotations

import struct
import unittest

from dmrec.layout import (LENGTH_WORD_SIZE, TRX_TAIL_SIZE, calibrate_row,
                          calibrate_rows, meta_bytes_for, parse_bitmap,
                          parse_length_word, parse_trx_tail, split_fixed_var,
                          varlen_prefix)


COLS = [{"name": "id", "type": "int4"},
        {"name": "salary", "type": "float8"},
        {"name": "name", "type": "varchar"},
        {"name": "note", "type": "varchar"}]


def _tail(trx_id: int = 0x1234, clu_rowid: int = 7,
          roll_file: int = 0xFF, roll_page: int = 0x7FFFFFFF,
          roll_off: int = 0xFFFF) -> bytes:
    return (struct.pack("<Q", clu_rowid)[:6] +
            bytes([roll_file]) +
            struct.pack("<I", roll_page) +
            struct.pack("<H", roll_off) +
            struct.pack("<Q", trx_id)[:6])


def _row(values: tuple, deleted: bool = False, trx_id: int = 0x1234) -> bytes:
    """Full row: BE length word + bitmap + fixed + var + 19B tail.

    Storage order (fixed block first): id, salary, then name, note.
    NULL columns store NO bytes at all (metadata state 11).
    """
    states = [3 if v is None else 0 for v in values]
    meta = bytearray(meta_bytes_for(len(COLS)))
    for i, s in enumerate(states):
        meta[i // 4] |= s << (2 * (i % 4))
    fixed = b""
    if values[0] is not None:
        fixed += struct.pack("<i", values[0])
    if values[2] is not None:
        fixed += struct.pack("<d", values[2])

    def vl(s) -> bytes:
        s = s.encode() if isinstance(s, str) else (s or b"")
        if len(s) < 0x80:
            return bytes([0x80 + len(s)]) + s
        return struct.pack(">H", len(s)) + s

    var = vl(values[1]) if values[1] is not None else b""
    var += vl(values[3]) if values[3] is not None else b""
    body = bytes(meta) + fixed + var + _tail(trx_id)
    word = len(body) + LENGTH_WORD_SIZE
    if deleted:
        word |= 0x8000
    return struct.pack(">H", word) + body


class LengthWordTest(unittest.TestCase):
    def test_big_endian_length_counts_itself(self):
        # alice row on the live sample: 00 25 = 37 = 35B body + 2B word
        row = _row((1, "alice", 100.0, "hi"))
        w, = struct.unpack_from(">H", row, 0)
        self.assertEqual(len(row), w)              # word counts itself
        parsed = parse_length_word(row, 0)
        self.assertEqual(len(row), parsed["length"])
        self.assertEqual("big", parsed["endian"])
        self.assertFalse(parsed["deleted"])

    def test_delete_flag_is_bit15(self):
        dead = _row((2, "张三", 36.0, "x"), deleted=True)
        w, = struct.unpack_from(">H", dead, 0)
        self.assertTrue(w & 0x8000)
        parsed = parse_length_word(dead, 0)
        self.assertTrue(parsed["deleted"])
        self.assertEqual(len(dead), parsed["length"])   # flag not in length

    def test_le_rewritten_word_detected(self):
        # some page rewrites leave the word byte-swapped: 25 00
        row = _row((1, "a", 1.0, "n"))
        swapped = bytes([row[1], row[0]]) + row[2:]
        parsed = parse_length_word(swapped, 0)
        self.assertTrue(parsed["plausible"])
        self.assertEqual(len(row), parsed["length"])

    def test_implausible_word_flagged(self):
        parsed = parse_length_word(b"\x00\x00", 0)
        self.assertFalse(parsed["plausible"])


class BitmapTest(unittest.TestCase):
    def test_two_bits_per_column_lsb_first(self):
        body = bytes([0b11100100])                 # col0=00 col1=01 col2=10 col3=11
        bm = parse_bitmap(body, 4)
        self.assertEqual(1, bm["size"])
        self.assertEqual([0, 1, 2, 3], bm["states"])

    def test_size_is_ceil_ncols_over_4(self):
        self.assertEqual(1, meta_bytes_for(4))
        self.assertEqual(2, meta_bytes_for(5))
        self.assertEqual(1, meta_bytes_for(3))

    def test_null_column_stores_no_bytes(self):
        # 4 columns, all NULL -> state 11 for every column, row = bitmap+tail
        row = _row((None, None, None, None))
        rep = calibrate_row(row[LENGTH_WORD_SIZE:], COLS)
        self.assertEqual([3, 3, 3, 3], rep["meta"]["states"])
        self.assertEqual(rep["offsets"]["variable"], rep["offsets"]["tail"])
        self.assertEqual(TRX_TAIL_SIZE, len(row) - LENGTH_WORD_SIZE -
                         rep["meta"]["size"])


class FixedVarSplitTest(unittest.TestCase):
    def test_fixed_block_first(self):
        fixed, var = split_fixed_var(COLS)
        self.assertEqual(["id", "salary"], [c["name"] for c in fixed])
        self.assertEqual(["name", "note"], [c["name"] for c in var])

    def test_fixed_area_little_endian(self):
        rep = calibrate_row(_row((1, "alice", 100.0, "hi"))[2:], COLS)
        self.assertEqual(0, rep["meta"]["offset"])
        self.assertEqual(1, rep["fixed_area"]["offset"])    # right after bitmap
        self.assertEqual(12, rep["fixed_area"]["size"])     # int4 + float8
        self.assertEqual(13, rep["var_area"]["offset"])     # 1 + 12

    def test_varlen_prefix_encoding(self):
        self.assertEqual((0, 1), varlen_prefix(b"\x80", 0))          # empty
        self.assertEqual((5, 1), varlen_prefix(b"\x85alice", 0))     # short
        self.assertEqual((300, 2), varlen_prefix(b"\x01\x2c", 0))    # BE u16

    def test_var_area_offsets(self):
        body = _row((1, "alice", 100.0, "普通员工"))[2:]
        rep = calibrate_row(body, COLS)
        # var area: 6B alice (1+5) then 13B note (1+12 GBK bytes)
        self.assertEqual([5, 12], rep["var_area"]["value_lengths"])
        self.assertEqual(rep["offsets"]["variable"] + 6 + 13,
                         rep["offsets"]["tail"])


class TrxTailTest(unittest.TestCase):
    def test_tail_is_19_bytes_with_pinned_fields(self):
        tail = _tail(trx_id=0x1234, clu_rowid=7, roll_file=0xFF,
                     roll_page=0x7FFFFFFF, roll_off=0xFFFF)
        self.assertEqual(TRX_TAIL_SIZE, len(tail))
        facts = parse_trx_tail(tail)
        self.assertEqual(7, facts["clu_rowid"])
        self.assertEqual(0xFF, facts["roll_file"])
        self.assertEqual(0x7FFFFFFF, facts["roll_page"])
        self.assertEqual(0xFFFF, facts["roll_offset"])
        self.assertEqual(0x1234, facts["trx_id"])
        self.assertEqual(TRX_TAIL_SIZE, facts["size"])

    def test_field_offsets_pinned(self):
        tail = _tail(clu_rowid=0xAABBCCDDEEFF % (1 << 48), trx_id=0x11223344)
        self.assertEqual(tail[0:6].hex(), "ffeeddccbbaa")   # u48 LE at 0
        self.assertEqual(0xFF, tail[6])                     # roll_file
        self.assertEqual(b"\xff\xff\xff\x7f", tail[7:11])   # roll_page LE
        self.assertEqual(b"\x44\x33", tail[13:15])          # trx_id LE head

    def test_deviant_tail_reported_not_assumed(self):
        body = _row((1, "a", 1.0, "n"))[2:]
        rep = calibrate_row(body[:-1], COLS)                # 18B tail
        self.assertEqual(18, rep["tail"]["size"])
        self.assertEqual(1, rep["tail"]["size_deviation"])


class CalibrateRowsTest(unittest.TestCase):
    def test_layout_pins_across_samples(self):
        rows = [_row((1, "alice", 100.0, "hi")),
                _row((2, "bob", 200.0, None), deleted=True),
                _row((None, None, None, None))]
        bodies = [r[2:] for r in rows]
        flags = [False, True, False]
        res = calibrate_rows(bodies, COLS, flags)
        self.assertTrue(res["consistent"])
        self.assertEqual([1], res["meta_bytes"])
        self.assertEqual([1], res["fixed_area_offset"])
        self.assertEqual([TRX_TAIL_SIZE], res["tail_size"])
        self.assertTrue(res["tail_size_19"])
        self.assertTrue(res["rows"][1]["deleted"])

    def test_live_sample_offsets(self):
        # documented live-DM8 alice row (page 88, MAIN.DBF): word 00 25 = 37
        # body = bitmap(1) + id int4(4) + varchar alice(6) + varchar(5) + tail
        cols = [{"name": "id", "type": "int4"},
                {"name": "name", "type": "varchar"},
                {"name": "note", "type": "varchar"}]
        body = (bytes([0x00]) +                       # bitmap: all inline
                struct.pack("<i", 1) +
                bytes([0x85]) + b"alice" +
                bytes([0x84]) + b"note" +
                _tail())                              # 1+4+6+5+19 = 35
        row = struct.pack(">H", len(body) + LENGTH_WORD_SIZE) + body
        word = parse_length_word(row, 0)
        self.assertEqual(0x25, word["word"])                # 00 25
        rep = calibrate_row(body, cols)
        self.assertEqual(rep["tail"]["size"], TRX_TAIL_SIZE)
        # areas tile the row body exactly
        self.assertEqual(rep["offsets"]["tail"] + TRX_TAIL_SIZE, len(body))


if __name__ == "__main__":                             # pragma: no cover
    unittest.main()
