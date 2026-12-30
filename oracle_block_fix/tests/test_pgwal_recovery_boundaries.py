"""Synthetic WAL through the pgwal CLI with CRC checks on executable exports."""
import contextlib
import io
import json
import struct
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from cli.commands import CliRunner
from pgrec.catalog import Column
from pgrec.redo import TableSpec
from pgrec.wal import BLOCKSZ
from pgrec.wal_integrity import crc32c
from pgrec.redo import parse_lsn
from test_pgwal_replica_identity_cli import NODE, finish, insert, record
from test_wal_segments import segment



class LsnInputBoundsTests(unittest.TestCase):
    def test_accepts_maximum_unsigned_64_bit_decimal_and_hex_lsns(self):
        maximum = 0xFFFFFFFFFFFFFFFF
        self.assertEqual(parse_lsn(str(maximum)), maximum)
        self.assertEqual(parse_lsn("FFFFFFFF/FFFFFFFF"), maximum)
        self.assertEqual(parse_lsn("1/28"), (1 << 32) | 0x28)

    def test_rejects_negative_signed_and_overflow_decimal_lsns(self):
        for value in ("-1", "+1", str(1 << 64), "18446744073709551616"):
            with self.subTest(value=value):
                self.assertIsNone(parse_lsn(value))

    def test_rejects_malformed_or_out_of_range_hex_lsn_halves(self):
        for value in ("1/", "/1", "1/2/3", "+1/0", "0/-1",
                      "100000000/0", "0/100000000", "0x1/2"):
            with self.subTest(value=value):
                self.assertIsNone(parse_lsn(value))

    def test_rejects_non_ascii_decimal_digits(self):
        self.assertIsNone(parse_lsn("１２３"))
        self.assertIsNone(parse_lsn("12a3"))

class RecoveryBoundaryTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def write_wal(self, records, base=0):
        wal = segment(base)
        pos, prev = 40, 0
        ends = []
        for data in records:
            raw = bytearray(data)
            struct.pack_into("<Q", raw, 8, prev)
            struct.pack_into("<I", raw, 20, crc32c(raw[24:], raw[:20]))
            prev = base + pos
            page_end = (pos // BLOCKSZ + 1) * BLOCKSZ
            first = min(len(raw), page_end - pos)
            wal[pos:pos + first] = raw[:first]
            if first < len(raw):
                remaining = len(raw) - first
                struct.pack_into("<H", wal, page_end + 2, 1)
                struct.pack_into("<I", wal, page_end + 16, remaining)
                pos = page_end + 24
                wal[pos:pos + remaining] = raw[first:]
                pos += remaining
            else:
                pos += first
            pos = (pos + 7) & ~7
            ends.append(base + pos)
        src = self.root / f"00000001{base >> 32:08X}00000000"
        src.write_bytes(wal)
        return src, ends

    def invoke(self, src, fmt, out, *options, catalog=False):
        original = src.read_bytes()
        stdout = io.StringIO()
        args = ["pgwal", str(src), "--format", fmt, "--out", str(out), *options]
        if catalog:
            args += ["--pgdata", str(self.root), "--db", str(NODE[1])]
        tables = {NODE: TableSpec(NODE, "public.recovered", [Column("id", 23, 4, 1)])}
        with patch("pgrec.redo.table_map_from_catalog", return_value=tables), \
                contextlib.redirect_stdout(stdout):
            status = CliRunner(args).run()
        self.assertEqual(src.read_bytes(), original)
        return status, stdout.getvalue()

    def test_commit_crossing_wal_page_respects_aligned_end_lsn(self):
        records = [insert(31, 101), finish(31), insert(32, 202)]
        pos = 40 + sum((len(raw) + 7) & ~7 for raw in records)
        padding_len = BLOCKSZ - 16 - pos
        padding = struct.pack("<IIQBBHI", padding_len, 0, 0, 0, 0, 0, 0)
        records += [padding.ljust(padding_len, b"\0"), finish(32)]
        src, ends = self.write_wal(records)
        for name, limit, expected in [("partial", ends[-1] - 8, False),
                                     ("complete", ends[-1], True)]:
            out = self.root / f"{name}.sql"
            rc, log = self.invoke(src, "sql", out, "--end-lsn", str(limit), catalog=True)
            self.assertEqual(rc, 0, log)
            self.assertIn("VALUES (101)", out.read_text())
            self.assertEqual("VALUES (202)" in out.read_text(), expected)

    def test_prepared_transaction_requires_prepared_finish(self):
        def prepare(xid):
            return record(xid, 0x10, struct.pack("<III", 0x57F94534, 68, xid) + bytes(52),
                          manager=1)

        def commit_prepared(xid):
            return record(0, 0xB0, bytes(8) + struct.pack("<II", 16, xid), manager=1)

        src, _ = self.write_wal([insert(31, 101), prepare(31), finish(31),
                                 insert(32, 202), prepare(32), commit_prepared(32),
                                 insert(33, 303), commit_prepared(33)])
        out = self.root / "prepared.sql"
        rc, log = self.invoke(src, "sql", out, catalog=True)
        self.assertNotIn("VALUES (101)", out.read_text())
        self.assertIn("VALUES (202)", out.read_text())
        self.assertIn("VALUES (303)", out.read_text())
        self.assertEqual(rc, 1, log)
        self.assertIn("conflicting XIDs=1", log)

    def test_malformed_xact_fails_sql_and_copy_status_but_preserves_verified_rows(self):
        src, _ = self.write_wal([insert(31, 101), record(31, 0, b"x", manager=1),
                                  insert(32, 202), finish(32)])
        for fmt in ("sql", "copy"):
            with self.subTest(fmt=fmt):
                out = self.root / fmt
                rc, log = self.invoke(src, fmt, out, catalog=True)
                self.assertEqual(rc, 1, log)
                self.assertIn("malformed XACT records=1", log)
                files = [out] if fmt == "sql" else list(out.rglob("*.data"))
                data = "".join(path.read_text() for path in files)
                self.assertIn("202", data)
                self.assertNotIn("101", data)

    def test_json_lsn_at_four_gib_round_trips_into_cli_filter(self):
        src, _ = self.write_wal([insert(31, 101), finish(31)], base=1 << 32)
        out = self.root / "high.jsonl"
        rc, log = self.invoke(src, "json", out)
        self.assertEqual(rc, 0, log)
        lsn = json.loads(out.read_text().splitlines()[0])["lsn"]
        self.assertEqual(lsn, "1/28")
        filtered = self.root / "filtered.jsonl"
        rc, log = self.invoke(src, "json", filtered, "--start-lsn", lsn, "--end-lsn", lsn)
        self.assertEqual(rc, 0, log)
        self.assertEqual(len(filtered.read_text().splitlines()), 1)
        invalid = self.root / "invalid.jsonl"
        rc, log = self.invoke(src, "json", invalid, "--start-lsn", "0/100000028")
        self.assertNotEqual(rc, 0, log)
        self.assertFalse(invalid.exists())

    def test_csv_resolves_default_tablespace_alias(self):
        src, _ = self.write_wal([insert(31, 101), finish(31)])
        out = self.root / "rows.csv"
        rc, log = self.invoke(src, "csv", out, "--cols", "id:int4", "--rnode", "0,40960,40966")
        self.assertEqual(rc, 0, log)
        self.assertIn("101", out.read_text())
        self.assertIn("rows: 1", log)

    def test_catalog_scope_mismatch_is_error_before_creating_output(self):
        src, _ = self.write_wal([insert(31, 101), finish(31)])
        out = self.root / "wrong.sql"
        rc, log = self.invoke(src, "sql", out, "--rnode", "0,40960,40967", catalog=True)
        self.assertNotEqual(rc, 0, log)
        self.assertIn("does not match any table", log)
        self.assertFalse(out.exists())
