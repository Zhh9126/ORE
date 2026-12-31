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

    def write(self, old=False, xid=9011, prev=None, node=55):
        def header(slot,link):
            return struct.pack("<QIII2BQIH",xid,3,34,node,2,1,link,0,slot)
        pages = bytearray(8192*3)
        pages[2*8192+80:2*8192+116] = header(1,self.prev if prev is None else prev)
        data = header(2,0)
        if old:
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
