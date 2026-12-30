import struct
import unittest
import zlib

from mysqlrec.pagezip import (PageZipError, decode_page_zip_frame, reconstruct_secondary_leaf_page, _decode_field_descriptor)


def pagezip_frame(*, slots=(0x4000 | 130,), records=1, heap=None,
                  stream=b"\x01\x02\x03", modification_log=b"\x00",
                  heap_top=140, page_dir_slots=None, free_head=0, page_level=0, descriptor=bytes((3, 3, 0))):
    heap = heap if heap is not None else len(slots) + 2
    raw = bytearray(1024)
    struct.pack_into(">I", raw, 4, 7)
    struct.pack_into(">H", raw, 24, 0x45BF)
    owned = sum(bool(slot & 0x4000) for slot in slots[:records])
    struct.pack_into(">H", raw, 38, page_dir_slots if page_dir_slots is not None else owned + 2)
    struct.pack_into(">H", raw, 40, heap_top)
    struct.pack_into(">H", raw, 42, heap | 0x8000)
    struct.pack_into(">H", raw, 44, free_head)
    struct.pack_into(">H", raw, 64, page_level)
    struct.pack_into(">H", raw, 54, records)
    struct.pack_into(">Q", raw, 66, 1234)
    compressor = zlib.compressobj(wbits=14)
    compressed = (compressor.compress(descriptor) + compressor.flush(zlib.Z_BLOCK) +
                  compressor.compress(stream) + compressor.flush())
    raw[94:94 + len(compressed)] = compressed
    raw[94 + len(compressed):94 + len(compressed) + len(modification_log)] = modification_log
    directory_start = len(raw) - len(slots) * 2
    for i, slot in enumerate(slots):
        struct.pack_into(">H", raw, len(raw) - (i + 1) * 2, slot)
    return bytes(raw)


class PageZipFrameTests(unittest.TestCase):
    def test_inflates_pagezip_stream_and_dense_directory(self):
        result = decode_page_zip_frame(pagezip_frame())
        self.assertEqual(result["format"], "innodb-page-zip-v1")
        self.assertEqual(result["page_number"], 7)
        self.assertEqual(result["index_id"], 1234)
        self.assertEqual(result["record_stream"], bytes((3, 3, 0, 1, 2, 3)))
        self.assertTrue(result["dense_directory"][0]["owned"])
        self.assertFalse(result["record_stream_decoded"])
        if result["field_descriptor_decoded"]:
            self.assertEqual(result["field_descriptor"]["field_count"], 2)
            self.assertIsNone(result["field_descriptor"]["trx_id_column"])

    def test_decodes_large_fixed_and_variable_field_descriptors(self):
        decoded = _decode_field_descriptor(bytes((0x80, 127, 126, 0)), leaf=True)
        self.assertEqual(decoded['field_count'], 2)
        self.assertEqual(decoded['fields'][0], {'kind': 'fixed', 'length': 63, 'not_null': True})
        self.assertEqual(decoded['fields'][1], {'kind': 'variable', 'max_length': 0x7FFF, 'not_null': False})
    def test_reconstructs_secondary_leaf_record_bodies_and_sparse_directory(self):
        record_data = b"abcdefghijklmno"
        raw = pagezip_frame(stream=record_data, heap_top=140,
                            slots=(0x4000 | 130,), records=1, heap=3,
                            page_dir_slots=3)
        frame = decode_page_zip_frame(raw)
        if not frame["field_descriptor_decoded"]:
            self.skipTest("system zlib Z_BLOCK ABI is unavailable")
        reconstructed = reconstruct_secondary_leaf_page(raw, frame, index_is_clustered=False)
        page = reconstructed["page"]
        self.assertTrue(reconstructed["record_bodies_reconstructed"])
        self.assertFalse(reconstructed["sql_rows_decoded"])
        self.assertEqual(reconstructed["records"][0]["raw"], b"fghijklmno")
        self.assertEqual(struct.unpack_from(">H", page, 128)[0], 112)
        self.assertEqual(struct.unpack_from(">H", page, 126)[0], 16)
        self.assertEqual(struct.unpack_from(">H", page, 97)[0], 130)
        self.assertEqual(struct.unpack_from(">H", page, len(page) - 10)[0], 99)
        self.assertEqual(struct.unpack_from(">H", page, len(page) - 12)[0], 130)
        self.assertEqual(struct.unpack_from(">H", page, len(page) - 14)[0], 112)
        self.assertEqual(page[-8:], bytes(8))


    def test_secondary_rejects_nonzero_bytes_after_log_terminator(self):
        raw = pagezip_frame(stream=b"abcdefghijklmno", heap_top=140,
                            slots=(0x4000 | 130,), records=1, heap=3,
                            page_dir_slots=3, modification_log=b"\0\x01")
        frame = decode_page_zip_frame(raw)
        if not frame["field_descriptor_decoded"]:
            self.skipTest("system zlib Z_BLOCK ABI is unavailable")
        with self.assertRaisesRegex(PageZipError, "secondary Page-Zip page"):
            reconstruct_secondary_leaf_page(raw, frame, index_is_clustered=False)

    def test_secondary_rejects_frame_metadata_from_different_image(self):
        raw = pagezip_frame(stream=b"abcdefghijklmno", heap_top=140,
                            slots=(0x4000 | 130,), records=1, heap=3,
                            page_dir_slots=3)
        frame = decode_page_zip_frame(raw)
        if not frame["field_descriptor_decoded"]:
            self.skipTest("system zlib Z_BLOCK ABI is unavailable")
        stale = dict(frame)
        stale["page_number"] += 1
        with self.assertRaisesRegex(PageZipError, "frame metadata"):
            reconstruct_secondary_leaf_page(raw, stale, index_is_clustered=False)

    def test_rejects_wrong_fil_page_type(self):
        raw = bytearray(pagezip_frame())
        struct.pack_into(">H", raw, 24, 0x000E)
        with self.assertRaisesRegex(PageZipError, "INDEX page"):
            decode_page_zip_frame(raw)

    def test_rejects_invalid_heap_record_counters(self):
        with self.assertRaisesRegex(PageZipError, "PAGE_N_HEAP"):
            decode_page_zip_frame(pagezip_frame(heap=2, records=1))

    def test_rejects_flags_on_free_list_dense_directory_slots(self):
        raw = pagezip_frame(slots=(130, 0x4000 | 140), records=1)
        with self.assertRaisesRegex(PageZipError, 'free-list dense-directory'):
            decode_page_zip_frame(raw)
    def test_rejects_duplicate_dense_directory_offsets(self):
        raw = pagezip_frame(slots=(130, 130), records=2)
        with self.assertRaisesRegex(PageZipError, "duplicate"):
            decode_page_zip_frame(raw)

    def test_directory_is_reported_in_heap_order_and_physical_order_separately(self):
        raw = pagezip_frame(slots=(140, 130), records=2)
        result = decode_page_zip_frame(raw)
        self.assertEqual([slot['offset'] for slot in result['dense_directory']], [140, 130])
        self.assertEqual(result['physical_record_offsets'], [130, 140])

    def test_rejects_corrupt_zlib_stream(self):
        raw = bytearray(pagezip_frame())
        raw[94:102] = b"badzlib!"
        with self.assertRaises(PageZipError):
            decode_page_zip_frame(raw)



class SecondaryReplayTests(unittest.TestCase):
    def read(self, log, **options):
        from mysqlrec.innodb import InnodbScanner
        args = dict(slots=(126,), stream=b"\x03oldK", heap_top=130,
                    descriptor=bytes([1, 3, 0]), modification_log=log)
        args.update(options)
        raw = pagezip_frame(**args)
        return InnodbScanner.from_bytes(raw, 1024).view_page_zip_records(
            0, index_is_clustered=False)

    def test_repeated_resize(self):
        out = self.read(b"\x02\x01aK\x02\x02bcK\0")
        self.assertEqual(out["updated_heap_numbers"], [2, 2])
        self.assertEqual(out["records"][0]["raw"], b"bcK")
        self.assertEqual(out["records"][0]["group_lengths"], [2, 1])
        self.assertEqual(out["frame"]["modification_log_operation_count"], 2)

    def test_new_record_before_original_in_key_order(self):
        out = self.read(b"\x04\x02abJ\0", slots=(136, 126), records=2, heap_top=139)
        self.assertEqual(out["inserted_heap_numbers"], [3])
        self.assertEqual([x["raw"] for x in out["records"]], [b"abJ", b"oldK"])
        self.assertEqual(struct.unpack_from(">H", out["page"], 134)[0], 65526)

    def test_clear_free_slot(self):
        out = self.read(b"\x03\0", records=0, free_head=126)
        self.assertEqual(out["cleared_heap_numbers"], [2])
        self.assertEqual(out["page"][126:130], bytes(4))
        self.assertEqual(out["records"], [])

    def test_null_to_non_null_reuse(self):
        out = self.read(b"\x03\x02\0\x01xJ\0", slots=(127,),
                        descriptor=bytes([0, 3, 0]), stream=b"\0\x01K_", heap_top=129)
        self.assertEqual(out["records"][0]["raw"], b"xJ")

    def test_two_byte_variable_insert(self):
        out = self.read(b"\x04\x80\x82" + b"x"*130 + b"J\0",
                        descriptor=bytes([127, 3, 0]), slots=(126, 137),
                        records=2, heap_top=268)
        self.assertEqual(out["records"][1]["group_lengths"], [130, 1])

    def test_bad_logs(self):
        from mysqlrec.innodb import InnoDBError
        for log in (b"\x03\0", b"\x02\x04longK\0", b"\x06\0",
                    b"\x02\x01aK\0\x01", b"\\0\\x01"):
            with self.subTest(log=log), self.assertRaises(InnoDBError):
                self.read(log)


class ClusteredTest(unittest.TestCase):
    def frame(self, **kwargs):
        params = dict(slots=(0x8000 | 149, 125), records=2, heap_top=168,
                      stream=b"key1AAkey2BB", descriptor=bytes([9, 31, 1]))
        params.update(kwargs)
        raw = bytearray(pagezip_frame(**params))
        for i in range(len(params["slots"])):
            end = len(raw) - len(params["slots"])*2 - i*13
            raw[end-13:end] = (101+i).to_bytes(6, "big") + bytes([i+1])*7
        return bytes(raw)

    def read(self, raw):
        from mysqlrec.innodb import InnodbScanner
        return InnodbScanner.from_bytes(raw, 1024).view_page_zip_records(0, index_is_clustered=True)

    def test_physical_and_key_order(self):
        result = self.read(self.frame())
        b, a = result["records"]
        self.assertEqual(a["raw"], b"key1" + (101).to_bytes(6, "big") + bytes([1])*7 + b"AA")
        self.assertEqual(b["trx_id"], 102)
        self.assertEqual(b["roll_ptr"], bytes([2])*7)
        import hashlib
        self.assertEqual(a["sha256"], hashlib.sha256(a["raw"]).hexdigest())
        self.assertEqual(b["sha256"], hashlib.sha256(b["raw"]).hexdigest())
        self.assertTrue(b["deleted"])
        self.assertEqual(struct.unpack_from(">h", result["page"], 147)[0], -24)

    def test_nullable_variable(self):
        raw = self.frame(slots=(127,), records=1, heap_top=143,
                         descriptor=bytes([1, 27, 0, 1]), stream=bytes([3, 1])+b"key")
        row = self.read(raw)["records"][0]
        self.assertEqual(row["raw"][:3], b"key")
        self.assertEqual(len(row["raw"]), 16)

    def test_free_slot(self):
        result = self.read(self.frame(records=1, free_head=125, slots=(149, 125)))
        self.assertEqual([r["trx_id"] for r in result["records"]], [102])

    def test_rejections(self):
        from mysqlrec.innodb import InnoDBError
        for kwargs in [dict(modification_log=bytes([1])), dict(heap_top=169),
                       dict(descriptor=bytes([9, 25, 1])), dict(page_level=1),
                       dict(descriptor=bytes([9, 31, 0]))]:
            with self.subTest(kwargs=kwargs), self.assertRaises(InnoDBError):
                self.read(self.frame(**kwargs))

    def test_rejects_sparse_directory_owned_slot_count_mismatch(self):
        from mysqlrec.innodb import InnoDBError
        raw = self.frame(page_dir_slots=3)
        with self.assertRaisesRegex(InnoDBError, "sparse directory slot count"):
            self.read(raw)

    def test_rejects_free_list_head_that_disagrees_with_dense_directory(self):
        from mysqlrec.innodb import InnoDBError
        raw = self.frame(records=1, free_head=149, slots=(149, 125))
        with self.assertRaisesRegex(InnoDBError, "free-list head"):
            self.read(raw)

    def test_changed_trailer(self):
        raw = self.frame()
        changed = bytearray(raw)
        changed[-6] ^= 1
        with self.assertRaises(PageZipError):
            reconstruct_secondary_leaf_page(changed, decode_page_zip_frame(raw),
                                            index_is_clustered=True)

    def test_extended_key_and_external_guard(self):
        from mysqlrec.innodb import InnoDBError
        options = dict(slots=(127,), records=1, heap_top=440,
                       descriptor=bytes([127, 27, 1]))
        key = bytes(range(100))*3
        row = self.read(self.frame(stream=bytes([44, 129])+key, **options))["records"][0]
        self.assertEqual(row["raw"][:300], key)
        with self.assertRaisesRegex(InnoDBError, "external"):
            self.read(self.frame(stream=bytes([44, 193])+key, **options))


    def test_empty_clustered_modification_log_is_reported_as_replayed(self):
        result = self.read(self.frame(modification_log=b"\0"))
        self.assertTrue(result["modification_log_replayed"])
        self.assertTrue(result["modification_log_terminated"])
        self.assertEqual(result["modification_log_operation_count"], 0)
        self.assertEqual(result["frame"]["modification_log_replay_status"], "replayed")
        self.assertTrue(result["frame"]["modification_log_decoded"])

    def test_clustered_replay_count_is_exposed_in_frame(self):
        result = self.read(self.frame(modification_log=b"\x02new1XX\0"))
        self.assertEqual(result["modification_log_operation_count"], 1)
        self.assertEqual(result["frame"]["modification_log_operation_count"], 1)
        self.assertTrue(result["frame"]["modification_log_terminated"])

    def test_rejects_repeated_clear_of_same_heap_record(self):
        from mysqlrec.innodb import InnoDBError
        # Clear heap number 2 twice; the second operation must not silently
        # replay against an already-free record.
        with self.assertRaisesRegex(InnoDBError, "repeated clear target"):
            self.read(self.frame(modification_log=b"\x03\x03\0"))

    def test_rejects_truncated_extended_modification_identifier(self):
        from mysqlrec.innodb import InnoDBError
        with self.assertRaisesRegex(InnoDBError, "truncated modification identifier"):
            self.read(self.frame(modification_log=b"\x80"))

    def test_replay_status_is_not_claimed_for_failed_or_unterminated_log(self):
        from mysqlrec.innodb import InnoDBError
        # A zero-filled tail is itself a valid terminator. Fill every byte
        # up to the system trailer with complete clear/rewrite operations.
        capacity = len(decode_page_zip_frame(self.frame())["post_stream_bytes"]) - 26
        count, clears = divmod(capacity, 7)
        update = b"\x02new1XX"
        full = (b"\x03"+update)*clears + update*(count-clears)
        self.assertEqual(len(full), capacity)
        for log in (full, b"\x06"):
            with self.subTest(log=log), self.assertRaises(InnoDBError):
                self.read(self.frame(modification_log=log))

    def test_replay(self):
        log = b"\x02new1XX\x04new2YY\x02end1ZZ\0"
        result = self.read(self.frame(modification_log=log))
        self.assertEqual(result["updated_heap_numbers"], [2, 3, 2])
        b, a = result["records"]
        self.assertEqual(a["raw"][:4] + a["raw"][-2:], b"end1ZZ")
        self.assertEqual(b["raw"][:4], b"new2")
        self.assertEqual(b["trx_id"], 102)

    def test_rejects_nonzero_bytes_after_modification_log_terminator(self):
        from mysqlrec.innodb import InnoDBError
        log = b"\x02new1XX\0\x01"
        with self.assertRaisesRegex(InnoDBError, "non-zero bytes follow modification-log terminator"):
            self.read(self.frame(modification_log=log))

    def test_allows_zero_padding_after_modification_log_terminator(self):
        result = self.read(self.frame(modification_log=b"\x02new1XX\0\0\0"))
        self.assertEqual(result["updated_heap_numbers"], [2])
        self.assertEqual({row["offset"]: row["raw"][:4] for row in result["records"]},
                         {125: b"new1", 149: b"key2"})

    def test_reject_clear_or_unknown(self):
        from mysqlrec.innodb import InnoDBError
        for tag in (3, 6):
            with self.assertRaises(InnoDBError):
                self.read(self.frame(modification_log=bytes([tag])))

    def test_external_and_update(self):
        from mysqlrec.innodb import InnodbScanner
        page = bytearray(self.frame(slots=(127,), records=1, heap_top=166,
                        descriptor=bytes([9, 27, 127, 1]),
                        stream=bytes([22, 192])+b"key1AB",
                        modification_log=bytes([2, 192, 22])+b"key2CD"+bytes(1)))
        ref = struct.pack(">IIIQ", 0, 1, 12, 5)
        page[-35:-15] = ref
        blob = bytearray(1024)
        struct.pack_into(">I", blob, 4, 1)
        struct.pack_into(">I", blob, 12, 0xffffffff)
        struct.pack_into(">H", blob, 24, 11)
        data = zlib.compress(b"hello")
        blob[38:38+len(data)] = data
        for space in [0, 99]:
            struct.pack_into(">I", blob, 34, space)
            scanner = InnodbScanner.from_bytes(bytes(page+blob), 1024)
            row = scanner.view_page_zip_records(0, index_is_clustered=True,
                                               resolve_external=True)["records"][0]
            self.assertEqual(row["raw"][-20:], ref)
            field = row["external"][0]
            if space:
                self.assertIn("error", field)
            else:
                import hashlib
                self.assertEqual(field["value"], b"CDhello")
                self.assertEqual(field["length"], 7)
                self.assertEqual(field["sha256"], hashlib.sha256(b"CDhello").hexdigest())

    def test_log_variable_layout(self):
        params = dict(slots=(126,), records=1, heap_top=142,
                      descriptor=bytes([1, 27, 1]), stream=bytes([3])+b"key")
        good = self.frame(**params, modification_log=bytes([2, 3])+b"new"+bytes(1))
        self.assertEqual(self.read(good)["records"][0]["raw"][:3], b"new")
        from mysqlrec.innodb import InnoDBError
        with self.assertRaises(InnoDBError):
            self.read(self.frame(**params, modification_log=bytes([2, 4])+b"test"))

    def test_insert_suffix(self):
        result = self.read(self.frame(stream=b"key1AA", modification_log=b"\x04new2BB\0"))
        self.assertEqual(result["inserted_heap_numbers"], [3])
        self.assertEqual(result["records"][0]["raw"][:4], b"new2")

    def test_multiple_inserts(self):
        result = self.read(self.frame(stream=b"", modification_log=b"\x02key1AA\x04key2BB\0"))
        self.assertEqual(result["inserted_heap_numbers"], [2, 3])
        from mysqlrec.innodb import InnoDBError
        for log in [b"\x04key2BB\0", b"\x02key1AA\0", b"\x03\0"]:
            with self.assertRaises(InnoDBError):
                self.read(self.frame(stream=b"", modification_log=log))

    def test_free_and_reuse(self):
        result = self.read(self.frame(records=1, free_head=125, slots=(149, 125),
                                      modification_log=b"\x03\0"))
        self.assertEqual(result["cleared_heap_numbers"], [2])
        self.assertEqual(result["page"][125:144], bytes(19))
        result = self.read(self.frame(modification_log=b"\x03\x02new1ZZ\0"))
        self.assertEqual(result["cleared_heap_numbers"], [])
        self.assertEqual(result["records"][1]["raw"][:4], b"new1")

    def test_resize_moves_transaction(self):
        params = dict(slots=(126,), records=1, heap_top=142,
                      descriptor=bytes([1, 27, 1]), stream=bytes([3])+b"key")
        result = self.read(self.frame(**params, modification_log=bytes([2, 1])+b"x\0"))
        self.assertEqual(result["records"][0]["raw"], b"x"+(101).to_bytes(6,"big")+bytes([1])*7)
        self.assertEqual(result["page"][120], 1)
        result = self.read(self.frame(**params, modification_log=b"\x02\x01x\x02\x03abc\0"))
        self.assertEqual(result["records"][0]["raw"][:3], b"abc")

    def test_null_changes(self):
        params = dict(slots=(127,), records=1, heap_top=145,
                      descriptor=bytes([9, 27, 0, 1]), stream=bytes([1, 0])+b"key1X")
        result = self.read(self.frame(**params, modification_log=b"\x02\x01key2\0"))
        self.assertEqual(len(result["records"][0]["raw"]), 17)
        self.assertEqual(result["page"][121], 1)
        result = self.read(self.frame(**params, modification_log=b"\x02\x01key2\x02\0\x01key3Z\0"))
        self.assertEqual(result["records"][0]["raw"][-1:], b"Z")

    def test_resize_cannot_cross_neighbor(self):
        from mysqlrec.innodb import InnoDBError
        raw = self.frame(slots=(126, 148), records=2, heap_top=164,
                         descriptor=bytes([1,27,1]), stream=b"\x03key\x03two",
                         modification_log=b"\x02\x04oops\0")
        with self.assertRaises(InnoDBError):
            self.read(raw)

    def test_variable_append(self):
        result = self.read(self.frame(slots=(126, 148), records=2, heap_top=165,
            stream=b"\x03key", descriptor=bytes([1,27,1]), modification_log=b"\x04\x04more\0"))
        self.assertEqual(result["inserted_heap_numbers"], [3])
        self.assertEqual(result["records"][1]["raw"][:4], b"more")

    def test_nullable_append(self):
        result = self.read(self.frame(slots=(126, 150), records=2, heap_top=168,
            stream=b"", descriptor=bytes([9,27,0,1]),
            modification_log=b"\x02\x01key1\x04\x00\x01key2Z\0"))
        self.assertEqual(result["inserted_heap_numbers"], [2,3])
        self.assertEqual(result["records"][1]["raw"][-1:], b"Z")

    def test_bad_append(self):
        from mysqlrec.innodb import InnoDBError
        with self.assertRaises(InnoDBError):
            self.read(self.frame(slots=(126,), records=1, heap_top=142,
                stream=b"", descriptor=bytes([1,27,1]), modification_log=b"\x02\x04more\0"))

    def test_binary_json_cli(self):
        import contextlib, io, tempfile, json
        from pathlib import Path
        from cli.commands import CliRunner
        from test_mysql_lob_checked import CheckedLobReaderTests

        def scan(value, external=False, kind="json", chunks=None):
            if external:
                fixture = CheckedLobReaderTests()
                root, page, ref = fixture.shared(chunks) if chunks else fixture.shared()
                prefix = bytes(5120)+root+page
                leaf = bytearray(self.frame(slots=(127,), records=1, heap_top=166,
                    descriptor=bytes([9,27,127,1]), stream=bytes([22,192])+b"key1"+value))
                leaf[-35:-15] = ref
                spec = "id:int4!,v:json!"
            else:
                prefix = bytes(7168)
                leaf = self.frame(slots=(127,), records=1, heap_top=144+len(value),
                    descriptor=bytes([9,27,0,1]), stream=bytes([len(value),0,128,0,0,7])+value)
                spec = "id:int4!,v:" + kind
            with tempfile.TemporaryDirectory() as tmp:
                src = Path(tmp)/"json.ibd"
                src.write_bytes(prefix+leaf)
                buf = io.StringIO()
                with contextlib.redirect_stdout(buf):
                    code = CliRunner(["mysql-recover","recover",str(src),"PAGEZIP=1",
                        "PAGESIZE=1024","INDEX_ID=1234","SPACE_ID=0","BLOB=1",
                        "COLS="+spec]).run()
                self.assertEqual(src.read_bytes(),prefix+leaf)
                row, summary = map(json.loads,buf.getvalue().splitlines())
                self.assertEqual(summary["errors"],int(code != 0))
                return code, row

        with self.subTest(kind="varbinary"):
            rc, row = scan(bytes.fromhex("ff0001"), kind="varbinary(3)")
            self.assertEqual(rc, 0, row)
            self.assertEqual(row["values"]["v"], "ff0001")
        date = (((2024*13+2)<<22) + (29<<17)) << 24
        clock = ((12<<12 | 34<<6 | 56)<<24) + 789
        for tag, payload, expected in [
                (246, bytes.fromhex("05027ff3e1"), "-12.30"),
                (10, struct.pack("<q", date), "2024-02-29"),
                (11, struct.pack("<q", -clock), "-12:34:56.000789"),
                (12, struct.pack("<q", date+clock), "2024-02-29 12:34:56.000789"),
                (7, struct.pack("<q", date+clock), "2024-02-29 12:34:56.000789")]:
            with self.subTest(tag=tag):
                opaque = bytes([15,tag,len(payload)])+payload
                rc, row = scan(opaque)
                self.assertEqual(rc, 0, row)
                self.assertEqual(row["values"]["v"], {
                    "_mysql_type":tag, "_opaque":payload.hex(), "_decoded":expected})
                wrapped = bytes.fromhex("02 0100")+struct.pack("<H", 6+len(opaque))+bytes([15,7,0])+opaque[1:]
                rc, row = scan(wrapped)
                self.assertEqual(row["values"]["v"][0]["_decoded"], expected)

        suffix = bytes([8]) + struct.pack("<q", date+clock)
        rc, row = scan(bytes([15,12]), True, chunks=(suffix[:3], suffix[3:6], suffix[6:]))
        self.assertEqual(rc, 0, row)
        self.assertEqual(row["values"]["v"]["_decoded"], "2024-02-29 12:34:56.000789")
        self.assertEqual(row["lobs"][0]["length"], 11)
        array = bytes.fromhex("02 0100 0700 05 ffff")
        large = bytes([1])+struct.pack("<IIIHBi",1,20,19,1,7,-123456)+b"k"
        nested = bytes.fromhex("00 0100 1300 0b00 0100 02 0c00 61")+array[1:]
        moved = bytes.fromhex("02 0200 0e00 0c 0c00 0c 0a00 0162 0161")
        for data, expected in (
                (array,[-1]), (large,{"k":-123456}), (nested,{"a":[-1]}),
                (moved,["a","b"]), (bytes.fromhex("0c03e4b8ad"),"中"),
                (bytes.fromhex("0ff602ff00"),{"_mysql_type":246,"_opaque":"ff00"}),
                (bytes.fromhex("03 01000000 0d000000 08 ffffffff"),[4294967295])):
            rc,row = scan(data)
            self.assertEqual(rc,0,row)
            self.assertEqual(row["values"]["v"],expected)
        self.assertEqual(scan(bytes([4,0]))[1]["json_null_columns"],["v"])
        rc,row = scan(bytes([12,12]),True)
        self.assertEqual(rc,0,row)
        self.assertEqual(row["values"]["v"],"onemiddleend")
        for damage in (array[:-1], bytes([4,3]), bytes([12,2,65]), moved[:-1],
                       bytes.fromhex("02 0100 0700 02 0000"), array+b"x"):
            rc,row = scan(damage)
            self.assertNotEqual(rc,0)
            self.assertEqual(row["partial_values"],{"id":7})
            self.assertEqual(row["invalid_json_hex"]["v"],damage.hex())
            self.assertNotIn("values",row)

    def test_json_varint(self):
        from mysqlrec.decoders import decode_json
        self.assertEqual(decode_json(bytes([12,128,1])+b"x"*128,strict=True),"x"*128)
        for bad in (bytes([12,128]), bytes([12,1,255]), bytes([11])+struct.pack("<d",float("nan"))):
            with self.assertRaises(ValueError):
                decode_json(bad,strict=True)

    def test_sparse_cli(self):
        import contextlib, io, tempfile, json, hashlib
        from pathlib import Path
        from cli.commands import CliRunner
        from test_mysql_lob_checked import CheckedLobReaderTests
        root,page,ref = CheckedLobReaderTests().shared()
        page[290] ^= 1
        leaf = bytearray(self.frame(slots=(127,), records=1, heap_top=166,
                         descriptor=bytes([9,27,127,1]),stream=bytes([22,192])+b"key1AB"))
        leaf[-35:-15] = ref
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"sample.ibd"
            image = bytes(5120)+root+page+leaf
            path.write_bytes(image)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                code = CliRunner(["mysql-recover","recover",str(path),"PAGEZIP=1",
                    "PAGESIZE=1024","INDEX_ID=1234","SPACE_ID=0","BLOB=1",
                    "COLS=id:int4!,v:blob!"]).run()
            self.assertNotEqual(code,0)
            row, summary = map(json.loads,buf.getvalue().splitlines())
            self.assertNotIn("values",row)
            lob = row["lobs"][0]
            self.assertEqual([p["offset"] for p in lob["pieces"]],[2,5,11])
            self.assertEqual(lob["pieces"][0]["hex"],b"one".hex())
            self.assertIn("gap",lob["pieces"][1])
            self.assertNotIn("hex",lob["pieces"][1])
            self.assertEqual(lob["pieces"][2]["sha256"],hashlib.sha256(b"end").hexdigest())
            self.assertEqual(lob["pieces"][2]["pages"],[6])
            self.assertEqual(summary["zlob_missing_bytes"],6)
            self.assertEqual(summary["zlob_salvaged_bytes"],6)
            self.assertEqual(path.read_bytes(),image)

    def test_fragment_cli(self):
        import contextlib, io, tempfile, json
        from pathlib import Path
        from cli.commands import CliRunner
        from test_mysql_lob_checked import CheckedLobReaderTests
        root, ref = CheckedLobReaderTests().indexed()
        root = root[:1024]
        struct.pack_into(">I",root,34,0)
        struct.pack_into(">IH",root,184,6,0)
        struct.pack_into(">I",root,54,0)
        page = bytearray(1024)
        page[25] = 27
        struct.pack_into(">I",page,4,6)
        struct.pack_into(">HH",page,1012,200,1)
        struct.pack_into(">HH",page,204,22,0)
        page[208:222] = root[900:914]
        leaf = bytearray(self.frame(slots=(127,), records=1, heap_top=166,
                         descriptor=bytes([9,27,127,1]),stream=bytes([22,192])+b"key1AB"))
        leaf[-35:-15] = bytes(4)+ref[4:]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"sample.ibd"
            image = bytes(5120)+root+page+leaf
            path.write_bytes(image)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                code = CliRunner(["mysql-recover","recover",str(path),"PAGEZIP=1",
                    "PAGESIZE=1024","INDEX_ID=1234","SPACE_ID=0","BLOB=1",
                    "COLS=id:int4!,v:blob!"]).run()
            self.assertEqual(code,0,buf.getvalue())
            row = json.loads(buf.getvalue().splitlines()[0])
            self.assertEqual(row["lobs"][0]["pages"][-1]["fragment"],0)
            self.assertEqual(row["values"]["v"],"ABsample")
            self.assertEqual(path.read_bytes(),image)

    def test_lob_cli_evidence(self):
        import contextlib, io, tempfile, json, hashlib
        from pathlib import Path
        from cli.commands import CliRunner
        leaf = bytearray(self.frame(slots=(127,), records=1, heap_top=166,
                         descriptor=bytes([9,27,127,1]),
                         stream=bytes([22,192])+b"key1AB"))
        leaf[-35:-15] = struct.pack(">IIIQ",0,1,12,5)
        blob = bytearray(1024)
        struct.pack_into(">I",blob,4,1)
        struct.pack_into(">I",blob,12,0xffffffff)
        blob[25] = 11
        packed = zlib.compress(b"hello")
        blob[38:38+len(packed)] = packed
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"sample.ibd"
            for valid in (True, False):
                image = bytes(1024)+(blob if valid else bytes(1024))+bytes(5120)+leaf
                path.write_bytes(image)
                buf = io.StringIO()
                with contextlib.redirect_stdout(buf):
                    code = CliRunner(["mysql-recover","recover",str(path),"PAGEZIP=1",
                        "PAGESIZE=1024","INDEX_ID=1234","SPACE_ID=0","BLOB=1",
                        "COLS=id:int4!,v:blob!"]).run()
                row, summary = map(json.loads,buf.getvalue().splitlines())
                self.assertEqual(path.read_bytes(),image)
                info = row["lobs"][0]
                self.assertEqual(info["prefix_hex"],"4142")
                if valid:
                    self.assertEqual(code,0,row)
                    self.assertEqual(info["sha256"],hashlib.sha256(b"ABhello").hexdigest())
                    self.assertEqual(info["pages"][0]["sha256"],hashlib.sha256(blob).hexdigest())
                    self.assertEqual(summary["lob_resolved"],1)
                else:
                    self.assertNotEqual(code,0)
                    self.assertNotIn("values",row)
                    self.assertIn("id",row["partial_values"])
                    self.assertIn("v",row["missing_columns"])
                    self.assertEqual(summary["lob_failed"],1)

    def test_zip_evidence_cli(self):
        import contextlib, io, tempfile, json
        from pathlib import Path
        from cli.commands import CliRunner
        frame = self.frame(slots=(127,), records=1, heap_top=147,
                           descriptor=bytes([9,27,0,1]),
                           stream=bytes([3,0,128,0,0,7])+b"abc")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"sample.ibd"
            original = bytes(1024*7)+frame
            path.write_bytes(original)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                code = CliRunner(["mysql-recover","recover",str(path),"PAGEZIP=1",
                    "PAGESIZE=1024","INDEX_ID=1234","SPACE_ID=0",
                    "COLS=id:int4!,name:varchar(20)"]).run()
            self.assertEqual(code,0,buf.getvalue())
            row, summary = map(json.loads,buf.getvalue().splitlines())
            self.assertEqual(row["values"], {"id":7,"name":"abc"})
            self.assertEqual(summary["candidates"],1)
            self.assertEqual(path.read_bytes(),original)

    def test_zip_evidence_damage(self):
        from mysqlrec.innodb import InnodbScanner, parse_columns
        scanner = InnodbScanner.from_bytes(self.frame()+bytes(1024*6)+self.frame()+b"x",1024)
        cols = parse_columns("id:int4!,v:int2!")
        rows = list(scanner.iter_zip_evidence(1234,0,cols))
        self.assertEqual(rows[0]["error"],"page_identity")
        self.assertIn("values",rows[1])
        self.assertEqual(rows[2]["error"],"partial_physical_page")
        self.assertEqual(len(list(scanner.iter_zip_evidence(1234,0,cols,include_deleted=True))),4)
        wrong = list(scanner.iter_zip_evidence(1234,0,parse_columns("id:int8!")))
        self.assertIn("error",wrong[1])
        self.assertNotIn("values",wrong[1])

    def test_zlob_reconstruction_cli(self):
        import contextlib, hashlib, io, json, tempfile
        from pathlib import Path
        from cli.commands import CliRunner
        from test_mysql_lob_checked import CheckedLobReaderTests
        def digest(data):
            return hashlib.sha256(data).hexdigest()
        def torn(data, offset):
            copy = bytearray(data)
            copy[offset] ^= 1
            return bytes(copy)
        for mode in ("sectors", "vote", "xor", "spans", "revision", "size", "wrong_hash",
                     "word_swap", "byte_lanes", "byte_rotate", "zero_span", "single_bit", "torn_join"):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as tmp:
                root, page, ref = CheckedLobReaderTests().shared()
                leaf = bytearray(self.frame(slots=(127,),records=1,heap_top=166,
                    descriptor=bytes([9,27,127,1]),stream=bytes([22,192])+b"key1AB"))
                leaf[-35:-15] = ref
                pages = [bytes(1024)]*5 + [root, torn(page,290), leaf]
                target = dict(page=6, sha256=digest(page))
                if mode == "word_swap":
                    pages[6] = bytearray(page)
                    pages[6][::2], pages[6][1::2] = page[1::2], page[::2]
                elif mode == "byte_lanes":
                    pages[6] = page[::2]+page[1::2]
                elif mode == "byte_rotate":
                    pages[6] = page[6:]+page[:6]
                elif mode == "zero_span":
                    pages[6] = page[:512]+bytes([255])*256+page[768:]
                elif mode == "single_bit":
                    pages[6] = torn(page,294)
                elif mode == "torn_join":
                    pages[6] = page[:297]+bytes([255])*23+page[320:]
                    pages.append(page[:280]+bytes([254])*17+page[297:])
                    target.update(copies=[8])
                elif mode in ("sectors","wrong_hash"):
                    pages.append(torn(page,800))
                    target.update(copies=[8])
                    if mode == "wrong_hash":
                        target["sha256"] = "0"*64
                elif mode == "vote":
                    pages.extend([torn(page,292), torn(page,294)])
                    target.update(copies=[8,9])
                elif mode == "xor":
                    pages.append(bytes(a^b for a,b in zip(root,page)))
                    target.update(xor_pages=[5,8])
                elif mode == "spans":
                    pages.append(bytes(17)+page[200:400]+bytes(807))
                    target.update(spans=[[6,0,200],[8,17,200],[6,400,624]])
                else:
                    pages[6] = page
                    struct.pack_into(">I",root,264 if mode=="revision" else 256,0)
                manifest = dict(page_size=1024,space_id=0,index_id=1234,
                    pages=[dict(page=7,records=1,sha256=digest(leaf))],
                    lob_pages=[dict(page=5,sha256=digest(root)),target])
                src, mf, dest = (Path(tmp)/name for name in ("db.ibd","mf.json","out"))
                image = b"".join(pages)
                src.write_bytes(image)
                mf.write_text(json.dumps(manifest))
                buf = io.StringIO()
                with contextlib.redirect_stdout(buf):
                    rc = CliRunner(["mysql-recover","recover",str(src),"PAGEZIP=1",
                        "PAGESIZE=1024","INDEX_ID=1234","SPACE_ID=0","BLOB=1",
                        "COLS=id:int4!,v:blob!","LEAF_MANIFEST="+str(mf),"LOB_DIR="+str(dest)]).run()
                self.assertEqual(src.read_bytes(),image)
                row, stats = map(json.loads,buf.getvalue().splitlines())
                lob = row["lobs"][0]
                if mode in ("revision","size","wrong_hash"):
                    self.assertNotEqual(rc,0)
                    self.assertFalse(list(dest.glob("*.bin")))
                    if mode != "wrong_hash":
                        self.assertEqual([(p["offset"],(dest/p["file"]).read_bytes())
                            for p in lob["exports"]],[(0,b"ABone"),(11,b"end")])
                        self.assertEqual(stats["zlob_retry"]["5"][0]["range"],[5,11])
                else:
                    self.assertEqual(rc,0)
                    self.assertEqual(lob["pages"][1]["repair"]["method"],mode)
                    self.assertEqual(next(dest.glob("*.bin")).read_bytes(),b"ABonemiddleend")
                    self.assertEqual(stats["verified_lob_pages"],2)

    def test_zlob_link_repairs_cli(self):
        import contextlib
        import hashlib
        import io
        import json
        import tempfile
        from pathlib import Path

        from cli.commands import CliRunner
        from mysqlrec.lob import PT_ZLOB_DATA, PT_ZLOB_FRAG
        from test_mysql_lob_checked import CheckedLobReaderTests

        scenarios = (
            ("first_locator", 5, ((4, b"\x99"*4), (24, b"\x00\x00"),
                                  (34, b"\x99"*4), (40, b"\x99"*4))),
            ("first_payload_length", 5, ((54, b"\x00"*4),)),
            ("data_payload_length", 6, ((39, b"\x00"*4),)),
            ("data_end_link", 6, ((12, b"\x00"*4),)),
            ("fragment_suffix_extent", 8, ((204, b"\x00"*2),)),
            ("index_logical_length", 5, ((190, b"\x00"*4),)),
            ("chain_identity", 6, ((4, b"\x99"*4), (24, b"\x00\x00"), (34, b"\x99"*4))),
            ("data_next_link", 6, ((12, b"\x00"*4),)),
            ("data_intermediate_length", 6, ((39, b"\x00"*4),)),
            ("fragment_slot_header", 8, ((204, b"\x00\x00\xff\xff"),)),
        )
        for method, target, overwrites in scenarios:
            for verified in (False, True):
                with self.subTest(method=method, verified=verified), tempfile.TemporaryDirectory() as tmp:
                    root, _ = CheckedLobReaderTests().indexed()
                    root = root[:1024]
                    struct.pack_into(">I", root, 34, 0)
                    packed = zlib.compress(b"sample")
                    pages = [bytes(1024)]*5 + [root, bytes(1024)]
                    uses_fragment = target == 8 or method in ("data_next_link", "data_intermediate_length")
                    if target != 5:
                        root[900:900+len(packed)] = bytes(len(packed))
                        struct.pack_into(">I", root, 54, 0)
                        struct.pack_into(">I", root, 184, 6)
                        data = bytearray(1024)
                        pages[6] = data
                        data[25] = PT_ZLOB_DATA
                        split = 5 if uses_fragment else len(packed)
                        for offset, value in ((4, 6), (12, 8 if uses_fragment else 0xffffffff),
                                              (39, split)):
                            struct.pack_into(">I", data, offset, value)
                        data[49:49+split] = packed[:split]
                    leaf = bytearray(self.frame(
                        slots=(127,), records=1, heap_top=166, descriptor=bytes([9, 27, 127, 1]),
                        stream=bytes([22, 192])+b"key1AB"))
                    leaf[-35:-15] = struct.pack(">IIIQ", 0, 5, 1, 6)
                    pages.append(leaf)
                    lob_pages = [5] if target == 5 else [5, 6]
                    if uses_fragment:
                        struct.pack_into(">H", root, 188, 0)
                        frag = bytearray(1024)
                        frag[25] = PT_ZLOB_FRAG
                        struct.pack_into(">I", frag, 4, 8)
                        struct.pack_into(">HH", frag, 1012, 200, 1)
                        struct.pack_into(">HH", frag, 204, 8+len(packed)-split, 0)
                        frag[208:208+len(packed)-split] = packed[split:]
                        pages.append(frag)
                        lob_pages.append(8)
                    manifest = dict(
                        page_size=1024, space_id=0, index_id=1234,
                        pages=[dict(page=7, records=1, sha256=hashlib.sha256(leaf).hexdigest())],
                        lob_pages=[dict(page=n, sha256=hashlib.sha256(pages[n]).hexdigest())
                                   for n in lob_pages],
                    )
                    if not verified:
                        for entry in manifest["lob_pages"]:
                            if entry["page"] == target:
                                entry["sha256"] = "0"*64
                    for offset, replacement in overwrites:
                        pages[target][offset:offset+len(replacement)] = replacement
                    src, mf, dest = (Path(tmp)/name for name in ("db.ibd", "mf.json", "out"))
                    image = b"".join(pages)
                    src.write_bytes(image)
                    mf.write_text(json.dumps(manifest))
                    output = io.StringIO()
                    with contextlib.redirect_stdout(output):
                        rc = CliRunner(["mysql-recover", "recover", str(src), "PAGEZIP=1",
                            "PAGESIZE=1024", "INDEX_ID=1234", "SPACE_ID=0", "BLOB=1",
                            "COLS=id:int4!,v:blob!", "LEAF_MANIFEST="+str(mf),
                            "LOB_DIR="+str(dest)]).run()
                    self.assertEqual(src.read_bytes(), image)
                    row, stats = map(json.loads, output.getvalue().splitlines())
                    files = list(dest.glob("*.bin"))
                    if verified:
                        self.assertEqual(rc, 0, row)
                        page = next(p for p in row["lobs"][0]["pages"] if p["page"] == target)
                        self.assertEqual(page["repair"]["method"], method)
                        self.assertEqual(stats["verified_lob_pages"], len(lob_pages))
                        self.assertEqual([path.read_bytes() for path in files], [b"ABsample"])
                    else:
                        self.assertNotEqual(rc, 0)
                        self.assertNotIn("values", row)
                        self.assertEqual(files, [])

    def test_zlob_export(self):
        import contextlib, io, json, tempfile
        from pathlib import Path
        from cli.commands import CliRunner
        from test_mysql_lob_checked import CheckedLobReaderTests
        root, page, ref = CheckedLobReaderTests().shared()
        leaf = bytearray(self.frame(slots=(127,), records=1, heap_top=166,
                         descriptor=bytes([9,27,127,1]),stream=bytes([22,192])+b"key1AB"))
        leaf[-35:-15] = ref
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp)/"mix.ibd"
            def run(name):
                dest = Path(tmp)/name
                image = bytes(5120)+root+page+leaf
                src.write_bytes(image)
                buf = io.StringIO()
                with contextlib.redirect_stdout(buf):
                    code = CliRunner(["mysql-recover","recover",str(src),"PAGEZIP=1",
                        "PAGESIZE=1024","INDEX_ID=1234","SPACE_ID=0","BLOB=1",
                        "COLS=id:int4!,v:blob!","START_PAGE=7","LOB_DIR="+str(dest)]).run()
                self.assertEqual(src.read_bytes(), image)
                return code,buf.getvalue(),dest
            rc,out,dest = run("good")
            self.assertEqual(rc,0,out)
            self.assertEqual(next(dest.glob("*.bin")).read_bytes(),b"ABonemiddleend")
            self.assertNotEqual(run("good")[0],0)
            struct.pack_into(">H",page,1010,65535)
            rc,out,dest = run("bad")
            self.assertNotEqual(rc,0,out)
            row,stats = map(json.loads,out.splitlines())
            lob = row["lobs"][0]
            self.assertEqual([(p["offset"],(dest/p["file"]).read_bytes())
                              for p in lob["exports"]],[(0,b"ABone"),(11,b"end")])
            self.assertEqual(stats["zlob_retry"]["6"][0]["range"],[5,11])
            self.assertFalse(list(dest.glob("*.bin")))

    def zip_scalar_cli(self, kind, value, damaged=False):
        import contextlib, io, json, tempfile
        from pathlib import Path
        from cli.commands import CliRunner
        payload = value + b"\x80\x2a"
        frame = self.frame(slots=(125,), records=1, heap_top=142+len(payload),
                           descriptor=bytes([9, 27+2*len(payload), 1]),
                           stream=b"\x80\0\0\x07"+payload)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"scalar.ibd"
            path.write_bytes(bytes(7168)+frame)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = CliRunner(["mysql-recover", "recover", str(path), "PAGEZIP=1",
                                "PAGESIZE=1024", "INDEX_ID=1234", "SPACE_ID=0",
                                f"COLS=id:int4!,v:{kind}!,tail:int2!"]).run()
            self.assertEqual(path.read_bytes(), bytes(7168)+frame)
            row, stats = map(json.loads, buf.getvalue().splitlines())
            self.assertEqual(bool(rc), damaged, row)
            self.assertEqual(stats["errors"], int(damaged))
            if damaged:
                self.assertEqual(row["partial_values"], {"id":7, "tail":42})
                self.assertEqual(row["invalid_scalar_hex"], {"v":value.hex()})
                self.assertIn("v", row["missing_columns"])
                self.assertEqual(stats["failed_ranges"], [[7,8]])
            else:
                self.assertEqual(row["values"]["tail"], 42)
                return row["values"]["v"]

    def test_packed_domains(self):
        for kind, raw, expected in [
                ("enum(Red,Green,蓝)", b"\x02", "Green"),
                ("set(A,B,C,D,E,F,G,H,I)", bytes.fromhex("0101"), "A,I"),
                ("set("+",".join(map(str,range(33)))+")", (1<<32).to_bytes(8,"big"), "32"),
                ("binary(3)", bytes.fromhex("ff0100"), "ff0100")]:
            with self.subTest(kind=kind):
                self.assertEqual(self.zip_scalar_cli(kind, raw), expected)
        for kind, raw in [("enum(A,B)", b"\x03"), ("set(A,B)", b"\x04"),
                          ("bit(3)", b"\x08")]:
            with self.subTest(damaged=kind):
                self.zip_scalar_cli(kind, raw, True)

    def test_sql_widths_and_legacy_values(self):
        for kind, raw, expected in [
            ("bigint unsigned", b"\xff"*8, 2**64-1),
            ("mediumint(8) unsigned zerofill", b"\xff"*3, 16777215),
            ("tinyint(1) zerofill", b"\xfe", 254),
            ("smallint(5)", bytes.fromhex("7fff"), -1),
            ("int(11)", bytes.fromhex("80000011"), 17),
            ("integer(2)", bytes.fromhex("8000000a"), 10),
            ("int(2)", bytes.fromhex("800a"), 10),
            ("float(24)", struct.pack("<f", 1.25), 1.25),
            ("datetime_old", (2**63).to_bytes(8,"big"), "0000-00-00 00:00:00"),
            ("float(53)", struct.pack("<d", 1.25), 1.25),
            ("time_old", (2**23-123456).to_bytes(3,"big"), "-12:34:56"),
            ("datetime_old", (2**63+20240229123456).to_bytes(8,"big"), "2024-02-29 12:34:56"),
        ]:
            with self.subTest(kind=kind):
                self.assertEqual(self.zip_scalar_cli(kind, raw), expected)

    def test_legacy_invalid_neighbors(self):
        self.zip_scalar_cli("time_old", (2**23+126099).to_bytes(3,"big"), True)
        self.zip_scalar_cli("datetime_old", (2**63+20241301000000).to_bytes(8,"big"), True)

    def test_scalar_cli(self):
        dt = (1<<39) + ((2024*13+2)<<22) + (29<<17) + (12<<12)
        for kind, raw, expected in [
            ("date", b"\x80\0\0", "0000-00-00"),
            ("date", (0x800000+(2024<<9)+32).to_bytes(3,"big"), "2024-01-00"),
            ("year", b"\0", 0),
            ("datetime2(3)", dt.to_bytes(5,"big")+b"\0\x0a", "2024-02-29 12:00:00.001"),
            ("datetime", (1<<39).to_bytes(5,"big"), "0000-00-00 00:00:00"),
            ("time", (0x800000-4096).to_bytes(3,"big"), "-01:00:00"),
            ("time2(3)",
             ((1<<39)-10).to_bytes(5,"big"), "-00:00:00.001"),
            ("timestamp2(1)", bytes(5), "0000-00-00 00:00:00.0"),
            ("decimal(5,2)", bytes.fromhex("7ff3e1"), "-12.30"),
        ]:
            with self.subTest(kind=kind, raw=raw):
                self.assertEqual(self.zip_scalar_cli(kind, raw), expected)

    def test_bad_scalar_cli(self):
        for kind, raw in [("date", b"\x80\x01\xff"), ("time", b"\x80\0\x3f"),
                          ("datetime", bytes(5)), ("timestamp(3)", b"\0\0\0\1\0\1"),
                          ("timestamp", b"\x80\0\0\0"),
                          ("decimal(5,2)", bytes.fromhex("800164")),
                          ("decimal(9,0)", bytes.fromhex("bb9aca00")),
                          ("float", bytes.fromhex("0000807f"))]:
            with self.subTest(kind=kind):
                self.zip_scalar_cli(kind, raw, True)

    def test_interval_cli(self):
        import contextlib, io, tempfile, json
        from pathlib import Path
        from cli.commands import CliRunner
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"partial.ibd"
            path.write_bytes(self.frame()*8+b"x")
            def scan(*args):
                buf = io.StringIO()
                with contextlib.redirect_stdout(buf):
                    rc = CliRunner(["mysql-recover","recover",str(path),"PAGEZIP=1",
                        "PAGESIZE=1024","INDEX_ID=1234","SPACE_ID=0",
                        "COLS=id:int4!,v:int2!",*args]).run()
                return rc, buf.getvalue()
            rc, out = scan("START_PAGE=7","STOP_PAGE=8")
            self.assertEqual(rc,0,out)
            summary = json.loads(out.splitlines()[-1])
            self.assertEqual(summary["next_page"],8)
            self.assertEqual(summary["skipped_deleted"],1)
            rc, out = scan()
            self.assertNotEqual(rc,0)
            self.assertEqual(json.loads(out.splitlines()[-1])["failed_ranges"],[[0,7],[8,9]])
            self.assertNotEqual(scan("STOP_PAGE=10")[0],0)

    def test_strict_text(self):
        from mysqlrec.innodb import InnodbScanner, parse_columns
        def scan(value, width, codec):
            frame = self.frame(slots=(127,),records=1,heap_top=144+len(value),
                descriptor=bytes([9,27,0,1]),stream=bytes([len(value),0,128,0,0,7])+value)
            scanner = InnodbScanner.from_bytes(bytes(7168)+frame,1024)
            return next(scanner.iter_zip_evidence(1234,0,
                parse_columns(f"id:int4!,v:varchar({width})"),text_codec=codec))
        self.assertIn("error",scan(b"abc",1,"utf-8"))
        damaged = scan(b"\xff",1,"utf-8")
        self.assertIn("error", damaged)
        self.assertEqual(damaged["partial_values"], {"id": 7})
        self.assertEqual(damaged["invalid_scalar_hex"], {"v": "ff"})
        self.assertEqual(scan("中".encode("gbk"),2,"gbk")["values"]["v"],"中")
        self.assertEqual(scan(b"\xff",1,"binary")["values"]["v"],"ff")

    def test_manifest_external_cli(self):
        import json, tempfile, contextlib, io, hashlib
        from pathlib import Path
        from cli.commands import CliRunner
        leaf = bytearray(self.frame(slots=(127,), records=1, heap_top=166,
                         descriptor=bytes([9,27,127,1]),stream=bytes([22,192])+b"key1AB"))
        leaf[-35:-15] = struct.pack(">IIIQ",0,1,12,5)
        def blob(data):
            raw = bytearray(1024)
            struct.pack_into(">I",raw,4,1)
            struct.pack_into(">I",raw,12,0xffffffff)
            raw[25] = 11
            packed = zlib.compress(data)
            raw[38:38+len(packed)] = packed
            return raw
        good = blob(b"hello")
        other = blob(b"wrong")
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp)/"mix.ibd"
            mf = Path(tmp)/"trusted.json"
            def scan(entries, torn=False):
                image = bytes(1024)+other+good+leaf+bytes(3072)+(bytes(1024) if torn else leaf)
                src.write_bytes(image)
                entry = dict(page=7, records=1, sha256=hashlib.sha256(leaf).hexdigest(),copies=[3])
                mf.write_text(json.dumps(dict(index_id=1234,space_id=0,page_size=1024,
                                               pages=[entry],lob_pages=entries)))
                buf = io.StringIO()
                with contextlib.redirect_stdout(buf):
                    code = CliRunner(["mysql-recover","recover",str(src),"PAGEZIP=1",
                        "PAGESIZE=1024","INDEX_ID=1234","SPACE_ID=0","BLOB=1",
                        "COLS=id:int4!,v:blob!","LEAF_MANIFEST="+str(mf)]).run()
                self.assertEqual(src.read_bytes(), image)
                return code, buf.getvalue()
            item = dict(page=1,sha256=hashlib.sha256(good).hexdigest())
            for entries in ([item],[]):
                rc, out = scan(entries)
                self.assertNotEqual(rc,0,out)
                row, stats = map(json.loads,out.splitlines())
                self.assertNotIn("values",row)
                self.assertIn("id",row["partial_values"])
                self.assertEqual(stats["failed_lob_pages"],[1])
            rc,out = scan([dict(item,copies=[2])],True)
            self.assertEqual(rc,0,out)
            row, stats = map(json.loads,out.splitlines())
            self.assertEqual(row["values"]["v"],"ABhello")
            self.assertEqual(row["source_page"],3)
            self.assertEqual(row["lobs"][0]["pages"][0]["source_page"],2)
            self.assertEqual(stats["lob_fallbacks"],1)
            self.assertEqual(stats["leaf_fallbacks"],1)
            self.assertEqual(stats["verified_lob_pages"],1)
            for bad in ([item,item],[dict(item,copies=[3])],[dict(item,copies=[True])]):
                self.assertNotEqual(scan(bad)[0],0)

    def test_leaf_read_once(self):
        import hashlib
        from mysqlrec.innodb import InnodbScanner,parse_columns
        frame = self.frame()
        scanner = InnodbScanner.from_bytes(bytes(7168)+frame,1024)
        calls = []
        def page(n):
            calls.append(n)
            return frame if len(calls)==1 else bytes(1024)
        scanner.page = page
        mf = dict(index_id=1234,space_id=0,page_size=1024,
                  pages=[dict(page=7,records=2,sha256=hashlib.sha256(frame).hexdigest())])
        rows = list(scanner.iter_zip_evidence(1234,0,parse_columns("id:int4!,v:int2!"),manifest=mf))
        self.assertEqual(calls,[7])
        self.assertIn("values",rows[0])

    def test_manifest_cli(self):
        import json, tempfile, contextlib, io, hashlib
        from pathlib import Path
        from cli.commands import CliRunner
        with tempfile.TemporaryDirectory() as folder:
            src = Path(folder)/"data.ibd"
            mf = Path(folder)/"leaves.json"
            frame = self.frame()
            src.write_bytes(bytes(7168)+frame)
            entry = dict(page=7, records=2, sha256=hashlib.sha256(frame).hexdigest())
            def run(entries):
                mf.write_text(json.dumps(dict(index_id=1234,space_id=0,page_size=1024,pages=entries)))
                buf = io.StringIO()
                with contextlib.redirect_stdout(buf):
                    code = CliRunner(["mysql-recover","recover",str(src),"PAGEZIP=1",
                        "PAGESIZE=1024","INDEX_ID=1234","SPACE_ID=0","COLS=id:int4!,v:int2!",
                        "LEAF_MANIFEST="+str(mf)]).run()
                return code,buf.getvalue()
            code,out = run([entry])
            self.assertEqual(code,0,out)
            self.assertEqual(json.loads(out.splitlines()[-1])["verified_pages"],1)
            self.assertNotEqual(run([entry,entry])[0],0)
            for change,reason in [({"page":9},"missing_or_short_leaf"),
                    ({"records":1},"leaf_record_count_mismatch"),
                    ({"sha256":"0"*64},"leaf_digest_mismatch")]:
                code,out = run([dict(entry,**change)])
                self.assertNotEqual(code,0)
                self.assertEqual(json.loads(out.splitlines()[0])["error"],reason)
                self.assertNotIn('"values"',out)

    def test_joint_leaf_and_zlob_repair_cli(self):
        import contextlib, hashlib, io, json, tempfile
        from pathlib import Path
        from cli.commands import CliRunner
        from test_mysql_lob_checked import CheckedLobReaderTests

        def digest(data):
            return hashlib.sha256(data).hexdigest()

        def damage(raw, position):
            result = bytearray(raw)
            result[position] ^= 1
            return bytes(result)

        root, frag, ref = CheckedLobReaderTests().shared()
        leaf = bytearray(self.frame(slots=(127,), records=1, heap_top=166,
            descriptor=bytes([9,27,127,1]), stream=bytes([22,192])+b"key1AB"))
        leaf[-35:-15] = ref
        corrupt = {
            "index_count": (5, 88, bytes(4)),
            "frag_count": (6, 1014, bytes(2)),
            "slot_ids": (6, 286, b"\xff\xff"),
            "extent": (6, 284, bytes(2)),
            "wrapper": (6, 288, bytes(2)),
            "page_kind": (6, 24, bytes(2)),
        }
        native = ("directory", "links", "fil_page", "adler", "bit_vote", "rotate", *corrupt)
        decoder = zlib.decompressobj()
        decoder.decompress(leaf[94:])
        end = len(leaf) - len(decoder.unused_data)
        layouts = {
            "leaf_identity": [(4, bytes(4)), (24, bytes(2)), (34, b"bad!"), (64, bytes(10))],
            "leaf_directory": [(38, bytes(2)), (42, bytes(2)), (54, bytes(2))],
            "leaf_wrapper": [(94, bytes(2))],
            "leaf_adler": [(end-4, bytes(4))],
            "byte_rotate": [(0, leaf[6:]+leaf[:6])],
            "leaf_dword": [(0, b"".join(leaf[i:i+4][::-1] for i in range(0, len(leaf), 4)))],
        }
        for mode in ("vote", "sectors", "xor", "spans", "runs", "byte_offsets", *native, *layouts):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as folder:
                image = bytearray(bytes(5120)+root+damage(frag,290)+damage(leaf,100))
                entry = dict(page=7, records=1, sha256=digest(leaf))
                target = dict(page=6, sha256=digest(frag))
                if mode in native:
                    image[7168:] = leaf
                    image[6144:7168] = frag
                    if mode in corrupt:
                        number, offset, replacement = corrupt[mode]
                        start = number*1024 + offset
                        image[start:start+len(replacement)] = replacement
                    elif mode == "directory":
                        image[6144+1008:6144+1014] = bytes(6)
                    elif mode == "links":
                        image[5120+142:5120+148] = bytes(6)
                        image[5120+208:5120+214] = bytes(6)
                    elif mode == "fil_page":
                        image[6148:6152] = bytes(4)
                    elif mode == "adler":
                        end = 6144+280+struct.unpack_from(">H",frag,284)[0]
                        image[end-4:end] = bytes(4)
                    elif mode == "bit_vote":
                        image.extend(frag+frag)
                        for n, mask in [(6,1),(8,2),(9,4)]:
                            image[n*1024+290] ^= mask
                        target.update(copies=[8,9])
                    else:
                        image[6144:7168] = frag[512:]+frag[:512]
                elif mode in layouts:
                    image[7168:] = leaf
                    for offset, patch in layouts[mode]:
                        start = 7168 + offset
                        image[start:start+len(patch)] = patch
                elif mode == "vote":
                    image.extend(damage(leaf,102)+damage(leaf,104))
                    entry.update(copies=[8,9])
                elif mode == "sectors":
                    image.extend(damage(leaf,990))
                    entry.update(copies=[8])
                elif mode == "xor":
                    image.extend(bytes(a ^ b for a,b in zip(root,leaf)))
                    entry.update(xor_pages=[5,8])
                elif mode == "spans":
                    image.extend(bytes(12)+leaf[90:110]+bytes(992))
                    entry.update(spans=[[7,0,90],[8,12,20],[7,110,914]])
                elif mode == "runs":
                    image.extend(damage(leaf,105)+damage(frag,302))
                    entry.update(copies=[8])
                    target.update(copies=[9])
                else:
                    image.extend(bytes(37)+leaf+frag)
                    entry.update(byte_offsets=[8229])
                    target.update(byte_offsets=[9253])
                if mode not in ("runs","byte_offsets",*native):
                    image[6144:7168] = frag
                manifest = dict(page_size=1024, space_id=0, index_id=1234, pages=[entry],
                    lob_pages=[dict(page=5, sha256=digest(root)), target])
                src, mf = Path(folder)/"db.ibd", Path(folder)/"manifest.json"
                src.write_bytes(image)
                for valid in (True, False):
                    dest = Path(folder)/str(valid)
                    if not valid:
                        if mode in native:
                            manifest["lob_pages"][int(mode not in ("links", "index_count"))]["sha256"] = "0"*64
                        else:
                            entry["sha256"] = "0"*64
                    mf.write_text(json.dumps(manifest))
                    buf = io.StringIO()
                    with contextlib.redirect_stdout(buf):
                        rc = CliRunner(["mysql-recover","recover",str(src),"PAGEZIP=1",
                            "PAGESIZE=1024","INDEX_ID=1234","SPACE_ID=0","BLOB=1",
                            "COLS=id:int4!,v:blob!","LEAF_MANIFEST="+str(mf),
                            "LOB_DIR="+str(dest)]).run()
                    self.assertEqual(src.read_bytes(),image)
                    if not valid:
                        self.assertNotEqual(rc,0)
                        self.assertNotIn('"values"',buf.getvalue())
                        self.assertFalse(list(dest.glob("*.bin")) if mode in native else list(dest.iterdir()))
                        continue
                    self.assertEqual(rc,0,buf.getvalue())
                    row, stats = map(json.loads,buf.getvalue().splitlines())
                    if mode in native:
                        pages = row["lobs"][0]["pages"]
                        self.assertEqual(pages[int(mode not in ("links", "index_count"))]["repair"]["method"],mode)
                        self.assertEqual(stats["lob_fallbacks"],1)
                        self.assertEqual(next(dest.glob("*.bin")).read_bytes(),b"ABonemiddleend")
                        continue
                    self.assertEqual(stats["leaf_fallbacks"],1)
                    self.assertIsNone(row["source_page"])
                    self.assertEqual(row["leaf_repair"]["method"],mode)
                    self.assertEqual(row["sha256"],digest(leaf))
                    self.assertEqual(stats["verified_lob_pages"],2)
                    if mode in ("runs","byte_offsets"):
                        self.assertEqual(row["lobs"][0]["pages"][1]["repair"]["method"],mode)
                    self.assertEqual(next(dest.glob("*.bin")).read_bytes(),b"ABonemiddleend")

    def test_repair_limits_and_truncation(self):
        import hashlib
        from mysqlrec.innodb import InnodbScanner
        from mysqlrec.innodb import parse_columns
        leaf = self.frame()
        entry = dict(page=7, records=2, sha256=hashlib.sha256(leaf).hexdigest())
        manifest = dict(page_size=1024, space_id=0, index_id=1234, pages=[entry])

        def scan(image):
            scanner = InnodbScanner.from_bytes(image,1024)
            return list(scanner.iter_zip_evidence(1234,0,
                parse_columns("id:int4!,v:int2!"),manifest=manifest))

        entry.update(byte_offsets=[17])
        self.assertEqual(scan(bytes(17)+leaf[:-1])[0]["error"],"missing_or_short_leaf")
        self.assertEqual(scan(bytes(17)+leaf)[0]["sha256"],entry["sha256"])
        for offsets in ([True], [-1], [17]*9):
            entry.update(byte_offsets=offsets)
            with self.assertRaisesRegex(ValueError,"byte offsets"):
                scan(bytes(17)+leaf)
        del entry["byte_offsets"]
        entry.update(copies=[8])
        a, b = bytearray(leaf), bytearray(leaf)
        for i in range(9):
            (a if i%2 else b)[100+i*2] ^= 1
        self.assertEqual(scan(bytes(7168)+a+b)[0]["error"],"leaf_digest_mismatch")
