"""Synthetic Oracle heap unload through the regular CLI."""
import contextlib
import csv
import io
import os
import struct
import tempfile
import unittest
from pathlib import Path

from cli.commands import CliRunner

BLOCK = 8192


def heap(block, objd, *rows):
    raw = bytearray(BLOCK)
    raw[:2] = b"\x06\xa2"
    struct.pack_into("<I", raw, 4, (1 << 22) | block)
    raw[20] = 1
    struct.pack_into("<I", raw, 24, objd)
    pos = BLOCK - 4 - sum(map(len, rows))
    struct.pack_into("<BBHhHHHHHH", raw, 100, 0, 1, len(rows), -1,
                     18 + 2 * len(rows), pos - 100, 0, 0, 0, len(rows))
    for i, row in enumerate(rows):
        struct.pack_into("<H", raw, 118 + 2*i, pos-100)
        raw[pos:pos+len(row)] = row
        pos += len(row)
    return raw


def image(*blocks):
    header = bytearray(BLOCK*2)
    struct.pack_into("<II", header, BLOCK, 1, BLOCK)
    return bytes(header) + b"".join(blocks)


def plain(value):
    return b"\x2c\0\1" + bytes([len(value)]) + value


def head(target, value=b"A", file_id=1):
    return b"\x28\0\1" + struct.pack(">IH", (file_id << 22) | target, 0) + bytes([len(value)]) + value


class OracleUnloadIntegrityTests(unittest.TestCase):
    def run_cli(self, commands):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = CliRunner(commands).run()
        return rc, out.getvalue(), err.getvalue()

    def unload(self, data, *options, end=2, code=0):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source, output = root / "source.dbf", root / "rows.csv"
            source.write_bytes(data)
            rc, out, err = self.run_cli(["unload", "block", str(source), "2", str(end),
                                         "OUTPUT=" + str(output), *options])
            self.assertEqual(source.read_bytes(), data)
            self.assertEqual(rc, code, (out, err))
            with output.open(newline="", encoding="utf-8") as stream:
                return list(csv.DictReader(stream)), out

    def test_output_cannot_replace_a_hardlink_to_the_datafile(self):
        data = image(heap(2, 91, plain(b"A")))
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source, alias = root / "source.dbf", root / "alias.csv"
            source.write_bytes(data)
            os.link(source, alias)
            rc, _, err = self.run_cli(["unload", "block", str(source), "2", "2",
                                       "OUTPUT=" + str(alias)])
            self.assertEqual(source.read_bytes(), data)
            self.assertEqual(alias.read_bytes(), data)
            self.assertEqual(rc, 1)
            self.assertIn("File exists", err)

    def test_explicit_limit_bounds_block_unload(self):
        rows, _ = self.unload(image(heap(2, 91, plain(b"A"), plain(b"B"))), "LIMIT=1")
        self.assertEqual([r["COL_0"] for r in rows], ["A"])

    def test_object_id_stays_in_its_own_column_with_wider_layout(self):
        rows, _ = self.unload(image(heap(2, 91, plain(b"A"))), "COLS=V,EXTRA")
        self.assertEqual([(r["V"], r["EXTRA"], r["_OBJD"]) for r in rows], [("A", "", "91")])

    def test_corrupt_column_length_does_not_export_as_null(self):
        rows, out = self.unload(image(heap(2, 91, b"\x2c\0\1\x06Z", plain(b"B"))), code=1)
        self.assertEqual([r["COL_0"] for r in rows], ["B"])
        self.assertIn("corrupt_rows=1", out)

    def test_missing_chain_target_does_not_export_a_truncated_row(self):
        rows, out = self.unload(image(heap(2, 91, head(99), plain(b"B"))), code=1)
        self.assertEqual([r["COL_0"] for r in rows], ["B"])
        self.assertIn("incomplete_chains=1", out)

    def test_nrid_cannot_resolve_to_same_block_number_in_another_file(self):
        tail = b"\x04\0\1\1Z"
        rows, out = self.unload(image(heap(2, 91, head(3, file_id=2), plain(b"B")),
                                      heap(3, 91, tail)), code=1)
        self.assertEqual([r["COL_0"] for r in rows], ["B"])
        self.assertIn("foreign_chains=1", out)

    def test_same_object_chain_can_follow_tail_outside_scan_range(self):
        tail = b"\x04\0\1\1Z"
        rows, _ = self.unload(image(heap(2, 91, head(3)), heap(3, 91, tail)))
        self.assertEqual([(r["COL_0"], r["COL_1"]) for r in rows], [("A", "Z")])

    def test_chain_cannot_follow_a_continuation_in_a_different_object(self):
        tail = b"\x04\0\1\1Z"
        rows, out = self.unload(image(heap(2, 91, head(3), plain(b"B")),
                                      heap(3, 92, tail)), code=1)
        self.assertEqual([r["COL_0"] for r in rows], ["B"])
        self.assertIn("foreign_chains=1", out)

    def test_deleted_chain_does_not_leave_a_false_orphan_warning(self):
        deleted = bytes([0x38]) + head(3)[1:]
        tail = b"\x04\0\1\1Z"
        rows, out = self.unload(image(heap(2, 91, deleted, plain(b"B")),
                                      heap(3, 91, tail)), end=3)
        self.assertEqual([r["COL_0"] for r in rows], ["B"])
        self.assertIn("deleted skipped: 1", out)

    def test_sqlldr_control_conflict_leaves_no_partial_data_export(self):
        data = image(heap(2, 91, plain(b"A")))
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source, ctl = root / "source.dbf", root / "output.ctl"
            source.write_bytes(data)
            os.link(source, ctl)
            rc, _, err = self.run_cli(["unload", "block", str(source), "2", "2",
                                       "OUTPUT=" + str(ctl), "FORMAT=sqlldr"])
            self.assertEqual(source.read_bytes(), data)
            self.assertEqual(rc, 1)
            self.assertIn("File exists", err)
            self.assertFalse(ctl.with_suffix(".dat").exists())

    def test_number_minimum_exponent_and_invalid_digits(self):
        values = (b"\x80\x02", b"\x80", b"\xc1\x02\xff", b"\x3e\x63\x66")
        rows, _ = self.unload(image(heap(2, 91, *(plain(v) for v in values))), "TYPES=2")
        self.assertEqual([r["COL_0"] for r in rows],
                         ["0." + "0"*129 + "1", "0", "0xc102ff", "-2"])

    def test_date_exports_only_real_calendar_and_clock_fields(self):
        good = bytes([120, 124, 2, 29, 24, 60, 60])
        bad_day = bytes([120, 123, 2, 29, 24, 60, 60])
        bad_clock = good[:4]+bytes([25, 60, 0])
        too_long = good+b"\x01"
        rows, _ = self.unload(image(heap(2, 91, *(plain(v) for v in
                                               (good, bad_day, bad_clock, too_long)))), "TYPES=12")
        self.assertEqual([r["COL_0"] for r in rows], [
            "2024-02-29 23:59:59", *("0x"+v.hex() for v in (bad_day, bad_clock, too_long))])

    def test_timestamp_retains_nanoseconds_and_invalid_fraction_bytes(self):
        date = bytes([120, 124, 2, 29, 1, 1, 1])
        precise = date+struct.pack(">I", 123456789)
        corrupt = date+struct.pack(">I", 1000000000)
        trimmed = date+struct.pack(">I", 65536)[:3]
        micro = date+struct.pack(">I", 123456000)
        rows, _ = self.unload(image(heap(2, 91, *(plain(v) for v in
                                               (precise, corrupt, trimmed, micro)))), "TYPES=180")
        self.assertEqual([r["COL_0"] for r in rows], [
            "2024-02-29 00:00:00.123456789", "0x"+corrupt.hex(),
            "2024-02-29 00:00:00.000065536", "2024-02-29 00:00:00.123456"])

    def test_interval_day_second_keeps_signed_nanoseconds(self):
        positive = struct.pack(">IBBBI", 0x80000001, 62, 63, 64, 0x80000000+123456789)
        negative = struct.pack(">IBBBI", 0x80000000, 60, 60, 60, 0x80000000-1)
        corrupt = struct.pack(">IBBBI", 0x80000001, 59, 63, 64, 0x80000000+123456789)
        rows, _ = self.unload(image(heap(2, 91, *(plain(v) for v in
                                               (positive, negative, corrupt)))), "TYPES=183")
        self.assertEqual([r["COL_0"] for r in rows],
                         ["+01 02:03:04.123456789", "-00 00:00:00.000000001", "0x"+corrupt.hex()])

    def test_interval_year_month_preserves_impossible_components_as_raw(self):
        negative = struct.pack(">IB", 0x80000000, 53)
        overflow = struct.pack(">IB", 0x80000001, 72)
        mixed_sign = struct.pack(">IB", 0x80000001, 59)
        rows, _ = self.unload(image(heap(2, 91, *(plain(v) for v in
                                               (negative, overflow, mixed_sign)))), "TYPES=182")
        self.assertEqual([r["COL_0"] for r in rows],
                         ["-00-07", "0x"+overflow.hex(), "0x"+mixed_sign.hex()])

    def test_zoned_timestamp_preserves_bytes_until_zone_can_be_decoded(self):
        stored = bytes([120, 124, 2, 29, 1, 1, 1]) + struct.pack(">IBB", 123456789, 25, 90)
        rows, _ = self.unload(image(heap(2, 91, plain(stored))), "TYPES=181")
        self.assertEqual(rows[0]["COL_0"], "0x"+stored.hex())

    def test_shared_continuation_does_not_attach_to_either_head(self):
        tail = b"\x04\0\1\1Z"
        rows, out = self.unload(image(heap(2, 91, head(3, b"A"), head(3, b"B"), plain(b"C")),
                                      heap(3, 91, tail)), end=3, code=1)
        self.assertEqual([r["COL_0"] for r in rows], ["C"])
        self.assertIn("shared_continuations=2", out)

    def test_split_column_requires_matching_continuation_flags(self):
        first = bytes([0x29]) + head(3)[1:]
        matching = b"\x06\0\1\1Z"
        ordinary = b"\x04\0\1\1Z"
        good = heap(2, 91, first, plain(b"B"))
        rows, _ = self.unload(image(good, heap(3, 91, matching)), "TYPES=1", end=3)
        self.assertEqual([r["COL_0"] for r in rows], ["AZ", "B"])
        rows, out = self.unload(image(good, heap(3, 91, ordinary)), "TYPES=1", end=3, code=1)
        self.assertEqual([r["COL_0"] for r in rows], ["B"])
        self.assertIn("split_column_mismatch=1", out)

    def test_live_head_cannot_take_deleted_continuation(self):
        deleted_tail = b"\x14\0\1\1Z"
        rows, out = self.unload(image(heap(2, 91, head(3), plain(b"B")),
                                      heap(3, 91, deleted_tail)), end=3, code=1)
        self.assertEqual([r["COL_0"] for r in rows], ["B"])
        self.assertIn("mixed_visibility_chains=1", out)
        deleted_head = bytes([0x38])+head(3)[1:]
        for tail in (deleted_tail, b"\x04\0\1\1Z"):
            rows, _ = self.unload(image(heap(2, 91, deleted_head),
                                        heap(3, 91, tail)), "DELETED=1", end=3)
            self.assertEqual([(r["COL_0"], r["COL_1"]) for r in rows], [("A", "Z")])

    def test_type_list_preserves_columns_with_trailing_nulls(self):
        rows, _ = self.unload(image(heap(2, 91, plain(b"A"))), "TYPES=1,2,12")
        self.assertEqual([(r["COL_0"], r["COL_1"], r["COL_2"], r["_OBJD"]) for r in rows],
                         [("A", "", "", "91")])

    def test_json_does_not_lose_rowid_or_duplicate_named_values(self):
        import json

        data = image(heap(2, 91, b"\x2c\0\5\1A\1B\1C\1D\1E"))
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src, out = root/"source.dbf", root/"rows.json"
            src.write_bytes(data)
            code, log, err = self.run_cli(["unload", "block", str(src), "2", "2",
                "OUTPUT="+str(out), "FORMAT=json", "COLS=ROWID,X,X,X_2,_OBJD"])
            self.assertEqual(code, 0, (log, err))
            got, = json.loads(out.read_text())
            self.assertEqual((got["ROWID_2"], got["X"], got["X_3"], got["X_2"],
                              got["_OBJD_2"], got["_OBJD"]),
                             ("A", "B", "C", "D", "E", "91"))
            self.assertNotEqual(got["ROWID"], "A")
            self.assertEqual(src.read_bytes(), data)
