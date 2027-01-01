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
