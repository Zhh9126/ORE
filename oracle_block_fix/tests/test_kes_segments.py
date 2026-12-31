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
