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
