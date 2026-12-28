"""Regression tests for Page-Zip recovery through the standalone MySQL CLI."""
import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch
import zlib

from mysqlrec.standalone import main
import test_mysql_pagezip as fixtures


class PageZipRecoveryIntegrityCliTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.source = self.root / "source.ibd"
        self.leaves = self.root / "leaves.json"

    def recover(self, image, *options, columns="id:int4!,v:int2!"):
        self.source.write_bytes(image)
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            result = main(["mysql-recover", "recover", str(self.source), "PAGEZIP=1",
                           "PAGESIZE=1024", "SPACE_ID=0", "INDEX_ID=1234",
                           "COLS="+columns, *options])
        self.assertEqual(self.source.read_bytes(), image)
        return result, output.getvalue()

    @staticmethod
    def set_page(raw, number):
        result = bytearray(raw)
        struct.pack_into(">I", result, 4, number)
        return result

    def manifest(self, pages):
        entries = [dict(page=n, records=2, sha256=hashlib.sha256(data).hexdigest())
                   for n, data in pages.items()]
        self.leaves.write_text(json.dumps(dict(index_id=1234, space_id=0, page_size=1024,
                                               pages=entries)), encoding="utf-8")
        return "LEAF_MANIFEST="+str(self.leaves)

    def test_leaf_manifest_scopes_read_budget_and_recovers_page_zero(self):
        frame = fixtures.ClusteredTest().frame()
        pages = {n: self.set_page(frame, n) for n in range(80)}
        option = self.manifest(pages)
        damaged = bytearray(pages[0])
        damaged[25] = 0
        image = bytes(damaged) + b"".join(pages[n] for n in range(1, 80))
        result, output = self.recover(image, option, "STOP_PAGE=2")
        self.assertEqual(result, 0, output)
        first, second, summary = map(json.loads, output.splitlines())
        self.assertEqual(first["leaf_repair"]["method"], "leaf_identity")
        self.assertEqual([first["page"], second["page"]], [0, 1])
        self.assertEqual(summary["verified_pages"], 2)

    def test_duplicate_manifest_fields_fail_before_recovery(self):
        leaf = fixtures.ClusteredTest().frame()
        option = self.manifest({7: leaf})
        original = self.leaves.read_text()
        self.leaves.write_text(original.replace('"records": 2', '"records": 100, "records": 2'))
        result, output = self.recover(bytes(7168)+leaf, option)
        self.assertNotEqual(result, 0)
        self.assertIn("duplicate manifest key", output)
        self.assertNotIn('"values"', output)

    def test_empty_capture_reports_trusted_missing_pages(self):
        option = self.manifest({7: fixtures.ClusteredTest().frame()})
        result, output = self.recover(b"", option)
        self.assertNotEqual(result, 0)
        row, summary = map(json.loads, output.splitlines())
        self.assertEqual(row["error"], "missing_or_short_leaf")
        self.assertEqual(summary["failed_ranges"], [[7, 8]])
        self.assertEqual(summary["verified_pages"], 0)

    def external_image(self, *, deleted=False, updated=False):
        blob = bytearray(1024)
        struct.pack_into(">I", blob, 4, 1)
        struct.pack_into(">I", blob, 12, 0xffffffff)
        blob[25] = 11
        compressed = zlib.compress(b"hello")
        blob[38:38+len(compressed)] = compressed
        options = dict(slots=((0x8000 if deleted else 0) | 127,), records=1,
                       heap_top=166, descriptor=bytes([9, 27, 127, 1]),
                       stream=bytes([22, 192])+b"key1AB")
        if updated:
            options["modification_log"] = bytes([2, 192, 22])+b"key2CD"+b"\0"
        leaf = bytearray(fixtures.ClusteredTest().frame(**options))
        leaf[-35:-15] = struct.pack(">IIIQ", 0, 1, 12, 5)
        return bytes(1024)+blob+bytes(5120)+leaf

    def test_modification_log_updates_existing_external_row(self):
        image = self.external_image(updated=True)
        result, output = self.recover(image, "BLOB=1", columns="id:int4!,v:blob!")
        self.assertEqual(result, 0, output)
        row, summary = map(json.loads, output.splitlines())
        self.assertEqual(row["values"]["v"], "CDhello")
        self.assertEqual(row["lobs"][0]["sha256"], hashlib.sha256(b"CDhello").hexdigest())
        self.assertEqual(summary["lob_resolved"], 1)

    def test_filtered_deleted_records_do_not_read_lob_pages(self):
        image = self.external_image(deleted=True)
        live = self.external_image()[-1024:]
        image += self.set_page(live, 8)
        import mysqlrec.lob
        with patch("mysqlrec.lob.read_lob_checked", wraps=mysqlrec.lob.read_lob_checked) as reads:
            result, output = self.recover(image, "BLOB=1", columns="id:int4!,v:blob!")
        self.assertEqual(result, 0, output)
        self.assertEqual(reads.call_count, 1)
        row, summary = map(json.loads, output.splitlines())
        self.assertEqual(row["page"], 8)
        self.assertEqual(summary["skipped_deleted"], 1)

    def test_lob_output_failure_preserves_row_and_continues_to_later_leaf(self):
        image = self.external_image()
        image += self.set_page(image[-1024:], 8)
        destination = self.root / "lobs"
        link = os.link

        def fail_first(source, target):
            if Path(target).name.startswith("7-"):
                raise OSError("synthetic first sidecar write failure")
            return link(source, target)

        with patch("os.link", side_effect=fail_first):
            result, output = self.recover(image, "BLOB=1", "LOB_DIR="+str(destination),
                                          columns="id:int4!,v:blob!")
        self.assertNotEqual(result, 0)
        first, second, summary = map(json.loads, output.splitlines())
        self.assertIn("synthetic first sidecar write failure",
                      first["lobs"][0]["export_errors"][0]["error"])
        self.assertEqual(first["values"]["v"], "ABhello")
        self.assertEqual(second["page"], 8)
        self.assertEqual(summary["lob_export_failed"], 1)
        files = list(destination.iterdir())
        self.assertEqual([item.name for item in files], [second["lobs"][0]["exports"][0]["file"]])
        self.assertEqual(files[0].read_bytes(), b"ABhello")

    def replay(self, slots, top, stream, log, pointers=0):
        leaf = bytearray(fixtures.ClusteredTest().frame(
            slots=slots, records=len(slots), heap_top=top, stream=stream,
            descriptor=bytes([9, 27, 127, 1]), modification_log=log+b"\0"))
        end = len(leaf)-15*len(slots)
        for _ in range(pointers):
            leaf[end-20:end] = struct.pack(">IIIQ", 0, 1, 12, 5)
            end -= 20
        image = self.external_image()[:-1024] + leaf
        rc, output = self.recover(image, "BLOB=1", columns="id:int4!,v:blob!")
        self.assertEqual(rc, 0, output)
        *rows, summary = map(json.loads, output.splitlines())
        self.assertEqual(summary.get("lob_resolved", 0), pointers)
        return [row["values"]["v"] for row in rows]

    def test_update_before_variable_allocation(self):
        self.assertEqual(self.replay((126, 151), 171, b"\x02key1AA",
            b"\x02\x01key1Z\x04\x03key2abc"), ["Z", "abc"])

    def test_interleaved_allocations_in_key_order(self):
        self.assertEqual(self.replay((151, 126), 171, b"",
            b"\x02\x02key1AA\x02\x01key1Z\x04\x03key2abc"), ["abc", "Z"])

    def test_allocate_external_from_log(self):
        self.assertEqual(self.replay((127,), 166, b"", b"\x02\xc0\x16key1AB", 1), ["ABhello"])

    def test_external_prefix_resize(self):
        self.assertEqual(self.replay((127,), 166, b"\x16\xc0key1AB",
            b"\x02\xc0\x15key1Z", 1), ["Zhello"])

    def test_materialize_external_to_inline(self):
        self.assertEqual(self.replay((127,), 166, b"\x16\xc0key1AB",
            b"\x02\x03key1abc"), ["abc"])

    def test_external_base_and_new_pointer(self):
        self.assertEqual(self.replay((173, 127), 212, b"\x16\xc0key1AB",
            b"\x04\xc0\x16key2CD", 2), ["CDhello", "ABhello"])

    def test_distinct_pointer_order_after_insert(self):
        leaf = bytearray(fixtures.ClusteredTest().frame(
            slots=(173, 127), records=2, heap_top=212, stream=b"\x16\xc0key1AB",
            descriptor=bytes([9, 27, 127, 1]), modification_log=b"\x04\xc0\x16key2CD\0"))
        leaf[-50:-30] = struct.pack(">IIIQ", 0, 1, 12, 5)
        leaf[-70:-50] = struct.pack(">IIIQ", 0, 2, 12, 5)
        image = bytearray(self.external_image())
        second = self.set_page(image[1024:2048], 2)
        compressed = zlib.compress(b"world")
        second[38:38+len(compressed)] = compressed
        image[2048:3072] = second
        image[-1024:] = leaf
        rc, output = self.recover(image, "BLOB=1", columns="id:int4!,v:blob!")
        self.assertEqual(rc, 0, output)
        first, second, summary = map(json.loads, output.splitlines())
        self.assertEqual([r["values"]["v"] for r in (first, second)], ["CDworld", "ABhello"])
        self.assertEqual(summary["lob_resolved"], 2)
