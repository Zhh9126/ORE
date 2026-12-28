"""Recovery of trusted native ZLOB index and fragment data through ORE's CLI."""
import hashlib
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib

import test_mysql_pagezip as zip_fixtures
import test_mysql_lob_checked as lob_fixtures
from test_mysql_myscan_physical import PAGE, compact, index_page
from mysqlrec.innodb import write_checksum


PROJECT = Path(__file__).resolve().parents[1]
ZIP = 1024


class NativeZlobIntegrityCliTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.source = self.root / "source.ibd"

    def run_cli(self, image, options):
        self.source.write_bytes(image)
        result = subprocess.run([sys.executable, "-m", "mysqlrec", "mysql-recover",
                                 "recover", str(self.source), *options],
                                cwd=PROJECT, capture_output=True, text=True, timeout=15)
        self.assertEqual(self.source.read_bytes(), image)
        return result

    def pagezip(self, expected, captured, ref, *, offset_copy=None, exports=False,
                truncate=0):
        leaf = bytearray(zip_fixtures.ClusteredTest().frame(
            slots=(127,), records=1, heap_top=166, descriptor=bytes([9, 27, 127, 1]),
            stream=bytes([22, 192])+b"key1AB"))
        leaf[-35:-15] = ref
        image = bytearray((max(7, *captured)+1)*ZIP)
        for n, page in {7: leaf, **captured}.items():
            image[n*ZIP:(n+1)*ZIP] = page
        entries = {n: dict(page=n, sha256=hashlib.sha256(page).hexdigest())
                   for n, page in expected.items()}
        if offset_copy:
            n, offset = offset_copy
            image.extend(bytes(max(0, offset+ZIP-len(image))))
            image[offset:offset+ZIP] = expected[n]
            entries[n]["byte_offsets"] = [offset]
        manifest = self.root / "leaves.json"
        manifest.write_text(json.dumps(dict(index_id=1234, space_id=0, page_size=ZIP,
              pages=[dict(page=7, records=1, sha256=hashlib.sha256(leaf).hexdigest())],
              lob_pages=list(entries.values()))))
        options = ["PAGEZIP=1", "PAGESIZE=1024", "SPACE_ID=0", "INDEX_ID=1234", "BLOB=1",
                   "COLS=id:int4!,v:blob!", f"LEAF_MANIFEST={manifest}"]
        if exports:
            options.append(f"LOB_DIR={self.root / 'parts'}")
        result = self.run_cli(bytes(image[:len(image)-truncate]), options)
        row, summary = map(json.loads, result.stdout.splitlines())
        return result, row, summary

    def test_ordinary_tablespace_dispatches_native_zlob_first(self):
        root, ref = lob_fixtures.CheckedLobReaderTests().indexed()
        leaf = bytearray(index_page([compact(160, 7, b"AB"+ref, lengths=b"\x16\xc0")]))
        struct.pack_into(">Q", leaf, 66, 42)
        write_checksum(leaf)
        out = self.root / "normal.sql"
        result = self.run_cli(bytes(leaf)+bytes(4*PAGE)+root,
                              ["PAGESIZE=4096", "INDEX_ID=42", "BLOB=1",
                               "COLS=id:int!,v:blob!", f"OUT={out}"])
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn("(7, 'ABsample')", out.read_text())

    def test_trusted_root_recovers_count_and_reciprocal_index_link_together(self):
        root, fragment, ref = lob_fixtures.CheckedLobReaderTests().shared()
        torn = bytearray(root)
        struct.pack_into(">I", torn, 88, 0)
        struct.pack_into(">IH", torn, 136, 5, 400)
        good = {5: root, 6: fragment}
        result, row, _ = self.pagezip(good, {**good, 5: torn}, ref)
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertEqual(row["values"]["v"], "ABonemiddleend")
        self.assertEqual(row["lobs"][0]["pages"][0]["repair"]["method"], "index_count_links")

    def test_far_unaligned_fragment_copy_uses_file_geometry_not_read_count(self):
        root, fragment, ref = lob_fixtures.CheckedLobReaderTests().shared()
        good = {5: root, 6: fragment}
        location = 4101*ZIP+31
        result, row, _ = self.pagezip(good, {5: root, 6: bytes(ZIP)}, ref,
                                      offset_copy=(6, location))
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertEqual(row["values"]["v"], "ABonemiddleend")
        trace = row["lobs"][0]["pages"][1]
        self.assertEqual(trace["repair"], {"method": "byte_offsets", "sources": [location]})
        result, row, _ = self.pagezip(good, {5: root, 6: bytes(ZIP)}, ref,
                                      offset_copy=(6, location), truncate=1)
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("byte offset exceeds the capture bounds", row["lobs"][0]["error"])
        self.assertNotIn("values", row)

    def test_trusted_link_can_be_repaired_when_wrong_page_is_also_listed(self):
        root, fragment, ref = lob_fixtures.CheckedLobReaderTests().shared()
        good = {5: root, 6: fragment, 8: bytes(ZIP)}
        torn = bytearray(root)
        struct.pack_into(">I", torn, 184, 8)
        result, row, _ = self.pagezip(good, {**good, 5: torn}, ref)
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertEqual(row["values"]["v"], "ABonemiddleend")
        self.assertEqual(row["lobs"][0]["pages"][0]["repair"]["method"], "index_start_page")
        # With an inline FIRST prefix, the successor can collide in the same way.
        original, _ = lob_fixtures.CheckedLobReaderTests().indexed()
        root = original[:ZIP]
        struct.pack_into(">III", root, 4, 5, 0, 6)
        struct.pack_into(">I", root, 34, 0)
        data = bytearray(ZIP)
        struct.pack_into(">I", data, 4, 6)
        struct.pack_into(">I", data, 12, 0xffffffff)
        data[25] = 26
        packed = zlib.compress(b"sample")
        struct.pack_into(">I", root, 54, 4)
        struct.pack_into(">I", data, 39, len(packed)-4)
        data[49:49+len(packed)-4] = packed[4:]
        torn = bytearray(root)
        struct.pack_into(">I", torn, 12, 8)
        good = {5: root, 6: data, 8: bytes(ZIP)}
        result, row, _ = self.pagezip(good, {**good, 5: torn}, struct.pack(">IIIQ", 0, 5, 1, 6))
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertEqual(row["values"]["v"], "ABsample")
        self.assertEqual(row["lobs"][0]["pages"][0]["repair"]["method"], "first_next_link")

    def test_one_failed_fragment_probe_does_not_hide_repairable_siblings(self):
        root, fragment, ref = lob_fixtures.CheckedLobReaderTests().shared()
        torn = bytearray(fragment)
        struct.pack_into(">H", torn, 1010, 0)
        struct.pack_into(">H", torn, 284, 65535)
        result, row, summary = self.pagezip({5: root, 6: fragment}, {5: root, 6: torn}, ref,
                                           exports=True)
        self.assertEqual(result.returncode, 0, result.stdout)
        lob = row["lobs"][0]
        self.assertEqual(row["values"]["v"], "ABonemiddleend")
        self.assertTrue(any(p["page"] == 6 and p.get("verified") is False for p in lob["pages"]))
        self.assertTrue(any(p.get("repair", {}).get("method") == "fragment_directory_offset"
                            for p in lob["pages"]))
        self.assertEqual(summary["verified_lob_pages"], 2)
        self.assertEqual(summary["failed_lob_pages"], [])
        self.assertEqual([(p["offset"], (self.root / "parts" / p["file"]).read_bytes())
                          for p in lob["exports"]], [(0, b"ABonemiddleend")])
