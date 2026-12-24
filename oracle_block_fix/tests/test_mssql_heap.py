import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest

from mssql_heap import PAGE, decode, inspect_page, layout

FIELDS = layout("i32,nvarchar,var,raw:2,var")


def record(text="数据库"):
    body = text.encode("utf-16-le")
    end = 19 + len(body)
    return (struct.pack("<BBHi2sHBHHH", 48, 0, 10, -77, b"AB", 5, 16, 2, end, end)
            + body)


def fixture():
    page = bytearray(PAGE)
    page[:2] = bytes([1, 1])
    struct.pack_into("<IH", page, 32, 1, 3)
    struct.pack_into("<H", page, 22, 2)
    struct.pack_into("<HH", page, PAGE-4, 100, 150)
    for off in [100, 150]:
        row = record()
        page[off:off+len(row)] = row
    return page


class HeapTest(unittest.TestCase):
    def inspect(self, data):
        return inspect_page(bytes(data), 1, 3, FIELDS)

    def test_reverse_slots(self):
        rows = self.inspect(fixture())["rows"]
        self.assertEqual([r["offset"] for r in rows], [150, 100])
        self.assertEqual(rows[0]["values"], [-77, "数据库", "", "4142", None])
        self.assertEqual(rows[0]["raw"], record().hex())

    def test_fixed_null(self):
        data = struct.pack("<BBHqHB", 16, 0, 12, -8, 1, 1)
        self.assertEqual(decode(data, layout("i64")), ([None], 15))

    def test_bad_slot(self):
        data = fixture()
        struct.pack_into("<H", data, PAGE-2, 8191)
        report = self.inspect(data)
        self.assertEqual(report["rows"][0]["slot"], 1)
        self.assertEqual(report["rejected"][0]["slot"], 0)

    def test_duplicate(self):
        data = fixture()
        struct.pack_into("<H", data, PAGE-2, 100)
        self.assertFalse(self.inspect(data)["rows"])

    def test_neighbor(self):
        data = fixture()
        struct.pack_into("<HH", data, 115, 51, 51)
        report = self.inspect(data)
        self.assertEqual(len(report["rows"]), 1)
        self.assertEqual(report["rejected"][0]["error"], "bad_variable_range")

    def test_invalid_unicode(self):
        data = bytearray(record("A"))
        data[-2:] = bytes([0, 216])
        self.assertEqual(decode(data, FIELDS)[0][1]["hex"], "00d8")

    def test_no_guess(self):
        for off, value in [(0, 0x3c), (1, 1), (12, 0), (16, 128)]:
            data = bytearray(record())
            data[off] = value
            with self.assertRaises(ValueError):
                decode(data, FIELDS)

    def test_identity(self):
        for off in (0, 1, 3, 32, 36):
            page = fixture()
            page[off] ^= 1
            with self.assertRaises(ValueError):
                self.inspect(page)

    def test_short(self):
        for n in range(len(record())):
            with self.assertRaises(ValueError):
                decode(record()[:n], FIELDS)

    def test_corruption_stays_local(self):
        import random
        rng = random.Random(712)
        for _ in range(500):
            data = fixture()
            data[rng.randrange(100, 125)] ^= rng.randrange(1, 256)
            report = self.inspect(data)
            self.assertEqual(report["rows"][0]["raw"], record().hex())
            for row in report["rows"]:
                if row["offset"] == 100:
                    self.assertLessEqual(row["length"], 50)

    def test_partial_columns(self):
        data = fixture()
        struct.pack_into("<H",data,117,51)
        report = self.inspect(data)
        self.assertEqual(report["rejected"][0]["partial_columns"],
                         {"1":-77,"2":"数据库","4":"4142"})
        self.assertEqual(len(report["rows"]),1)
        data[100] = 255
        self.assertNotIn("partial_columns",self.inspect(data)["rejected"][0])

    def test_batch(self):
        import hashlib
        with tempfile.TemporaryDirectory() as tmp:
            src, copy, mf, prior = [Path(tmp)/n for n in ("src","mirror","hash","retry")]
            good = fixture()
            torn = fixture()
            torn[119:121] = bytes([0,216])
            image = bytes(PAGE)+torn
            src.write_bytes(image)
            copy.write_bytes(bytes(PAGE)+good)
            mf.write_text(json.dumps(dict(file_id=3,pages={"1":hashlib.sha256(good).hexdigest()})))
            def scan(*args):
                return subprocess.run([sys.executable,"-m","mssql_heap",str(src),*args,
                    "--file-id","3","--layout","i32,nvarchar,var,raw:2,var","--summary"],
                    cwd=Path(__file__).resolve().parents[1],capture_output=True)
            run = scan("1:3","1","--strict")
            self.assertEqual(run.returncode,1,run.stderr)
            warn,error,summary = map(json.loads,run.stdout.splitlines())
            self.assertEqual(summary["summary"]["pages"],2)
            self.assertEqual(warn["warnings"][0]["column"],2)
            self.assertEqual(error["error"],"short_page")
            self.assertEqual(scan("1","--strict").returncode,1)
            self.assertEqual(scan("1").returncode,0)
            prior.write_bytes(run.stdout)
            run = scan("2","--retry",str(prior),"--mirror",str(copy),"--hashes",str(mf))
            error,recovered,summary = map(json.loads,run.stdout.splitlines())
            self.assertEqual(error["error"],"missing_or_invalid_digest")
            self.assertEqual(recovered["rows"][1]["values"][1],"数据库")
            self.assertEqual(summary["summary"]["fallback"],1)
            self.assertEqual(recovered["attempts"][0]["error"],"digest_mismatch")
            self.assertEqual(src.read_bytes(),image)
            self.assertEqual(copy.read_bytes(),bytes(PAGE)+good)
            self.assertNotEqual(scan("1","--mirror",str(copy)).returncode,0)
            prior.write_text(json.dumps(dict(warn,file_id=2)))
            self.assertNotEqual(scan("--retry",str(prior)).returncode,0)

    def test_cli(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"offline.ndf"
            original = bytes(PAGE) + fixture()
            path.write_bytes(original)
            run = subprocess.run([sys.executable, "-m", "mssql_heap", str(path), "2", "1",
                                  "--file-id", "3", "--layout", "i32,nvarchar,var,raw:2,var"],
                                 cwd=Path(__file__).resolve().parents[1], capture_output=True)
            self.assertEqual(run.returncode, 1)
            error, report = map(json.loads, run.stdout.splitlines())
            self.assertEqual(error["error"], "short_page")
            self.assertEqual(len(report["rows"]), 2)
            self.assertEqual(path.read_bytes(), original)
