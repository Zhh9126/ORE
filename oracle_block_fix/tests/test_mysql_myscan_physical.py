import contextlib
import csv
import io
from pathlib import Path
import struct
import tempfile
import unittest

from cli.commands import CliRunner
from mysqlrec.innodb import write_checksum


PAGE = 4096
SPACE = 9
SYSTEM = bytes(13)


def index_page(records, *, redundant=False, heap_top=None):
    page = bytearray(PAGE)
    struct.pack_into(">III", page, 4, 0, 0xffffffff, 0xffffffff)
    struct.pack_into(">H", page, 24, 0x45bf)
    struct.pack_into(">I", page, 34, SPACE)
    struct.pack_into(">HHH", page, 38, 2, heap_top or 600,
                     (0 if redundant else 0x8000) | (len(records) + 2))
    struct.pack_into(">H", page, 54, len(records))
    infimum, supremum = (101, 116) if redundant else (99, 112)
    order = [infimum, *(record[0] for record in records), supremum]
    for origin, before, data in records:
        page[origin-len(before):origin] = before
        page[origin:origin+len(data)] = data
    page[infimum:infimum+8] = b"infimum\0"
    page[supremum:supremum+8] = b"supremum"
    if not redundant:
        page[infimum-3] = 2
        page[supremum-3] = 3
    for origin, nxt in zip(order, order[1:]):
        struct.pack_into(">H", page, origin-2, nxt if redundant else (nxt-origin) & 0xffff)
    write_checksum(page)
    return bytes(page)


def compact(origin, key, value, *, lengths=b"", nulls=b""):
    return origin, lengths + nulls + bytes(5), (0x80000000+key).to_bytes(4, "big") + SYSTEM + value


def redundant(origin, key, value, width):
    entries = (4, 10, 17, 17+len(value), (0x80 if width == 1 else 0x8000) | (18+len(value)))
    offsets = b"".join(n.to_bytes(width, "big") for n in reversed(entries))
    header = ((2 << 11) | (len(entries) << 1) | int(width == 1)).to_bytes(4, "big")
    data = (0x80000000+key).to_bytes(4, "big") + SYSTEM + value + b"\0"
    return origin, offsets + header + bytes(2), data


def blob_page(number, data, nxt=0xffffffff, *, space=SPACE):
    page = bytearray(PAGE)
    struct.pack_into(">I", page, 4, number)
    struct.pack_into(">H", page, 24, 10)
    struct.pack_into(">III", page, 34, space, len(data), nxt)
    page[46:46+len(data)] = data
    write_checksum(page)
    return bytes(page)


class PhysicalMyscanTests(unittest.TestCase):
    def mycarve(self, image, *options, code=0, output_source=False):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp)/"disk.img"
            src.write_bytes(image)
            stdout, stderr = io.StringIO(), io.StringIO()
            cmd = ["mycarve", str(src), "PAGESIZE=4096", *options]
            if output_source:
                cmd.append("OUT="+str(src))
            with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                result = CliRunner(cmd).run()
            self.assertEqual(src.read_bytes(), image)
            self.assertEqual(result, code, (stdout.getvalue(), stderr.getvalue()))
            return stdout.getvalue(), stderr.getvalue()

    def test_carve_keeps_page_within_requested_end(self):
        page = index_page([compact(160, 7, b"")])
        image = page + page
        result, _ = self.mycarve(image, f"END={2*PAGE-1}", "COLS=id:int!")
        self.assertIn("rows recovered: 1", result)
        self.assertNotIn(f"7,{PAGE}", result)

    def test_carve_keeps_sector_phase_across_read_windows(self):
        step = 3072
        offset = ((4 << 20)//step + 1)*step
        page = index_page([compact(160, 7, b"")])
        result, _ = self.mycarve(bytes(offset) + page, f"STEP={step}", "COLS=id:int!")
        self.assertIn(f"7,{offset}", result)

    def test_carve_recovers_transparently_compressed_leaf(self):
        import zlib

        page = bytearray(index_page([compact(160, 7, b"")]))
        struct.pack_into(">Q", page, 66, 19)
        write_checksum(page)
        packed = zlib.compress(page[38:])
        header = bytearray(page[:38])
        struct.pack_into(">HBBHHH", header, 24, 14, 1, 1, 0x45bf, PAGE-38, len(packed))
        physical = (header + packed).ljust(PAGE, b"\x00")
        result, _ = self.mycarve(bytes(512) + physical, "COLS=id:int!", "INDEX=19")
        self.assertIn("7,512", result)
        bad = bytearray(physical)
        bad[0] ^= 1
        result, _ = self.mycarve(bad, "COLS=id:int!", "INDEX=19")
        self.assertIn("rows recovered: 0", result)

    def test_carve_rejects_overrun_but_recovers_neighbor(self):
        page = index_page([compact(160, 7, b"wrong", lengths=b"\x5a"),
                           compact(210, 8, b"ok", lengths=b"\x02")])
        result, errors = self.mycarve(page, "COLS=id:int!,v:varchar(120)!", code=1)
        self.assertIn("rows recovered: 1", result)
        self.assertIn("8,ok,0", result)
        self.assertIn("row at byte 0 offset 160", errors)

    def test_carve_preserves_text_with_csv_delimiters(self):
        raw = b'a,"b"\nc'
        page = index_page([compact(160, 7, raw, lengths=bytes([len(raw)]))])
        result, _ = self.mycarve(page, "COLS=id:int!,v:varchar(120)!")
        rows = list(csv.DictReader(io.StringIO(result.split("id,v,_offset\r\n", 1)[1]),
                                   fieldnames=("id", "v", "_offset")))
        self.assertEqual(rows, [dict(id="7", v=raw.decode(), _offset="0")])

    def test_carve_never_overwrites_existing_source(self):
        page = index_page([compact(160, 7, b"")])
        _, errors = self.mycarve(page, "COLS=id:int!", code=1, output_source=True)
        self.assertIn("cannot create recovery output", errors)

    def scan(self, image, layout, code=0, options=()):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp)/"copy.ibd"
            src.write_bytes(image)
            output, errors = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors):
                result = CliRunner(["myscan", str(src), "PAGESIZE=4096", "COLS="+layout, *options]).run()
            self.assertEqual(src.read_bytes(), image)
            self.assertEqual(result, code, (output.getvalue(), errors.getvalue()))
            return list(csv.DictReader(io.StringIO(output.getvalue()))), errors.getvalue()

    def test_nullable_fields_do_not_consume_length_bytes(self):
        fields = "id:int!,first:varchar(16),second:varchar(16),last:int!"
        data = b"hello" + b"\x80\0\0\x2a"
        pg = index_page([compact(160, 1, data, lengths=b"\x05", nulls=b"\x01")])
        rows, _ = self.scan(pg, fields)
        self.assertEqual((rows[0]["first"], rows[0]["second"], rows[0]["last"],
                          rows[0]["_null_columns"]), ("", "hello", "42", "[2]"))

    def test_varbinary_exports_arbitrary_and_empty_bytes(self):
        fields = "id:int!,value:varbinary(256)!"
        pg = index_page([compact(160, 1, b"\x00\xff", lengths=b"\x02"),
                         compact(220, 2, b"", lengths=b"\x00")])
        rows, _ = self.scan(pg, fields)
        self.assertEqual([row["value"] for row in rows], ["0x00ff", "0x"])

    def test_external_blob_joins_inline_prefix_and_checks_chain(self):
        ref = struct.pack(">IIIQ", SPACE, 1, 38, 5)
        pg = index_page([compact(160, 1, b"pre-" + ref + b"\x80\0\0\x2a", lengths=b"\x18\xc0"),
                         compact(230, 2, b"ok\x80\0\0\x01", lengths=b"\x02")])
        fields = "id:int!,value:blob!,last:int!"
        rows, _ = self.scan(pg + blob_page(1, b"ta", 2) + blob_page(2, b"ils"), fields)
        self.assertEqual([(r["value"], r["last"]) for r in rows], [("pre-tails", "42"), ("ok", "1")])
        for bad_tail in (blob_page(2, b"ils", space=10), blob_page(2, b"ils+"),
                         blob_page(2, b"ils", 1)):
            rows, err = self.scan(pg + blob_page(1, b"ta", 2) + bad_tail, fields, code=1)
            self.assertEqual([r["id"] for r in rows], ["2"])
            self.assertIn("external BLOB page 1", err)

    def test_redundant_reads_absolute_links_and_both_offset_widths(self):
        data = "v"*150
        pg = index_page([redundant(160, 1, b"abc", 1),
                         redundant(300, 2, data.encode(), 2)], redundant=True)
        rows, _ = self.scan(pg, "id:int!,value:varchar(200)!,nullable:tinyint")
        self.assertEqual([(r["id"], r["value"], r["_null_columns"]) for r in rows],
                         [("1", "abc", "[3]"), ("2", data, "[3]")])

    def test_rejects_values_crossing_the_next_record_or_heap_end(self):
        pg = index_page([compact(160, 1, b"bad", lengths=b"\x70"),
                         compact(210, 2, b"valid", lengths=b"\x05"),
                         compact(270, 3, b"torn", lengths=b"\x20")], heap_top=300)
        rows, err = self.scan(pg, "id:int!,value:varchar(120)!", code=1)
        self.assertEqual([(r["id"], r["value"]) for r in rows], [("2", "valid")])
        self.assertIn("page 0 offset 160", err)
        self.assertIn("page 0 offset 270", err)


    def test_transparent_compression_cli(self):
        import zlib

        def logical(key, index=12, level=0):
            raw = bytearray(index_page([compact(160, key, b"ok", lengths=b"\x02")]))
            struct.pack_into(">HQ", raw, 64, level, index)
            write_checksum(raw)
            return bytes(raw)

        def count_bytes(size):
            return b"\xff"*(size//255) + bytes([size % 255])

        def compressed(raw, alg, *, corrupt=False, wrong_checksum=False):
            body = raw[38:]
            if alg == 1:
                payload = zlib.compress(body)
            else:
                prefix, trailer = body[:650], body[-8:]
                match = len(body)-len(prefix)-len(trailer)
                payload = (b"\xff"+count_bytes(len(prefix)-15)+prefix+b"\x01\x00"
                           +count_bytes(match-19)+b"\x80"+trailer)
            if corrupt:
                payload = payload[:-2]
            header = bytearray(raw[:38])
            struct.pack_into(">HBBHHH", header, 24, 14, 1, alg, 0x45bf, len(body), len(payload))
            if wrong_checksum:
                header[0] ^= 1
            return (header+payload).ljust(PAGE, b"\x00")

        fields = "id:int!,value:varchar(16)!"
        fixed = logical(2)
        for mode in ("zlib", "lz4", "truncated", "checksum", "index_filter"):
            with self.subTest(mode=mode):
                first = compressed(logical(1), 2 if mode == "lz4" else 1,
                                   corrupt=mode == "truncated", wrong_checksum=mode == "checksum")
                image = first
                options = ()
                expected = 0
                if mode in ("truncated", "checksum"):
                    expected = 1
                    image += fixed
                elif mode == "index_filter":
                    image = logical(1) + logical(2, index=13) + compressed(logical(3, level=1), 1)
                    options = ("INDEX_ID=12",)
                rows, errors = self.scan(image, fields, code=expected, options=options)
                wanted = ["2"] if expected else ["1"]
                self.assertEqual([r["id"] for r in rows], wanted)
                if mode == "truncated":
                    self.assertIn("incomplete or excessive zlib page", errors)
                elif mode == "checksum":
                    self.assertIn("checksum mismatch", errors)

    def test_typed_scan_reports_bad_checksum_and_exports_healthy_page(self):
        bad = bytearray(index_page([compact(160, 1, b"bad", lengths=b"\x03")]))
        bad[0] ^= 1
        good = index_page([compact(160, 2, b"ok", lengths=b"\x02")])
        rows, errors = self.scan(bytes(bad) + good, "id:int!,value:varchar(16)!",
                                 code=1, options=("PAGES=0,1",))
        self.assertEqual([r["id"] for r in rows], ["2"])
        self.assertIn("page 0: checksum mismatch", errors)

    def test_raw_scan_never_exports_page_directory_as_record_bytes(self):
        origin = PAGE - 32
        data = bytearray(index_page([compact(origin, 1, b"")], heap_top=PAGE-8))
        struct.pack_into(">HH", data, PAGE-12, 112, 99)
        data[PAGE-13] = 0xfa
        write_checksum(data)
        rows, _ = self.scan(bytes(data), "", options=("RAW=1",))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["_length"], "20")
        self.assertTrue(rows[0]["_hex"].endswith("fa"))

    def test_raw_scan_reports_a_broken_chain_and_keeps_readable_rows(self):
        data = bytearray(index_page([compact(160, 1, b"first", lengths=b"\x05"),
                                     compact(220, 2, b"lost", lengths=b"\x04")]))
        struct.pack_into(">H", data, 158, 0)
        write_checksum(data)
        rows, errors = self.scan(bytes(data), "", code=1, options=("RAW=1",))
        self.assertEqual([r["_origin"] for r in rows], ["160"])
        self.assertIn("record chain yielded 1 of 2 declared records", errors)

    def test_explicit_page_selection_does_not_repeat_recovered_rows(self):
        data = index_page([compact(160, 1, b"ok", lengths=b"\x02")])
        for layout, other in (("id:int!,value:varchar(16)!", ()), ("", ("RAW=1",))):
            with self.subTest(layout=layout):
                rows, _ = self.scan(data, layout, options=(*other, "PAGES=0,0,0"))
                self.assertEqual(len(rows), 1)

    def test_typed_limit_does_not_read_beyond_last_exported_row(self):
        good = index_page([compact(160, 1, b"ok", lengths=b"\x02")])
        short = good[:100]
        rows, errors = self.scan(good+short, "id:int!,value:varchar(16)!",
                                 options=("PAGES=0,1", "LIMIT=1"))
        self.assertEqual([r["id"] for r in rows], ["1"])
        self.assertNotIn("Rejected", errors)
