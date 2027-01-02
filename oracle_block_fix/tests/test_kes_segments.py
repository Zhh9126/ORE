"""Constructed KES WAL pages with a full image spanning a segment boundary."""
import hashlib
from pathlib import Path
import struct
import tempfile
import unittest

from pgrec.kes_segments import recover
from pgrec.wal_integrity import crc32c
from pgrec.wal import WalError
from test_kes_old_image import TABLES, NODE, change


def record(body,rmid,op,prev=0):
    raw = struct.pack("<IIQBBH",24+len(body),42,prev,op,rmid,0)
    return raw+struct.pack("<I",crc32c(body,raw))+body


def pages(address):
    data = bytearray(1<<20)
    for i in range(0,len(data),8192):
        struct.pack_into("<HHIQ",data,i,0xd101,0 if i else 2,1,address+i)
    struct.pack_into("<QII",data,24,12345,len(data),8192)
    return data


class Segments(unittest.TestCase):
    def test_auto_pages(self):
        self.build()
        segments = self.capture()
        for item in segments:
            item.pop("mirror")
            item["pages"] = "auto"
        result = recover(segments,TABLES)
        self.assertEqual(result["operations"][0]["values"],{"id":89})
        self.assertEqual(result["wal_integrity"],"record_crc_and_chain")
        self.assertEqual(result["repairs"],[])
        with self.assertRaises(ValueError):
            recover([dict(segments[0],repair_body_bit=True),segments[1]],TABLES)
        self.b[45] ^= 1
        segments[1]["source"].write_bytes(self.b)
        with self.assertRaisesRegex(WalError,"CRC32C"):
            recover(segments,TABLES)

    def test_mixed_directory_bits_and_lost_bodies(self):
        data,item = self.inserts(batch=True)
        expected = bytearray(data)
        expected[58] ^= 1
        item["sha256"] = hashlib.sha256(expected).hexdigest()
        before = self.tear_directory(item,data)
        page, = recover(self.capture(),TABLES,heap_pages=[item])["heap_pages"]
        self.assertEqual(bytes.fromhex(page["recovered_hex"]),expected)
        self.assertEqual(item["source"].read_bytes(),before)

    def test_mixed_directory_wrong_digest(self):
        data,item = self.inserts(batch=True)
        self.tear_directory(item,data)
        with self.assertRaises(WalError):
            recover(self.capture(),TABLES,heap_pages=[dict(item,sha256="0"*64)])

    def test_flipped_directory_bit(self):
        data,item = self.inserts()
        torn = bytearray(data)
        torn[62] ^= 1
        item["source"].write_bytes(bytes(7*8192)+torn)
        page, = recover(self.capture(),TABLES,heap_pages=[item])["heap_pages"]
        self.assertEqual(bytes.fromhex(page["recovered_hex"]),data)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)
        self.a,self.b = pages(1<<20),pages(2<<20)

    def build(self,abort=False,wrong_prev=False,update=True):
        item = change(update)
        main = item.main_data
        body = struct.pack("<BBHHHB4IBB",0,16,0,8192,0,4,*NODE,7,255,len(main))
        raw = record(body+item.blocks[0]["fpi"]+main,13,item.info)
        pos = len(self.a)-8192+24
        self.a[pos:] = raw[:8168]
        tail = raw[8168:]
        struct.pack_into("<H",self.b,2,3)
        struct.pack_into("<I",self.b,16,len(tail))
        self.b[40:40+len(tail)] = tail
        end = (40+len(tail)+7)&~7
        finish = record(bytes([255,8])+bytes(8),1,32 if abort else 0,
                        0 if wrong_prev else len(self.a)+pos)
        self.b[end:end+len(finish)] = finish

    def capture(self,damage=False):
        segments = []
        for i, raw in enumerate((self.a,self.b),1):
            name = "%08X%016X"%(1,i)
            hashes = [hashlib.sha256(raw[k:k+8192]).hexdigest() for k in range(0,len(raw),8192)]
            left,right = bytearray(raw),bytearray(raw)
            if damage and i==1:
                left[-103:-99] = b"abcd"
                right[-99:-96] = b"xyz"
            src,peer = self.path/name,self.path/(name+".peer")
            src.write_bytes(left)
            peer.write_bytes(right)
            segments.append(dict(name=name,source=src,mirror=peer,pages=hashes))
        return segments

    def test_lost_continuation_header_without_mirror(self):
        self.build()
        segments = self.capture()
        tail = segments[1]
        del tail["mirror"]
        raw = bytearray(tail["source"].read_bytes())
        raw[:40] = bytes(40)
        tail["source"].write_bytes(raw)
        result = recover(segments,TABLES)
        self.assertEqual(result["operations"][0]["where"],{"id":88})
        self.assertEqual(result["repairs"][0]["method"],"continuation_header")
        self.assertEqual(tail["source"].read_bytes(),raw)
        raw[43] ^= 1
        tail["source"].write_bytes(raw)
        with self.assertRaisesRegex(WalError,"continuation header"):
            recover(segments,TABLES)

    def test_cross_segment_torn_fpi_from_heap_snapshot(self):
        tables,req,target,images,heap = self.external_history()
        segments = self.capture()
        donor = self.path/"independent_heap"
        donor.write_bytes(bytes(7*8192)+heap)
        source = dict(target,source=donor)
        originals = []
        for item,lo,hi in zip(segments,(-512,40),(None,92)):
            del item["mirror"]
            raw = bytearray(item["source"].read_bytes())
            raw[lo:hi] = b"!"*len(raw[lo:hi])
            item["source"].write_bytes(raw)
            originals.append(raw)
        result = recover(segments,tables,xid=42,heap_pages=[target],toast_pages=req,
                         fpi_sources=[source])
        self.assertEqual(result["operations"][0]["where"],{"v":"oldval"})
        self.assertEqual(result["operations"][0]["values"],{"v":"newval"})
        self.assertEqual(bytes.fromhex(result["heap_pages"][0]["recovered_hex"]),heap)
        self.assertEqual([r["method"] for r in result["repairs"]],["heap_fpi","heap_fpi"])
        self.assertEqual([i["source"].read_bytes() for i in segments],originals)
        import json
        from integration.damaged_files import run
        spec,ref = self.path/"input.json",self.path/"truth.json"
        spec.write_text(json.dumps(dict(tables=[dict(name="public.docs",rnode=NODE,
            columns=[["v",8014,-1]],toast_oid=700,toast_node=[0,100,905])],
            segments=segments,heap_pages=[target],toast_pages=req,xid=42,
            fpi_sources=[source]),default=str))
        ref.write_text(json.dumps([dict(qname="public.docs",xid=42,op="UPDATE",
                                        where={"v":"oldval"},values={"v":"newval"})]))
        verified = run("kes",spec,ref,as_received=True)["result"]
        self.assertEqual((verified["wal_repairs"],verified["matched_changes"],
                          verified["toast_repaired"]),(2,1,1))
        self.assertEqual(donor.read_bytes(),bytes(7*8192)+heap)
        for bad in (dict(source,block=8),dict(source,sha256="0"*64)):
            with self.assertRaises((WalError,ValueError)):
                recover(segments,tables,heap_pages=[target],toast_pages=req,fpi_sources=[bad])

    def test_two_torn_donors_repair_wal_and_toast(self):
        tables,req,target,_,heap = self.external_history()
        segments = self.capture()
        for item,at in zip(segments,(-80,42)):
            item.pop("mirror")
            with item["source"].open("r+b") as stream:
                stream.seek(at,2 if at<0 else 0)
                stream.write(b"!"*32)
        mirror = self.path/"partial_peer"
        peer = bytearray(heap)
        peer[120:152] = b"?"*32
        mirror.write_bytes(bytes(7*8192)+peer)
        source = dict(target,mirror=mirror)
        result = recover(segments,tables,xid=42,heap_pages=[target],toast_pages=req,
                         fpi_sources=[source])
        self.assertEqual(result["operations"][0]["where"],{"v":"oldval"})
        self.assertEqual([r["donor"]["method"] for r in result["repairs"]],["disjoint"]*2)
        self.assertEqual(mirror.read_bytes()[7*8192:],peer)
        mirror.write_bytes(target["source"].read_bytes())
        with self.assertRaises(ValueError):
            recover(segments,tables,xid=42,heap_pages=[target],toast_pages=req,fpi_sources=[source])

    def test_cross_segment_payload_bit_loss(self):
        self.build()
        segments = self.capture()
        for item,offset in zip(segments,(-8000,45)):
            item.pop("mirror")
            item["repair_body_bit"] = True
            data = bytearray(item["source"].read_bytes())
            data[offset] ^= 32
            item["source"].write_bytes(data)
        result = recover(segments,TABLES)
        self.assertEqual(result["operations"][0]["values"],{"id":89})
        self.assertEqual([r["offset"] for r in result["repairs"]],[192,45])

    def test_third_copy(self):
        self.build()
        segments = self.capture()
        item = segments[1]
        item["third"] = self.path/"third"
        item["third"].write_bytes(self.b)
        for key in ("source","mirror"):
            raw = bytearray(self.b)
            raw[40:56] = bytes(range(16))
            item[key].write_bytes(raw)
        result = recover(segments,TABLES)
        self.assertEqual(result["repairs"][0]["copy"],2)
        self.assertEqual(result["operations"][0]["values"],{"id":89})
        item["third"].write_bytes(raw)
        with self.assertRaisesRegex(WalError,"continuation header"):
            recover(segments,TABLES)
        for n,key in enumerate(("source","mirror","third")):
            raw = bytearray(self.b)
            for i in range(40+n,100,3):
                raw[i] ^= 51
            item[key].write_bytes(raw)
        result = recover(segments,TABLES)
        self.assertEqual(result["repairs"][0]["method"],"three_copy_vote")

    def test_arbitrary_continuation_bytes(self):
        self.build()
        segments = self.capture()
        for item in segments:
            item.pop("mirror")
        tail = segments[1]
        tail["repair_continuation_crc"] = True
        for n in (2,3,4,5):
            raw = bytearray(self.b)
            for i in range(n):
                raw[43+i] ^= [123,31,99,17,255][i]
            tail["source"].write_bytes(raw)
            if n==5:
                with self.assertRaises(WalError):
                    recover(segments,TABLES)
            else:
                result = recover(segments,TABLES)
                self.assertEqual(result["operations"][0]["values"],{"id":89})
                self.assertEqual(result["repairs"][0]["method"],"continuation_crc")
            self.assertEqual(tail["source"].read_bytes(),raw)

    def test_five_byte_continuation(self):
        self.build()
        segments = self.capture()
        for item in segments:
            item.pop("mirror")
        tail = segments[1]
        tail["repair_continuation_crc5"] = True
        for start in (40,49,35+struct.unpack_from("<I",self.b,16)[0]):
            raw = bytearray(self.b)
            for i,mask in enumerate((17,255,98,37,12)):
                raw[start+i] ^= mask
            tail["source"].write_bytes(raw)
            result = recover(segments,TABLES)
            self.assertEqual(result["repairs"][0]["changed"],list(range(start,start+5)))
            self.assertEqual(result["operations"][0]["values"],{"id":89})
            self.assertEqual(tail["source"].read_bytes(),raw)
        raw[start-1] ^= 19
        tail["source"].write_bytes(raw)
        with self.assertRaises(WalError):
            recover(segments,TABLES)

    def test_six_byte_continuation(self):
        self.build()
        segments = self.capture()
        for item in segments:
            item.pop("mirror")
        tail = segments[1]
        start = 44
        raw = bytearray(self.b)
        for i,mask in enumerate((119,34,255,18,31,72)):
            raw[start+i] ^= mask
        tail["source"].write_bytes(raw)
        tail["repair_crc6_offset"] = start
        result = recover(segments,TABLES)
        self.assertEqual(result["repairs"][0]["changed"],list(range(start,start+6)))
        self.assertEqual(result["operations"][0]["values"],{"id":89})
        tail["repair_crc6_offset"] = start+1
        with self.assertRaises(WalError):
            recover(segments,TABLES)
        self.assertEqual(tail["source"].read_bytes(),raw)

    def test_auto_fill_continuation(self):
        self.build()
        segments = self.capture()
        for item in segments:
            item.pop("mirror")
        tail = segments[1]
        raw = bytearray(self.b)
        raw[44:50] = bytes([0xa5])*6
        tail["source"].write_bytes(raw)
        tail["repair_crc6_offset"] = "auto"
        result = recover(segments,TABLES)
        self.assertEqual(result["repairs"][0]["window_start"],44)
        self.assertEqual(result["operations"][0]["values"],{"id":89})
        self.assertEqual(tail["source"].read_bytes(),raw)
        raw[44:50] = bytes(range(101,107))
        tail["source"].write_bytes(raw)
        with self.assertRaises(WalError):
            recover(segments,TABLES)

    def test_locate_nonuniform_six_bytes(self):
        self.build()
        segments = self.capture()
        for item in segments:
            item.pop("mirror")
        tail = segments[1]
        raw = bytearray(self.b)
        start = 40+struct.unpack_from("<I",raw,16)[0]-8
        for i,mask in enumerate((91,52,18,255,33,46)):
            raw[start+i] ^= mask
        tail["source"].write_bytes(raw)
        tail["repair_crc6_offset"] = "scan"
        result = recover(segments,TABLES)
        self.assertEqual(result["repairs"][0]["window_start"],start)
        self.assertEqual(result["operations"][0]["values"],{"id":89})
        self.assertEqual(tail["source"].read_bytes(),raw)

    def test_scan_limit(self):
        self.build()
        segments = self.capture()
        tail = segments[1]
        tail.pop("mirror")
        tail["repair_crc6_offset"] = "scan"
        struct.pack_into("<I",self.b,16,134)
        tail["source"].write_bytes(self.b)
        with self.assertRaisesRegex(WalError,"128 continuation"):
            recover(segments,TABLES)

    def test_boundary_burst(self):
        self.build()
        segments = self.capture()
        for item,offset in zip(segments,(-3,40)):
            item.pop("mirror")
            item["repair_body_burst"] = True
            raw = bytearray(item["source"].read_bytes())
            for i in range(3):
                raw[offset+i] ^= 4
            item["source"].write_bytes(raw)
        result = recover(segments,TABLES)
        self.assertEqual(result["operations"][0]["values"],{"id":89})
        self.assertEqual([r["length"] for r in result["repairs"]],[3,3])
        self.assertEqual(item["source"].read_bytes(),raw)
        raw[41] ^= 8
        item["source"].write_bytes(raw)
        with self.assertRaises(ValueError):
            recover(segments,TABLES)

    def test_double_bit_corruption_rejected(self):
        self.build()
        segments = self.capture()
        tail = segments[1]
        tail.pop("mirror")
        tail["repair_body_bit"] = True
        raw = bytearray(tail["source"].read_bytes())
        raw[45] ^= 3
        tail["source"].write_bytes(raw)
        with self.assertRaisesRegex(ValueError,"body correction"):
            recover(segments,TABLES)
        self.assertEqual(tail["source"].read_bytes(),raw)

    def test_catalog_toast_without_page_digests(self):
        tables,req,target,images,_ = self.external_history()
        req[0]["source"].write_bytes(bytes(7*8192)+images[0])
        req[0]["source"].with_suffix(".1").write_bytes(images[1])
        result = recover(self.capture(),tables,xid=42,toast_directory=self.path)
        self.assertEqual(result["operations"][0]["where"],{"v":"oldval"})
        self.assertIsNone(tables[NODE].toast_path)
        req[0]["source"].with_suffix(".1").unlink()
        with self.assertRaises(WalError):
            recover(self.capture(),tables,xid=42,toast_directory=self.path)

    def test_committed_split_image(self):
        self.build()
        result = recover(self.capture(True),TABLES)
        row, = result["operations"]
        self.assertEqual((row["where"],row["values"]),({"id":88},{"id":89}))
        self.assertEqual(result["repairs"][0]["method"],"byte_seam")

    def test_crc_even_when_hashes_match(self):
        self.build()
        self.a[-100] ^= 1
        with self.assertRaisesRegex(WalError,"CRC32C"):
            recover(self.capture(),TABLES)

    def test_chain(self):
        self.build(wrong_prev=True)
        with self.assertRaisesRegex(WalError,"prev-link"):
            recover(self.capture(),TABLES)

    def test_unsorted_segments_and_commit_provenance(self):
        self.build()
        pair = self.capture()
        result = recover(pair[::-1], TABLES)
        self.assertEqual(result["cross_segment_xids"], [42])
        self.assertEqual(result["segment_order"], [item["name"] for item in pair])
        with self.assertRaisesRegex(WalError, "discontinuous"):
            recover(pair[:1] * 2, TABLES)

    def test_abort(self):
        self.build(abort=True)
        with self.assertRaisesRegex(WalError,"no matching"):
            recover(self.capture(),TABLES)

    def test_delete_cli(self):
        import io
        import json
        from contextlib import redirect_stdout
        from pgrec.kes_segments import main
        self.build(update=False)
        spec = self.path/"files.json"
        spec.write_text(json.dumps(dict(
            tables=[dict(name="public.t",rnode=NODE,columns=[["id",23,4]])],
            segments=self.capture(True)),default=str),encoding="utf-8")
        with redirect_stdout(io.StringIO()) as stream:
            main([str(spec),"--xid","42"])
        row, = json.loads(stream.getvalue())["operations"]
        self.assertEqual((row["op"],row["values"]),("DELETE",{"id":88}))

    def test_cannot_mix_sources(self):
        self.build()
        segments = self.capture(True)
        segments[0]["pages"][-1] = "0"*64
        with self.assertRaises(ValueError):
            recover(segments,TABLES)

    def damaged_heap(self,lsn=False):
        original = bytearray(change(True).blocks[0]["fpi"])
        if lsn:
            original[:4] = b"abcd"
        path = self.path/"500"
        damaged = bytearray(original)
        damaged[8024:8028] = b"lost"
        path.write_bytes(bytes(7*8192)+damaged)
        return original,dict(rnode=NODE,block=7,source=path,
                             sha256=hashlib.sha256(original).hexdigest())

    def test_heap_and_wal_both_torn(self):
        self.build()
        for lsn in (True,False):
            original,item = self.damaged_heap(lsn)
            result = recover(self.capture(True),TABLES,heap_pages=[item])
            self.assertEqual(result["heap_pages_by_source"],dict(fpi=1,delta=0,unchanged=0))
            page, = result["heap_pages"]
            self.assertTrue(page["repaired"])
            self.assertEqual(page["repair"]["method"],"disjoint" if lsn else "copy")
            self.assertEqual(page["wal_lsn"],result["operations"][0]["lsn"])
            self.assertEqual(page["xid"],42)
            self.assertEqual(bytes.fromhex(page["recovered_hex"]),original)
            self.assertEqual(item["source"].read_bytes()[-168:-164],b"lost")

    def test_no_unrelated_image_or_untrusted_repair(self):
        self.build()
        original,item = self.damaged_heap()
        for req in ([dict(item,block=6)],[dict(item,sha256="0"*64)],[item,item],
                    [dict(item,rnode=(1663,100,501))]):
            with self.assertRaises((WalError,ValueError)):
                recover(self.capture(),TABLES,heap_pages=req)
        item["source"].write_bytes(bytes(7*8192)+original)
        page, = recover(self.capture(),TABLES,heap_pages=[item])["heap_pages"]
        self.assertFalse(page["repaired"])
        self.assertIsNone(page["wal_lsn"])
        self.build(abort=True)
        with self.assertRaises(WalError):
            recover(self.capture(),TABLES,heap_pages=[item])

    def test_end_to_end_damage_drill(self):
        from integration.damaged_files import run
        import json
        self.build()
        data,item = self.damaged_heap()
        item["source"].write_bytes(bytes(7*8192)+data)
        spec,ref = self.path/"spec.json",self.path/"sql.json"
        spec.write_text(json.dumps(dict(
            tables=[dict(name="public.test",rnode=NODE,columns=[["id",23,4]])],
            segments=self.capture(),heap_pages=[item],xid=42),default=str))
        ref.write_text(json.dumps([dict(qname="public.test",xid=42,op="UPDATE",
                                        where={"id":88},values={"id":89})]))
        result = run("kes",spec,ref)
        self.assertEqual(result["result"],dict(wal_pages=256,heap_pages=1,changes=1))
        self.assertEqual(item["source"].read_bytes()[7*8192:],data)
        ref.write_text("[]")
        with self.assertRaisesRegex(ValueError,"SQL truth"):
            run("kes",spec,ref)

    def inserts(self,batch=False,abort=False,swapped=False):
        from test_kes_insert_images import insert
        data = insert(swapped=swapped).blocks[0]["fpi"]
        body1,body2 = data[8018:8028],data[8050:8060]
        if batch:
            payload = b"".join(struct.pack("<H",5)+v for v in (body2,body1))
            ops = [(12,0x50,struct.pack("<4H",0,2,2,1),payload)]
        else:
            ops = [(13,0,struct.pack("<HB",slot,0),body)
                   for slot,body in enumerate((body1,body2),1)]
        pos,prev = 40,0
        for rm,op,main,payload in ops:
            body = struct.pack("<BBH4IBB",0,32,len(payload),*NODE,7,255,len(main))
            raw = record(body+payload+main,rm,op,prev)
            self.a[pos:pos+len(raw)] = raw
            prev = (1<<20)+pos
            pos = (pos+len(raw)+7)&~7
        finish = record(bytes([255,8])+bytes(8),1,32 if abort else 0,prev)
        self.a[pos:pos+len(finish)] = finish
        src = self.path/"inserts"
        damaged = bytearray(data)
        damaged[8024:8028] = b"lost"
        damaged[8050:8060] = bytes(10)
        src.write_bytes(bytes(7*8192)+damaged)
        return data,dict(rnode=NODE,block=7,source=src,sha256=hashlib.sha256(data).hexdigest())

    def test_no_fpi_two_records(self):
        data,item = self.inserts()
        result = recover(self.capture(),TABLES,heap_pages=[item])
        page, = result["heap_pages"]
        self.assertEqual(result["heap_pages_by_source"],dict(fpi=0,delta=1,unchanged=0))
        self.assertEqual(page["repair"]["method"],"wal_insert")
        self.assertEqual(len(page["repair"]["records"]),2)
        self.assertEqual(bytes.fromhex(page["recovered_hex"]),data)
        self.assertEqual(item["source"].read_bytes()[-168:-164],b"lost")

    def test_no_fpi_batch(self):
        data,item = self.inserts(batch=True,swapped=True)
        result = recover(self.capture(),TABLES,heap_pages=[item])
        page, = result["heap_pages"]
        self.assertEqual(page["repair"]["records"][0]["slots"],[2,1])
        self.assertEqual(bytes.fromhex(page["recovered_hex"]),data)

    def test_no_fpi_wrong_identity_or_digest(self):
        data,item = self.inserts()
        src = item["source"]
        segments = self.capture()
        with self.assertRaises(WalError):
            recover(segments,TABLES,heap_pages=[dict(item,sha256="0"*64)])
        for offset in (8000,8004,8016,56):
            # Even a matching digest for the altered identity must not
            # authorize a WAL payload belonging to a different record.
            other = bytearray(data)
            other[offset] ^= 1
            expected = hashlib.sha256(other).hexdigest()
            other[8024:8028] = b"lost"
            src.write_bytes(bytes(7*8192)+other)
            with self.assertRaises(WalError):
                recover(segments,TABLES,heap_pages=[dict(item,sha256=expected)])

    def test_no_fpi_abort(self):
        _,item = self.inserts(abort=True)
        with self.assertRaisesRegex(WalError,"no matching"):
            recover(self.capture(),TABLES,heap_pages=[item])

    def test_no_fpi_intact_page_not_counted(self):
        data,item = self.inserts()
        item["source"].write_bytes(bytes(7*8192)+data)
        page, = recover(self.capture(),TABLES,heap_pages=[item])["heap_pages"]
        self.assertFalse(page["repaired"])
        self.assertIsNone(page["wal_lsn"])

    def history(self,op=0x20,abort=False,cross=False,wrong_link=False,batch=False):
        data = bytearray(change(op!=0x10).blocks[0]["fpi"])
        target = 8 if cross else 7
        struct.pack_into("<H",data,8014,9 if wrong_link else target)
        main = struct.pack("<IHBB",42,1,0,0 if op==0x10 else 0x40)
        if op != 0x10:
            main += struct.pack("<IH",0,2)
        pos,prev = 40,0
        def emit(xid,rm,code,body):
            nonlocal pos,prev
            header = struct.pack("<IIQBBH",24+len(body),xid,prev,code,rm,0)
            raw = header+struct.pack("<I",crc32c(body,header))+body
            self.a[pos:pos+len(raw)] = raw
            prev = (1<<20)+pos
            pos = (pos+len(raw)+7)&~7
        def heap(xid,code,block,main,payload):
            head = struct.pack("<BBH4I",0,32 if payload else 0,len(payload),*NODE,block)
            if cross and code:
                head += struct.pack("<BBHI",1,128,0,7)
            emit(xid,13,code,head+bytes([255,len(main)])+payload+main)
        finish = bytes([255,8])+bytes(8)
        if batch:
            payload = b"".join(struct.pack("<H",5)+data[pos:pos+10] for pos in (8018,8050))
            head = struct.pack("<BBH4IBB",0,32,len(payload),*NODE,7,255,8)
            emit(11,12,0x50,head+payload+struct.pack("<4H",0,2,1,2))
        else:
            heap(11,0,7,struct.pack("<HB",1,0),data[8018:8028])
        emit(11,1,0,finish)
        # The final three bytes of the successor are borrowed from the predecessor.
        heap(42,op,target,main,b"" if op==0x10 else struct.pack("<H",3)+data[8050:8057])
        emit(42,1,32 if abort else 0,finish)
        expected = {7:bytes(data)}
        if cross:
            struct.pack_into("<H",data,8046,8)
            expected[8] = bytes(data)
        path = self.path/"versions"
        requests = []
        with path.open("wb") as stream:
            for block,raw in expected.items():
                damaged = bytearray(raw)
                if block==7:
                    damaged[8022:8028] = b"broken"
                if (batch or op != 0x10) and block==target:
                    damaged[8050:8060] = bytes(10)
                stream.seek(block*8192)
                stream.write(damaged)
                requests.append(dict(rnode=NODE,block=block,source=path,
                                     sha256=hashlib.sha256(raw).hexdigest()))
        return expected,requests

    def test_update_and_hot_old_and_new(self):
        for op in (0x20,0x40):
            expected,requests = self.history(op)
            result = recover(self.capture(),TABLES,heap_pages=requests,xid=42)
            page, = result["heap_pages"]
            self.assertEqual(bytes.fromhex(page["recovered_hex"]),expected[7])
            self.assertEqual({r["kind"] for r in page["repair"]["records"]},
                             {"UPDATE_OLD","UPDATE_NEW"})
            self.assertEqual(result["operations"][0]["where"],{"id":88})
            self.assertEqual(result["operations"][0]["values"],{"id":89})

    def test_delete_does_not_resurrect(self):
        expected,requests = self.history(0x10)
        result = recover(self.capture(),TABLES,heap_pages=requests,xid=42)
        page, = result["heap_pages"]
        self.assertEqual(bytes.fromhex(page["recovered_hex"]),expected[7])
        evidence, = page["repair"]["records"]
        self.assertEqual((evidence["kind"],evidence["creator"]),("DELETE_OLD",11))
        self.assertEqual(result["operations"][0]["op"],"DELETE")

    def test_cross_page_update(self):
        expected,requests = self.history(cross=True)
        result = recover(self.capture(),TABLES,heap_pages=requests,xid=42)
        self.assertEqual({p["block"]:bytes.fromhex(p["recovered_hex"])
                          for p in result["heap_pages"]},expected)

    def test_reject_wrong_successor_or_abort(self):
        for opts in (dict(wrong_link=True),dict(abort=True)):
            _,requests = self.history(**opts)
            with self.assertRaises(WalError):
                recover(self.capture(),TABLES,heap_pages=requests,xid=42)

    def test_delete_requires_creator_modifier_and_nonlocking_xmax(self):
        expected,requests = self.history(0x10)
        item, = requests
        for pos,fmt,val in [(8000,"I",12),(8004,"I",41),(8020,"H",0x80)]:
            raw = bytearray(expected[7])
            struct.pack_into("<"+fmt,raw,pos,val)
            digest = hashlib.sha256(raw).hexdigest()
            raw[8024:8028] = b"lost"
            item["source"].write_bytes(bytes(7*8192)+raw)
            with self.assertRaises(WalError):
                recover(self.capture(),TABLES,heap_pages=[dict(item,sha256=digest)],xid=42)

    def test_unselected_transaction_cannot_repair_history(self):
        _,requests = self.history()
        with self.assertRaises(WalError):
            recover(self.capture(),TABLES,heap_pages=requests,xid=11)

    def test_batch_with_later_delete(self):
        expected,requests = self.history(0x10,batch=True)
        result = recover(self.capture(),TABLES,heap_pages=requests)
        page, = result["heap_pages"]
        self.assertEqual(bytes.fromhex(page["recovered_hex"]),expected[7])
        self.assertEqual([(r["kind"],r["slots"]) for r in page["repair"]["records"]],
                         [("DELETE_OLD",[1]),("INSERT",[2])])

    def test_batch_does_not_resurrect_or_cross_filter(self):
        _,requests = self.history(0x10,batch=True)
        for xid in (11,42):
            with self.assertRaises(WalError):
                recover(self.capture(),TABLES,heap_pages=requests,xid=xid)

    def tear_directory(self,item,raw,only=False):
        src = item["source"]
        torn = bytearray(raw if only else src.read_bytes()[7*8192:])
        torn[56:64] = bytes(8)
        src.write_bytes(bytes(7*8192)+torn)
        return src.read_bytes()

    def test_directory_and_bodies_both_layouts(self):
        for swapped in (True,False):
            data,item = self.inserts(batch=True,swapped=swapped)
            before = self.tear_directory(item,data)
            page, = recover(self.capture(),TABLES,heap_pages=[item])["heap_pages"]
            self.assertEqual(bytes.fromhex(page["recovered_hex"]),data)
            self.assertTrue(page["repaired"])
            self.assertEqual(len(page["repair"]["directory"]),2)
            self.assertEqual(item["source"].read_bytes(),before)

    def test_directory_only(self):
        data,item = self.inserts()
        self.tear_directory(item,data,only=True)
        page, = recover(self.capture(),TABLES,heap_pages=[item])["heap_pages"]
        self.assertEqual(page["repair"]["method"],"wal_directory")
        self.assertTrue(page["repaired"])
        self.assertEqual(bytes.fromhex(page["recovered_hex"]),data)

    def test_directory_update_predecessor_and_successor(self):
        expected,items = self.history()
        self.tear_directory(items[0],expected[7])
        page, = recover(self.capture(),TABLES,heap_pages=items,xid=42)["heap_pages"]
        self.assertEqual(bytes.fromhex(page["recovered_hex"]),expected[7])
        self.assertEqual({p["slot"] for p in page["repair"]["directory"]},{1,2})

    def test_directory_ambiguous_ctid(self):
        data,item = self.inserts()
        before = bytearray(self.tear_directory(item,data))
        before[-128:-110] = data[8000:8018]
        item["source"].write_bytes(before)
        with self.assertRaisesRegex(WalError,"ambiguous"):
            recover(self.capture(),TABLES,heap_pages=[item])

    def test_received_damage_directory_and_wal(self):
        import json
        from integration.damaged_files import run
        expected,items = self.history()
        before = self.tear_directory(items[0],expected[7])
        spec,ref = self.path/"received.json",self.path/"ref.json"
        spec.write_text(json.dumps(dict(tables=[dict(name="public.test",rnode=NODE,
            columns=[["id",23,4]])],segments=self.capture(True),heap_pages=items,xid=42),default=str))
        ref.write_text(json.dumps([dict(qname="public.test",xid=42,op="UPDATE",
                                        where={"id":88},values={"id":89})]))
        result = run("kes",spec,ref,as_received=True)
        self.assertEqual(result["result"],dict(damaged_pages=1,heap_pages=1,
                                               wal_repairs=1,matched_changes=1))
        self.assertEqual(items[0]["source"].read_bytes(),before)
        ref.write_text("[]")
        with self.assertRaisesRegex(ValueError,"SQL truth"):
            run("kes",spec,ref,as_received=True)

    def test_reject_reordered_modifications(self):
        from integration.damaged_files import compare_changes
        import json
        ops = [dict(qname="t",xid=42,op="UPDATE",where={"id":n},values={"id":n+1})
               for n in (1,2)]
        ref = self.path/"truth.json"
        ref.write_text(json.dumps(ops))
        self.assertEqual(compare_changes(dict(operations=ops),ref),ops)
        with self.assertRaisesRegex(ValueError,"SQL truth"):
            compare_changes(dict(operations=ops[::-1]),ref)

    def external_history(self,wrong_xmax=False,duplicate_conflict=False,duplicate_identical=False):
        from pgrec.catalog import Column
        from pgrec.redo import TableSpec
        from test_kes_toast_wal import chunk
        from test_kes_pages import _kes_page
        toast = (1663,100,905)
        tables = {NODE:TableSpec(NODE,"public.docs",[Column("v",8014,-1,1)],
                                 toast_oid=700,toast_node=(0,100,905))}
        def piece(seq,payload,block):
            row = bytearray(chunk(seq,payload))
            struct.pack_into("<II",row,0,41,43 if wrong_xmax and seq else 42)
            struct.pack_into("<HHH",row,12,0,block,1)
            return row
        def version(xmin,xmax):
            return (struct.pack("<IIIHHHHHBx",xmin,xmax,0,0,7,2,1,6,24)
                    +struct.pack("<BBIIII",1,18,10,6,71,700))
        old = piece(0,b"old",7)
        images = [_kes_page([(old,False)]),_kes_page([(piece(1,b"val",8),False)])]
        heap = _kes_page([(version(41,42),False),(version(42,0),False)])
        def emit(xid,rm,op,body,prev):
            header = struct.pack("<IIQBBH",24+len(body),xid,prev,op,rm,0)
            return header+struct.pack("<I",crc32c(body,header))+body
        pos,prev = 40,0
        events = [(41,0,7,old[18:]),(41,None,0,b""),
                  (42,16,7,b""),(42,0,9,chunk(0,b"newval")[18:])]
        if duplicate_conflict:
            # Same committed owner and value ID/sequence, conflicting bytes.
            events.append((42,0,10,chunk(0,b"conflict")[18:]))
        if duplicate_identical:
            # Exact duplicate is idempotent and must not poison the version.
            events.append((42,0,10,chunk(0,b"newval")[18:]))
        for xid,op,block,payload in events:
            if op is None:
                raw = emit(xid,1,0,bytes([255,8])+bytes(8),prev)
            else:
                main = struct.pack("<IHBB",42,1,0,0) if op else bytes([1,0,0])
                header = struct.pack("<BBH4IBB",0,32 if payload else 0,len(payload),
                                     *toast,block,255,len(main))
                raw = emit(xid,13,op,header+payload+main,prev)
            self.a[pos:pos+len(raw)] = raw
            prev = len(self.a)+pos
            pos = (pos+len(raw)+7)&~7
        self.build()
        main = change(True).main_data
        body = struct.pack("<BBHHHB4IBB",0,16,0,8192,0,4,*NODE,7,255,len(main))
        raw = emit(42,13,32,body+heap+main,prev)
        self.a[-8168:] = raw[:8168]
        self.b[40:40+len(raw)-8168] = raw[8168:]
        def request(node,n,data):
            return dict(source=self.path/str(node[2]),block=n,rnode=node,
                        sha256=hashlib.sha256(data).hexdigest())
        req = [request(toast,7,images[0]),request(toast,8,images[1])]
        req[0]["source"].write_bytes(bytes(7*8192)+images[0][:-3]+b"bad"+images[1])
        target = request(NODE,7,heap)
        target["source"].write_bytes(bytes(7*8192)+heap[:-3]+b"bad")
        return tables,req,target,images,heap

    def test_auto_locate_historical_toast_page(self):
        tables,req,target,images,_ = self.external_history()
        del req[1]["block"]
        result = recover(self.capture(),tables,xid=42,heap_pages=[target],toast_pages=req)
        self.assertEqual(result["operations"][0]["where"],{"v":"oldval"})
        page, = [p for p in result["toast_pages"] if p.get("located_by_digest")]
        self.assertEqual(page["block"],8)
        self.assertNotIn("block",req[1])
        with req[1]["source"].open("ab") as stream:
            stream.write(images[1])
        with self.assertRaisesRegex(ValueError,"ambiguous TOAST"):
            recover(self.capture(),tables,xid=42,heap_pages=[target],toast_pages=req)

    def test_joint_toast_heap_wal(self):
        tables,req,target,images,heap = self.external_history()
        sources = [r["source"].read_bytes() for r in (target,req[0])]
        result = recover(self.capture(True),tables,xid=42,heap_pages=[target],toast_pages=req)
        row, = result["operations"]
        self.assertEqual((row["where"],row["values"]),({"v":"oldval"},{"v":"newval"}))
        self.assertEqual(bytes.fromhex(result["heap_pages"][0]["recovered_hex"]),heap)
        actual = {p["block"]:p for p in result["toast_pages"]}
        self.assertEqual(bytes.fromhex(actual[7]["recovered_hex"]),images[0])
        self.assertEqual(actual[7]["repair"]["method"],"wal_versions")
        self.assertFalse(actual[8]["repaired"])
        self.assertIsNone(tables[NODE].toast_path)
        self.assertEqual(sources,[r["source"].read_bytes() for r in (target,req[0])])

    def test_joint_toast_identity_and_integrity(self):
        tables,req,target,_,_ = self.external_history()
        for requests in ([req[0]],[dict(req[0],sha256="0"*64),req[1]],
                         [dict(req[0],rnode=(1663,100,906))],req+[req[0]]):
            with self.assertRaises((ValueError,WalError)):
                recover(self.capture(),tables,xid=42,heap_pages=[target],toast_pages=requests)
        tables,req,target,_,_ = self.external_history(wrong_xmax=True)
        with self.assertRaises(WalError):
            recover(self.capture(),tables,xid=42,heap_pages=[target],toast_pages=req)

    def test_conflicting_wal_toast_chunks_quarantine_version(self):
        tables,req,target,_,_ = self.external_history(duplicate_conflict=True)
        with self.assertRaises(WalError):
            recover(self.capture(True),tables,xid=42,heap_pages=[target],toast_pages=req)

    def test_identical_wal_toast_duplicate_is_idempotent(self):
        tables,req,target,_,_ = self.external_history(duplicate_identical=True)
        result = recover(self.capture(True),tables,xid=42,heap_pages=[target],toast_pages=req)
        row, = result["operations"]
        self.assertEqual(row["values"],{"v":"newval"})
        self.assertEqual(next(p for p in result["toast_pages"] if p["block"] == 7)["repair"]["method"],"wal_versions")

    def test_received_toast_end_to_end(self):
        import json
        from integration.damaged_files import run
        _,req,target,_,_ = self.external_history()
        spec,ref = self.path/"input.json",self.path/"sql.json"
        spec.write_text(json.dumps(dict(tables=[dict(name="public.docs",rnode=NODE,
            columns=[["v",8014,-1]],toast_oid=700,toast_node=[0,100,905])],
            segments=self.capture(True),heap_pages=[target],toast_pages=req,xid=42),default=str))
        ref.write_text(json.dumps([dict(qname="public.docs",xid=42,op="UPDATE",
                                        where={"v":"oldval"},values={"v":"newval"})]))
        result = run("kes",spec,ref,as_received=True)["result"]
        self.assertEqual((result["damaged_pages"],result["wal_repairs"],result["toast_pages"],
                          result["toast_repaired"],result["matched_changes"]),(2,1,2,1,1))


    def test_received_joint_per_commit_sql(self):
        import json
        from integration.damaged_files import run
        _,req,target,_,_ = self.external_history()
        spec,ref = self.path/"joint.json",self.path/"truth.json"
        spec.write_text(json.dumps(dict(tables=[dict(name="public.docs",rnode=NODE,
            columns=[["v",8014,-1]],toast_oid=700,toast_node=[0,100,905])],
            segments=self.capture(True)[::-1],heap_pages=[target],toast_pages=req,xid=42),default=str))
        old,new = {"v":"oldval"},{"v":"newval"}
        row = dict(qname="public.docs",xid=42,op="UPDATE",where=old,values=new)
        ref.write_text(json.dumps(dict(before={"public.docs":[old]},transactions=[
            dict(xid=42,changes=[row],after={"public.docs":[new]})])))
        audit, = run("kes",spec,ref,as_received=True)["result"]["verified_transactions"]
        self.assertEqual((audit["xid"],audit["rows"]), (42,1))
        self.assertGreater(audit["toast_changes"],0)


class PerCommitTruth(unittest.TestCase):
    def test_intermediate_snapshot_duplicate_and_subtransaction(self):
        from integration.damaged_files import verify_transactions
        a,b = {"id":1},{"id":2}
        first = dict(qname="t",xid=41,op="UPDATE",where=a,values=b)
        second = dict(qname="t",xid=42,op="DELETE",where=None,values=a)
        result = dict(operations=[dict(first,source_xid=40,lsn=10),dict(second,source_xid=42,lsn=30)],
                      transactions=dict(commit_owners={"40":41,"41":41,"42":42},
                                        commit_lsns={"41":20,"42":40}))
        tx = [dict(xid=41,changes=[first],after={"t":[b,a]}),
              dict(xid=42,changes=[second],after={"t":[b]})]
        truth = dict(before={"t":[a,a]},transactions=tx)
        self.assertEqual([r["rows"] for r in verify_transactions(result,truth)[1]],[2,1])
        tx[0]["after"] = {"t":[b]}
        with self.assertRaisesRegex(ValueError,"snapshot mismatch"):
            verify_transactions(result,truth)
