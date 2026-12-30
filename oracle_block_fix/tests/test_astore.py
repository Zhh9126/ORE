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
    def test_variable_arrays(self):
        for kind, oid, parts, expected in (
            ("text",25,["恢复".encode("gbk"),b"NULL"],'{"恢复",NULL,"NULL"}'),
            ("varchar",1043,[b'a,b',b'c"d'],r'{"a,b",NULL,"c\"d"}'),
            ("bytea",17,[bytes([0,255]),b""],r'{"\\x00ff",NULL,"\\x"}'),
            ("numeric",1700,[struct.pack("<HhHH",0x4002,0,123,4500),
                             struct.pack("<H",0xc000)],"{-123.45,NULL,NaN}"),
            ("inet",869,[bytes.fromhex("0218c0a80101"),bytes([3,128])+bytes(15)+b"\x01"],
             "{192.168.1.1/24,NULL,::1}"),
            ("cidr",650,[bytes.fromhex("0218c0a80100"),bytes([3,64])+bytes(16)],
             "{192.168.1.0/24,NULL,::/64}"),
            ("bit",1560,[struct.pack("<iB",3,160),struct.pack("<iB",3,64)],"{101,NULL,010}"),
            ("varbit",1562,[bytes(4),struct.pack("<iB",2,64)],'{"",NULL,01}'),
        ):
            with self.subTest(kind=kind):
                payload = struct.pack("<iiIiiB7x",1,32,oid,3,1,5)
                for part in parts:
                    payload += struct.pack("<I",(4+len(part))<<2)+part+bytes(-len(part)%4)
                body = bytes([1,2*len(payload)+3])+payload
                body += bytes(-len(body)%4)+struct.pack("<i",73)
                image = page((4096,1,row(body,2,3)))
                args = ["--cols",f"ok:bool,v:{kind}[],tail:int4"]
                item, = self.run_scan(image,*args,"--encoding","gbk")
                self.assertEqual(item["values"],["t",expected,73])
                if kind == "text":
                    item, = self.run_scan(image,*args,"--partial-columns",partial=True)
                    self.assertEqual(item["partial_values"],{"ok":"t","tail":73})

    def test_redirect_scan(self):
        live = (4096,1,row(struct.pack("<i",73)))
        data = page((3,2,b""),live,(2,2,b""))
        item, = self.run_scan(data,"--cols","a:int4")
        self.assertEqual(item["redirect_slots"],[1,3])
        for target in (1,7):
            with self.subTest(target=target):
                item, = self.run_scan(page((target,2,b""),live),"--cols","a:int4",partial=True)
                self.assertEqual(item["values"],[73])

    def test_inline_arrays(self):
        uid = "00010203-0405-0607-0809-0a0b0c0d0e0f"
        for kind, oid, raw, expected in (
            ("bool", 16, bytes([1,0]), "{t,f}"),
            ("int2", 21, struct.pack("<hh",-32768,42), "{-32768,42}"),
            ("int4", 23, struct.pack("<ii",-123456,42), "{-123456,42}"),
            ("int8", 20, struct.pack("<qq",2**60,-1), "{1152921504606846976,-1}"),
            ("oid", 26, struct.pack("<II",2**32-1,0), "{4294967295,0}"),
            ("float4", 700, struct.pack("<ff",-1.25,0.5), "{-1.25,0.5}"),
            ("float8", 701, struct.pack("<dd",1.000000001,float("inf")), "{1.000000001,Infinity}"),
            ("uuid", 2950, bytes(range(16))*2, "{"+uid+","+uid+"}"),
        ):
            with self.subTest(kind=kind):
                payload = struct.pack("<iiIii",1,0,oid,2,1) + raw
                body = bytes([1,2*len(payload)+3]) + payload
                body += bytes(-len(body)%4) + struct.pack("<i",73)
                image = page((4096,1,row(body,2,3)))
                item, = self.run_scan(image,"--cols",f"ok:bool,v:{kind}[],tail:int4")
                self.assertEqual(item["values"],["t",expected,73])

    def test_array_mismatch_partial(self):
        payload = struct.pack("<iiIiii",1,0,26,1,1,5)
        body = struct.pack("<I",4*(4+len(payload))) + payload + struct.pack("<i",73)
        image = page((4096,1,row(body,2,2)))
        args = ["--cols","v:int4[],tail:int4"]
        self.assertEqual(self.run_scan(image,*args,partial=True),[])
        item, = self.run_scan(image,*args,"--partial-columns",partial=True)
        self.assertEqual(item["partial_values"],{"tail":73})

    def test_pglz_array(self):
        # 16 zero int4 elements. Copy 63 zeros from the last literal.
        raw = struct.pack("<iiIii",1,0,23,16,1) + bytes(1)
        stream = bytes(1)+raw[:8]+bytes(1)+raw[8:16]+bytes([32])+raw[16:]+bytes([15,1,45])
        body = struct.pack("<II",((8+len(stream))<<2)|2,84)+stream
        body += bytes(-len(body)%4)+struct.pack("<i",73)
        item, = self.run_scan(page((4096,1,row(body,2,2))),"--cols","v:int4[],tail:int4")
        self.assertEqual(item["values"],["{"+",".join(["0"]*16)+"}",73])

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

    def test_verified_page_repairs_cli(self):
        import hashlib

        rows = [row(struct.pack("<i", value)) for value in (42, 73)]
        original = page((4096, 1, rows[0]), (5000, 1, rows[1]))
        slot_word, = struct.unpack_from("<I", original, 44)
        cases = (
            ("page_profile", 16, struct.pack("<HH", 0, 0xffff)),
            ("directory_end", 12, struct.pack("<H", 44)),
            ("tuple_area_start", 14, struct.pack("<H", 4608)),
            ("slot_offset", 44, struct.pack("<I", slot_word & ~32767)),
            ("zero_tail", 8101, b""),
        )
        for method, offset, patch in cases:
            with self.subTest(method=method), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                src, manifest = root/"901", root/"hashes.json"
                damaged = original[:offset]+patch
                if method != "zero_tail":
                    damaged += original[offset+len(patch):]
                image = bytes(8192)+damaged
                src.write_bytes(image)
                cmd = ["ogrecover", str(src), "--cols", "id:int4"]
                out, err = io.StringIO(), io.StringIO()
                with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                    unchecked = CliRunner(cmd).run()
                unchecked_rows = [json.loads(line) for line in out.getvalue().splitlines()]
                self.assertTrue(unchecked or len(unchecked_rows) != 2)
                if method == "directory_end":
                    self.assertEqual(unchecked, 0)
                    self.assertEqual([item["values"] for item in unchecked_rows], [[42]])
                for verified in (True, False):
                    digest = hashlib.sha256(original).hexdigest() if verified else "0"*64
                    manifest.write_text(json.dumps({"1":digest}))
                    out, err = io.StringIO(), io.StringIO()
                    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                        code = CliRunner(cmd+["--page-hashes", str(manifest)]).run()
                    self.assertEqual(code, int(not verified), (out.getvalue(), err.getvalue()))
                    self.assertEqual(src.read_bytes(), image)
                    if not verified:
                        self.assertFalse(out.getvalue())
                        self.assertIn("digest mismatch", err.getvalue())
                        continue
                    self.assertFalse(err.getvalue())
                    restored = [json.loads(line) for line in out.getvalue().splitlines()]
                    self.assertEqual([item["page"] for item in restored], [1, 1])
                    self.assertEqual([item["values"] for item in restored], [[42], [73]])
                    self.assertEqual([item["raw_hex"] for item in restored], [r.hex() for r in rows])
                    for item in restored:
                        self.assertEqual(item["page_repair"]["method"], method)
                        self.assertEqual(item["page_sha256"], digest)

    def test_verified_capture_sources_cli(self):
        import hashlib

        original = bytes(page((4096, 1, row(struct.pack("<i", 42))),
                              (5000, 1, row(struct.pack("<i", 73)))))
        block = len(original)
        cases = ("mirror", "fragments", "conflicting_copies", "displaced_capture", "export")
        for case in cases:
            with self.subTest(case=case), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                src, a, b, manifest = [root/name for name in ("main", "a", "b", "hashes.json")]
                source_files = {}
                extra = []
                if case == "mirror":
                    source_files.update({src: bytes(block*2), a: bytes(block)+original})
                    extra += ["--mirror", str(a)]
                elif case == "fragments":
                    split = 4231
                    source_files.update({src: bytes(block)+original[:split], a: original[split:]})
                    extra += ["--slice", str(block+split), str(a)]
                elif case == "conflicting_copies":
                    first, second = bytearray(original), bytearray(original)
                    first[4120] ^= 1
                    second[5024] ^= 1
                    source_files.update({src: bytes(block)+first, a: bytes(block)+second})
                    extra += ["--mirror", str(a)]
                elif case == "displaced_capture":
                    source_files.update({src: bytes(block*2), a: b"x"*65509+original,
                                         b: bytes(block)})
                    extra += ["--page-image", str(b), "--page-image", str(a)]
                else:
                    source_files[src] = bytes(block)+original
                for path, data in source_files.items():
                    path.write_bytes(data)

                cmd = ["ogrecover", str(src), "--cols", "id:int4", "--page", "1",
                       "--page-hashes", str(manifest), *extra]

                def run(args):
                    stdout, stderr = io.StringIO(), io.StringIO()
                    with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                        status = CliRunner(args).run()
                    return status, stdout.getvalue(), stderr.getvalue()

                for verified in (True, False):
                    digest = hashlib.sha256(original).hexdigest() if verified else "0"*64
                    manifest.write_text(json.dumps({"1": digest}))
                    dest = root/str(verified)
                    args = cmd + (["--export-pages", str(dest)] if case == "export" else [])
                    code, output, errors = run(args)
                    self.assertEqual(code, int(not verified), (output, errors))
                    for path, data in source_files.items():
                        self.assertEqual(path.read_bytes(), data)
                    if not verified:
                        self.assertEqual(output, "")
                        self.assertIn("digest mismatch", errors)
                        if case == "export":
                            self.assertEqual(list(dest.iterdir()), [])
                        continue
                    self.assertEqual(errors, "")
                    rows = list(map(json.loads, output.splitlines()))
                    self.assertEqual([r["values"] for r in rows], [[42], [73]])
                    self.assertTrue(all(r["page_sha256"] == digest for r in rows))
                    detail = rows[0]["page_repair"]
                    if case in ("fragments", "conflicting_copies"):
                        self.assertEqual(detail["method"], "capture_fragments")
                        self.assertEqual(set(detail["sources"]), {str(src), str(a)})
                    elif case == "displaced_capture":
                        self.assertEqual(detail, dict(method=case, source=str(a), source_offset=65509))
                    elif case == "mirror":
                        self.assertEqual(detail["method"], case)
                        self.assertEqual(detail["source"], str(a))
                    else:
                        target = dest/"1.page"
                        self.assertEqual(rows[0]["page_export"], str(target))
                        self.assertEqual(target.read_bytes(), original)
                        self.assertNotEqual(run(args)[0], 0)
                        self.assertEqual(target.read_bytes(), original)

    def test_recover_more_damaged_capture_layouts_cli(self):
        import hashlib

        original = bytes(page((4096, 1, row(struct.pack("<i", 42))),
                              (5000, 1, row(struct.pack("<i", 73)))))
        digest = hashlib.sha256(original).hexdigest()
        block = len(original)
        for case in ("missing_primary", "byte_ranges", "sector_rotation",
                     "fragment_metadata", "image_profile"):
            with self.subTest(case=case), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                src, donor, manifest = [root/name for name in ("main", "donor", "hashes.json")]
                extra = ["--mirror", str(donor)]
                if case == "missing_primary":
                    inputs = {donor: bytes(block)+original}
                    method = "mirror"
                elif case == "byte_ranges":
                    first, second = bytearray(original), bytearray(original)
                    for offset in (4120, 4150):
                        first[offset] ^= 1
                    for offset in (4135, 4165):
                        second[offset] ^= 1
                    inputs = {src: bytes(block)+first, donor: bytes(block)+second}
                    method = "capture_byte_ranges"
                elif case == "sector_rotation":
                    inputs = {src: bytes(block*2), donor: bytes(block)+original[512:]+original[:512]}
                    method = "capture_rotation"
                elif case == "fragment_metadata":
                    damaged = bytearray(original)
                    damaged[16:20] = bytes(4)
                    split = 4500
                    inputs = {src: bytes(block)+damaged[:split], donor: damaged[split:]}
                    extra = ["--slice", str(block+split), str(donor)]
                    method = "capture_fragments_repaired"
                else:
                    damaged = bytearray(original)
                    damaged[16:20] = bytes(4)
                    inputs = {src: bytes(block*2), donor: bytes(block*3)+damaged}
                    extra = ["--page-image", str(donor)]
                    method = "displaced_capture_profile"
                for path, data in inputs.items():
                    path.write_bytes(data)
                cmd = ["ogrecover", str(src), "--cols", "id:int4", "--page", "1",
                       "--page-hashes", str(manifest), *extra]
                for valid in (True, False):
                    manifest.write_text(json.dumps({"1": digest if valid else "0"*64}))
                    stdout, stderr = io.StringIO(), io.StringIO()
                    with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                        code = CliRunner(cmd).run()
                    self.assertEqual(code, int(not valid), (stdout.getvalue(), stderr.getvalue()))
                    if not valid:
                        self.assertEqual(stdout.getvalue(), "")
                        continue
                    rows = list(map(json.loads, stdout.getvalue().splitlines()))
                    self.assertEqual([r["values"] for r in rows], [[42], [73]])
                    self.assertTrue(all(r["page_sha256"] == digest for r in rows))
                    detail = rows[0]["page_repair"]
                    self.assertEqual(detail["method"], method)
                    if case == "missing_primary":
                        self.assertTrue(detail["primary_unavailable"])
                    elif case == "fragment_metadata":
                        self.assertEqual(detail["structural_repair"]["method"], "page_profile")
                    elif case == "image_profile":
                        self.assertEqual(detail["source_offset"], block*3)
                self.assertEqual({path: path.read_bytes() for path in inputs}, inputs)

    def test_verified_capture_gaps_and_independent_damage_cli(self):
        import hashlib

        good = bytes(page((4096, 1, row(struct.pack("<i", 42))),
                          (5000, 1, row(struct.pack("<i", 73)))))
        for case, method in (
            ("zero_gap", "capture_zero_gaps"),
            ("majority", "capture_majority"),
            ("mixed_profile", "capture_fragments_profile"),
            ("displaced_profile", "displaced_capture_profile"),
            ("same_sector_splice", "capture_splice"),
        ):
            with self.subTest(case=case), tempfile.TemporaryDirectory() as folder:
                root = Path(folder)
                main, donor, third, manifest = map(root.joinpath, ("main", "donor", "third", "manifest"))
                first, second, other = bytearray(good), bytearray(good), bytearray(good)
                args = ["--mirror", str(donor)]
                if case == "zero_gap":
                    first, second = good[:3300], good[3500:]
                    args = ["--slice", "3500", str(donor)]
                elif case == "majority":
                    for i in range(10):
                        first[4140+i*3] ^= 0x80
                        second[4141+i*3] ^= 0x80
                        other[4142+i*3] ^= 0x80
                    third.write_bytes(other)
                    args += ["--mirror", str(third)]
                elif case == "mixed_profile":
                    first[16:20] = second[16:20] = bytes(4)
                    first[4120] ^= 0x80
                    second[5024] ^= 0x80
                elif case == "displaced_profile":
                    first = bytes(len(good))
                    second[16:18] = bytes(2)
                    second = b"offset-prefix" + second
                    args = ["--page-image", str(donor)]
                else:
                    for pos in range(4160, 4224):
                        second[pos] ^= 0x80
                    for pos in range(4224, 4288):
                        first[pos] ^= 0x80
                main.write_bytes(first)
                donor.write_bytes(second)
                cmd = ["ogrecover", str(main), "--cols", "id:int4",
                       "--page-hashes", str(manifest), *args]
                for verified in (True, False):
                    expected = hashlib.sha256(good).hexdigest() if verified else "0"*64
                    manifest.write_text(json.dumps({"0": expected}))
                    stdout, stderr = io.StringIO(), io.StringIO()
                    with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                        code = CliRunner(cmd).run()
                    self.assertEqual(code, int(not verified), (stdout.getvalue(), stderr.getvalue()))
                    rows = [json.loads(line) for line in stdout.getvalue().splitlines()]
                    self.assertEqual([r["values"] for r in rows], [[42], [73]] if verified else [])
                    if verified:
                        repair = rows[0]["page_repair"]
                        self.assertEqual(repair["method"], method)
                        self.assertEqual(rows[0]["page_sha256"], expected)
                        if case == "zero_gap":
                            self.assertEqual(repair["zero_gaps"], [[3300, 3500]])
                        elif case == "displaced_profile":
                            self.assertEqual(repair["source_offset"], len(b"offset-prefix"))
                        elif case == "same_sector_splice":
                            self.assertEqual(repair["cut"], 4224)
                self.assertEqual(main.read_bytes(), first)
                self.assertEqual(donor.read_bytes(), second)
                if case == "majority":
                    self.assertEqual(third.read_bytes(), other)

    def test_verified_slot_and_tuple_repairs_cli(self):
        import hashlib

        rows = [row(struct.pack("<i", value)) for value in (42, 73)]
        original = page((4096, 1, rows[0]), (5000, 1, rows[1]), (2, 2, b""))
        slot_word, = struct.unpack_from("<I", original, 44)
        cases = (
            ("directory_bounds", 12, bytes(4)),
            ("slot_length", 44, struct.pack("<I", slot_word & 0x1ffff)),
            ("slot_state", 44, struct.pack("<I", slot_word & ~(3<<15))),
            ("redirect_target", 48, struct.pack("<I", (2<<15)|19999)),
            ("tuple_header_size", 5022, b"\x00"),
        )
        for method, offset, replacement in cases:
            with self.subTest(method=method), tempfile.TemporaryDirectory() as tmp:
                src, manifest = (Path(tmp)/name for name in ("901", "hashes.json"))
                damaged = original[:offset] + replacement + original[offset+len(replacement):]
                src.write_bytes(damaged)
                cmd = ["ogrecover", str(src), "--cols", "id:int4", "--page-hashes", str(manifest)]
                if method == "redirect_target":
                    cmd.extend(["--page", "0", "--slot", "3"])
                for verified in (True, False):
                    digest = hashlib.sha256(original).hexdigest() if verified else "0"*64
                    manifest.write_text(json.dumps({"0":digest}))
                    out, err = io.StringIO(), io.StringIO()
                    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                        code = CliRunner(cmd).run()
                    self.assertEqual(src.read_bytes(), damaged)
                    self.assertEqual(code, int(not verified), (out.getvalue(), err.getvalue()))
                    if not verified:
                        self.assertFalse(out.getvalue())
                        continue
                    self.assertFalse(err.getvalue())
                    restored = [json.loads(line) for line in out.getvalue().splitlines()]
                    values, expected_rows = ([[73]], rows[1:]) if method == "redirect_target" else ([[42], [73]], rows)
                    self.assertEqual([r["values"] for r in restored], values)
                    self.assertEqual([r["raw_hex"] for r in restored], [r.hex() for r in expected_rows])
                    self.assertEqual({r["page_sha256"] for r in restored}, {digest})
                    self.assertEqual({r["page_repair"]["method"] for r in restored}, {method})

    def test_verified_plausible_metadata_cli(self):
        import hashlib

        first = bytearray(row(struct.pack("<i", 42), mask=1))
        first[23] = 1
        second = row(struct.pack("<i", 73))
        original = page((4096, 1, first), (5000, 1, second), (2, 2, b""))
        word, = struct.unpack_from("<I", original, 40)
        other, = struct.unpack_from("<I", original, 44)
        cases = (
            ("redirect_retarget", 48, struct.pack("<I", (2<<15)|1)),
            ("slot_unalias", 40, struct.pack("<I", other)),
            ("slot_visibility", 40, struct.pack("<I", (word & ~(3<<15))|(3<<15))),
            ("tuple_attribute_count", 4096+18, struct.pack("<H", 2)),
            ("tuple_null_bitmap", 4096+23, b"\x00"),
        )
        for method, offset, replacement in cases:
            with self.subTest(method=method), tempfile.TemporaryDirectory() as tmp:
                src, manifest = (Path(tmp)/name for name in ("901", "hashes.json"))
                damaged = original[:offset] + replacement + original[offset+len(replacement):]
                src.write_bytes(damaged)
                cmd = ["ogrecover", str(src), "--cols", "id:int4", "--page-hashes", str(manifest)]
                if method == "redirect_retarget":
                    cmd.extend(["--page", "0", "--slot", "3"])
                for verified in (True, False):
                    digest = hashlib.sha256(original).hexdigest() if verified else "0"*64
                    manifest.write_text(json.dumps({"0": digest}))
                    out, err = io.StringIO(), io.StringIO()
                    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                        code = CliRunner(cmd).run()
                    self.assertEqual(src.read_bytes(), damaged)
                    self.assertEqual(code, int(not verified), err.getvalue())
                    if not verified:
                        self.assertFalse(out.getvalue())
                        continue
                    self.assertFalse(err.getvalue())
                    rows = [json.loads(line) for line in out.getvalue().splitlines()]
                    self.assertEqual([r["values"] for r in rows],
                                     [[73]] if method == "redirect_retarget" else [[42], [73]])
                    self.assertEqual([r["raw_hex"] for r in rows],
                                     [second.hex()] if method == "redirect_retarget"
                                     else [first.hex(), second.hex()])
                    self.assertEqual({r["page_repair"]["method"] for r in rows}, {method})
                    self.assertEqual({r["page_sha256"] for r in rows}, {digest})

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

    def test_redirect_chain(self):
        data = page((3,2,b""), (4096,1,row(struct.pack("<i",73))), (2,2,b""))
        r, = self.run_scan(data, "--slot", "1", "--cols", "a:int4")
        self.assertEqual((r["slots"], r["redirect_chain"], r["values"]), ([2],[1,3,2],[73]))
        cycle = page((2,2,b""), (1,2,b""))
        self.assertEqual(self.run_scan(cycle, "--slot", "1", partial=True), [])

    def test_blank_segment(self):
        self.assertEqual(self.run_scan(bytes(16384), partial=True), [])
        data = bytes(8192) + page((4096,1,row(b"x")))
        r, = self.run_scan(data)
        self.assertEqual(r["page"], 1)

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

    def test_temporal_network_bit_cli(self):
        for kind, align, raw, expected in [
            ("time",8,struct.pack("<q",86400000000),"24:00:00"),
            ("timetz",8,struct.pack("<qi",1,-19800),"00:00:00.000001+05:30"),
            ("timestamptz",8,struct.pack("<q",-1),"1999-12-31 23:59:59.999999+00"),
            ("interval",8,struct.pack("<qii",-17,2,-1),"-1 mons +2 days -17 microseconds"),
            ("macaddr",4,bytes.fromhex("0123456789ab"),"01:23:45:67:89:ab"),
            ("cidr",1,bytes.fromhex("0f0218c0a80100"),"192.168.1.0/24"),
            ("bit(9)",1,bytes.fromhex("0f090000000180"),"000000011"),
            ("varbit(10)",1,bytes.fromhex("0d03000000a0"),"101"),
            ("varbit",4,struct.pack("<IiB",9<<2,3,160),"101"),
            ("time",8,struct.pack("<q",-1),None),
            ("timetz",8,struct.pack("<qi",0,57600),None),
            ("cidr",1,bytes.fromhex("0f0218c0a80101"),None),
            ("bit(8)",1,bytes.fromhex("0d03000000a0"),None),
            ("varbit(2)",1,bytes.fromhex("0d03000000a0"),None),
            ("varbit",1,bytes.fromhex("0d03000000a1"),None),
        ]:
            with self.subTest(kind=kind,raw=raw):
                body = bytes([1])+bytes(align-1)+raw
                body += bytes(-len(body)%4)+struct.pack("<i",73)
                mask = 2 if kind.startswith(("bit","varbit","cidr")) else 0
                data = page((4096,1,row(body,mask,3)))
                args = ["--cols",f"ok:bool,v:{kind},tail:int4"]
                if expected is None:
                    self.assertEqual(self.run_scan(data,*args,partial=True),[])
                    item, = self.run_scan(data,*args,"--partial-columns",partial=True)
                    self.assertEqual(item["partial_values"],{"ok":"t","tail":73})
                    self.assertEqual(item["column_errors"][0]["raw_hex"],raw.hex())
                else:
                    item, = self.run_scan(data,*args)
                    self.assertEqual(item["values"],["t",expected,73])

    def test_geometry_and_tid_cli(self):
        def short(payload):
            return bytes([(len(payload)+1)*2+1])+payload

        points = struct.pack("<4d", 1, -2, 3, 4)
        for kind, align, raw, expected in [
            ("point", 8, points[:16], "(1,-2)"),
            ("line", 8, struct.pack("<3d", 1, -1, 0), "{1,-1,0}"),
            ("lseg", 8, points, "[(1,-2),(3,4)]"),
            ("box", 8, points[16:]+points[:16], "(3,4),(1,-2)"),
            ("circle", 8, struct.pack("<3d", 1, -2, 0.25), "<(1,-2),0.25>"),
            ("tid", 2, struct.pack("<3H", 2, 5, 7), "(131077,7)"),
            ("path", 1, short(struct.pack("<iii", 2, 0, 0)+points), "[(1,-2),(3,4)]"),
            ("path", 8, struct.pack("<Iiii", 48<<2, 2, 1, 0)+points, "((1,-2),(3,4))"),
            ("polygon", 1, short(struct.pack("<i10d", 3, 3, 4, 1, -2, 1, -2, 3, 4, 1, 4)),
             "((1,-2),(3,4),(1,4))"),
            ("circle", 8, struct.pack("<3d", 1, -2, -1), None),
            ("path", 1, short(struct.pack("<iii", 3, 0, 0)+points), None),
            ("polygon", 1, short(struct.pack("<i10d", 3, 9, 4, 1, -2, 1, -2, 3, 4, 1, 4)), None),
        ]:
            with self.subTest(kind=kind, raw=raw):
                body = bytes([1])+bytes(align-1)+raw
                body += bytes(-len(body)%4)+struct.pack("<i", 73)
                mask = 2 if kind in ("path", "polygon") else 0
                data = page((4096, 1, row(body, mask, 3)))
                args = ["--cols", f"ok:bool,v:{kind},tail:int4"]
                if expected is None:
                    self.assertEqual(self.run_scan(data, *args, partial=True), [])
                    item, = self.run_scan(data, *args, "--partial-columns", partial=True)
                    self.assertEqual(item["partial_values"], {"ok":"t", "tail":73})
                    self.assertEqual(item["column_errors"][0]["raw_hex"], raw.hex())
                else:
                    item, = self.run_scan(data, *args)
                    self.assertEqual(item["values"], ["t", expected, 73])

    def test_mixed_astore_layout(self):
        # timetz ends at 12. The short CIDR follows without padding,
        # then the interval starts at the next double-aligned boundary.
        body = struct.pack("<qi",1000000,3600)+bytes.fromhex("0f02180a000000")
        body += bytes(5)+struct.pack("<qii",3,-2,1)+bytes.fromhex("0d03000000a0")
        body += bytes(2)+struct.pack("<i",73)
        spec = "t:timetz, net:cidr, i:interval, b: bit(3), id:int4"
        data = page((4096,1,row(body,2,5)))
        item, = self.run_scan(data,"--cols",spec)
        self.assertEqual(item["values"],["00:00:01-01:00","10.0.0.0/24",
                                         "+1 mons -2 days +3 microseconds","101",73])
        body = bytearray(body)
        body[18] = 1
        item, = self.run_scan(page((4096,1,row(body,2,5))),"--cols",spec,
                              "--partial-columns",partial=True)
        self.assertEqual(item["partial_values"],dict(t="00:00:01-01:00",
                         i="+1 mons -2 days +3 microseconds",b="101",id=73))
