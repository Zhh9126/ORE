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
