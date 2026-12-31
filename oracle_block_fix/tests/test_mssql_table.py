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
