import json
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from core.heap_mine import mine


def page(order="<"):
    b = bytearray(8192)
    b[:2] = b"\x06\xa2"
    b[20] = 1
    struct.pack_into(order+"BBHhHHHHHHHH", b, 100, 0, 1, 2, -1,
                     22, 7900, 0, 0, 0, 2, 7906, 7900)
    b[8000:8012] = b"\x2c\0\2\1A\xff\x2c\0\2\1B\xff"
    return b


class MineTests(unittest.TestCase):
    def test_torn(self):
        b = page()
        b[15] = 4
        b[16:18] = b"\x01\x02"
        r = mine(bytes(b), columns=2, types=[1, 1])
        self.assertFalse(r["tail_ok"])
        self.assertFalse(r["checksum_ok"])
        self.assertEqual([x["slot"] for x in r["rows"]], [1, 0])
        self.assertEqual(r["rows"][0]["preview"], ["A", None])

    def test_damaged_length(self):
        b = page()
        b[8005] = 99
        a, c = mine(bytes(b), columns=2)["rows"]
        self.assertEqual((a["raw"], a["unknown_columns"]), (["41"], 1))
        self.assertEqual(c["raw"], ["42", None])

    def test_lost_header(self):
        b = page()
        b[:200] = bytes(200)
        self.assertFalse(mine(bytes(b), columns=2)["rows"])
        rows = mine(bytes(b), columns=2, scan_from=7900)["rows"]
        self.assertEqual([x["source"] for x in rows], ["heuristic"]*2)
        b[8006] = 0
        self.assertFalse(mine(bytes(b), columns=2, scan_from=7900)["rows"])

    def test_deleted(self):
        b = page()
        b[8000] = 0x3c
        self.assertEqual(len(mine(bytes(b), columns=2)["rows"]), 1)
        self.assertTrue(mine(bytes(b), columns=2, deleted=True)["rows"][0]["deleted"])

    def test_long_big_endian(self):
        b = page(">")
        b[108:110] = struct.pack(">H", 7500)
        b[118:122] = struct.pack(">HH", 7906, 7500)
        b[7600:7907] = b"\x2c\0\2\xfe\x01\x2c" + b"Z"*300 + b"\xff"
        r = mine(bytes(b), columns=2, order="big")
        self.assertEqual(r["rows"][0]["raw"][0], "5a"*300)

    def test_duplicate(self):
        b = page()
        b[118:120] = b[120:122]
        r = mine(bytes(b), columns=2)
        self.assertEqual(r["rejected_slots"], [0, 1])
        self.assertFalse(r["rows"])

    def test_cli(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)/"sample.dbf"
            p.write_bytes(page())
            run = subprocess.run([sys.executable, "-m", "core.heap_mine", str(p),
                                  "4", "0", "--columns", "2"], capture_output=True,
                                 cwd=Path(__file__).resolve().parents[1])
            self.assertEqual(run.returncode, 1)
            err, ok = map(json.loads, run.stdout.splitlines())
            self.assertEqual(err["error"], "short block")
            self.assertEqual(len(ok["rows"]), 2)
            self.assertEqual(p.read_bytes(), page())
