import hashlib
from pathlib import Path
import tempfile
import unittest

from core.oracle import OracleBlock
from core.verified_dbf import repair, _unique


class VerifiedDBF(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.src, self.dest, self.peer = (Path(tmp.name)/p for p in ("in","out","peer"))

    def create(self, endian="<"):
        pages = [bytes(8192), bytes(8192)]
        self.hashes = {}
        for i in (2,3,4):
            buf = bytearray(8192)
            buf[:2] = bytes([6,162])
            buf[8:15] = bytes(range(7))
            buf[100] = i
            b = OracleBlock(bytes(buf),8192,endian,layout="oracle")
            b.fix_rdba(3,i)
            b.fix_tailchk()
            b.fix_checksum()
            pages.append(b.data)
            self.hashes[str(i)] = hashlib.sha256(b.data).hexdigest()
        self.good = b"".join(pages)
        return bytearray(self.good)

    def test_joint_damage(self):
        for order,endian in (("little","<"),("big",">")):
            data = self.create(endian)
            data[16388:16392] = bytes(4)
            data[16400:16402] = bytes(2)
            data[24572:24576] = bytes(4)
            data[24576+14] = 255
            data[24576+4:24576+8] = bytes(4)
            self.src.write_bytes(data)
            result = repair(self.src,self.dest,self.hashes,rfile=3,order=order)
            self.assertEqual(self.dest.read_bytes(),self.good)
            self.assertEqual(self.src.read_bytes(),data)
            self.assertEqual(result["unchecked_blocks"],2)
            self.dest.unlink()

    def test_payload_damage_and_mirror(self):
        data = self.create()
        data[16484:16548] = b"z"*64
        self.src.write_bytes(data)
        with self.assertRaises(ValueError):
            repair(self.src,self.dest,self.hashes,rfile=3)
        self.assertFalse(self.dest.exists())
        self.peer.write_bytes(self.good)
        repair(self.src,self.dest,self.hashes,rfile=3,mirrors=[self.peer])
        self.assertEqual(self.dest.read_bytes(),self.good)
        with self.assertRaises(FileExistsError):
            repair(self.src,self.dest,self.hashes,rfile=3,mirrors=[self.peer])

    def test_wrong_file_and_header(self):
        self.src.write_bytes(self.create())
        with self.assertRaises(ValueError):
            repair(self.src,self.dest,self.hashes,rfile=4)
        with self.assertRaises(ValueError):
            repair(self.src,self.dest,{"1":"0"*64},rfile=3)
        with self.assertRaises(ValueError):
            _unique([("2","x"),("2","y")])
        self.assertFalse(self.dest.exists())
