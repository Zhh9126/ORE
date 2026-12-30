"""End-to-end tests for offline KingBase recovery using synthetic heap pages."""
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest

from pgrec.catalog import OID_PG_ATTRIBUTE, OID_PG_CLASS, OID_PG_DATABASE, RELMAP_MAGIC
from test_kes_pages import _kes_page


def tup(value, columns=1):
    header = struct.pack("<III6sHHB", 20, 0, 0, bytes(6), columns, 0, 24)
    return header + b"\x00" + value


def heap(*rows):
    return _kes_page([(row, False) for row in rows])


def database(name):
    body = struct.pack("<I", 42) + name.encode("utf-8").ljust(64, b"\0")
    return heap(tup(body))


def relmap(magic, oid, node):
    return struct.pack("<4I", magic, 1, oid, node)


class KingbaseOfflineCliTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.pgdata = self.root / "kes"
        self.inputs = {}

    def write(self, path, image):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(image)
        self.inputs[path] = image

    def invoke(self, *args):
        run = subprocess.run([sys.executable, "oracle_block_fix.py", *map(str, args)],
                             cwd=Path(__file__).resolve().parents[1],
                             capture_output=True, text=True, timeout=15)
        for path, data in self.inputs.items():
            self.assertEqual(path.read_bytes(), data)
        return run

    def catalog(self, name="testdb", filename=OID_PG_DATABASE):
        self.write(self.pgdata / "kingbase.conf", b"")
        self.write(self.pgdata / "PG_VERSION", b"12\n")
        self.write(self.pgdata / "global" / str(filename), database(name))

    def test_discovers_non_ascii_utf8_database(self):
        self.catalog("金仓恢复库")
        run = self.invoke("pgtables", "--pgdata", self.pgdata, "--db", "金仓恢复库")
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertIn("金仓恢复库", run.stdout)

    def test_cross_checks_renamed_catalog_map_when_primary_is_unusable(self):
        self.catalog(filename=9000)
        self.write(self.pgdata / "global" / "sys_filenode.map",
                   relmap(0x00592717, OID_PG_DATABASE, 9000))
        for primary in (struct.pack("<II", RELMAP_MAGIC, 5),
                        relmap(RELMAP_MAGIC, OID_PG_DATABASE, 9001)):
            with self.subTest(primary=primary.hex()):
                self.write(self.pgdata / "global" / "pg_filenode.map", primary)
                run = self.invoke("pgtables", "--pgdata", self.pgdata)
                self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
                self.assertIn("testdb", run.stdout)

    def test_short_catalog_tuple_does_not_prevent_dictionary_recovery(self):
        self.catalog()
        base = self.pgdata / "base" / "42"
        table = bytearray(144)
        struct.pack_into("<I", table, 0, 7000)
        table[4:12] = b"evidence"
        struct.pack_into("<I", table, 68, 2200)
        struct.pack_into("<I", table, 88, 7100)
        table[112] = ord("r")
        struct.pack_into("<H", table, 113, 1)
        self.write(base / str(OID_PG_CLASS), heap(tup(table)))
        attribute = bytearray(96)
        struct.pack_into("<I", attribute, 0, 7000)
        attribute[4:6] = b"id"
        struct.pack_into("<Ihh", attribute, 68, 23, 4, 1)
        attribute[87] = ord("i")
        self.write(base / str(OID_PG_ATTRIBUTE), heap(tup(b""), tup(attribute)))
        self.write(base / "7100", heap(tup(struct.pack("<i", 101))))
        out = self.root / "rows.json"
        run = self.invoke("kbrecover", "--pgdata", self.pgdata, "--db", "testdb",
                          "--table", "evidence", "--format", "json", "--out", out)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertEqual([row["id"] for row in json.loads(out.read_text())], [101])

    def test_mixed_slot_encoding_exports_only_nonconflicting_rows(self):
        rows = [tup(struct.pack("<i", key)) for key in (101, 202, 303)]
        page = bytearray(heap(*rows))
        offset, length = struct.unpack_from("<HH", page, 56+8)
        struct.pack_into("<HH", page, 56+8, length >> 1, offset)
        src, out = self.root / "7100", self.root / "mixed.json"
        self.write(src, bytes(page))
        run = self.invoke("kbrecover", src, "--cols", "id:int4", "--format", "json", "--out", out)
        self.assertEqual(run.returncode, 1, run.stdout + run.stderr)
        self.assertIn("conflicting KingBase slot encoding", run.stdout)
        self.assertEqual([row["id"] for row in json.loads(out.read_text())], [101, 202])

    def test_numbered_heap_copy_retains_segment_identity(self):
        src, out = self.root / "7100.2", self.root / "segment.jsonl"
        self.write(src, heap(tup(struct.pack("<i", 202))))
        self.write(self.root / "7100.2.1", heap(tup(struct.pack("<i", 303))))
        run = self.invoke("kbrecover", src, "--cols", "id:int4", "--stream", out)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertEqual([(row["id"], row["_segment"]) for row in map(json.loads, out.read_text().splitlines())],
                         [(202, 2)])
