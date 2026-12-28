"""Ordinary InnoDB tablespace recovery through the standalone CLI."""
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib

from mysqlrec.innodb import write_checksum
from mysqlrec.pagereader import FSEG_MAGIC
from test_mysql_myscan_physical import PAGE, SPACE, blob_page, compact, index_page


PROJECT = Path(__file__).resolve().parents[1]


def leaf(number, index, key, *, corrupt=False, records=None):
    page = bytearray(index_page(records or [compact(160, key, b"")]))
    struct.pack_into(">I", page, 4, number)
    struct.pack_into(">Q", page, 66, index)
    write_checksum(page)
    if corrupt:
        page[0] ^= 1
    return bytes(page)


def inode(root=None, next_page=0xffffffff):
    page = bytearray(PAGE)
    struct.pack_into(">III", page, 4, 2, 0xffffffff, next_page)
    struct.pack_into(">H", page, 24, 3)
    if root is not None:
        struct.pack_into(">II", page, 110, FSEG_MAGIC, root)
    return bytes(page)


def compressed(page):
    header = bytearray(page[:38])
    payload = zlib.compress(page[38:])
    struct.pack_into(">HBBHHH", header, 24, 14, 1, 1, 0x45bf, PAGE-38, len(payload))
    return (header + payload).ljust(PAGE, b"\0")


class MySQLTablespaceUnloadCliTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.source = self.root / "copy.ibd"
        self.output = self.root / "out"

    def run_recovery(self, image, *options, mode="unload", columns="id:int!", output=None):
        self.source.write_bytes(image)
        args = [sys.executable, "-m", "mysqlrec", "mysql-recover", mode, str(self.source),
                "PAGESIZE=4096", "COLS="+columns, f"OUT={output or self.output}", *options]
        result = subprocess.run(args, text=True, capture_output=True, cwd=PROJECT, timeout=3)
        self.assertEqual(self.source.read_bytes(), image)
        return result

    def ids(self):
        return [json.loads(line)["id"] for line in self.output.read_text().splitlines()]

    def test_recovery_outputs_never_replace_source_hardlinks_or_reports(self):
        image = leaf(0, 42, 7)
        self.source.write_bytes(image)
        alias = self.root / "hardlink.ibd"
        os.link(self.source, alias)
        result = self.run_recovery(image, "FORMAT=dmp", output=alias)
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertEqual(alias.read_bytes(), image)

        self.output.write_bytes(b"previous recovery")
        result = self.run_recovery(image, "FORMAT=dmp")
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertEqual(self.output.read_bytes(), b"previous recovery")

        self.output.unlink()
        deleted = bytearray(leaf(0, 42, 7))
        deleted[155] |= 0x20
        write_checksum(deleted)
        sidecar = Path(str(self.output) + ".deleted.sql")
        os.link(self.source, sidecar)
        result = self.run_recovery(bytes(deleted), "INCLUDE_DELETED=1")
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertEqual(sidecar.read_bytes(), bytes(deleted))
        self.assertFalse(self.output.exists())

    def test_explicit_index_applies_to_unload_and_corrupt_page_recovery(self):
        good = leaf(0, 42, 7)
        other = leaf(1, 51, 8)
        result = self.run_recovery(good+other, "FORMAT=dmp", "INDEX_ID=51")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertEqual(self.ids(), [8])
        self.output.unlink()
        result = self.run_recovery(good+leaf(1, 51, 8, corrupt=True), "INDEX_ID=42",
                                   mode="recover")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn("(7)", self.output.read_text())
        self.assertNotIn("(8)", self.output.read_text())
        self.output.unlink()
        result = self.run_recovery(good+other, "INDEX_ID=99")
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("no leaf pages found for INDEX_ID=99", result.stdout)
        self.assertFalse(self.output.exists())

    def test_clustered_leaf_outside_inode_chain_is_recovered(self):
        image = bytes(2*PAGE)+inode(3)+leaf(3, 42, 7)+leaf(4, 42, 8)+leaf(5, 51, 99)
        result = self.run_recovery(image, "FORMAT=dmp")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertEqual(self.ids(), [7, 8])

    def test_inode_link_cycle_falls_back_to_leaf_scan(self):
        image = bytes(2*PAGE)+inode(next_page=2)+leaf(3, 42, 7)
        result = self.run_recovery(image, "FORMAT=dmp")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertEqual(self.ids(), [7])

    def test_unload_uses_logical_header_and_checksum_for_transparent_compression(self):
        good = compressed(leaf(0, 42, 7))
        corrupt = bytearray(compressed(leaf(1, 42, 8)))
        corrupt[0] ^= 1
        result = self.run_recovery(good+bytes(corrupt)+leaf(2, 42, 9),
                                   "FORMAT=dmp", "INDEX_ID=42")
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("page 1", result.stdout)
        self.assertEqual(self.ids(), [7, 9])

    def test_blob_recovery_preserves_inline_bytes_and_joins_external_prefix(self):
        ref = struct.pack(">IIIQ", SPACE, 1, 38, 4)
        inline = ref
        prefix = b"AB"
        external = prefix+ref
        pg = leaf(0, 42, 0, records=[
            compact(160, 7, inline, lengths=bytes([len(inline)])),
            compact(250, 8, external, lengths=bytes([len(external), 0xc0])),
        ])
        image = pg+blob_page(1, b"tail")
        result = self.run_recovery(image, "BLOB=1", mode="recover", columns="id:int!,v:blob!")
        self.assertEqual(result.returncode, 0, result.stdout)
        sql = self.output.read_text()
        self.assertIn(f"(7, x'{inline.hex()}')", sql)
        self.assertIn("(8, 'ABtail')", sql)

        self.output.unlink()
        result = self.run_recovery(pg+bytes(PAGE), "BLOB=1", mode="recover", columns="id:int!,v:blob!")
        self.assertEqual(result.returncode, 1, result.stdout)
        sql = self.output.read_text()
        self.assertIn(f"(7, x'{inline.hex()}')", sql)
        self.assertNotIn("(8,", sql)
        self.assertIn("external LOB", result.stdout)

    def test_bad_scalar_does_not_discard_a_readable_neighbor(self):
        page = leaf(0, 42, 0, records=[
            compact(160, 7, (0x800000+10299).to_bytes(3, "big")),
            compact(250, 8, (0x800000+10203).to_bytes(3, "big")),
        ])
        result = self.run_recovery(page, "FORMAT=dmp", columns="id:int!,v:time_old!")
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("page 0 offset 160", result.stdout)
        self.assertEqual(self.ids(), [8])
        self.assertEqual(json.loads(self.output.read_text())["v"], "01:02:03")
