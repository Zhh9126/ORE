import struct
import unittest

from mysqlrec.lob import LobError, PT_BLOB, PT_ZLOB_FIRST, read_lob_checked


class Scanner:
    def __init__(self, pages):
        self.pages = pages
        self.calls = []

    def page(self, number):
        self.calls.append(number)
        if number not in self.pages:
            raise KeyError(number)
        return self.pages[number]


def blob_page(payload, next_page=0xFFFFFFFF, size=None, page_size=4096,
              page_no=5, space_id=9):
    raw = bytearray(page_size)
    struct.pack_into(">I", raw, 4, page_no)
    struct.pack_into(">H", raw, 24, PT_BLOB)
    struct.pack_into(">I", raw, 34, space_id)
    struct.pack_into(">I", raw, 38, len(payload) if size is None else size)
    struct.pack_into(">I", raw, 42, next_page)
    raw[46:46 + len(payload)] = payload
    return bytes(raw)


def reference(page_no, length):
    return struct.pack(">3LQ", 9, page_no, 0, length)


class CheckedLobReaderTests(unittest.TestCase):
    def test_zlob_damaged_index_and_fragment_cli(self):
        import contextlib
        import hashlib
        import io
        import json
        import tempfile
        import zlib
        from pathlib import Path
        from cli.commands import CliRunner
        from test_mysql_pagezip import ClusteredTest

        scenarios = (
            ("first_next_link", 5, 12, 4),
            ("index_start_page", 5, 184, 4),
            ("index_chunk_revision", 5, 198, 4),
            ("index_packed_length", 5, 194, 4),
            ("fragment_directory_offset", 8, 1012, 2),
        )
        for method, target, off, width in scenarios:
            with self.subTest(method=method), tempfile.TemporaryDirectory() as tmp:
                root, _ = self.indexed()
                root = root[:1024]
                struct.pack_into(">I", root, 34, 0)
                packed = zlib.compress(b"sample")
                pages = {5:root}
                if method in ("first_next_link", "index_start_page", "fragment_directory_offset"):
                    data = bytearray(1024)
                    data[25] = 26
                    pages[6] = data
                    if method == "first_next_link":
                        split = 5
                        struct.pack_into(">I", root, 12, 6)
                        struct.pack_into(">I", root, 54, split)
                        root[900+split:900+len(packed)] = bytes(len(packed)-split)
                        payload, following = packed[split:], 0xffffffff
                    else:
                        struct.pack_into(">I", root, 54, 0)
                        struct.pack_into(">I", root, 184, 6)
                        root[900:900+len(packed)] = bytes(len(packed))
                        payload, following = packed, 0xffffffff
                    if method == "fragment_directory_offset":
                        frag = bytearray(1024)
                        frag[25] = 27
                        pages[8] = frag
                        struct.pack_into(">I", frag, 4, 8)
                        struct.pack_into(">HH", frag, 1012, 200, 1)
                        struct.pack_into(">HH", frag, 204, 8+len(packed)-5, 0)
                        frag[208:208+len(packed)-5] = packed[5:]
                        struct.pack_into(">H", root, 188, 0)
                        payload, following = packed[:5], 8
                    for at, value in ((4,6),(12,following),(39,len(payload))):
                        struct.pack_into(">I", data, at, value)
                    data[49:49+len(payload)] = payload
                leaf = bytearray(ClusteredTest().frame(
                    slots=(127,), records=1, heap_top=166, descriptor=bytes([9,27,127,1]),
                    stream=bytes([22,192])+b"key1AB"))
                leaf[-35:-15] = struct.pack(">IIIQ",0,5,1,6)
                manifest = dict(page_size=1024, space_id=0, index_id=1234,
                    pages=[dict(page=7, records=1, sha256=hashlib.sha256(leaf).hexdigest())],
                    lob_pages=[dict(page=n, sha256=hashlib.sha256(data).hexdigest())
                               for n,data in pages.items()])
                pages[target][off:off+width] = b"\xff"*width if method == "index_chunk_revision" else bytes(width)
                if method == "fragment_directory_offset":
                    pages[target][204:206] = b"\xff\xff"
                pages[7] = leaf
                src, mf = (Path(tmp)/name for name in ("db.ibd", "manifest.json"))
                image = b"".join(pages.get(i, bytes(1024)) for i in range(max(pages)+1))
                src.write_bytes(image)
                for verified in (True, False):
                    dest = Path(tmp)/str(verified)
                    if not verified:
                        next(e for e in manifest["lob_pages"] if e["page"] == target)["sha256"] = "0"*64
                    mf.write_text(json.dumps(manifest))
                    output = io.StringIO()
                    with contextlib.redirect_stdout(output):
                        rc = CliRunner(["mysql-recover","recover",str(src),"PAGEZIP=1",
                            "PAGESIZE=1024","INDEX_ID=1234","SPACE_ID=0","BLOB=1",
                            "COLS=id:int4!,v:blob!","LEAF_MANIFEST="+str(mf),
                            "LOB_DIR="+str(dest)]).run()
                    self.assertEqual(src.read_bytes(), image)
                    row, _ = map(json.loads, output.getvalue().splitlines())
                    if verified:
                        self.assertEqual(rc,0,row)
                        page = next(p for p in row["lobs"][0]["pages"] if p["page"] == target)
                        self.assertEqual(page["repair"]["method"], method)
                        self.assertEqual([p.read_bytes() for p in dest.glob("*.bin")],[b"ABsample"])
                    else:
                        self.assertNotEqual(rc,0,row)
                        self.assertNotIn("values",row)
                        self.assertFalse(list(dest.glob("*.bin")))

    def indexed(self):
        import zlib
        raw = bytearray(4096)
        for off, value in [(4,5),(12,0xffffffff),(34,9),(40,1),(88,1)]:
            struct.pack_into(">I", raw, off, value)
        raw[25] = PT_ZLOB_FIRST
        for off in (92,98):
            struct.pack_into(">IH", raw, off, 5,136)
        for off in (136,142):
            struct.pack_into(">IH", raw, off, 0xffffffff,0)
        packed = zlib.compress(b"sample")
        struct.pack_into(">I", raw, 54, len(packed))
        struct.pack_into(">IHIII",raw,184,5,65535,6,len(packed),1)
        raw[900:900+len(packed)] = packed
        return raw, struct.pack(">IIIQ",9,5,1,6)

    def test_window_and_ambiguity(self):
        import zlib
        root, ref = self.indexed()
        compressor = zlib.compressobj(wbits=10)
        packed = compressor.compress(b"sample") + compressor.flush()
        root[900:914] = packed
        self.assertEqual(read_lob_checked(Scanner({5:root}),ref,4096,zip_space=9), b"sample")
        root[950:964] = zlib.compress(b"sample")
        with self.assertRaisesRegex(LobError, "ambiguous"):
            read_lob_checked(Scanner({5:root}),ref,4096,zip_space=9)

    def test_fragment_tail(self):
        root, ref = self.indexed()
        page = bytearray(4096)
        page[25] = 27
        for off,val in ((4,6),(34,9)):
            struct.pack_into(">I",page,off,val)
        struct.pack_into(">I",root,12,6)
        struct.pack_into(">I",root,54,5)
        struct.pack_into(">H",root,188,1)
        struct.pack_into(">HHH",page,4082,200,0,2)
        struct.pack_into(">HH",page,204,17,1)
        page[208:217] = root[905:914]
        self.assertEqual(read_lob_checked(Scanner({5:root,6:page}),ref,4096,zip_space=9),b"sample")
        for off in (4082,4087,205,207,209):
            bad = bytearray(page)
            bad[off] ^= 2
            with self.assertRaises(LobError):
                read_lob_checked(Scanner({5:root,6:bad}),ref,4096,zip_space=9)

    def shared(self, chunks=(b"one", b"middle", b"end")):
        import zlib
        root = bytearray(1024)
        page = bytearray(1024)
        for pg, num, kind in ((root,5,25),(page,6,27)):
            pg[25] = kind
            struct.pack_into(">I",pg,4,num)
            struct.pack_into(">I",pg,12,0xffffffff)
        struct.pack_into(">I",root,40,1)
        struct.pack_into(">IIHIH",root,88,3,5,136,5,268)
        struct.pack_into(">H",page,1014,3)
        for i, value in enumerate(chunks):
            data = zlib.compress(value)
            pos = 200+i*80
            off = 136+i*66
            struct.pack_into(">IH",root,off,*((5,off-66) if i else (0xffffffff,0)))
            struct.pack_into(">IH",root,off+6,*((5,off+66) if i<2 else (0xffffffff,0)))
            struct.pack_into(">IHIII",root,off+48,6,i,len(value),len(data),1)
            struct.pack_into(">H",page,1012-i*2,pos)
            struct.pack_into(">HH",page,pos+4,8+len(data),i)
            page[pos+8:pos+8+len(data)] = data
        return root,page,struct.pack(">IIIQ",0,5,1,sum(map(len, chunks)))

    def test_verified_fragment_copy(self):
        import hashlib
        root,page,ref = self.shared()
        damaged = bytearray(page)
        damaged[290] ^= 1
        trusted = {5:dict(sha256=hashlib.sha256(root).hexdigest()),
                   6:dict(sha256=hashlib.sha256(page).hexdigest(),copies=[9])}
        io = Scanner({5:root,6:damaged,9:page})
        trace = []
        self.assertEqual(read_lob_checked(io,ref,1024,zip_space=0,max_pages=3,
                                         trusted=trusted,trace=trace),b"onemiddleend")
        self.assertEqual(io.calls,[5,6,9])
        self.assertEqual(trace[1]["source_page"],9)
        self.assertEqual(len(trace[1]["attempts"]),2)
        with self.assertRaises(LobError):
            read_lob_checked(io,ref,1024,zip_space=0,max_pages=2,trusted=trusted)

    def test_repair_read_budget(self):
        import hashlib
        root, page, ref = self.shared()
        parity = bytes(x^y for x,y in zip(root,page))
        trusted = {5:dict(sha256=hashlib.sha256(root).hexdigest()),
                   6:dict(sha256=hashlib.sha256(page).hexdigest(),xor_pages=[5,8])}
        scanner = Scanner({5:root,6:bytes(1024),8:parity})
        with self.assertRaisesRegex(LobError, "budget"):
            read_lob_checked(scanner,ref,1024,zip_space=0,max_pages=3,trusted=trusted)
        self.assertEqual(scanner.calls,[5,6,5])
        self.assertEqual(read_lob_checked(scanner,ref,1024,zip_space=0,max_pages=4,
                                          trusted=trusted),b"onemiddleend")

    def test_ambiguous_gap_widths(self):
        root,page,ref = self.shared()
        for off in (190,256):
            struct.pack_into(">I",root,off,0)
        with self.assertRaisesRegex(LobError,"coverage mismatch"):
            read_lob_checked(Scanner({5:root,6:page}),ref,1024,zip_space=0)

    def test_shared_budget(self):
        root,page,ref = self.shared()
        io = Scanner({5:root,6:page})
        self.assertEqual(read_lob_checked(io,ref,1024,zip_space=0,max_pages=2),b"onemiddleend")
        self.assertEqual(io.calls,[5,6])

    def test_torn_slot_keeps_siblings(self):
        from mysqlrec.lob import PartialZlobError
        for damage in ("slot","missing","duplicate"):
            root,page,ref = self.shared()
            if damage == "slot":
                page[287] ^= 1
            elif damage == "missing":
                struct.pack_into(">I",root,250,9)
            else:
                struct.pack_into(">H",root,254,0)
            with self.assertRaises(PartialZlobError) as caught:
                read_lob_checked(Scanner({5:root,6:page}),ref,1024,zip_space=0)
            first,middle,last = caught.exception.pieces
            self.assertIn("gap",middle)
            if damage == "duplicate":
                self.assertNotIn("hex",first)
            else:
                self.assertEqual(first["hex"],b"one".hex())
            self.assertEqual(last["hex"],b"end".hex())
            self.assertEqual(last["fragment_offset"],368)

    def test_shared_data_invalidates_both_claims(self):
        import zlib
        from mysqlrec.lob import PartialZlobError
        root,page,ref = self.shared()
        data = bytearray(1024)
        data[25] = 26
        packed = zlib.compress(b"one")
        data[49:49+len(packed)] = packed
        for off,n in ((4,7),(12,0xffffffff),(39,len(packed))):
            struct.pack_into(">I",data,off,n)
        for off in (184,250):
            struct.pack_into(">IHIII",root,off,7,65535,3,len(packed),1)
        with self.assertRaises(PartialZlobError) as caught:
            read_lob_checked(Scanner({5:root,6:page,7:data}),
                             struct.pack(">IIIQ",0,5,1,9),1024,zip_space=0)
        first,second,last = caught.exception.pieces
        for claim in (first,second):
            self.assertIn("gap",claim)
            self.assertNotIn("hex",claim)
        self.assertEqual(last["hex"],b"end".hex())


    def test_trusted_manifest_requires_lowercase_sha256(self):
        for digest in ("0"*63, "G"*64, 7):
            with self.subTest(digest=digest), self.assertRaisesRegex(
                    LobError, "lowercase SHA-256"):
                read_lob_checked(Scanner({}), reference(5, 1), 4096,
                                 zip_space=9, trusted={5: {"sha256": digest}})

    def test_trusted_manifest_rejects_boolean_or_invalid_page_keys(self):
        for page in (True, 0, -1, 0xFFFFFFFF):
            with self.subTest(page=page), self.assertRaisesRegex(
                    LobError, "invalid page number"):
                read_lob_checked(Scanner({}), reference(5, 1), 4096,
                                 zip_space=9, trusted={page: {"sha256": "0"*64}})

    def test_trusted_manifest_bounds_replica_copies(self):
        digest = "0"*64
        for copies in ([6, 6], [True], list(range(6, 16)), "6"):
            with self.subTest(copies=copies), self.assertRaises(LobError):
                read_lob_checked(Scanner({}), reference(5, 1), 4096,
                                 zip_space=9, trusted={5: {"sha256": digest, "copies": copies}})

    def test_trusted_manifest_bounds_byte_offsets(self):
        digest = "0"*64
        for offsets in ([True], [-1], [4096*3], list(range(9))):
            with self.subTest(offsets=offsets), self.assertRaisesRegex(
                    LobError, "byte offset"):
                read_lob_checked(Scanner({}), reference(5, 1), 4096, max_pages=3,
                                 zip_space=9, trusted={5: {"sha256": digest, "byte_offsets": offsets}})

    def test_trusted_manifest_validates_span_page_ranges(self):
        digest = "0"*64
        for spans in ([[6, 4090, 10]], [[6, -1, 1]], [[True, 0, 1]],
                      [[6, 0, 0]], [[6, 0, 1]]*33):
            with self.subTest(spans=spans), self.assertRaises(LobError):
                read_lob_checked(Scanner({}), reference(5, 1), 4096,
                                 zip_space=9, trusted={5: {"sha256": digest, "spans": spans}})
        good = [[6, 0, 2048], [7, 0, 2048]]
        reader = Scanner({6: bytes(4096), 7: bytes(4096)})
        with self.assertRaises(LobError):
            read_lob_checked(reader, reference(5, 1), 4096, zip_space=9,
                             trusted={5: {"sha256": digest, "spans": good}})

    def test_trusted_manifest_requires_bounded_xor_donors(self):
        digest = "0"*64
        for donors in ([6], [6]*2+[7], [6]*17, [True, 7]):
            with self.subTest(donors=donors), self.assertRaises(LobError):
                read_lob_checked(Scanner({}), reference(5, 1), 4096,
                                 zip_space=9, trusted={5: {"sha256": digest, "xor_pages": donors}})

    def test_trusted_manifest_page_count_is_bounded_by_read_budget(self):
        manifest = {n: {"sha256": "0"*64} for n in (5, 6, 7)}
        with self.assertRaisesRegex(LobError, "exceeds page budget"):
            read_lob_checked(Scanner({}), reference(5, 1), 4096, max_pages=2,
                             zip_space=9, trusted=manifest)

    def test_trace_sink_must_be_mutable_list(self):
        with self.assertRaisesRegex(LobError, "trace must be a list"):
            read_lob_checked(Scanner({}), reference(5, 1), 4096,
                             zip_space=9, trace=())

    def test_zblob_page_size_rejects_boolean_and_unsupported_geometry(self):
        for size in (True, False, 0, 3000, 131072):
            with self.subTest(size=size), self.assertRaisesRegex(LobError, "unsupported page size"):
                read_lob_checked(Scanner({}), reference(5, 1), size, zip_space=9)

    def test_zblob_tablespace_id_is_uint32(self):
        for space in (True, -1, 1 << 32, "9"):
            with self.subTest(space=space), self.assertRaisesRegex(
                    LobError, "tablespace id"):
                read_lob_checked(Scanner({}), reference(5, 1), 4096, zip_space=space)

    def test_alias(self):
        root,page,ref = self.shared()
        struct.pack_into(">HH",page,1012,200,4)
        struct.pack_into(">H",page,1006,200)
        with self.assertRaises(LobError):
            read_lob_checked(Scanner({5:root,6:page}),ref,1024,zip_space=0)

    def test_indexed(self):
        page, ref = self.indexed()
        self.assertEqual(read_lob_checked(Scanner({5:page}),ref,4096,zip_space=9), b"sample")
        for pos in (4,34,40,88,92,98,142,188,190,900):
            bad = bytearray(page)
            bad[pos] ^= 1
            with self.assertRaises(LobError):
                read_lob_checked(Scanner({5:bad}),ref,4096,zip_space=9)

    def test_indexed_continuation(self):
        root, ref = self.indexed()
        page = bytearray(4096)
        n = struct.unpack_from(">I",root,54)[0]-5
        struct.pack_into(">I",root,54,5)
        struct.pack_into(">I",root,12,6)
        for off, value in ((4,6),(12,0xffffffff),(34,9),(39,n)):
            struct.pack_into(">I",page,off,value)
        page[25] = 26
        page[49:49+n] = root[905:905+n]
        self.assertEqual(read_lob_checked(Scanner({5:root,6:page}),ref,4096,zip_space=9), b"sample")

    def test_split_header(self):
        root, ref = self.indexed()
        data = bytearray(4096)
        data[25] = 26
        for off, value in ((4,6),(12,0xffffffff),(34,9),(39,13)):
            struct.pack_into(">I",data,off,value)
        data[49:62] = root[901:914]
        root[901:914] = bytes(13)
        struct.pack_into(">I",root,54,1)
        struct.pack_into(">I",root,12,6)
        trace = []
        self.assertEqual(read_lob_checked(Scanner({5:root,6:data}),ref,4096,
                                          zip_space=9,trace=trace), b"sample")
        self.assertEqual([p["page"] for p in trace], [5,6])

    def test_zip_two_pages(self):
        import zlib
        payload = bytes(range(256))*6
        stream = zlib.compress(payload, 0)
        pages = {}
        for i, data in enumerate((stream[:986], stream[986:])):
            raw = bytearray(1024)
            struct.pack_into(">I", raw, 4, 5+i)
            struct.pack_into(">I", raw, 12, 6 if not i else 0xffffffff)
            struct.pack_into(">H", raw, 24, 11+i)
            struct.pack_into(">I", raw, 34, 9)
            raw[38:38+len(data)] = data
            pages[5+i] = bytes(raw)
        ref = struct.pack(">3LQ", 9, 5, 12, len(payload))
        self.assertEqual(read_lob_checked(Scanner(pages), ref, 1024, zip_space=9), payload)
        for size in (100, len(payload)+1):
            with self.assertRaises(LobError):
                read_lob_checked(Scanner(pages), struct.pack(">3LQ", 9, 5, 12, size),
                                 1024, zip_space=9)
        with self.assertRaises(LobError):
            read_lob_checked(Scanner(pages), ref, 1024, max_pages=1, zip_space=9)

    def test_reads_complete_legacy_blob(self):
        payload = b"verified-payload"
        scanner = Scanner({5: blob_page(payload)})
        self.assertEqual(read_lob_checked(
            scanner, reference(5, len(payload)), page_size=4096), payload)

    def test_legacy_blob_respects_single_page_read_budget(self):
        payload = b"one-read"
        scanner = Scanner({5: blob_page(payload)})
        self.assertEqual(read_lob_checked(scanner, reference(5, len(payload)),
                                          4096, max_pages=1), payload)
        self.assertEqual(scanner.calls, [5])

    def test_legacy_blob_rejects_wrong_page_type(self):
        page = bytearray(blob_page(b"abc"))
        struct.pack_into(">H", page, 24, 0x45bf)
        with self.assertRaisesRegex(LobError, "unexpected page type"):
            read_lob_checked(Scanner({5: page}), reference(5, 3), 4096)

    def test_legacy_chain_rejects_compressed_continuation_and_trailer(self):
        page = bytearray(blob_page(b"def", page_no=6))
        struct.pack_into(">H", page, 24, PT_ZLOB_FIRST)
        with self.assertRaisesRegex(LobError, "unexpected page type"):
            read_lob_checked(Scanner({5: blob_page(b"abc", 6), 6: page}), reference(5, 6), 4096)
        with self.assertRaisesRegex(LobError, "payload exceeds"):
            read_lob_checked(Scanner({5: blob_page(b"x"*4043)}), reference(5, 4043), 4096)

    def test_legacy_blob_rejects_wrong_page_number(self):
        page = blob_page(b"abc", page_no=6)
        with self.assertRaisesRegex(LobError, "page number mismatch"):
            read_lob_checked(Scanner({5: page}), reference(5, 3), 4096)

    def test_legacy_blob_rejects_wrong_space(self):
        page = blob_page(b"abc", space_id=10)
        with self.assertRaisesRegex(LobError, "space id mismatch"):
            read_lob_checked(Scanner({5: page}), reference(5, 3), 4096)

    def test_legacy_blob_rejects_page_overrun(self):
        page = blob_page(b"abc", size=4096)
        with self.assertRaisesRegex(LobError, "payload exceeds page boundary"):
            read_lob_checked(Scanner({5: page}), reference(5, 3), 4096)

    def test_legacy_blob_rejects_cycles_instead_of_truncating(self):
        first = blob_page(b"abc", next_page=6, page_no=5)
        second = blob_page(b"def", next_page=5, page_no=6)
        with self.assertRaisesRegex(LobError, "cyclic or invalid"):
            read_lob_checked(Scanner({5: first, 6: second}),
                             reference(5, 6), 4096)

    def test_legacy_blob_rejects_overlong_and_short_chains(self):
        first = blob_page(b"abcd")
        with self.assertRaisesRegex(LobError, "exceeds reference length"):
            read_lob_checked(Scanner({5: first}), reference(5, 3), 4096)
        first = blob_page(b"abc", next_page=6)
        with self.assertRaisesRegex(LobError, "LOB page read failed"):
            read_lob_checked(Scanner({5: first}), reference(5, 6), 4096)

    def test_rejects_short_page(self):
        scanner = Scanner({5: b"x" * 100})
        with self.assertRaisesRegex(LobError, "short or oversized"):
            read_lob_checked(scanner, reference(5, 3), page_size=4096)

    def test_rejects_incomplete_chain(self):
        scanner = Scanner({5: blob_page(b"abc")})
        with self.assertRaisesRegex(LobError, "incomplete LOB"):
            read_lob_checked(scanner, reference(5, 5), page_size=4096)

    def test_enforces_page_read_budget(self):
        scanner = Scanner({
            5: blob_page(b"a" * 10, next_page=6, page_no=5),
            6: blob_page(b"b" * 10, next_page=7, page_no=6),
            7: blob_page(b"c" * 10, page_no=7),
        })
        with self.assertRaisesRegex(LobError, "read budget"):
            read_lob_checked(scanner, reference(5, 30),
                             page_size=4096, max_pages=2)

    def test_rejects_oversized_declared_lob(self):
        with self.assertRaisesRegex(LobError, "configured limit"):
            read_lob_checked(Scanner({}), reference(5, 100),
                             page_size=4096, max_lob_bytes=99)

    def test_requires_exact_reference_length(self):
        with self.assertRaisesRegex(LobError, "exactly 20"):
            read_lob_checked(Scanner({}), b"x" * 19, page_size=4096)

    def test_rejects_invalid_page_size_and_budget(self):
        with self.assertRaisesRegex(LobError, "unsupported page size"):
            read_lob_checked(Scanner({}), reference(5, 0), page_size=1234)
        with self.assertRaisesRegex(LobError, "max_pages"):
            read_lob_checked(Scanner({}), reference(5, 0),
                             page_size=4096, max_pages=True)

    def test_reads_complete_compressed_zlob_chain(self):
        import zlib
        payload = b'compressed-row-format-lob' * 100
        raw = bytearray(4096)
        struct.pack_into('>H', raw, 24, PT_ZLOB_FIRST)
        raw[38:38 + len(zlib.compress(payload))] = zlib.compress(payload)
        scanner = Scanner({5: bytes(raw)})
        self.assertEqual(read_lob_checked(scanner, reference(5, len(payload)),
                                          page_size=4096), payload)

    def test_rejects_truncated_compressed_zlob_stream_even_if_prefix_is_readable(self):
        import zlib
        payload = b'lob-prefix-data' * 100
        compressed = zlib.compress(payload)[:-2]
        raw = bytearray(4096)
        struct.pack_into('>H', raw, 24, PT_ZLOB_FIRST)
        raw[38:38 + len(compressed)] = compressed
        with self.assertRaisesRegex(LobError, 'zlib stream completed'):
            read_lob_checked(Scanner({5: bytes(raw)}), reference(5, len(payload)),
                             page_size=4096)

    def test_zero_length_lob_is_empty_without_page_io(self):
        scanner = Scanner({})
        self.assertEqual(read_lob_checked(
            scanner, reference(5, 0), page_size=4096), b"")
        self.assertEqual(scanner.calls, [])


if __name__ == "__main__":
    unittest.main()
