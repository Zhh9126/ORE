"""CLI regression cases for raw PostgreSQL-family heap recovery."""
import contextlib
import csv
import io
import struct
import tempfile
import unittest
from pathlib import Path

from cli.commands import CliRunner
import test_pgrec


def tuple_bytes(value):
    page = test_pgrec.StreamStopTest._page(20, value)
    return page[struct.unpack_from("<H", page, 14)[0]:]


def page(*items):
    data = bytearray(8192)
    struct.pack_into("<4H", data, 12, 24+4*len(items), min(i[0] for i in items), 8192, 0x2004)
    for slot, (start, payload, state) in enumerate(items):
        data[start:start+len(payload)] = payload
        struct.pack_into("<I", data, 24+slot*4, start | state<<15 | len(payload)<<17)
    return data


class PgCarveIntegrityTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.source = self.root / "disk.img"
        self.out = self.root / "recovered.csv"

    def run_cli(self, args):
        log = io.StringIO()
        with contextlib.redirect_stdout(log), contextlib.redirect_stderr(log):
            code = CliRunner(args).run()
        return code, log.getvalue()

    def carve(self, data, *, via_kb=False, code=0):
        self.source.write_bytes(data)
        cmd = ["kbrecover", "--carve", str(self.source), "--deleted", "0"] if via_kb else [
            "pgcarve", str(self.source)]
        rc, log = self.run_cli(cmd + ["--cols", "id:int4,val:text", "--out", str(self.out)])
        self.assertEqual(self.source.read_bytes(), data)
        self.assertEqual(rc, code, log)
        with self.out.open(newline="") as stream:
            return list(csv.DictReader(stream)), log

    def test_output_alias_cannot_overwrite_source(self):
        data = page((8000, tuple_bytes(7), 1))
        self.source.write_bytes(data)
        self.out.hardlink_to(self.source)
        code, _ = self.run_cli(["pgcarve", str(self.source), "--out", str(self.out)])
        self.assertNotEqual(code, 0)
        self.assertEqual(self.source.read_bytes(), data)

    def test_equal_values_in_distinct_slots_are_both_recovered(self):
        row = tuple_bytes(7)
        rows, _ = self.carve(page((8000, row, 1), (8100, row, 1)))
        self.assertEqual([r["id"] for r in rows], ["7", "7"])

    def test_overlapping_slots_are_excluded_without_losing_the_neighbor(self):
        first = tuple_bytes(7)
        data = page((7900, first, 1), (7920, tuple_bytes(9), 1), (8100, tuple_bytes(11), 1))
        rows, log = self.carve(data, code=1)
        self.assertEqual([r["id"] for r in rows], ["11"])
        self.assertIn("slot conflicts", log)

    def test_kbrecover_carve_fallback_honors_deleted_filter(self):
        data = page((8000, tuple_bytes(7), 3), (8100, tuple_bytes(11), 1))
        rows, _ = self.carve(data, via_kb=True)
        self.assertEqual([r["id"] for r in rows], ["11"])

    def test_empty_carve_is_reported_as_incomplete(self):
        rows, log = self.carve(bytes(8192), code=1)
        self.assertEqual(rows, [])
        self.assertIn("no recoverable rows", log)

    def test_kb_json_carve_preserves_format_and_physical_evidence(self):
        import json

        data = page((8000, tuple_bytes(7), 1))
        self.source.write_bytes(data)
        rc, log = self.run_cli(["kbrecover", "--carve", str(self.source), "--format", "json",
                               "--cols", "id:int4,val:text", "--out", str(self.out)])
        self.assertEqual(rc, 0, log)
        recovered, = json.loads(self.out.read_text())
        self.assertEqual((recovered["id"], recovered["_offset"], recovered["_source"]),
                         (7, 8000, self.source.name))
        self.assertEqual(self.source.read_bytes(), data)

    def test_directory_carve_keeps_relative_source_of_equal_offsets(self):
        captures = self.root/"captures"
        inputs = {}
        for directory, ident in (("a", 7), ("b", 9)):
            path = captures/directory/"rel.0"
            path.parent.mkdir(parents=True)
            inputs[path] = page((8000, tuple_bytes(ident), 1))
            path.write_bytes(inputs[path])
        for raw in (True, False):
            out = self.root/("raw.csv" if raw else "typed.csv")
            cmd = ["pgcarve", str(captures), "--out", str(out)]
            if not raw:
                cmd += ["--cols", "id:int4,val:text"]
            rc, log = self.run_cli(cmd)
            self.assertEqual(rc, 0, log)
            with out.open(newline="") as stream:
                rows = list(csv.DictReader(stream))
            self.assertEqual({(row["_source"], row["_page_offset"]) for row in rows},
                             {("a/rel.0", "0"), ("b/rel.0", "0")})
        self.assertEqual({path:path.read_bytes() for path in inputs}, inputs)

    def test_typed_carve_reports_undecodable_rows_and_exports_healthy_neighbor(self):
        bad = bytearray(tuple_bytes(7))
        bad[28] = 255  # Short varlena length exceeds the recorded tuple size.
        data = page((8000, bad, 1), (8100, tuple_bytes(9), 1))
        rows, log = self.carve(data, via_kb=True, code=1)
        self.assertEqual([r["id"] for r in rows], ["9"])
        self.assertIn("1 undecodable row", log)

    def test_raw_carve_rejects_invalid_tuple_header_offset(self):
        bad = bytearray(tuple_bytes(7))
        bad[22] = 8  # The declared data start points into the transaction fields.
        data = page((8000, bad, 1), (8100, tuple_bytes(9), 1))
        self.source.write_bytes(data)
        rc, log = self.run_cli(["pgcarve", str(self.source), "--out", str(self.out)])
        self.assertEqual(rc, 1, log)
        self.assertIn("1 invalid slot", log)
        with self.out.open(newline="") as stream:
            self.assertEqual([row["_offset"] for row in csv.DictReader(stream)], ["8100"])
        self.assertEqual(self.source.read_bytes(), data)

    def test_overlapping_false_page_cannot_win_with_conflicting_slots(self):
        true = page((8000, tuple_bytes(19), 1))
        damaged = bytearray(tuple_bytes(3))
        damaged[28] = 1  # Invalid external pointer inside the false page.
        false = page((2000, tuple_bytes(1), 1), (2008, tuple_bytes(2), 1),
                     (2016, damaged, 1))
        capture = bytearray(bytes(512)+true)
        capture[:512] = false[:512]
        capture[2000:2100] = false[2000:2100]
        rows, _ = self.carve(capture)
        self.assertEqual([(r["id"], r["_page_offset"]) for r in rows], [("19", "512")])
