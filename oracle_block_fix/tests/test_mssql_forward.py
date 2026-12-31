import hashlib
import struct
import tempfile
import unittest
from pathlib import Path

from mssql_forward import recover
from mssql_heap import PAGE, layout


def image(fid, row):
    data = bytearray(PAGE)
    data[:2] = bytes([1, 1])
    struct.pack_into("<H", data, 22, 1)
    struct.pack_into("<HIH", data, 30, 96+len(row), 1, fid)
    struct.pack_into("<H", data, PAGE-2, 96)
    data[96:96+len(row)] = row
    return data


class Forward(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.files = {n: Path(tmp.name)/str(n) for n in (1, 2)}
        self.stub = bytearray(struct.pack("<BIHH", 4, 1, 2, 0))
        self.row = bytearray(struct.pack("<BBHiHBHHH", 50, 0, 8, 77, 2, 0, 2, 20, 32798)
                             + b"abc" + bytes(2) + struct.pack("<IHH", 1, 1, 0))

    def read(self, bad=False, spec="i32,utf8", **options):
        hashes = {}
        for fid, row in enumerate((self.stub, self.row), 1):
            data = image(fid, row)
            self.files[fid].write_bytes(bytes(PAGE)+data)
            hashes[fid, 1] = hashlib.sha256(data).hexdigest()
        if bad:
            hashes[2, 1] = "0"*64
        return recover(self.files, hashes, (1, 1, 0), layout(spec), **options)

    def test_identity_and_slot_damage_both_files(self):
        for torn in (False, True):
            hashes = {}
            originals = {}
            for fid, row in enumerate((self.stub, self.row), 1):
                data = image(fid, row)
                hashes[fid, 1] = hashlib.sha256(data).hexdigest()
                data[32:38] = b"\xff"*6
                if torn:
                    data[-2:] = bytes(2)
                originals[fid] = bytes(PAGE) + data
                self.files[fid].write_bytes(originals[fid])
            result = recover(self.files, hashes, (1,1,0), layout("i32,utf8"))
            self.assertEqual(result["values"], [77, "abc"])
            method = "rid_identity_slot" if torn else "rid_identity"
            self.assertEqual([p["repair"]["method"] for p in result["pages"]], [method]*2)
            self.assertEqual(originals, {i:p.read_bytes() for i,p in self.files.items()})

    def test_unverified_identity_rejected(self):
        hashes = {}
        for fid, row in enumerate((self.stub, self.row), 1):
            data = image(fid, row)
            hashes[fid, 1] = hashlib.sha256(data).hexdigest()
            data[32:38] = bytes(6)
            if fid == 2:
                data[101] ^= 1
            self.files[fid].write_bytes(bytes(PAGE)+data)
        with self.assertRaisesRegex(ValueError, "digest mismatch"):
            recover(self.files, hashes, (1,1,0), layout("i32,utf8"))

    def test_both_directories_torn(self):
        hashes = {}
        for fid, row in enumerate((self.stub, self.row), 1):
            page = image(fid, row)
            hashes[fid, 1] = hashlib.sha256(page).hexdigest()
            page[-2:] = b"\xff\xff"
            self.files[fid].write_bytes(bytes(PAGE)+page)
        result = recover(self.files, hashes, (1, 1, 0), layout("i32,utf8"))
        self.assertEqual(result["values"], [77, "abc"])
        self.assertEqual([p["repair"]["offset"] for p in result["pages"]], [96, 96])
        hashes[1, 1] = "0"*64
        with self.assertRaises(ValueError):
            recover(self.files, hashes, (1, 1, 0), layout("i32,utf8"))

    def test_discover_from_target_without_source_slot(self):
        from mssql_forward import discover
        hashes = {}
        for fid, row in enumerate((self.stub, self.row), 1):
            page = image(fid, row)
            hashes[fid, 1] = hashlib.sha256(page).hexdigest()
            page[-2:] = b"\xff\xff"
            self.files[fid].write_bytes(bytes(PAGE)+page)
        result, = discover(self.files, hashes, layout("i32,utf8"))
        self.assertEqual(result["hint"]["kind"], "backlink")
        self.assertEqual(result["source"], (1, 1, 0))
        self.assertEqual(result["values"], [77, "abc"])
        hashes[2, 1] = "0"*64
        self.assertEqual(list(discover(self.files, hashes, layout("i32,utf8"))), [])

    def test_discover_both_identities_and_directories_torn(self):
        from mssql_forward import discover
        hashes = {}
        for fid, row in enumerate((self.stub, self.row), 1):
            page = image(fid, row)
            hashes[fid, 1] = hashlib.sha256(page).hexdigest()
            page[32:38] = b"\xff"*6
            page[-2:] = bytes(2)
            self.files[fid].write_bytes(bytes(PAGE)+page)
        result, = discover(self.files, hashes, layout("i32,utf8"))
        self.assertTrue(result["hint"]["damaged_identity"])
        self.assertEqual(result["values"], [77, "abc"])
        self.assertEqual([p["repair"]["method"] for p in result["pages"]],
                         ["rid_identity_slot"]*2)
        hashes[1,1] = "0"*64
        self.assertEqual(list(discover(self.files, hashes, layout("i32,utf8"))), [])

    def test_both_slot_counts_and_identity_lost(self):
        from mssql_forward import discover
        hashes = {}
        for fid, row in enumerate((self.stub, self.row), 1):
            data = image(fid, row)
            hashes[fid,1] = hashlib.sha256(data).hexdigest()
            struct.pack_into("<H", data, 22, 0 if fid == 1 else 65535)
            data[32:38] = bytes(6)
            self.files[fid].write_bytes(bytes(PAGE)+data)
        result, = discover(self.files, hashes, layout("i32,utf8"))
        self.assertEqual(result["values"], [77,"abc"])
        self.assertEqual([x["repair"]["count"] for x in result["pages"]], [1,1])
        hashes[2,1] = "0"*64
        self.assertEqual(list(discover(self.files, hashes, layout("i32,utf8"))), [])

    def test_pointer_repair_from_reciprocal_record(self):
        from mssql_forward import discover
        for broken, method in ((1,"forward_rid"),(2,"backlink_rid")):
            hashes = {}
            for fid, row in enumerate((self.stub, self.row), 1):
                data = image(fid, row)
                hashes[fid,1] = hashlib.sha256(data).hexdigest()
                if fid == broken:
                    pos = 97 if fid == 1 else 118
                    data[pos:pos+8] = bytes(8)
                    data[32:38] = bytes(6)
                self.files[fid].write_bytes(bytes(PAGE)+data)
            result, = discover(self.files, hashes, layout("i32,utf8"))
            self.assertEqual(result["values"], [77,"abc"])
            self.assertEqual(result["pages"][broken-1]["repair"]["method"], method)
            hashes[broken,1] = "0"*64
            self.assertFalse(list(discover(self.files, hashes, layout("i32,utf8"))))

    def test_cross_file(self):
        result = self.read()
        self.assertEqual(result["values"], [77, "abc"])
        self.assertEqual(result["record_hex"], self.row.hex())

    def test_backlink(self):
        self.row[-1] ^= 1
        with self.assertRaisesRegex(ValueError, "nonreciprocal"):
            self.read()

    def test_digest(self):
        with self.assertRaisesRegex(ValueError, "digest"):
            self.read(True)

    def test_self(self):
        self.stub[5] = 1
        with self.assertRaisesRegex(ValueError, "self"):
            self.read()

    def test_truncated(self):
        self.row.pop()
        with self.assertRaisesRegex(ValueError, "layout"):
            self.read()

    def test_damaged_target_reassembled(self):
        hashes = {}
        copies = []
        for fid, row in enumerate((self.stub, self.row), 1):
            data = image(fid, row)
            hashes[fid, 1] = hashlib.sha256(data).hexdigest()
            self.files[fid].write_bytes(bytes(PAGE)+data)
        for i in range(3):
            path = self.files[2] if i == 0 else self.files[2].with_suffix(".%d" % i)
            damaged = data.copy()
            damaged[100+i] ^= 1
            path.write_bytes(bytes(PAGE)+damaged)
            copies.append(path)
        result = recover(self.files, hashes, (1, 1, 0), layout("i32,utf8"), mirrors={2: copies[1:]})
        self.assertEqual(result["values"], [77, "abc"])
        self.assertEqual(result["pages"][1]["repair"]["method"], "vote")

    def test_versioned_row(self):
        self.row[0] |= 64
        self.row.extend(bytes(range(14)))
        report = self.read()
        self.assertEqual(report["version_tag"], bytes(range(14)).hex())
        self.assertEqual(report["record_hex"], self.row.hex())
        self.assertEqual(report["values"], [77, "abc"])

    def test_short_tag(self):
        self.row[0] |= 64
        self.row.extend(bytes(13))
        with self.assertRaisesRegex(ValueError, "version tag"):
            self.read()

    def test_opaque_neighbor(self):
        self.row[14] |= 128
        with self.assertRaisesRegex(ValueError, "complex_variable"):
            self.read()
        report = self.read(opaque_complex=True)
        self.assertEqual(report["warnings"], [2])
        self.assertEqual(report["values"], [77, dict(hex="616263", warning="opaque_complex")])

    def test_added_columns_cross_bitmap_byte(self):
        spec = "i32,utf8" + ",i32"*7
        with self.assertRaisesRegex(ValueError, "layout"):
            self.read(spec=spec)
        report = self.read(spec=spec, allow_short_layout=True)
        self.assertEqual(report["values"][:2], [77, "abc"])
        self.assertEqual(report["warnings"], list(range(3, 10)))
        self.assertEqual(report["values"][-1], {"warning": "not_stored"})

    def test_joint_count_slot_identity_damage(self):
        hashes = {}
        for fid, row in enumerate((self.stub,self.row),1):
            data = image(fid,row)
            hashes[fid,1] = hashlib.sha256(data).hexdigest()
            data[22:24] = data[-2:] = bytes(2)
            data[32:38] = bytes(6)
            self.files[fid].write_bytes(bytes(PAGE)+data)
        result = recover(self.files, hashes, (1,1,0), layout("i32,utf8"))
        self.assertEqual(result["values"], [77,"abc"])
        self.assertEqual([p["repair"]["method"] for p in result["pages"]], ["rid_count_slot"]*2)
        hashes[2,1] = "0"*64
        with self.assertRaisesRegex(ValueError,"digest mismatch"):
            recover(self.files, hashes, (1,1,0), layout("i32,utf8"))

    def test_discover_joint_damage_without_header_hint(self):
        from mssql_forward import discover
        hashes = {}
        for fid, row in enumerate((self.stub, self.row),1):
            data = image(fid, row)
            hashes[fid,1] = hashlib.sha256(data).hexdigest()
            data[22:24] = b"\xff\xff"
            data[-2:] = bytes(2)
            self.files[fid].write_bytes(bytes(PAGE)+data)
        result, = discover(self.files, hashes, layout("i32,utf8"))
        self.assertEqual(result["values"], [77,"abc"])

    def test_joint_slot_pointer_damage(self):
        from mssql_forward import discover
        for broken, method in ((1,"forward_rid_slot"),(2,"backlink_rid_slot")):
            hashes = {}
            for fid, row in enumerate((self.stub,self.row),1):
                data = image(fid, row)
                hashes[fid,1] = hashlib.sha256(data).hexdigest()
                if fid == broken:
                    pos = 97 if fid == 1 else 118
                    data[pos:pos+8] = bytes(8)
                    data[-2:] = bytes(2)
                    data[32:38] = bytes(6)
                self.files[fid].write_bytes(bytes(PAGE)+data)
            result, = discover(self.files,hashes,layout("i32,utf8"))
            self.assertEqual(result["values"],[77,"abc"])
            self.assertEqual(result["pages"][broken-1]["repair"]["method"],method)
            hashes[broken,1] = "0"*64
            self.assertFalse(list(discover(self.files,hashes,layout("i32,utf8"))))
