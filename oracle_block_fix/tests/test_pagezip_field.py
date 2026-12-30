import hashlib
import io
import json
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib
from pathlib import Path

from mysqlrec.pagezip_field import extract, LobError
if __package__:
    from . import test_mysql_pagezip as zipfix, test_zlob_external_index as idx
else:
    import test_mysql_pagezip as zipfix, test_zlob_external_index as idx

VALUE = b"XYonemiddleend"
DIGEST = hashlib.sha256(VALUE).hexdigest()


def image(bad=None, slack=b"pad", log=b"\x04\xc0\x16key2AB\x04\xc0\x16key2XY\0"):
    fixture = idx.ExternalIndex()
    fixture.setUp()
    pages = fixture.pages
    # Move the last index node off page 7 to make room for the leaf.
    pages[9] = pages.pop(7)
    struct.pack_into(">I", pages[9], 4, 9)
    struct.pack_into(">I", pages[8], 45, 9)
    struct.pack_into(">I", pages[5], 98, 9)
    if bad is not None:
        pos = 208 + 80 * bad
        packed = zlib.compress(b"bad")
        pages[6][pos:pos+len(packed)] = packed
    leaf = bytearray(zipfix.ClusteredTest().frame(
        slots=(127, 176), records=2, heap_top=215, descriptor=bytes([9, 27, 127, 1]),
        stream=b"\x16\xc0key1AB" + slack, modification_log=log))
    leaf[-70:-30] = fixture.ref * 2
    pages[7] = leaf
    return b"".join(pages.get(i, bytes(1024)) for i in range(10))


class Field(unittest.TestCase):
    def read(self, *data, digest=DIGEST, offset=176):
        return extract(list(map(io.BytesIO, data)), 1024, 7, 1234, offset, 2, digest)

    def test_fixed_insert_after_slack(self):
        fixture = zipfix.ClusteredTest()
        page = fixture.frame(slots=(125, 152), heap_top=171,
                             stream=b"key1AApad", modification_log=b"\x04key2BB\0")
        result = fixture.read(page)
        self.assertEqual(result["page"][144:147], b"pad")
        self.assertEqual(result["inserted_heap_numbers"], [3])
        self.assertEqual(result["records"][1]["raw"][:4], b"key2")

    def test_insert_and_overwrite(self):
        value, report = self.read(image())
        self.assertEqual(value, VALUE)
        self.assertEqual(report["replay"], [3, 3])
        self.assertEqual(report["inserted"], [3])
        self.assertEqual(list(report["read_pages"][0]), [7, 5, 8, 9, 6])

    def test_reject_bad_geometry_and_truncated_log(self):
        for data in (image(slack=b"x"), image(log=b"\x04\xc0")):
            with self.assertRaises(ValueError):
                self.read(data)

    def test_no_matching_field(self):
        with self.assertRaises(ValueError):
            self.read(image(), offset=128)
        with self.assertRaises(LobError):
            self.read(image(), digest="0"*64)
        with self.assertRaises(LobError):
            self.read(image(0), image(0))

    def test_cli_complementary_valid_streams(self):
        with tempfile.TemporaryDirectory() as tmp:
            a, b, out = [Path(tmp)/n for n in ("a", "b", "out")]
            a.write_bytes(image(0))
            b.write_bytes(image(2))
            package = Path(tmp)/"field.pyz"
            builder = Path(__file__).resolve().parents[1]/"build_pagezip_field.py"
            subprocess.run([sys.executable, str(builder), str(package)], check=True, cwd=tmp)
            cmd = [sys.executable, "-I", str(package), str(out), str(a), str(b),
                   "--size", "1024", "--leaf", "7", "--index", "1234", "--offset", "176",
                   "--group", "2", "--sha256", DIGEST]
            cwd = tmp
            run = subprocess.run(cmd, cwd=cwd, capture_output=True)
            self.assertEqual(run.returncode, 0, run.stderr)
            self.assertEqual(out.read_bytes(), VALUE)
            ranges = json.loads(run.stdout)["external_ranges"]
            self.assertEqual([r["source"] for r in ranges], [1, 0, 0])
            out.write_bytes(b"keep")
            self.assertNotEqual(subprocess.run(cmd, cwd=cwd, capture_output=True).returncode, 0)
            self.assertEqual(out.read_bytes(), b"keep")
