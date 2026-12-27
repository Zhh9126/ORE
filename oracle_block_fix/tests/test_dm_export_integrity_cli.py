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
