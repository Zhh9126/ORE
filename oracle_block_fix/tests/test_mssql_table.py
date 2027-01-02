import hashlib
import json
from pathlib import Path
import sqlite3
import struct
import tempfile
import unittest

from mssql_table import recover
from test_mssql_heap import fixture, PAGE


class MultiFile(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.out,self.ref = root/"out.db",root/"source.jsonl"
        self.spec = dict(layout="i32,nvarchar,var,raw:2,var",files=[])
        self.rows = []
        for fid,ext in ((1,"mdf"),(3,"ndf")):
            data = fixture()
            struct.pack_into("<H",data,36,fid)
            for pos in (100,150):
                struct.pack_into("<i",data,pos+4,fid)
                self.rows.append([fid,"数据库","","4142",None])
            digest = hashlib.sha256(data).hexdigest()
            src,mirror = root/("t."+ext),root/("copy."+ext)
            left,right = bytearray(data),bytearray(data)
            left[102:108] = b"x"*6
            right[108:112] = b"y"*4
            src.write_bytes(bytes(PAGE)+left)
            mirror.write_bytes(bytes(PAGE)+right)
            self.spec["files"].append(dict(file_id=fid,pages={"1":digest},source=src,mirror=mirror))
        self.baseline(self.rows[::-1])

    def baseline(self, rows):
        self.ref.write_text("".join(json.dumps(v)+"\n" for v in rows),encoding="utf-8")

    def iam_report(self):
        return """PAGE HEADER:
m_pageId = (1:125)
m_type = 10
m_objId = 42
m_indexId = 0
m_prevPage = (0:0)
m_nextPage = (0:0)
IAM: Header @0x100 Slot 0, Offset 96
sequenceNumber = 0 status = 0x0 objectId = 0
indexId = 0 page_count = 0 start_pg = (1:0)
IAM: Single Page Allocations @0x130
Slot 0 = (0:0)
IAM: Extent Alloc Status Slot 1 @0x160
(1:0) - (1:8) = ALLOCATED
(1:8) - (1:16) = NOT ALLOCATED
(3:0) - (3:8) = ALLOCATED
"""

    def test_iam_allocation_unit_gates_mdf_ndf_pages(self):
        self.spec["iam_reports"] = [dict(allocation_unit_id=72057594000000001,
            object_id=42,index_id=0,reports=[self.iam_report()])]
        result = recover(self.spec,self.ref,self.out)
        self.assertEqual(result["iam_verified_pages"],2)
        self.assertEqual(result["iam_allocation_units"],1)

    def test_iam_rejects_page_not_owned_by_table_allocation_unit(self):
        self.spec["iam_reports"] = [dict(allocation_unit_id=72057594000000001,
            object_id=42,index_id=0,reports=[self.iam_report()])]
        self.spec["files"][1]["pages"] = {"9": self.spec["files"][1]["pages"]["1"]}
        with self.assertRaisesRegex(ValueError,"IAM allocation ownership"):
            recover(self.spec,self.ref,self.out)
        self.assertFalse(self.out.exists())

    def test_iam_rejects_duplicate_ownership_across_allocation_units(self):
        report = self.iam_report()
        second_index_report = report.replace("m_indexId = 0", "m_indexId = 1")
        self.spec["iam_reports"] = [
            dict(allocation_unit_id=72057594000000001, object_id=42,
                 index_id=0, reports=[report]),
            dict(allocation_unit_id=72057594000000002, object_id=42,
                 index_id=1, reports=[second_index_report]),
        ]
        with self.assertRaisesRegex(ValueError, "conflicting IAM allocation ownership"):
            recover(self.spec, self.ref, self.out)
        self.assertFalse(self.out.exists())

    def test_both_files_torn(self):
        before = [f["source"].read_bytes() for f in self.spec["files"]]
        report = recover(self.spec,self.ref,self.out)
        self.assertEqual((report["files"],report["rows"],report["repaired"]),(2,4,2))
        db = sqlite3.connect(self.out)
        self.addCleanup(db.close)
        self.assertEqual([json.loads(r[0]) for r in db.execute(
            "SELECT values_json FROM recovered ORDER BY file_id,slot")], self.rows)
        self.assertEqual(before,[f["source"].read_bytes() for f in self.spec["files"]])

    def test_wrong_counts_and_missing_page(self):
        for values in (self.rows[1:],self.rows+[self.rows[0]],self.rows[1:]+[self.rows[-1]]):
            self.baseline(values)
            with self.assertRaises(ValueError):
                recover(self.spec,self.ref,self.out)
            self.assertFalse(self.out.exists())

    def test_invalid_digest(self):
        self.spec["files"][1]["pages"]["1"] = "0"*64
        with self.assertRaises(ValueError):
            recover(self.spec,self.ref,self.out)
        self.assertFalse(self.out.exists())

    def pair(self,backlink=1):
        from test_mssql_forward import image
        stub = struct.pack("<BIHH",4,1,3,0)
        target = (struct.pack("<BBHiHBHHH",50,0,8,77,2,0,2,20,32798)
                  +b"abc"+bytes(2)+struct.pack("<IHH",1,backlink,0))
        self.spec["layout"] = "i32,utf8"
        for entry,row in zip(self.spec["files"],(stub,target)):
            data = image(entry["file_id"],row)
            entry["pages"]["1"] = hashlib.sha256(data).hexdigest()
            left,right = bytearray(data),bytearray(data)
            left[97:101] = b"lost"
            right[101:104] = b"bad"
            entry["source"].write_bytes(bytes(PAGE)+left)
            entry["mirror"].write_bytes(bytes(PAGE)+right)
        self.spec["files"].reverse()
        self.baseline([[77,"abc"]])

    def test_torn_pair_counted_once_in_origin(self):
        self.pair()
        result = recover(self.spec,self.ref,self.out)
        self.assertEqual((result["rows"],result["forwarded"],result["repaired"]),(1,1,2))
        db = sqlite3.connect(self.out)
        self.addCleanup(db.close)
        self.assertEqual(db.execute("SELECT file_id,target_file FROM forward_links").fetchall(),[(1,3)])
        self.assertEqual(db.execute("SELECT file_id,values_json FROM recovered").fetchall(),
                         [(1,'[77,"abc"]')])

    def test_wrong_backlink(self):
        self.pair(backlink=2)
        with self.assertRaisesRegex(ValueError,"nonreciprocal"):
            recover(self.spec,self.ref,self.out)
        self.assertFalse(self.out.exists())

    def test_missing_endpoints(self):
        self.pair()
        for f in self.spec["files"]:
            with self.assertRaisesRegex(ValueError,"orphan|missing forwarding"):
                recover(dict(self.spec,files=[f]),self.ref,self.out)
            self.assertFalse(self.out.exists())

    def test_offline_damage_drill(self):
        from integration.damaged_files import run
        for file in self.spec["files"]:
            data = fixture()
            fid = file["file_id"]
            struct.pack_into("<H",data,36,fid)
            for pos in (100,150):
                struct.pack_into("<i",data,pos+4,fid)
            file["source"].write_bytes(bytes(PAGE)+data)
        manifest = self.out.parent/"input.json"
        manifest.write_text(json.dumps(self.spec,default=str))
        result = run("mssql",manifest,self.ref)
        self.assertEqual(result["result"]["rows"],4)
        self.assertEqual(result["result"]["repaired"],2)
        for f in self.spec["files"]:
            self.assertEqual(hashlib.sha256(f["source"].read_bytes()[PAGE:]).hexdigest(),f["pages"]["1"])

    def lose_pointers(self):
        self.pair()
        for f in self.spec["files"]:
            left = bytearray(f["source"].read_bytes())
            right = f.pop("mirror").read_bytes()
            left[PAGE+97:PAGE+101] = right[PAGE+97:PAGE+101]
            pos = PAGE + (97 if f["file_id"] == 1 else 118)
            left[pos:pos+8] = b"lost-rid"
            left[PAGE+32:PAGE+38] = bytes(6)
            f["source"].write_bytes(left)

    def test_both_rids_lost_without_mirror(self):
        self.lose_pointers()
        report = recover(self.spec,self.ref,self.out)
        self.assertEqual((report["rows"],report["repaired"],report["forwarded"]),(1,2,1))
        db = sqlite3.connect(self.out)
        self.addCleanup(db.close)
        repairs = [json.loads(r[0]) for r in db.execute("SELECT repair_json FROM pages")]
        self.assertEqual({p["method"] for p in repairs},{"forward_rid","backlink_rid"})
        self.assertTrue(all(p["identity_repaired"] for p in repairs))

    def test_both_rids_require_both_digests(self):
        self.lose_pointers()
        self.spec["files"][1]["pages"]["1"] = "1"*64
        with self.assertRaises(ValueError):
            recover(self.spec,self.ref,self.out)
        self.assertFalse(self.out.exists())

    def many_pairs(self,count,both,duplicates=False):
        from test_mssql_forward import image
        self.spec["layout"] = "i32,utf8"
        for entry in self.spec["files"]:
            fid = entry["file_id"]
            entry.pop("mirror")
            data = image(fid,b"")
            struct.pack_into("<H",data,22,count)
            offsets = []
            for i in range(count):
                peer = count-1-i
                stub = struct.pack("<BIHH",4,1,3,peer)
                target = (struct.pack("<BBHiHBHHH",50,0,8,peer%2 if duplicates else peer,2,0,2,20,32798)
                          +b"abc"+bytes(2)+struct.pack("<IHH",1,1,peer))
                pos = 96+i*32
                record = stub if fid==1 else target
                data[pos:pos+len(record)] = record
                struct.pack_into("<H",data,PAGE-2*i-2,pos)
                offsets.append(pos+(1 if fid==1 else 22))
            struct.pack_into("<H",data,30,96+count*32)
            entry["pages"]["1"] = hashlib.sha256(data).hexdigest()
            if both or fid==1:
                for pos in offsets:
                    data[pos:pos+8] = bytes(8)
            entry["source"].write_bytes(bytes(PAGE)+data)
        self.baseline([[i%2 if duplicates else i,"abc"] for i in range(count)])

    def test_multiple_missing_rids_on_both_pages(self):
        self.many_pairs(4,True)
        report = recover(self.spec,self.ref,self.out)
        self.assertEqual((report["rows"],report["forwarded"],report["repaired"]),(4,4,2))
        db = sqlite3.connect(self.out)
        self.addCleanup(db.close)
        for raw, in db.execute("SELECT repair_json FROM pages"):
            self.assertEqual(len(json.loads(raw)["repairs"]),4)

    def test_multiple_reverse_references(self):
        self.many_pairs(24,False)
        report = recover(self.spec,self.ref,self.out)
        self.assertEqual((report["forwarded"],report["repaired"]),(24,1))

    def test_multiple_missing_budget(self):
        self.many_pairs(7,True)
        with self.assertRaises(ValueError):
            recover(self.spec,self.ref,self.out)
        self.assertFalse(self.out.exists())

    def test_supplied_damage_no_injection(self):
        from integration.damaged_files import run
        manifest = self.out.parent/"received.json"
        manifest.write_text(json.dumps(self.spec,default=str))
        before = [f["source"].read_bytes() for f in self.spec["files"]]
        result = run("mssql",manifest,self.ref,as_received=True)
        self.assertEqual(result["damage"],"as_received")
        self.assertEqual(result["result"]["matched_rows"],4)
        self.assertEqual(result["result"]["damaged_pages"],2)
        self.assertEqual(before,[f["source"].read_bytes() for f in self.spec["files"]])
        for entry in self.spec["files"]:
            src = entry["source"]
            data = bytearray(src.read_bytes())
            data[PAGE+102:PAGE+108] = entry["mirror"].read_bytes()[PAGE+102:PAGE+108]
            src.write_bytes(data)
        with self.assertRaisesRegex(ValueError,"no damaged"):
            run("mssql",manifest,self.ref,as_received=True)

    def test_repaired_page_readback_opt_in(self):
        recover(self.spec,self.ref,self.out,keep_repaired_pages=True)
        db = sqlite3.connect(self.out)
        self.addCleanup(db.close)
        images = dict(db.execute("SELECT file_id,image FROM repaired_pages"))
        self.assertEqual(set(images),{1,3})
        for f in self.spec["files"]:
            self.assertEqual(hashlib.sha256(images[f["file_id"]]).hexdigest(),f["pages"]["1"])
        other = self.out.parent/"no-pages.db"
        recover(self.spec,self.ref,other)
        conn = sqlite3.connect(other)
        self.addCleanup(conn.close)
        self.assertFalse(conn.execute("SELECT 1 FROM sqlite_master WHERE name='repaired_pages'").fetchone())

    def test_received_duplicate_forwarded_rows(self):
        from integration.damaged_files import run
        self.many_pairs(4,True,duplicates=True)
        manifest = self.out.parent/"received.json"
        manifest.write_text(json.dumps(self.spec,default=str))
        report = run("mssql",manifest,self.ref,as_received=True)["result"]
        self.assertEqual((report["verified_forwarded"],report["duplicate_rows"],
                          report["matched_rows"],report["verified_images"]),(4,2,4,2))

class RawIAM(unittest.TestCase):
    def test_three_fragments(self):
        from mssql_iam import _join_three
        a,b,c,d = [(i,2) for i in (3,1,5,2)]
        pages = {k:dict(previous=(0,0),next=(0,0)) for k in (d,c,b,a)}
        pages[b]["next"],pages[c]["previous"] = c,b
        with self.assertRaises(ValueError):
            _join_three(pages,{b},a,d)
        self.assertEqual(len(_join_three(pages,set(),a,d)),4)
        self.assertEqual([pages[k]["next"] for k in (a,b,c)],[b,c,d])
        self.assertEqual([pages[k]["previous"] for k in (b,c,d)],[a,b,c])

    def test_auto_root(self):
        self.install(broken=True)
        path = self.spec["files"][0]["source"]
        with path.open("r+b") as stream:
            stream.seek(2*PAGE+16)
            stream.write(bytes(6))
        self.spec["iam_root"] = "auto"
        self.spec["files"].reverse()
        result = recover(self.spec,self.ref,self.out)
        self.assertEqual(result["raw_iam_chain"],[(1,2),(3,2)])
        self.assertEqual(result["rows"],4)
        self.assertEqual([r["evidence"] for r in result["iam_link_repairs"]],["single_page_allocations"]*2)
        with path.open("r+b") as stream:
            stream.seek(2*PAGE+142)
            stream.write(bytes(12))
        with self.assertRaisesRegex(ValueError,"unique IAM"):
            recover(self.spec,self.ref,self.out)

    def test_reversed_iam_records_and_torn_slots(self):
        self.install()
        file = self.spec["files"][0]
        raw = bytearray(file["source"].read_bytes())
        at = 2*PAGE
        raw[at+96:at+8182] = raw[at+190:at+8182]+raw[at+96:at+190]
        struct.pack_into("<HH",raw,at+8188,96,8088)
        file["iam_sha256"] = {"2":hashlib.sha256(raw[at:at+PAGE]).hexdigest()}
        raw[at+8188:at+8192] = bytes(4)
        file["source"].write_bytes(raw)
        self.assertIn((8088,96),recover(self.spec,self.ref,self.out)["iam_slot_layouts"])

    def test_joint_directory_and_peer_loss(self):
        self.install()
        for file in self.spec["files"]:
            raw = bytearray(file["source"].read_bytes())
            at = 2*PAGE
            file["iam_sha256"] = {"2":hashlib.sha256(raw[at:at+PAGE]).hexdigest()}
            raw[at+8:at+14] = raw[at+16:at+22] = bytes(6)
            raw[at+8188:at+8192] = bytes(4)
            file["source"].write_bytes(raw)
        result = recover(self.spec,self.ref,self.out)
        self.assertEqual(result["raw_iam_chain"],[(1,2),(3,2)])
        self.assertEqual(result["rows"],4)

    def test_infer_lost_slots_without_page_hash(self):
        self.install()
        self.spec["infer_iam_slots"] = True
        for f in self.spec["files"]:
            raw = bytearray(f["source"].read_bytes())
            at = PAGE*2
            if f["file_id"]==3:
                raw[at+96:at+8182] = raw[at+190:at+8182]+raw[at+96:at+190]
            raw[at+8188:at+8192] = bytes(4)
            f["source"].write_bytes(raw)
        result = recover(self.spec,self.ref,self.out)
        self.assertEqual(result["rows"],4)
        self.assertEqual(result["iam_slot_layouts"],[(96,190),(8088,96)])
        self.assertTrue(all(r["evidence"]=="unique_slot_geometry" for r in result["iam_link_repairs"]))

    def test_ambiguous_slot_geometry_rejected(self):
        self.install()
        self.spec["infer_iam_slots"] = True
        file = self.spec["files"][0]
        raw = bytearray(file["source"].read_bytes())
        at = 2*PAGE
        raw[at+8188:at+8192] = bytes(4)
        struct.pack_into("<IH",raw,at+8088+40,0,1)
        file["source"].write_bytes(raw)
        with self.assertRaisesRegex(ValueError,"ambiguous IAM slot"):
            recover(self.spec,self.ref,self.out)
        self.assertFalse(self.out.exists())

    def test_missing_one_slot_and_free_offset(self):
        self.install()
        self.spec["infer_iam_slots"] = True
        for file in self.spec["files"]:
            raw = bytearray(file["source"].read_bytes())
            off = 2*PAGE
            if file["file_id"]==3:
                raw[off+96:off+8182] = raw[off+190:off+8182]+raw[off+96:off+190]
                struct.pack_into("<HH",raw,off+8188,0,8088)
            else:
                struct.pack_into("<HH",raw,off+8188,190,0)
            struct.pack_into("<H",raw,off+30,0)
            file["source"].write_bytes(raw)
        result = recover(self.spec,self.ref,self.out)
        self.assertEqual(result["rows"],4)
        self.assertEqual(result["iam_slot_layouts"],[(96,190),(8088,96)])

    def test_erased_slot_count(self):
        self.install()
        self.spec["infer_iam_slots"] = True
        for file in self.spec["files"]:
            raw = bytearray(file["source"].read_bytes())
            at = 2*PAGE
            raw[at+22:at+24] = bytes(2)
            if file["file_id"]==1:
                raw[at+8188:at+8192] = bytes(4)
            else:
                raw[at+30:at+32] = bytes(2)
            file["source"].write_bytes(raw)
        result = recover(self.spec,self.ref,self.out)
        self.assertEqual(result["rows"],4)
        self.assertEqual(len(result["iam_link_repairs"]),2)

    def test_conflicting_slot_count_rejected(self):
        self.install()
        self.spec["infer_iam_slots"] = True
        file = self.spec["files"][0]
        raw = bytearray(file["source"].read_bytes())
        struct.pack_into("<H",raw,2*PAGE+22,3)
        raw[3*PAGE-4:3*PAGE] = bytes(4)
        file["source"].write_bytes(raw)
        with self.assertRaises(ValueError):
            recover(self.spec,self.ref,self.out)
        self.assertFalse(self.out.exists())

    def test_mixed_slot_order_without_dbcc(self):
        self.install()
        f = self.spec["files"][1]
        raw = bytearray(f["source"].read_bytes())
        at = 3*PAGE
        raw[at-4:at] = raw[at-2:at]+raw[at-4:at-2]
        f["source"].write_bytes(raw)
        with self.assertRaises(ValueError):
            recover(self.spec,self.ref,self.out)
        self.spec["infer_iam_slots"] = True
        result = recover(self.spec,self.ref,self.out)
        self.assertEqual(result["rows"],4)
        self.assertEqual(result["iam_reversed_slots"],[(f["file_id"],2)])
        self.assertEqual(f["source"].read_bytes(),raw)

    def test_directory_requires_correct_digest(self):
        self.install()
        file = self.spec["files"][0]
        raw = bytearray(file["source"].read_bytes())
        raw[3*PAGE-4:3*PAGE] = bytes(4)
        file["source"].write_bytes(raw)
        for hashes in ({},{"2":"0"*64}):
            file["iam_sha256"] = hashes
            with self.assertRaises(ValueError):
                recover(self.spec,self.ref,self.out)
            self.assertFalse(self.out.exists())

    def test_iam_missing_directory_and_free_offset(self):
        self.install()
        for file in self.spec["files"]:
            raw = bytearray(file["source"].read_bytes())
            at = 2*PAGE
            if file["file_id"] == 3:
                raw[at+100:at+8186] = raw[at+96:at+8182]
                struct.pack_into("<HH",raw,at+8188,194,100)
                struct.pack_into("<H",raw,at+30,8186)
            file["iam_sha256"] = {"2":hashlib.sha256(raw[at:at+PAGE]).hexdigest()}
            for off in (22,30,8188,8190):
                raw[at+off:at+off+2] = bytes(2)
            file["source"].write_bytes(raw)
        result = recover(self.spec,self.ref,self.out)
        self.assertEqual(result["iam_slot_layouts"],[(96,190),(100,194)])
        self.assertEqual(result["rows"],4)
        self.assertTrue(all(r["directory_rebuilt"] for r in result["iam_link_repairs"]))
        self.assertEqual(self.spec["files"][0]["source"].read_bytes()[3*PAGE-4:3*PAGE],bytes(4))

    def test_both_iam_links_and_page_ids_lost(self):
        self.install()
        sources = {}
        for file in self.spec["files"]:
            path = file["source"]
            raw = bytearray(path.read_bytes())
            pos = 2*PAGE
            file["iam_sha256"] = {"2":hashlib.sha256(raw[pos:pos+PAGE]).hexdigest()}
            raw[pos+32:pos+38] = bytes(6)
            off = pos + (16 if file["file_id"] == 1 else 8)
            raw[off:off+6] = bytes(6)
            path.write_bytes(raw)
            sources[path] = raw
        result = recover(self.spec,self.ref,self.out)
        self.assertEqual(result["raw_iam_chain"],[(1,2),(3,2)])
        self.assertEqual((result["rows"],len(result["iam_link_repairs"])),(4,2))
        for path,raw in sources.items():
            self.assertEqual(path.read_bytes(),raw)

    setUp = MultiFile.setUp
    baseline = MultiFile.baseline

    def install(self, broken=False, overlap=False):
        self.spec["raw_iam_unit"] = (256 << 48) | (68 << 16)
        for file in self.spec["files"]:
            fid = file["file_id"]
            raw = bytearray(PAGE)
            raw[:2] = b"\x01\x0a"
            for off, value in [(6,256),(22,2),(30,8182),(8188,190),(8190,96)]:
                struct.pack_into("<H",raw,off,value)
            struct.pack_into("<I",raw,24,68)
            struct.pack_into("<IH",raw,32,2,fid)
            struct.pack_into("<IH",raw,136,0,fid)
            if fid == 1:
                struct.pack_into("<IH",raw,16,2,3)
                struct.pack_into("<IHIH",raw,142,1,1,1,3)
                if overlap:
                    struct.pack_into("<IH",raw,154,9,1)
            elif not broken:
                struct.pack_into("<IH",raw,8,2,1)
            raw[194] = 2
            with file["source"].open("ab") as stream:
                stream.write(raw + bytes(13*PAGE))

    def test_discovery_and_recovery(self):
        from mssql_iam import discover_iam, owner_for_page
        self.install()
        unit = self.spec["raw_iam_unit"]
        mapping = discover_iam(self.spec["files"][::-1],unit)
        self.assertEqual(owner_for_page(mapping,3,15),unit)
        self.assertIsNone(owner_for_page(mapping,3,7))
        result = recover(self.spec,self.ref,self.out)
        self.assertEqual(result["raw_iam_chain"],[(1,2),(3,2)])
        self.assertEqual((result["iam_verified_pages"],result["rows"]),(2,4))

    def test_no_iam_digest_reciprocal_repair(self):
        self.install(broken=True)
        self.spec["infer_iam_links"] = True
        result = recover(self.spec,self.ref,self.out)
        self.assertEqual(result["raw_iam_chain"],[(1,2),(3,2)])
        self.assertEqual(result["rows"],4)
        repair, = result["iam_link_repairs"]
        self.assertEqual(repair["evidence"],"reciprocal_pointer")
        self.assertEqual(repair["previous"],(1,2))

    def test_inference_never_overrides_digest_or_conflicting_peer(self):
        self.install(broken=True)
        self.spec["infer_iam_links"] = True
        file = self.spec["files"][1]
        raw = bytearray(file["source"].read_bytes())
        file["iam_sha256"] = {"2":hashlib.sha256(raw[2*PAGE:3*PAGE]).hexdigest()}
        with self.assertRaisesRegex(ValueError,"conflicting"):
            recover(self.spec,self.ref,self.out)
        del file["iam_sha256"]
        struct.pack_into("<IH",raw,2*PAGE+8,2,3)
        file["source"].write_bytes(raw)
        with self.assertRaises(ValueError):
            recover(self.spec,self.ref,self.out)

    def test_no_iam_digest_missing_both_ends(self):
        self.install(broken=True)
        self.spec["infer_iam_links"] = True
        with self.spec["files"][0]["source"].open("r+b") as stream:
            stream.seek(2*PAGE+16)
            stream.write(bytes(6))
        with self.assertRaises(ValueError):
            recover(self.spec,self.ref,self.out)
        self.assertFalse(self.out.exists())

    def test_dual_loss_with_catalog_root_only(self):
        self.install(broken=True)
        with self.spec["files"][0]["source"].open("r+b") as stream:
            stream.seek(2*PAGE+16)
            stream.write(bytes(6))
        self.spec["iam_root"] = [3,2]
        with self.assertRaises(ValueError):
            recover(self.spec,self.ref,self.out)
        self.spec["iam_root"] = [1,2]
        self.spec["files"].reverse()
        result = recover(self.spec,self.ref,self.out)
        self.assertEqual(result["raw_iam_chain"],[(1,2),(3,2)])
        self.assertEqual(result["rows"],4)
        self.assertEqual([r["evidence"] for r in result["iam_link_repairs"]],["catalog_root"]*2)

    def test_dbcc_dual_loss_and_slot_order(self):
        from test_mssql_iam import report
        self.install(broken=True)
        root,tail = self.spec["files"]
        with root["source"].open("r+b") as stream:
            stream.seek(2*PAGE+16)
            stream.write(bytes(6))
        with tail["source"].open("r+b") as stream:
            stream.seek(3*PAGE-4)
            stream.write(struct.pack("<HH",96,190))
        first = report(2,0,(0,0),(3,2),"(1:8) - (1:16) = ALLOCATED",
                       "Slot 0 = (1:1)\nSlot 1 = (3:1)")
        last = report(2,1,(1,2),(0,0),"(3:8) - (3:16) = ALLOCATED")
        last = last.replace("m_pageId = (1:2)","m_pageId = (3:2)").replace("start_pg = (1:0)","start_pg = (3:0)")
        def identity(text):
            return text.replace("m_objId = 42","m_objId = 68").replace("m_indexId = 0","m_indexId = 256")
        first,last = identity(first),identity(last)
        proof = self.spec["iam_chain_evidence"] = dict(object_id=68,index_id=256,reports=[last,first])
        proof["reports"][0] = last.replace("= ALLOCATED","= NOT ALLOCATED")
        with self.assertRaises(ValueError):
            recover(self.spec,self.ref,self.out)
        proof["reports"][0] = last
        result = recover(self.spec,self.ref,self.out)
        self.assertEqual(result["raw_iam_chain"],[(1,2),(3,2)])
        self.assertEqual(result["rows"],4)
        self.assertEqual(len(result["iam_link_repairs"]),2)
        self.assertEqual(result["iam_reversed_slots"],[(3,2)])

    def test_broken_link(self):
        self.install(broken=True)
        with self.assertRaisesRegex(ValueError,"root"):
            recover(self.spec,self.ref,self.out)

    def test_overlapping_extent(self):
        self.install(overlap=True)
        with self.assertRaisesRegex(ValueError,"overlapping"):
            recover(self.spec,self.ref,self.out)

    def damage_links(self, extra=False):
        self.install()
        file = self.spec["files"][0]
        data = bytearray(file["source"].read_bytes())
        pos = 2*PAGE
        file["iam_sha256"] = {"2":hashlib.sha256(data[pos:pos+PAGE]).hexdigest()}
        data[pos+16:pos+22] = b"broken"
        if extra:
            data[pos+200] ^= 1
        file["source"].write_bytes(data)
        return data

    def test_repair_link_from_ndf_backlink(self):
        original = self.damage_links()
        result = recover(self.spec,self.ref,self.out)
        self.assertEqual(result["iam_link_repairs"][0]["next"],(3,2))
        self.assertEqual(result["rows"],4)
        self.assertEqual(self.spec["files"][0]["source"].read_bytes(),original)

    def test_digest_rejects_damage_outside_link(self):
        self.damage_links(True)
        with self.assertRaisesRegex(ValueError,"digest-confirmed"):
            recover(self.spec,self.ref,self.out)
        self.assertFalse(self.out.exists())

    def test_slot_relative_layout(self):
        self.install()
        file = self.spec["files"][1]
        data = bytearray(file["source"].read_bytes())
        pos = 2*PAGE
        data[pos+100:pos+8186] = data[pos+96:pos+8182]
        struct.pack_into("<HH",data,pos+8188,194,100)
        struct.pack_into("<H",data,pos+30,8186)
        file["source"].write_bytes(data)
        result = recover(self.spec,self.ref,self.out)
        self.assertEqual(result["iam_slot_layouts"],[(96,190),(100,194)])

    def test_received_mdf_ndf_with_torn_iam(self):
        from integration.damaged_files import run
        self.damage_links()
        path = self.out.parent/"case.json"
        path.write_text(json.dumps(self.spec,default=str))
        result = run("mssql",path,self.ref,as_received=True)["result"]
        self.assertEqual((result["matched_rows"],result["verified_images"]),(4,2))
        self.assertEqual(result["iam_link_repairs"][0]["next"],[3,2])
