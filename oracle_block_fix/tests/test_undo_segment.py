"""Binary fixtures, not a vendor validation."""
from contextlib import redirect_stdout
import hashlib
import io
import json
from pathlib import Path
import struct
import tempfile
import unittest

from pgrec.ustore import extract, main
from pgrec.undo_segment import from_segments


class Segment(unittest.TestCase):
    def test_auto_header(self):
        for size in (24,48):
            path = self.root/"b"
            data = path.read_bytes()
            path.write_bytes(bytes(size)+data[24:8192+24-size]+data[8192:])
            result = self.read(page_header="auto")
            self.assertEqual(result["page_header"],size)
            self.assertEqual(result["physical_values"],{"id":42})
        with self.assertRaises(ValueError):
            self.read(page_header="auto",sha256="0"*64)

    def test_torn_length_across_segments(self):
        for old in (False,True):
            self.write(old=old)
            path = self.root/"b"
            raw = bytearray(path.read_bytes())
            pos = 24+36-18+(8 if old else 0)
            raw[pos+1] ^= 128
            path.write_bytes(raw)
            row = self.read()
            self.assertEqual(row["physical_values"],{"id":42})
            self.assertEqual(row["length_repair"]["corrected"],11 if old else 15)
            self.assertEqual(path.read_bytes(),raw)
            raw[pos] ^= 1
            path.write_bytes(raw)
            with self.assertRaises(ValueError):
                self.read()

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.head = (7<<44) + 20*8192 + 80
        self.prev = (7<<44) + 18*8192 + 8174
        buf = bytearray(8192)
        struct.pack_into("<6H",buf,12,168,8152,8192,0x2007,0,4)
        struct.pack_into("<QQ",buf,32,9000,0)
        struct.pack_into("<QQ",buf,96,9011,self.head)
        struct.pack_into("<I",buf,164,8152|32768|(15<<17))
        struct.pack_into("<IBBHHBi",buf,8152,11,1,0,0,1,11,49)
        (self.root/"heap").write_bytes(buf)
        self.report = extract(buf,160,slot=2,td_offset=96,layout="id:int4:0")
        self.prior = struct.pack("<IBBHHBi",9,1,0,0,1,11,42)
        self.opts = dict(slot=2,reloid=34,relfilenode=55,page_header=24,
                         sha256=hashlib.sha256(self.prior).hexdigest())
        self.write()

    def write(self, old=False, xid=9011, prev=None, node=55, delta=None):
        def header(slot,link):
            return struct.pack("<QIII2BQIH",xid,3,34,node,2,1,link,0,slot)
        pages = bytearray(8192*3)
        pages[2*8192+80:2*8192+116] = header(1,self.prev if prev is None else prev)
        data = header(2,0)
        if delta is not None:
            data += struct.pack('<HQ',len(delta),9009)+delta
        elif old:
            data += struct.pack("<QHQ",1234,11,9009)+self.prior[4:]
        else:
            data += struct.pack("<H",15)+self.prior
        pages[8174:8192] = data[:18]
        pages[8192+24:8192+24+len(data)-18] = data[18:]
        (self.root/"a").write_bytes(pages[:8192])
        (self.root/"b").write_bytes(pages[8192:])

    def read(self, **kw):
        with (self.root/"a").open("rb") as a,(self.root/"b").open("rb") as b:
            return from_segments(self.report,[(7,18,a),(7,19,b)],**{**self.opts,**kw})

    def test_cli_rejects_duplicate_csn_evidence(self):
        from contextlib import redirect_stderr
        image = self.root/"before.image"
        image.write_bytes(self.prior)
        evidence = self.root/"csn.json"
        for raw in ('{"snapshot_csn":10,"snapshot_csn":20,"transactions":{}}',
                    '{"snapshot_csn":20,"transactions":{"9009":{},"9009":{}}}',
                    '{"snapshot_csn":20,"transactions":{"9009":{"status":"aborted","status":"prepared"}}}'):
            evidence.write_text(raw)
            with redirect_stderr(io.StringIO()) as err, self.assertRaises(SystemExit):
                main([str(self.root/"heap"),"--directory-offset","160","--td-offset","96",
                      "--slot","2","--layout","id:int4:0","--undo-image",str(image),
                      f"{self.head:x}","9011","0","2",self.opts["sha256"],
                      "--visibility-json",str(evidence)])
            self.assertIn("duplicate visibility evidence key",err.getvalue())

    def test_cli_csn_visibility_evidence(self):
        image = self.root/"before.image"
        image.write_bytes(self.prior)
        evidence = self.root/"csn.json"
        evidence.write_text(json.dumps(dict(snapshot_csn=20,transactions={
            "9009":dict(status="committed",csn=10),
            "9011":dict(status="committed",csn=30)})))
        with redirect_stdout(io.StringIO()) as output:
            rc = main([str(self.root/"heap"),"--directory-offset","160","--td-offset","96",
                       "--slot","2","--layout","id:int4:0","--undo-image",str(image),
                       f"{self.head:x}","9011","0","2",self.opts["sha256"],
                       "--visibility-json",str(evidence)])
        self.assertEqual(rc,0)
        result = json.loads(output.getvalue())["before_image"]["visibility_evidence"]
        self.assertEqual((result["visibility"],result["creator_xid"],
                          result["replacing_xid"]),("visible",9009,9011))

    def test_split_header_and_skipped_slot(self):
        row = self.read()
        self.assertEqual(row["physical_values"],{"id":42})
        self.assertEqual(row["undo_path"],[f"{p:016x}" for p in (self.head,self.prev)])
        self.assertEqual(row["visibility"],"unknown")

    def test_short_xid_rebuild(self):
        self.write(old=True)
        self.assertEqual(self.read()["image_mode"],"old_xid")

    def test_rejections(self):
        for kw in (dict(sha256="0"*64),dict(page_header=32),dict(reloid=41)):
            with self.assertRaises(ValueError):
                self.read(**kw)
        for kw in (dict(prev=self.head),dict(prev=0),dict(prev=1<<44),
                   dict(node=56),dict(xid=9012)):
            self.write(**kw)
            with self.assertRaises(ValueError):
                self.read()
        (self.root/"a").write_bytes(bytes(100))
        with self.assertRaisesRegex(ValueError,"truncated"):
            self.read()

    def test_cli(self):
        with redirect_stdout(io.StringIO()) as output:
            rc = main([str(self.root/"heap"),"--directory-offset","160","--td-offset","96",
                       "--slot","2","--layout","id:int4:0","--undo-segment","7","18",
                       str(self.root/"a"),"--undo-segment","7","19",str(self.root/"b"),
                       "--undo-target","34","55",self.opts["sha256"],"24"])
        self.assertEqual(rc,0)
        self.assertEqual(json.loads(output.getvalue())["before_image"]["physical_values"],{"id":42})

    def test_inplace_suffix(self):
        self.write(delta=self.prior[4:11]+struct.pack("<BH",2,3)+b"*")
        prior = self.read()
        self.assertEqual(prior["image_mode"],"inplace_delta")
        self.assertEqual(prior["delta"]["suffix_bytes"],3)
        self.assertEqual(prior["physical_values"],{"id":42})
        self.assertEqual(prior["visibility"],"unknown")
        with self.assertRaises(ValueError):
            self.read(sha256="0"*64)

    def test_changed_header_and_middle_length(self):
        self.report["layout"] = None
        row, = self.report["rows"]
        row["tuple_hex"] = (bytes.fromhex(row["tuple_hex"])[:11]+b"helloNEWworld").hex()
        row["length"] = len(bytes.fromhex(row["tuple_hex"]))
        row["tuple_sha256"] = hashlib.sha256(bytes.fromhex(row["tuple_hex"])).hexdigest()
        header = self.prior[:10]+bytes([12,1])
        self.write(delta=bytes([12])+header[4:]+struct.pack("<BHH",3,5,5)+b"old value")
        expected = header+b"helloold valueworld"
        digest = hashlib.sha256(expected).hexdigest()
        result = self.read(sha256=digest)
        self.assertEqual(result["tuple_hex"],expected.hex())
        self.assertEqual(result["delta"]["saved_bytes"],9)
        self.assertTrue(result["delta"]["explicit_hoff"])
        row["tuple_hex"] = (bytes.fromhex(row["tuple_hex"])[:-1]+b"!").hex()
        with self.assertRaisesRegex(ValueError,"inconsistent current"):
            self.read(sha256=digest)
        row["tuple_sha256"] = hashlib.sha256(bytes.fromhex(row["tuple_hex"])).hexdigest()
        with self.assertRaisesRegex(ValueError,"unverified"):
            self.read(sha256=digest)

    def test_delta_rejects_overlap_flags_and_truncation(self):
        from pgrec.undo_segment import _deltas
        for suffix in (bytes([4]),bytes([1,1]),struct.pack("<BHH",3,3,2),
                       struct.pack("<BH",2,5),struct.pack("<BH",1,0)):
            self.assertFalse(list(_deltas(self.prior[4:11]+suffix,self.prior[:4],self.prior)))

    def test_compare_old_page_and_sql_export(self):
        from integration.verify_ustore import check
        self.write(delta=self.prior[4:11]+struct.pack("<BH",2,3)+b"*")
        after = self.root/"heap"
        before = self.root/"old"
        raw = bytearray(after.read_bytes())
        raw[8152:8167] = self.prior
        struct.pack_into("<QQ",raw,96,9009,0)
        before.write_bytes(raw)
        case = dict(build="constructed",block=0,slot=2,td_offset=96,directory_offset=160,
                    before=before,after=after,layout="id:int4:0",page_header=24,reloid=34,
                    relfilenode=55,segments=[(7,18,self.root/"a"),(7,19,self.root/"b")],
                    before_sha256=hashlib.sha256(raw).hexdigest(),sql_before={"id":42},
                    after_sha256=hashlib.sha256(after.read_bytes()).hexdigest(),sql_after={"id":49})
        self.assertEqual(check(case)["old_sha256"],self.opts["sha256"])
        with self.assertRaisesRegex(ValueError,"SQL values"):
            check(dict(case,sql_before={"id":11}))
        self.write()
        with self.assertRaisesRegex(ValueError,"in-place delta"):
            check(case)

    def chain(self,cycle=False):
        # 49 -> 305 -> 298. The second delta needs byte 1 from 305.
        middle = struct.pack("<IBBHHBi",11,1,0,0,1,11,305)
        old = struct.pack("<IBBHHBi",9,1,0,0,1,11,298)
        self.write(delta=old[4:11]+struct.pack("<BH",2,3)+b"*")
        delta = middle[4:11]+struct.pack("<BHH",3,1,2)+b"\1"
        head = struct.pack("<QIII2BQIH",9011,4,34,55,2,1,self.head if cycle else self.prev,0,2)
        with (self.root/"b").open("r+b") as stream:
            stream.seek(8192+80)
            stream.write(head+struct.pack("<HQ",len(delta),9011)+delta)
        return dict(sha256=hashlib.sha256(middle).hexdigest(),older=[hashlib.sha256(old).hexdigest()])

    def test_two_deltas_same_transaction(self):
        first = self.read(**self.chain())
        self.assertEqual(first["physical_values"],{"id":305})
        prior, = first["older_versions"]
        self.assertEqual(prior["physical_values"],{"id":298})
        self.assertEqual(prior["undo_path"],[f"{p:016x}" for p in (self.head,self.prev)])
        self.assertEqual(first["undo_path"],[f"{self.head:016x}"])

    def test_history_fails_closed(self):
        opts = self.chain()
        with self.assertRaises(ValueError):
            self.read(**dict(opts,older=["0"*64]))
        with self.assertRaisesRegex(ValueError,"boundary"):
            self.read(**dict(opts,older=opts["older"]*2))
        with self.assertRaisesRegex(ValueError,"cyclic"):
            self.read(**self.chain(cycle=True))

    def test_older_cli(self):
        opts = self.chain()
        with redirect_stdout(io.StringIO()) as output:
            rc = main([str(self.root/"heap"),"--directory-offset","160","--td-offset","96",
                       "--slot","2","--layout","id:int4:0","--undo-segment","7","18",
                       str(self.root/"a"),"--undo-segment","7","19",str(self.root/"b"),
                       "--undo-target","34","55",opts["sha256"],"24","--undo-older",opts["older"][0]])
        self.assertEqual(rc,0)
        old, = json.loads(output.getvalue())["before_image"]["older_versions"]
        self.assertEqual(old["physical_values"],{"id":298})

    def prior_td(self,xid=9009,link=None):
        raw = bytearray(self.prior)
        raw[4] = 2
        self.prior = bytes(raw)
        self.write()
        self.opts["sha256"] = hashlib.sha256(raw).hexdigest()
        page = bytearray((self.root/"heap").read_bytes())
        ptr = (7<<44)+19*8192+320
        struct.pack_into("<QQ",page,112,xid,ptr if link is None else link)
        self.report = extract(page,160,slot=2,td_offset=96,layout="id:int4:0")
        (self.root/"heap").write_bytes(page)
        old = struct.pack("<IBBHHBi",7,3,0,0,1,11,33)
        delta = old[4:11]+struct.pack("<BH",2,3)+b"!"
        header = struct.pack("<QIII2BQIH",9009,1,34,55,2,1,0,0,2)
        with (self.root/"b").open("r+b") as stream:
            stream.seek(320)
            stream.write(header+struct.pack("<HQ",len(delta),9007)+delta)
        return dict(td_page=page,older=[hashlib.sha256(old).hexdigest()])

    def test_auto_history_binding(self):
        self.history_binding(True)

    def test_cross_transaction_external_value_id_reused(self):
        self.history_binding(False)

    def history_binding(self,automatic):
        from test_kes_pages import _kes_page
        from test_kes_toast_wal import chunk
        from contextlib import redirect_stderr
        opts = self.prior_td()
        def historical(short,td):
            # NULL prefix, external text, signed trailing scalar.
            return struct.pack("<IBBHHBBBBIIIIh",short,td,0,1,3,12,6,1,18,10,6,71,700,-short)
        newer,older = historical(9,2),historical(7,3)
        # First record header straddles the segment boundary. The next
        # transaction is found via TD 2, not the newer record's blkprev.
        with (self.root/"b").open("r+b") as stream:
            stream.seek(24+18)
            stream.write(struct.pack("<H",len(newer))+newer)
            stream.seek(320+36)
            stream.write(struct.pack("<H",len(older))+older)
        sha = lambda raw: hashlib.sha256(raw).hexdigest()
        args = [str(self.root/"heap"),"--directory-offset","160","--td-offset","96",
                "--slot","2","--packed","missing:int4,v:text,n:int2","--undo-segment","7","18",str(self.root/"a"),
                "--undo-segment","7","19",str(self.root/"b"),"--undo-target","34","55",
                sha(newer),"24","--undo-older",sha(older),"--undo-follow-td","--sha256",sha(opts["td_page"])]
        for image,value in ((newer,b"newval"),(older,b"oldval")):
            path = self.root/value.decode()
            path.write_bytes(_kes_page([(chunk(0,value),False)]))
            if automatic:
                args.extend(["--undo-toast","auto",str(path),"@0" if image == newer else "@1","v",sha(value)])
            else:
                args.extend(["--undo-toast","700",str(path),sha(image),"v",sha(value)])
        with redirect_stdout(io.StringIO()) as out:
            main(args)
        prior = json.loads(out.getvalue())["before_image"]
        self.assertEqual(prior["physical_values"],dict(missing=None,v="newval",n=-9))
        old, = prior["older_versions"]
        self.assertEqual((old["physical_values"]["v"],old["transaction_hops"]),("oldval",1))
        folder = self.root/"snapshots"
        folder.mkdir()
        for i,name in enumerate(("newval","oldval")):
            (folder/str(905+i)).write_bytes((self.root/name).read_bytes())
        if automatic:
            probe = args.copy()
            probe[-4],probe[-1] = str(folder),"unique"
            with redirect_stderr(io.StringIO()),self.assertRaises(SystemExit):
                main(probe)
            (folder/"905").unlink()
            with redirect_stdout(io.StringIO()) as stream:
                main(probe)
            report = json.loads(stream.getvalue())
            self.assertTrue(report["unverified_external_values"])
            self.assertFalse(report["before_image"]["older_versions"][0]["external_fields"]["v"]["independently_verified"])
            (folder/"905").write_bytes((self.root/"newval").read_bytes())
        args[-4] = args[-10] = str(folder)
        with redirect_stdout(io.StringIO()) as out:
            main(args)
        older = json.loads(out.getvalue())["before_image"]["older_versions"][0]
        self.assertEqual(older["external_fields"]["v"]["source_file"],"906")
        self.assertEqual(older["physical_values"],dict(missing=None,v="oldval",n=-7))
        (folder/"907").write_bytes((folder/"906").read_bytes())
        with redirect_stderr(io.StringIO()),self.assertRaises(SystemExit):
            main(args)
        args[-4] = str(self.root/"newval")
        with redirect_stderr(io.StringIO()),self.assertRaises(SystemExit):
            main(args)

    def test_cross_transaction_td(self):
        opts = self.prior_td()
        result = self.read(**opts)
        old, = result["older_versions"]
        self.assertEqual((old["undo_xid"],old["source_td"],old["transaction_hops"]),(9009,2,1))
        self.assertEqual(old["physical_values"],{"id":33})
        self.assertEqual(len(old["undo_path"]),1)
        self.assertEqual(result["physical_values"],{"id":42})
        self.assertEqual(old["visibility"],"unknown")
        with self.assertRaisesRegex(ValueError,"boundary"):
            self.read(older=opts["older"])

    def test_reused_td_and_cycle(self):
        for kw in (dict(xid=9008),dict(link=0),dict(link=self.head)):
            with self.assertRaises(ValueError):
                self.read(**self.prior_td(**kw))
        opts = self.prior_td()
        opts["td_page"][0] ^= 1
        with self.assertRaisesRegex(ValueError,"unverified"):
            self.read(**opts)

    def test_follow_td_cli(self):
        opts = self.prior_td()
        with redirect_stdout(io.StringIO()) as output:
            rc = main([str(self.root/"heap"),"--directory-offset","160","--td-offset","96",
                       "--slot","2","--layout","id:int4:0","--undo-segment","7","18",
                       str(self.root/"a"),"--undo-segment","7","19",str(self.root/"b"),
                       "--undo-target","34","55",self.opts["sha256"],"24",
                       "--undo-older",opts["older"][0],"--undo-follow-td",
                       "--sha256",hashlib.sha256(opts["td_page"]).hexdigest()])
        self.assertEqual(rc,0)
        prior, = json.loads(output.getvalue())["before_image"]["older_versions"]
        self.assertEqual(prior["physical_values"],{"id":33})

    def test_capture_header_selection(self):
        for header in (24,32,48):
            self.write(delta=self.prior[4:11]+struct.pack("<BH",2,3)+b"*")
            path = self.root/"b"
            page = bytearray(path.read_bytes())
            page[header:header+64] = page[24:88]
            page[:header] = bytes(header)
            path.write_bytes(page)
            row = self.read(page_header=[24,32,48])
            self.assertEqual(row["page_header"],header)
            self.assertEqual(row["physical_values"],{"id":42})
        with self.assertRaisesRegex(ValueError,"no verified"):
            self.read(page_header=[24,32])

    def test_header_ambiguity_and_invalid_candidates(self):
        path = self.root/"b"
        page = bytearray(path.read_bytes())
        page[72:120] = page[24:72]
        path.write_bytes(page)
        with self.assertRaisesRegex(ValueError,"ambiguous"):
            self.read(page_header=[24,72])
        for headers in ([24,24],[24,513],list(range(17))):
            with self.assertRaisesRegex(ValueError,"invalid continuation"):
                self.read(page_header=headers)

    def test_discover_moved_td_and_directory(self):
        from pgrec.ustore import discover_offsets
        for start in (64,96,112,128):
            raw = bytearray((self.root/"heap").read_bytes())
            entries = raw[96:168]
            raw[96:168] = bytes(72)
            raw[start:start+72] = entries
            struct.pack_into("<H",raw,12,start+72)
            report = discover_offsets(raw,0,2,hashlib.sha256(raw).hexdigest(),"id:int4:0")
            self.assertEqual((report["td_offset"],report["directory_offset"]),(start,start+64))
            self.report = report
            self.assertEqual(self.read()["physical_values"],{"id":42})

    def test_discovery_requires_verified_page_and_td(self):
        from pgrec.ustore import discover_offsets
        page = bytearray((self.root/"heap").read_bytes())
        with self.assertRaises(ValueError):
            discover_offsets(page,0,2,"0"*64)
        page[96] ^= 1
        with self.assertRaises(ValueError):
            discover_offsets(page,0,2,hashlib.sha256(page).hexdigest())

    def test_discover_cli_and_continuation(self):
        path = self.root/"heap"
        with redirect_stdout(io.StringIO()) as output:
            rc = main([str(path),"--discover-offsets","--slot","2","--layout","id:int4:0",
                       "--sha256",hashlib.sha256(path.read_bytes()).hexdigest(),
                       "--undo-segment","7","18",str(self.root/"a"),
                       "--undo-segment","7","19",str(self.root/"b"),
                       "--undo-target","34","55",self.opts["sha256"],"24,32,48"])
        self.assertEqual(rc,0)
        report = json.loads(output.getvalue())
        self.assertEqual(report["before_image"]["page_header"],24)
        self.assertEqual(report["before_image"]["physical_values"],{"id":42})
