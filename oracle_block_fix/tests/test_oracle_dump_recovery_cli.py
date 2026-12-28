"""End-to-end regressions using synthetic Oracle dump files."""
import csv
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest


ENTRY = Path(__file__).resolve().parents[1] / "oracle_block_fix.py"


def classic(statements, charset=873):
    return b"EXPORT:V11.02.00" + struct.pack(">H", charset) + b"\x00" + statements


def table(name, value):
    return b"EXP:TABLE:" + name + b"\x00" + struct.pack(">HHH", 1, 1, len(value)) + value


class OracleDumpRecoveryCliTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.source = self.root / "source.dmp"
        self.output = self.root / "out"

    def run_dump(self, payload, command="dumpexp"):
        self.source.write_bytes(payload)
        result = subprocess.run([sys.executable, str(ENTRY), command, str(self.source),
                                 f"OUTPUT={self.output}"],
                                cwd=self.root, capture_output=True, text=True, timeout=15)
        self.assertEqual(self.source.read_bytes(), payload)
        return result

    def rows(self, name):
        with (self.output / name).open(encoding="utf-8", newline="") as stream:
            return list(csv.reader(stream))

    def test_classic_finds_a_statement_spanning_original_scan_boundary(self):
        statement = b"CREATE TABLE APP.LATE_TABLE (ID NUMBER)"
        prefix = classic(b"")
        payload = prefix + bytes(4090-len(prefix)) + statement
        result = self.run_dump(payload)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.rows("source_tables.csv"), [["name"], ["APP.LATE_TABLE"]])

    def test_classic_preserves_qualified_and_case_sensitive_names(self):
        result = self.run_dump(classic(
            b'create\tTABLE app . "MiXeD" (id number)\n'
            b'CREATE TABLE APP.MIXED (id number)\n'
            b'CREATE TABLE "App.A"."A""B" (id number)\n'
            b'CREATE TABLE app.mixed (id number)\n'))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.rows("source_tables.csv"), [
            ["name"], ['APP."MiXeD"'], ["APP.MIXED"], ['"App.A"."A""B"'],
        ])

    def test_classic_uses_declared_character_set(self):
        for charset, codec, name in ((873, "utf-8", "客户🧾"), (850, "gbk", "客户账目")):
            with self.subTest(charset=charset):
                self.output = self.root / str(charset)
                result = self.run_dump(classic(f'CREATE TABLE APP."{name}" (id number)'.encode(codec), charset))
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(self.rows("source_tables.csv"), [["name"], [f'APP."{name}"']])
        self.output = self.root / "invalid"
        result = self.run_dump(classic(b'CREATE TABLE "\x81" (id number)\nCREATE TABLE GOOD (id number)'))
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("1 table identifiers could not be decoded", result.stdout)
        self.assertEqual(self.rows("source_tables.csv"), [["name"], ["GOOD"]])

    def test_truncated_table_exports_valid_prefix_and_later_table(self):
        bad_row = struct.pack(">HH", 1, 60000) + b"truncated"
        result = self.run_dump(table(b"FIRST", b"ok") + bad_row + table(b"NEXT", b"later") + b"\x00\x00")
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("FIRST", result.stdout)
        self.assertIn("truncated", result.stdout)
        self.assertEqual(self.rows("FIRST_1.partial.csv"), [["COL1"], ["ok"]])
        self.assertFalse((self.output / "FIRST_1.csv").exists())
        self.assertEqual(self.rows("NEXT_2.csv"), [["COL1"], ["later"]])
        self.output = self.root / "missing_end"
        result = self.run_dump(table(b"LAST", b"complete row"))
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertEqual(self.rows("LAST_1.partial.csv"), [["COL1"], ["complete row"]])

    def test_exports_do_not_overwrite_previous_artifacts_or_link_targets(self):
        self.output.mkdir()
        metadata = self.output / "source_tables.csv"
        metadata.write_bytes(b"existing inventory")
        result = self.run_dump(classic(b"CREATE TABLE OLD (ID NUMBER)"))
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertEqual(metadata.read_bytes(), b"existing inventory")

        existing = self.root / "existing.csv"
        existing.write_bytes(b"existing export")
        os.link(existing, self.output / "FIRST_1.csv")
        payload = table(b"FIRST", b"one") + b"\x00\x00" + table(b"NEXT", b"two") + b"\x00\x00"
        result = self.run_dump(payload)
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertEqual(existing.read_bytes(), b"existing export")
        self.assertEqual(self.rows("NEXT_2.csv"), [["COL1"], ["two"]])
