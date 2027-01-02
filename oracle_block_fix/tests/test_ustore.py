"""Synthetic UHeap layout tests, not vendor sample validation."""
import hashlib
import io
import json
import struct
import tempfile
import unittest
from contextlib import redirect_stdout

from pgrec.ustore import extract, main


class UHeapTests(unittest.TestCase):
    def test_packed_compressed_null_and_following_field(self):
        for codec,stream in ((0,b"\x02A\x08\x01"), (1,b"\x12A\x01\x00\x50AAAAA")):
            body = struct.pack("<II",((len(stream)+8)<<2)|2,(codec<<30)|12)+stream
            row = self.packed_row("x:text,y:bytea,z:int2",body+b"\xff\xff",b"\x06")
            self.assertEqual(row["physical_values"],dict(x=None,y="41"*12,z=-1))

    def test_packed_compression_does_not_fall_back_to_plain(self):
        for size in (12,1<<29,2<<30|12):
            raw = struct.pack("<II",12*4+2,size)+b"\x02A\x08\x00"
            row = self.packed_row("x:bytea",raw)
            self.assertIn("decode_error",row)
            self.assertNotIn("physical_values",row)

    def test_history_visibility_uses_creator_and_replacer_csn(self):
        from pgrec.ustore import classify_history_visibility
        version = dict(short_xid=9, undo_xid=12)
        statuses = {"109":dict(status="committed",csn=10),
                    "12":dict(status="committed",csn=30)}
        before = classify_history_visibility(version,xid_base=100,
                                              transactions=statuses,snapshot_csn=20)
        self.assertEqual(before["visibility"],"visible")
        after = classify_history_visibility(version,xid_base=100,
                                             transactions=statuses,snapshot_csn=40)
        self.assertEqual(after["visibility"],"invisible")

    def test_history_visibility_aborts_unknown_and_own_transaction(self):
        from pgrec.ustore import classify_history_visibility
        version = dict(short_xid=9, undo_xid=12)
        creator_aborted = {"109":dict(status="aborted"),
                           "12":dict(status="committed",csn=30)}
        self.assertEqual(classify_history_visibility(version,xid_base=100,
            transactions=creator_aborted,snapshot_csn=20)["visibility"],"invisible")
        modifier_aborted = {"109":dict(status="committed",csn=10),
                            "12":dict(status="aborted")}
        self.assertEqual(classify_history_visibility(version,xid_base=100,
            transactions=modifier_aborted,snapshot_csn=20)["visibility"],"visible")
        modifier_prepared = {"109":dict(status="committed",csn=10),
                             "12":dict(status="prepared")}
        self.assertEqual(classify_history_visibility(version,xid_base=100,
            transactions=modifier_prepared,snapshot_csn=20)["visibility"],"visible")
        self.assertEqual(classify_history_visibility(version,xid_base=100,
            transactions={"109":dict(status="committed",csn=10)},snapshot_csn=20)["visibility"],
            "unknown")
        self.assertEqual(classify_history_visibility(version,xid_base=100,
            transactions={"109":dict(status="committed",csn=10)},snapshot_csn=20,
            own_xid=12)["visibility"],"invisible")

    def test_history_visibility_rejects_invalid_status_evidence(self):
        from pgrec.ustore import classify_history_visibility
        version = dict(short_xid=9, undo_xid=12)
        for evidence in ({"109":dict(status="committed")},
                         {"109":dict(status="mystery")},
                         {"109":dict(status="committed",csn=-1)}):
            with self.assertRaises(ValueError):
                classify_history_visibility(version,xid_base=100,
                    transactions={**evidence,"12":dict(status="aborted")},snapshot_csn=20)


    def setUp(self):
        self.page = bytearray(8192)
        struct.pack_into("<6H", self.page, 12, 168, 8152, 8192, 0x2007, 0, 4)
        struct.pack_into("<QQ", self.page, 32, 9000, 123)
        for i, start in enumerate((8176, 8152)):
            struct.pack_into("<I", self.page, 160 + i * 4, start | 32768 | (16 << 17))
            struct.pack_into("<IBBHHB5s", self.page, start, 10+i, i, 0, 8, 1, 12, b'xDATA')

    def test_physical(self):
        result = extract(self.page, 160)
        self.assertEqual(result["xid_base"], 9000)
        self.assertEqual([r["short_xid"] for r in result["rows"]], [10, 11])
        self.assertEqual(result["rows"][0]["payload_hex"], b"DATA".hex())
        self.assertEqual(result["visibility"], "unknown")

    def test_geometry(self):
        for offset in (0, 161, 172):
            with self.assertRaises(ValueError):
                extract(self.page, offset)
        with self.assertRaises(ValueError):
            extract(self.page[:-1], 160)
        self.page[20] = 255  # potential free space does not affect physical bounds
        self.page[22] = 255
        with self.assertRaises(ValueError):
            extract(self.page, 160)

    def test_digest_and_slot(self):
        extract(self.page, 160, sha256=hashlib.sha256(self.page).hexdigest())
        with self.assertRaises(ValueError):
            extract(self.page, 160, sha256="00"*32)
        for slot in (0, 3):
            with self.assertRaises(ValueError):
                extract(self.page, 160, slot=slot)

    def test_alias_hidden_by_selection(self):
        self.page[164:168] = self.page[160:164]
        result = extract(self.page, 160, slot=1)
        self.assertFalse(result["rows"])
        self.assertIn("overlap", result["rejected"][0]["reason"])

    def test_damaged_header(self):
        for field, value in ((4, 5), (10, 10), (10, 17)):
            page = self.page.copy()
            page[8176+field] = value
            self.assertEqual([r["slot"] for r in extract(page, 160)["rows"]], [2])

    def test_pointer_damage(self):
        for word in (1 << 16, 8151 | 32768 | (16 << 17), 8190 | 32768 | (16 << 17)):
            struct.pack_into("<I", self.page, 160, word)
            result = extract(self.page, 160)
            self.assertEqual(len(result["rows"]), 1)
            self.assertEqual(result["rejected"][0]["slot"], 1)

    def test_cli(self):
        with tempfile.NamedTemporaryFile() as source, redirect_stdout(io.StringIO()) as out:
            source.write(bytes(8192) + self.page)
            source.flush()
            self.assertEqual(main([source.name, "--directory-offset", "160",
                                   "--page", "1", "--slot", "2"]), 0)
            row, = json.loads(out.getvalue())["rows"]
            self.assertEqual(row["file_offset"], 8192 + 8152)
            self.assertEqual(bytes.fromhex(row["tuple_hex"]), self.page[8152:8168])

    def test_signed_and_oid(self):
        self.page[8188:] = b'\xff'*4
        for layout, expected in (("x:int4:0", -1), ("x:oid:0", 4294967295)):
            row, = extract(self.page, 160, slot=1, layout=layout)["rows"]
            self.assertEqual(row["physical_values"]["x"], expected)

    def test_padding_and_bool(self):
        self.page[8188:] = b'\xfe\xffX\x01'
        row, = extract(self.page, 160, slot=1, layout="i:int2:0,b:bool:3")["rows"]
        self.assertEqual(row["physical_values"]["i"], -2)
        self.assertIs(row["physical_values"]["b"], True)

    def test_int8(self):
        struct.pack_into("<I", self.page, 164, 8152 | 32768 | (20 << 17))
        struct.pack_into("<q", self.page, 8164, -(2**60))
        row, = extract(self.page, 160, slot=2, layout="v:int8:0")["rows"]
        self.assertEqual(row["physical_values"]["v"], -(2**60))

    def test_layout_errors(self):
        for spec in ("x:int2:0,x:int2:2", "a:int4:0,b:bool:3", "x:text:0",
                     "x:int2:-1", "x:int8:8190", "bad"):
            with self.assertRaises(ValueError):
                extract(self.page, 160, layout=spec)

    def test_keep_raw_on_decode_failure(self):
        for spec in ("x:int2:0", "x:int8:0", "x:int2:0,b:bool:3"):
            row, = extract(self.page, 160, slot=1, layout=spec)["rows"]
            self.assertIn("decode_error", row)
            self.assertNotIn("physical_values", row)
            self.assertEqual(bytes.fromhex(row["payload_hex"]), b"DATA")

    def test_partial_decode_cli(self):
        self.page[-1] = 0
        with tempfile.NamedTemporaryFile() as source, redirect_stdout(io.StringIO()) as out:
            source.write(self.page)
            source.flush()
            self.assertEqual(main([source.name, "--directory-offset", "160",
                                   "--layout", "b:bool:3"]), 1)
            first, second = json.loads(out.getvalue())["rows"]
            self.assertIs(first["physical_values"]["b"], False)
            self.assertIn("decode_error", second)

    def packed_row(self, spec, payload, bitmap=b""):
        page = self.page.copy()
        page[12:16] = struct.pack("<HH", 164, 8000)
        header = struct.pack("<IBBHHB", 12, 1, 0, int(bool(bitmap)),
                             len(spec.split(",")), 11 + len(bitmap))
        raw = header + bitmap + payload
        struct.pack_into("<I", page, 160, 8000 | 32768 | (len(raw) << 17))
        page[8000:8000+len(raw)] = raw
        return extract(page, 160, packed=spec)["rows"][0]

    def test_packed_null_then_short(self):
        row = self.packed_row("a:int4,b:text,c:int2", b"\x09" + "金".encode() + b"\xff\xff", b"\x06")
        self.assertEqual(row["physical_values"], {"a": None, "b": "金", "c": -1})

    def test_packed_long_and_empty(self):
        raw = struct.pack("<I", 134 << 2) + b"\xff"*130 + b"\x03"
        row = self.packed_row("a:bytea,b:varchar", raw)
        self.assertEqual(row["physical_values"], {"a": "ff"*130, "b": ""})

    def test_bitmap_boundary(self):
        spec = ",".join(f"c{i}:bool" for i in range(9))
        values = self.packed_row(spec, b"\x00", b"\x00\x01")["physical_values"]
        self.assertIs(values["c8"], False)
        self.assertEqual(list(values.values()).count(None), 8)
        self.assertIn("decode_error", self.packed_row(spec, b"", b"\x00"))

    def test_all_null(self):
        self.assertEqual(self.packed_row("x:text", b"", b"\x00")["physical_values"], {"x": None})

    def test_bad_varlena_preserves_evidence(self):
        for data in (b"", b"\x01"+bytes(17), b"\x12\0\0\0", b"\x09x",
                     b"\x05\xff", b"\x03x", b"\x20\0\0\0"):
            row = self.packed_row("a:int2,b:text", bytes(2)+data)
            self.assertIn("decode_error", row)
            self.assertNotIn("physical_values", row)
            self.assertEqual(row["payload_hex"], (bytes(2)+data).hex())

    def test_packed_schema(self):
        for spec in ("x:text,x:int4", "x:unknown", "x"):
            with self.assertRaises(ValueError):
                extract(self.page, 160, packed=spec)
        with self.assertRaises(ValueError):
            extract(self.page, 160, packed="x:text", layout="x:int4:0")

    def test_wrong_column_count(self):
        row = extract(self.page, 160, slot=1, packed="x:int2,y:int2")["rows"][0]
        self.assertIn("column count", row["decode_error"])

    def test_undo_candidate(self):
        struct.pack_into("<QQ", self.page, 96, 9011, 0xf123456789abcdef)
        report = extract(self.page, 160, block=2, td_offset=96)
        self.assertEqual(report["rows"][0]["td_link"], "no_slot")
        self.assertEqual(report["rows"][1]["undo_candidate_hex"], "f123456789abcdef")
        self.assertEqual(report["td_entries"][0]["file_offset"], 16480)
        self.assertEqual(report["visibility"], "unknown")

    def test_shared_td_reuse(self):
        self.page[8176+4] = 1
        struct.pack_into("<QQ", self.page, 96, 9011, 1234)
        report = extract(self.page, 160, td_offset=96)
        self.assertEqual(report["td_entries"][0]["slots"], [1, 2])
        self.assertEqual(report["rows"][0]["td_link"], "xid_mismatch")
        self.assertNotIn("undo_candidate_hex", report["rows"][0])

    def test_no_pointer(self):
        for pointer in (0, 2**64-1):
            struct.pack_into("<QQ", self.page, 96, 9011, pointer)
            row, = extract(self.page, 160, slot=2, td_offset=96)["rows"]
            self.assertEqual(row["td_link"], "missing_pointer")

    def test_descriptor_bounds(self):
        for offset in (48, 95, 100, True):
            with self.assertRaisesRegex(ValueError, "TD array"):
                extract(self.page, 160, td_offset=offset)

    def test_special_xid(self):
        struct.pack_into("<I", self.page, 8152, 2)
        struct.pack_into("<QQ", self.page, 96, 9002, 200)
        row, = extract(self.page, 160, slot=2, td_offset=96)["rows"]
        self.assertEqual(row["td_link"], "unresolved_xid")

    def test_td_cli(self):
        with tempfile.NamedTemporaryFile() as f, redirect_stdout(io.StringIO()) as out:
            f.write(self.page)
            f.flush()
            self.assertEqual(main([f.name, "--directory-offset", "160",
                                   "--td-offset", "96", "--slot", "2"]), 0)
            self.assertEqual(json.loads(out.getvalue())["td_entries"][0]["slots"], [2])

    def test_prior_image(self):
        from pgrec.ustore import recover_before_image
        struct.pack_into("<QQ", self.page, 96, 9011, 1234)
        report = extract(self.page, 160, td_offset=96, layout="id:int4:0")
        raw = struct.pack("<IBBHHBi", 9, 1, 0, 0, 1, 11, 42)
        opts = dict(pointer=1234, xid=9011, block=0, slot=2, sha256=hashlib.sha256(raw).hexdigest())
        prior = recover_before_image(report, raw, **opts)
        self.assertEqual(prior["physical_values"], {"id":42})
        self.assertEqual(prior["visibility"], "unknown")
        for changes in (dict(pointer=999), dict(xid=9012), dict(block=1), dict(slot=1),
                        dict(sha256="0"*64)):
            with self.assertRaises(ValueError):
                recover_before_image(report, raw, **{**opts, **changes})

    def test_compressed_prior_image_text(self):
        from pgrec.ustore import recover_before_image
        struct.pack_into("<QQ",self.page,96,9011,1234)
        report = extract(self.page,160,td_offset=96,packed="v:text")
        raw = struct.pack("<IBBHHBII",9,1,0,0,1,11,50,12)+b"\x02A\x08\x01"
        row = recover_before_image(report,raw,pointer=1234,xid=9011,block=0,slot=2,
                                   sha256=hashlib.sha256(raw).hexdigest())
        self.assertEqual(row["physical_values"],{"v":"A"*12})
        self.assertEqual(row["visibility"],"unknown")

    def test_external_value_in_orphan_segments(self):
        from test_kes_pages import _kes_page
        from test_kes_toast_wal import chunk
        from pgrec.ustore import _external_history
        from pathlib import Path
        raw = struct.pack("<IBBHHBBBIIII",9,0,0,0,1,11,1,18,10,6,71,700)
        sha = hashlib.sha256(raw).hexdigest()
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            for i,data in enumerate((b"abc",b"def")):
                (folder/("905."+str(i+1))).write_bytes(_kes_page([(chunk(i,data),False)]))
            version = dict(tuple_sha256=sha,tuple_hex=raw.hex(),hoff=11)
            binding = [(700,tmp,sha,"v",hashlib.sha256(b"abcdef").hexdigest())]
            _external_history(dict(before_image=version),"v:text",binding)
            self.assertEqual(version["physical_values"],{"v":"abcdef"})
            self.assertEqual(version["external_fields"]["v"]["segments"],["905.1","905.2"])
            (folder/"905.2").rename(folder/"906.2")
            with self.assertRaises(ValueError):
                _external_history(dict(before_image=version),"v:text",binding)

    def test_undo_external_toast_and_trailing_field(self):
        from test_kes_pages import _kes_page
        from test_kes_toast_wal import chunk
        from pathlib import Path
        from contextlib import redirect_stderr
        struct.pack_into("<QQ",self.page,96,9011,1234)
        raw = struct.pack("<IBBHHB",9,0,0,0,2,11)+struct.pack("<BBIIIIh",1,18,10,6,71,700,-2)
        digest = hashlib.sha256(raw).hexdigest()
        with tempfile.TemporaryDirectory() as tmp:
            heap,image,toast = (Path(tmp)/n for n in ("heap","before","toast"))
            heap.write_bytes(self.page)
            image.write_bytes(raw)
            toast.write_bytes(_kes_page([(chunk(1,b"def"),False),(chunk(0,b"abc"),False)]))
            args = [str(heap),"--directory-offset","160","--td-offset","96","--slot","2",
                    "--packed","v:text,n:int2","--undo-image",str(image),"4d2","9011","0","2",
                    digest,"--undo-toast","700",str(toast),digest,"v",hashlib.sha256(b"abcdef").hexdigest()]
            with redirect_stdout(io.StringIO()) as out:
                main(args)
            row = json.loads(out.getvalue())["before_image"]
            self.assertEqual(row["physical_values"],{"v":"abcdef","n":-2})
            for index in (-1,-3):
                bad = args.copy()
                bad[index] = "0"*64
                with redirect_stderr(io.StringIO()),self.assertRaises(SystemExit):
                    main(bad)

    def test_prior_image_cli_packed_null(self):
        struct.pack_into("<QQ", self.page, 96, 9011, 1234)
        raw = struct.pack("<IBBHHBB", 9, 0, 0, 1, 1, 12, 0)
        with tempfile.NamedTemporaryFile() as page, tempfile.NamedTemporaryFile() as image, \
                redirect_stdout(io.StringIO()) as out:
            page.write(self.page)
            page.flush()
            image.write(raw)
            image.flush()
            main([page.name, "--directory-offset","160","--td-offset","96","--slot","2",
                  "--packed","id:int4","--undo-image",image.name,"4d2","9011","0","2",
                  hashlib.sha256(raw).hexdigest()])
            self.assertEqual(json.loads(out.getvalue())["before_image"]["physical_values"], {"id":None})

    def test_td_history_uses_block_chain(self):
        from pgrec.ustore import recover_from_chain
        struct.pack_into("<QQ", self.page, 96, 9011, 1234)
        report = extract(self.page, 160, td_offset=96, layout="id:int4:0")
        raw = struct.pack("<IBBHHBi", 9, 1, 0, 0, 1, 11, 42)
        head = dict(undoptr="1234",blkprev="0x400",prevurp="1",uoffset="1",
                    blockno="0",reloid="100",relfilenode="200",xactid="9011")
        tail = dict(head,undoptr=1024,uoffset=2,blkprev=0,tuple_hex=raw.hex(),
                    tuple_sha256=hashlib.sha256(raw).hexdigest())
        def read(*items):
            return recover_from_chain(report,list(items),slot=2,reloid=100,relfilenode=200)
        result = read(tail,head)
        self.assertEqual(result["physical_values"],{"id":42})
        self.assertEqual(result["undo_path"],["00000000000004d2","0000000000000400"])
        for changes in (dict(xactid=1),dict(blockno=1),dict(reloid=99),dict(relfilenode=9),
                        dict(tuple_hex="00"),dict(uoffset=1,blkprev=1234),dict(uoffset=1)):
            with self.assertRaises(ValueError):
                read(head,dict(tail,**changes))
        for rows in ([head],[head,tail,tail],[dict(head,uoffset=2),tail]):
            with self.assertRaises(ValueError):
                read(*rows)


class VisibilityEvidenceIdentityTests(unittest.TestCase):
    def test_rejects_duplicate_numeric_identity_with_different_key_types(self):
        from pgrec.ustore import classify_history_visibility
        version = dict(short_xid=9, undo_xid=12)
        transactions = {
            "109": dict(status="committed", csn=10),
            12: dict(status="committed", csn=30),
            "12": dict(status="aborted"),
        }
        with self.assertRaisesRegex(ValueError, "duplicate or out-of-range"):
            classify_history_visibility(version, xid_base=100,
                transactions=transactions, snapshot_csn=20)

    def test_rejects_noncanonical_or_out_of_range_transaction_keys(self):
        from pgrec.ustore import classify_history_visibility
        version = dict(short_xid=9, undo_xid=12)
        for key in ("012", "-12", "１２", str(1 << 64), True):
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "transaction identity"):
                classify_history_visibility(version, xid_base=100,
                    transactions={key: dict(status="aborted")}, snapshot_csn=20)
