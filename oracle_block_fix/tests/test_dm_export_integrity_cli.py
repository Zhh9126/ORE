"""DM8 export checks using synthetic datafile pages."""
import contextlib
import csv
import io
import struct
import tempfile
import unittest
from pathlib import Path

from cli.commands import CliRunner
from test_dmrec import _mk_page, _mk_row, _user_row


def page(storage, *rows, number=0):
    data = bytearray(_mk_page(list(rows), number))
    struct.pack_into("<I", data, 0x3a, storage)
    return bytes(data)


class DMExportIntegrityTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def export(self, image, *options, cols="id:int4,name:varchar"):
        src, out = self.root / "source.dbf", self.root / "recovered.csv"
        src.write_bytes(image)
        log = io.StringIO()
        with contextlib.redirect_stdout(log), contextlib.redirect_stderr(log):
            rc = CliRunner(["dmrecover", str(src), "LAYOUT=dmdul", "COLS="+cols,
                            "OUTPUT="+str(out), *options]).run()
        self.assertEqual(src.read_bytes(), image)
        return rc, out, log.getvalue()

    def test_strict_csv_keeps_rows_and_reports_truncated_source(self):
        rc, out, log = self.export(page(7, _user_row(1, b"ok")) + page(7, _user_row(2, b"ok"), number=1) + b"torn", "--strict")
        self.assertEqual(rc, 1, log)
        self.assertIn("trailing_bytes=4", log)
        with out.open(newline="") as stream:
            self.assertEqual([r["id"] for r in csv.DictReader(stream)], ["1", "2"])

    def test_sql_stays_evidence_only_when_another_segment_cannot_decode(self):
        broken = bytearray(_user_row(2, b"bad"))
        broken[2] = 2
        rc, out, log = self.export(page(7, _user_row(1, b"ok")) + page(9, broken, number=1), "FORMAT=sql")
        self.assertEqual(rc, 1, log)
        self.assertNotIn("INSERT INTO", out.read_text())
        self.assertIn("mixed_segments", out.read_text())

    def test_column_names_cannot_replace_export_metadata(self):
        for cols in ("_SEG:int4,name:varchar", "dup:int4,DUP:varchar"):
            with self.subTest(cols=cols):
                rc, out, log = self.export(page(7, _user_row(1, b"ok")) + page(7, _user_row(2, b"ok"), number=1), cols=cols)
                self.assertNotEqual(rc, 0, log)
                self.assertFalse(out.exists())
                self.assertIn("duplicate or reserved", log)

    def test_existing_segment_export_refuses_group_before_writing(self):
        occupied = self.root / "recovered.seg9.csv"
        occupied.write_bytes(b"protected")
        rc, out, log = self.export(page(7, _user_row(1, b"ok")) + page(9, _user_row(2, b"ok"), number=1))
        self.assertEqual(rc, 1, log)
        self.assertFalse(out.exists())
        self.assertFalse((self.root / "recovered.seg7.csv").exists())
        self.assertEqual(occupied.read_bytes(), b"protected")

    def test_wide_row_marked_possible_migration_stays_out_of_sql(self):
        wide = _mk_row((1, b"x"*2300, 1.0, b""))
        rc, out, log = self.export(page(7, wide) + page(7, wide, number=1), "FORMAT=sql",
                                   cols="id:int4,name:varchar,salary:float8,note:varchar")
        self.assertEqual(rc, 1, log)
        self.assertNotIn("INSERT INTO", out.read_text())
        self.assertIn("possible_migrated_row", out.read_text())

    def dm_cli(self, image, *options, cols="id:int4,name:varchar"):
        import subprocess
        import sys

        src = self.root / "source.dbf"
        src.write_bytes(image)
        cmd = [sys.executable, "oracle_block_fix.py", "dmrecover", str(src), "LAYOUT=dmdul"]
        if cols is not None:
            cmd.append("COLS=" + cols)
        run = subprocess.run(cmd + list(options), cwd=Path(__file__).resolve().parents[1],
                             capture_output=True, text=True, timeout=15)
        self.assertEqual(src.read_bytes(), image)
        return run

    def test_unparsed_foreign_storage_leaf_blocks_mixed_sql(self):
        out = self.root / "checked.sql"
        broken = bytearray(page(9, _user_row(2, b"other"), number=2))
        struct.pack_into("<H", broken, 0x24, 0)
        image = page(7, _user_row(1, b"ok")) + page(7, _user_row(3, b"ok"), number=1) + broken
        run = self.dm_cli(image, "FORMAT=sql", "OUT="+str(out))
        self.assertEqual(run.returncode, 1, run.stdout + run.stderr)
        self.assertIn("rejected_data_pages=1", run.stdout)
        self.assertIn("mixed_segments", out.read_text())
        self.assertNotIn("INSERT INTO", out.read_text())
        selected = self.root / "selected.sql"
        scoped = self.dm_cli(image, "FORMAT=sql", "OUT="+str(selected), "--segment", "7")
        self.assertEqual(scoped.returncode, 0, scoped.stdout + scoped.stderr)
        self.assertEqual(selected.read_text().count("INSERT INTO"), 2)

    def test_strict_csv_flags_uncertain_values_but_keeps_evidence(self):
        out = self.root / "checked.csv"
        image = page(7, _user_row(1, b"\xff")) + page(7, _user_row(2, b"ok"), number=1)
        run = self.dm_cli(image, "OUT="+str(out), "CHARSET=utf-8", "--strict")
        self.assertEqual(run.returncode, 1, run.stdout + run.stderr)
        self.assertIn("uncertain_rows=1", run.stdout)
        with out.open(newline="", encoding="utf-8") as stream:
            rows = list(csv.DictReader(stream))
        self.assertEqual([r["id"] for r in rows], ["1", "2"])
        self.assertIn("invalid_text", rows[0]["_warnings"])

    def test_deleted_only_salvage_does_not_decode_corrupt_live_rows(self):
        import json

        live = bytearray(_user_row(1, b"corrupt"))
        live[2] = 2
        deleted = bytearray(_user_row(2, b"wanted"))
        deleted[0] |= 0x80
        image = page(7, live, deleted) + page(7, deleted, number=1)
        run = self.dm_cli(image, "--salvage", "--page-size", "8192", "--deleted-only", "--strict")
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        report = json.loads(run.stdout)
        self.assertEqual([r["values"] for r in report["rows"]], [[2, "wanted"]] * 2)
        self.assertEqual(report["rejected_rows"], [])

    def test_auto_dictionary_csv_reports_truncated_capture(self):
        from test_dmrec import _cols_row, _objs_row

        dictionary = self.root / "SYSTEM.DBF"
        dict_data = _mk_page([_objs_row("EMP", 0x0C05)], 0) + _mk_page([
            _cols_row("ID", "INT", 1, 4, 0x0C05),
            _cols_row("NAME", "VARCHAR", 2, 50, 0x0C05),
        ], 1)
        dictionary.write_bytes(dict_data)
        out = self.root / "auto"
        image = page(7, _user_row(1, b"one")) + page(7, _user_row(2, b"two"), number=1) + b"torn"
        run = self.dm_cli(image, "DICT="+str(dictionary), "AUTO=1", "OUT="+str(out), cols=None)
        self.assertEqual(run.returncode, 1, run.stdout + run.stderr)
        self.assertIn("trailing_bytes=4", run.stdout)
        with (self.root / "auto.seg7.EMP.csv").open(newline="") as stream:
            self.assertEqual([r["ID"] for r in csv.DictReader(stream)], ["1", "2"])
        self.assertEqual(dictionary.read_bytes(), dict_data)

    def test_invalid_column_spec_fails_before_export(self):
        out = self.root / "recovered.csv"
        image = page(7, _user_row(1, b"one")) + page(7, _user_row(2, b"two"), number=1)
        for spec in ("id:int4,typo,name:varchar", "id:int4,name:varchar(garbage)"):
            with self.subTest(spec=spec):
                run = self.dm_cli(image, "OUT="+str(out), cols=spec)
                self.assertEqual(run.returncode, 2, run.stdout + run.stderr)
                self.assertIn("invalid DM column definition", run.stdout)
                self.assertFalse(out.exists())
