"""Synthetic profile only, no openGauss installation required."""
import contextlib
import io
import json
import struct
import tempfile
import unittest
from pathlib import Path

from cli.commands import CliRunner


def row(body, mask=0, natts=1, xmin=20, xmax=0):
    return struct.pack("<IIIHHHHHBx", xmin, xmax, 0, 1, 2, 3, natts, mask, 24) + body


def page(*items):
    data = bytearray(8192)
    struct.pack_into("<HHHH", data, 12, 40 + 4*len(items), 4096, 8192, 0x2005)
    struct.pack_into("<QQ", data, 24, 2**35, 2**36)
    for i, (pos, flag, raw) in enumerate(items):
        data[pos:pos+len(raw)] = raw
        struct.pack_into("<I", data, 40 + 4*i, pos | flag << 15 | len(raw) << 17)
    return data


class AstoreCLI(unittest.TestCase):
    def run_scan(self, data, *args, partial=False):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "901"
            path.write_bytes(data)
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = CliRunner(["ogrecover", str(path), *args]).run()
            self.assertEqual(path.read_bytes(), data)
            self.assertEqual(code, int(partial), err.getvalue())
            self.assertEqual(bool(err.getvalue()), partial)
            return [json.loads(s) for s in out.getvalue().splitlines()]

    def test_inline(self):
        raw = row(struct.pack("<i", -17) + b"\x07hi\x05\xff", 2, 3)
        data = page((4096, 1, raw))
        result, = self.run_scan(data, "--cols", "i:int4,t:text,b:bytea")
        self.assertEqual(result["values"], [-17, "hi", "\\xff"])
        self.assertEqual((result["xmin"], result["xmax"]), (2**35+20, 0))
        self.assertEqual(result["raw_hex"], raw.hex())

    def test_null_alignment_and_schema(self):
        raw = bytearray(row(struct.pack("<h6xq", -8, 12345678901), 1, 3))
        raw[23] = 5
        data = page((4096, 1, raw))
        r, = self.run_scan(data, "--cols", "x:int2,n:text,y:int8")
        self.assertEqual(r["values"], [-8, None, 12345678901])
        self.assertEqual(self.run_scan(data, "--cols", "x:int2", partial=True), [])

    def test_version(self):
        old = row(b"old", 0x1000, xmin=2, xmax=7)
        data = page((5000, 3, old))
        self.assertEqual(self.run_scan(data), [])
        result, = self.run_scan(data, "--dead")
        self.assertEqual(result["ctid"], [65538, 3])
        self.assertEqual(result["dead_slots"], [1])
        self.assertEqual((result["xmin"], result["xmax"]), (2, 2**36+7))

    def test_seek(self):
        data = bytes(8192) + page((4096, 1, row(b"a")), (5000, 1, row(b"b")))
        r, = self.run_scan(data, "--page", "1", "--slot", "2")
        self.assertEqual((r["page"], r["offset"]), (1, 5000))
        self.assertEqual(self.run_scan(data, "--page", "2", partial=True), [])

    def test_tail_and_bad_header(self):
        data = bytes([1])*8192 + page((4096, 1, row(b"x")), (5000, 1, row(b"z")))[:5001]
        r, = self.run_scan(data, partial=True)
        self.assertEqual((r["page"], r["slots"]), (1, [1]))

    def test_conflicts(self):
        a = (4096, 1, row(b"x"))
        data = page(a, a, (5000, 1, row(b"123456789")), (5032, 1, row(b"b")))
        r, = self.run_scan(data, partial=True)
        self.assertEqual(r["slots"], [1, 2])
        self.assertEqual(self.run_scan(data, "--slot", "3", partial=True), [])

    def test_no_silent_short_or_external(self):
        data = page((4096, 1, row(b"\x09a", 2)), (5000, 1, row(b"\x01"*18, 6)),
                    (6000, 1, row(b"\x05Z", 2)))
        r, = self.run_scan(data, "--cols", "v:text", partial=True)
        self.assertEqual(r["values"], ["Z"])

    def test_later_segment(self):
        with tempfile.TemporaryDirectory() as tmp:
            seg = Path(tmp) / "901.2"
            seg.write_bytes(page((4096, 1, row(b"x"))))
            r, = self.run_scan(bytes(8192), str(seg)+".missing", str(seg), partial=True)
            self.assertEqual(r["file"], str(seg))

    def test_more_inline_types(self):
        for kind, raw, expected in [
                ("bool", b"\x01", "t"),
                ("uuid", bytes(range(16)), "00010203-0405-0607-0809-0a0b0c0d0e0f"),
                ("date", struct.pack("<i", -1), "1999-12-31"),
                ("timestamp", struct.pack("<q", 123), "2000-01-01 00:00:00.000123"),
                ("numeric", b"\x0f"+struct.pack("<HHH",0x8100,12,3000), "12.30"),
                ("inet", bytes.fromhex("0f0218c0a8010a"), "192.168.1.10/24")]:
            with self.subTest(kind=kind):
                body = raw + bytes(-len(raw)%4) + struct.pack("<i", 73)
                data = page((4096,1,row(body, 2 if kind in ("numeric","inet") else 0, 2)))
                result, = self.run_scan(data, "--cols", f"v:{kind},tail:int4")
                self.assertEqual(result["values"], [expected,73])

    def test_partial_columns(self):
        for kind, damaged, bounded in [
                ("text", b"\x05\xff", True),
                ("bool", b"\x02", True),
                ("numeric", b"\x0b"+struct.pack("<HH",0x8000,10001), True),
                ("text", b"\x7fX", False)]:
            with self.subTest(kind=kind):
                body = struct.pack("<i",42)+damaged+bytes(-len(damaged)%4)+struct.pack("<i",73)
                data = page((4096,1,row(body, 2, 3)))
                spec = f"id:int4,v:{kind},tail:int4"
                self.assertEqual(self.run_scan(data,"--cols",spec,partial=True),[])
                result, = self.run_scan(data,"--cols",spec,"--partial-columns",partial=True)
                self.assertNotIn("values",result)
                self.assertEqual(result["partial_values"], {"id":42,"tail":73} if bounded else {"id":42})
                self.assertEqual(result["column_errors"][0]["column"],"v")

    def test_gbk(self):
        body = b"\x0b"+"金库".encode("gbk")
        data = page((4096,1,row(body,2)))
        result, = self.run_scan(data,"--cols","label:text","--encoding","gbk")
        self.assertEqual(result["values"],["金库"])

    def test_partial_null_and_stop(self):
        raw = bytearray(row(b"\x02\x7fZ",3,4))
        raw[23] = 13
        result, = self.run_scan(page((4096,1,raw)), "--cols",
                                "broken:bool,n:int4,t:text,tail:int4",
                                "--partial-columns",partial=True)
        self.assertEqual(result["partial_values"], {"n":None})
        self.assertEqual(result["unread_columns"], ["tail"])
        self.assertEqual([e["bounded"] for e in result["column_errors"]],[True,False])

    def test_pglz_inline(self):
        # One literal followed by a nine-byte overlapping match.
        packed = struct.pack("<II", (12<<2)|2, 10)+bytes([2,65,6,1])
        body = packed + struct.pack("<i",73)
        result, = self.run_scan(page((4096,1,row(body,2,2))),"--cols","v:text,id:int4")
        self.assertEqual(result["values"],["A"*10,73])

    def test_damaged_pglz_neighbors(self):
        for stream in (bytes([2,65,6,0]),bytes([2,65,7,1]),bytes([2,65,5,1])):
            body = struct.pack("<II",50,10)+stream+struct.pack("<i",73)
            r, = self.run_scan(page((4096,1,row(body,2,2))),"--cols","v:text,id:int4",
                               "--partial-columns",partial=True)
            self.assertEqual(r["partial_values"],{"id":73})

    def test_external_neighbors(self):
        pointer = bytes([1,18])+struct.pack("<IIII",104,100,99,123)
        body = struct.pack("<i",42)+pointer+bytes(2)+struct.pack("<i",73)
        data = page((4096,1,row(body,6,3)))
        r, = self.run_scan(data,"--cols","a:int4,v:bytea,b:int4","--partial-columns",partial=True)
        self.assertEqual(r["partial_values"],{"a":42,"b":73})
        self.assertEqual(r["column_errors"][0]["external"]["value_id"],99)
        self.assertEqual(r["column_errors"][0]["raw_hex"],pointer.hex())

    def test_pre_add_column(self):
        data = page((4096,1,row(struct.pack("<i",42))))
        r, = self.run_scan(data,"--cols","a:int4,b:text","--partial-columns",partial=True)
        self.assertEqual(r["partial_values"],{"a":42})
        self.assertEqual(r["unread_columns"],["b"])

    def test_torn_last_tuple(self):
        data = page((4096,1,row(struct.pack("<ii",42,73),0,2)))[:4126]
        r, = self.run_scan(data,"--cols","a:int4,b:int4","--partial-columns",partial=True)
        self.assertEqual(r["partial_values"],{"a":42})
        self.assertEqual(r["missing_tuple_bytes"],2)

    def test_redirect_target(self):
        data = page((2,2,b""),(4096,1,row(struct.pack("<i",73))))
        r, = self.run_scan(data,"--slot","1","--cols","a:int4")
        self.assertEqual((r["slots"],r["redirect_from"],r["values"]),([2],1,[73]))
        self.assertEqual(len(self.run_scan(data)),1)
        self.assertEqual(self.run_scan(page((1,2,b"")),"--slot","1",partial=True),[])

    def test_zero_target(self):
        self.assertEqual(self.run_scan(bytes(8192),"--page","0",partial=True),[])

    def test_unknown_pointer_stops(self):
        body = struct.pack("<i",42)+bytes([1,99])+bytes(18)+struct.pack("<i",73)
        r, = self.run_scan(page((4096,1,row(body,6,3))),"--cols","a:int4,v:bytea,b:int4",
                           "--partial-columns",partial=True)
        self.assertEqual(r["partial_values"],{"a":42})
        self.assertEqual(r["unread_columns"],["b"])

    def test_pglz_extended_and_limits(self):
        stream = bytes([2,65,15,1,81])
        for size in (100,2**30):
            raw = struct.pack("<II",54,size)+stream
            data = page((4096,1,row(raw,2)))
            rows = self.run_scan(data,"--cols","v:text",partial=size!=100)
            if size == 100:
                self.assertEqual(rows[0]["values"],["A"*100])
            else:
                self.assertEqual(rows,[])
