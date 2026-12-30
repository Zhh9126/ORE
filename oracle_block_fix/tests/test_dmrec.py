"""Tests for the dmrec (DaMeng) recovery engine against synthetic pages
built strictly per the dmdul research format notes."""
from __future__ import annotations

import struct
import unittest

from dmrec.pages import PAGE_KIND_DATA, parse_page, protection_tail_size
from dmrec.rows import (decode_row, read_varlen, split_metadata,
                        strip_trx_tail)
from dmrec.carve import scan_file, probe_page_size


PS = 8192
COLS = [{"name": "id", "type": "int4"},
        {"name": "name", "type": "varchar"},
        {"name": "salary", "type": "float8"},
        {"name": "note", "type": "varchar"}]


def _trx_tail(trx_id: int = 0x1234) -> bytes:
    return (struct.pack("<Q", 7)[:6] +            # clu_rowid (48 bit)
            bytes([0xFF]) +                        # roll_file
            struct.pack("<I", 0x7FFFFFFF) +        # roll_page
            struct.pack("<H", 0xFFFF) +            # roll_offset
            struct.pack("<Q", trx_id)[:6])         # trx_id (48 bit)


def _mk_row(values: tuple, deleted: bool = False) -> bytes:
    """Build a row: BE length word + metadata + fixed + varlen + trx tail.
    Column order (storage): fixed block [id, salary], var block [name, note].
    """
    meta_vals = []
    for i, v in enumerate(values):
        if v is None:
            meta_vals.append(3)
        else:
            meta_vals.append(0)
    meta = bytearray((len(COLS) + 3) // 4)
    for i, m in enumerate(meta_vals):
        meta[i // 4] |= m << (2 * (i % 4))
    fixed = struct.pack("<i", values[0] if values[0] is not None else 0)
    fixed += struct.pack("<d", values[2] if values[2] is not None else 0.0)

    def vl(s: bytes) -> bytes:
        if len(s) < 0x80:
            return bytes([0x80 + len(s)]) + s
        return struct.pack(">H", len(s)) + s

    var = b""
    for v in (values[1], values[3]):
        if v is not None:
            var += vl(v if isinstance(v, bytes) else str(v).encode())
        else:
            var += bytes([0x80])                   # empty (NULL is metadata)
    body = bytes(meta) + fixed + var + _trx_tail()
    length = len(body) + 2
    word = length | (0x8000 if deleted else 0)
    return struct.pack(">H", word) + body


def _mk_page(rows: list, page_no: int = 5) -> bytes:
    """Build a page per the calibrated layout: the row area tiles
    [ROW_AREA_START, free_end) exactly, slots live at the page tail."""
    page = bytearray(PS)
    struct.pack_into("<H H I", page, 0, 1, 2, page_no)
    struct.pack_into("<I", page, 0x14, PAGE_KIND_DATA)
    # rows from the row-area start, slots from the tail
    off = 0x40
    slot_start = PS - 8 - len(rows) * 2
    for i, r in enumerate(rows):
        page[off:off + len(r)] = r
        struct.pack_into("<H", page, slot_start + i * 2, off)
        off += len(r)
    struct.pack_into("<H", page, 0x24, len(rows))      # n_slot
    struct.pack_into("<H", page, 0x26, off)            # free_end = row-area end
    struct.pack_into("<H", page, 0x2C, len(rows))      # n_rec
    return bytes(page)


class RowsTest(unittest.TestCase):
    def test_varlen_encoding(self):
        payload, used = read_varlen(bytes([0x83]) + b"abc", 0)
        self.assertEqual(b"abc", payload)
        self.assertEqual(4, used)
        payload, used = read_varlen(bytes([0x80]), 0)
        self.assertEqual(b"", payload)
        long_val = b"x" * 300
        payload, used = read_varlen(struct.pack(">H", 300) + long_val, 0)
        self.assertEqual(long_val, payload)
        self.assertEqual(302, used)

    def test_trx_tail(self):
        area, trx = strip_trx_tail(b"abcd" + _trx_tail(0x1234))
        self.assertEqual(b"abcd", area)
        self.assertEqual(0x1234, trx["trx_id"])
        self.assertEqual(0x7FFFFFFF, trx["roll_page"])

    def test_metadata_split(self):
        meta, off = split_metadata(bytes([0b11100100]), 4)
        self.assertEqual([0, 1, 2, 3], meta)       # LSB-first 2-bit groups
        self.assertEqual(1, off)

    def test_decode_row_full(self):
        raw = _mk_row((1, "张三", 8500.5, "普通员工"))
        r = decode_row(raw[2:], COLS)
        self.assertEqual([1, "张三", 8500.5, "普通员工"], r["values"])
        self.assertEqual(0x1234, r["trx"]["trx_id"])

    def test_decode_row_nulls(self):
        raw = _mk_row((7, None, None, None))
        r = decode_row(raw[2:], COLS)
        self.assertEqual([7, None, None, None], r["values"])

    def test_null_placements(self):
        values = (None,None,37.5,"note")
        body = _mk_row(values)[2:]
        for sample in (body, body[:1]+body[5:13]+body[14:]):
            self.assertEqual(decode_row(sample,COLS)["values"],list(values))
        for mask in range(16):
            values = [None if mask & 1<<i else val
                      for i,val in enumerate((17,"中文",21.25,"tail"))]
            self.assertEqual(decode_row(_mk_row(values)[2:],COLS)["values"],values)

    def test_delete_flag_big_endian(self):
        live = _mk_row((1, "a", 1.0, "n"))
        dead = _mk_row((2, "b", 2.0, "n"), deleted=True)
        # length word must read BIG-endian: 0x8000 flag on a >255B row
        w_live = struct.unpack_from(">H", live, 0)[0]
        w_dead = struct.unpack_from(">H", dead, 0)[0]
        self.assertFalse(w_live & 0x8000)
        self.assertTrue(w_dead & 0x8000)
        self.assertEqual(w_live & 0x7FFF, w_dead & 0x7FFF)  # same length


class PageTest(unittest.TestCase):
    def test_mapped_rows_survive_source_close(self):
        import mmap
        import tempfile
        page = _mk_page([_mk_row((1, "张三", 8500.5, "普通员工"))])
        with tempfile.TemporaryFile() as stream:
            stream.write(bytes(PS) + page)
            stream.flush()
            with mmap.mmap(stream.fileno(), 0, access=mmap.ACCESS_READ) as source:
                parsed = parse_page(source, PS, PS)
        body = parsed.rows[0]["body"]
        self.assertIsInstance(body, bytes)
        self.assertEqual(decode_row(body, COLS)["values"][1], "张三")
        self.assertIsNone(parse_page(source, 0, PS))

    def test_typed_offsets_and_mutable_source(self):
        page = _mk_page([_mk_row((1, "李四", 9200.0, "离职"), deleted=True)])
        data = bytearray(bytes(PS) + page)
        view = memoryview(data).cast("I")
        parsed = parse_page(view, PS, PS)
        view.release()
        data.clear()
        self.assertTrue(parsed.rows[0]["deleted"])
        self.assertEqual(decode_row(parsed.rows[0]["body"], COLS)["values"][1], "李四")
        self.assertIsNone(parse_page(view, 0, PS))

    def test_parse_page_and_rows(self):
        rows = [_mk_row((1, "张三", 8500.5, "普通员工")),
                _mk_row((2, "李四", 9200.0, "离职"), deleted=True)]
        data = _mk_page(rows)
        pg = parse_page(data, 0, PS)
        self.assertIsNotNone(pg)
        self.assertTrue(pg.is_data_page)
        self.assertEqual(2, pg.n_slot)
        self.assertEqual(2, len(pg.rows))
        self.assertFalse(pg.rows[0]["deleted"])
        self.assertTrue(pg.rows[1]["deleted"])
        r = decode_row(pg.rows[0]["body"], COLS)
        self.assertEqual("张三", r["values"][1])

    def test_protection_tail_32k(self):
        self.assertEqual(8, protection_tail_size(8192))
        self.assertEqual(24, protection_tail_size(16384))
        self.assertEqual(40, protection_tail_size(32768))


class DamageTest(unittest.TestCase):
    def broken(self, size=PS, count=2):
        row = _mk_row((7, "测试", 123.0, "ok"))
        b = bytearray(size)
        b[:64] = _mk_page([row]*count)[:64]
        start = size - protection_tail_size(size) - count*2
        struct.pack_into("<H", b, 0x26, 65535)
        for i in range(count):
            off = 64 + len(row)*i
            b[off:off+len(row)] = row
            struct.pack_into("<H", b, start+2*i, off)
        return bytes(b)

    def test_missing_run_and_torn_watermark(self):
        raw = [_mk_row((i, "abc", 3.0, "x"), deleted=i == 2) for i in range(4)]
        page = bytearray(_mk_page(raw))
        struct.pack_into("<H", page, 0x26, 65535)
        struct.pack_into("<HH", page, PS-14, 0, 65535)
        result = parse_page(page, 0, PS, salvage=True)
        self.assertEqual([r["slot"] for r in result.rows], [0, -1, -1, 3])
        self.assertEqual([r["body"] for r in result.rows], [v[2:] for v in raw])
        self.assertTrue(result.rows[2]["deleted"])
        self.assertEqual(result.bad_slots, 2)
        page[64+len(raw[0])] = 127
        self.assertNotIn("bounded_missing_slots", parse_page(page, 0, PS, salvage=True).damage)

    def test_surviving_internal_run(self):
        raw = [_mk_row((i, "abc", 3.0, "x"), deleted=i == 2) for i in range(6)]
        page = bytearray(_mk_page(raw))
        struct.pack_into("<H", page, 0x26, 65535)
        struct.pack_into("<HH", page, PS-16, 0, 65535)
        page[64:66] = bytes(2)
        tail = 64 + sum(map(len, raw[:5]))
        page[tail:tail+2] = bytes(2)
        result = parse_page(page, 0, PS, salvage=True)
        self.assertEqual([r["body"] for r in result.rows], [v[2:] for v in raw[1:5]])
        self.assertEqual([r["slot"] for r in result.rows], [1,-1,-1,4])
        self.assertEqual(result.bad_slots, 4)
        self.assertTrue(result.rows[1]["deleted"])
        page[64+len(raw[0])+len(raw[1])] = 127
        self.assertNotIn("interior_missing_slots", parse_page(page, 0, PS, salvage=True).damage)

    def test_protected_slots(self):
        for size in (4096, 8192, 16384, 32768):
            data = self.broken(size)
            self.assertFalse(parse_page(data, 0, size, True).rows)
            pg = parse_page(data, 0, size, True, salvage=True)
            self.assertEqual([r["slot"] for r in pg.rows], [0, 1])
            self.assertEqual(pg.rows[0]["src"], "adjacent_slots")

    def test_chain_requires_intact_end_and_count(self):
        row = _mk_row((11, "a", 2.0, "x"))
        page = bytearray(_mk_page([row, row]))
        cut = 64 + 2*len(row)
        self.assertIsNone(parse_page(page[:cut-1], 0, PS, salvage=True, allow_partial=True))
        struct.pack_into("<H", page, 0x24, 65535)
        self.assertIsNone(parse_page(page, 0, PS))
        self.assertEqual(len(parse_page(page, 0, PS, salvage=True).rows), 2)
        struct.pack_into("<H", page, 0x2c, 3)
        self.assertIsNone(parse_page(page, 0, PS, salvage=True))

    def test_isolated_slot(self):
        self.assertFalse(parse_page(self.broken(count=1), 0, PS, salvage=True).rows)

    def test_duplicate(self):
        b = bytearray(self.broken(count=3))
        struct.pack_into("<H", b, PS-10, 64)
        pg = parse_page(b, 0, PS, salvage=True)
        self.assertEqual(pg.bad_slots, 3)
        self.assertFalse(pg.rows)

    def test_recover_after_damage(self):
        b = bytearray(self.broken(count=3))
        struct.pack_into(">H", b, 64, 65535)
        pg = parse_page(b, 0, PS, salvage=True)
        self.assertEqual([r["slot"] for r in pg.rows], [1, 2])
        self.assertEqual(pg.bad_slots, 1)

    def test_directory_boundary(self):
        b = bytearray(self.broken())
        off = struct.unpack_from("<H", b, PS-10)[0]
        struct.pack_into(">H", b, off, PS-off)
        self.assertFalse(parse_page(b, 0, PS, salvage=True).rows)

    def test_rejects_invalid_page_parser_arguments(self):
        page = self.broken()
        for off, size, data in (
            (True, PS, page), (1.0, PS, page), (-1, PS, page),
            (0, True, page), (0, 1234, page), (0, PS, None),
            (0, PS, object()),
        ):
            with self.subTest(off=off, size=size, data_type=type(data).__name__):
                self.assertIsNone(parse_page(data, off, size, salvage=True))

    def test_accepts_bytes_like_page_buffers(self):
        page = self.broken()
        for data in (page, bytearray(page), memoryview(page)):
            with self.subTest(data_type=type(data).__name__):
                parsed = parse_page(data, 0, PS, salvage=True)
                self.assertIsNotNone(parsed)
                self.assertEqual(parsed.page_size, PS)

    def test_bounds(self):
        b = self.broken()
        for offset, size in [(-1, PS), (0, 16), (1, PS)]:
            self.assertIsNone(parse_page(b, offset, size, salvage=True))

    def test_evidence(self):
        from pathlib import Path
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"MAIN.DBF"
            source = self.broken() + b"short"
            path.write_bytes(source)
            result = scan_file(str(path), COLS, charset="utf-8", salvage=True, page_size=PS)
            self.assertEqual(result["trailing_bytes"], 5)
            self.assertEqual(result["damaged_pages"][0]["issues"], ["invalid_free_end"])
            self.assertEqual(len(result["rows"]), 2)
            self.assertEqual(result["rows"][0]["file_offset"], 64)
            self.assertEqual(result["rows"][1]["values"][1], "测试")
            self.assertEqual(path.read_bytes(), source)


class CarveTest(unittest.TestCase):
    def test_scan_file_roundtrip(self):
        import tempfile, os
        rows = [_mk_row((1, "张三", 8500.5, "a")),
                _mk_row((2, "李四", 9200.0, "b"), deleted=True),
                _mk_row((3, "王五", 7800.75, "c"))]
        # two pages: the second one holds a deleted row only
        data = _mk_page(rows[:2], page_no=0) + _mk_page(rows[2:], page_no=1)
        fd, path = tempfile.mkstemp(suffix=".dbf")
        os.write(fd, data)
        os.close(fd)
        try:
            # _mk_row encodes its strings as UTF-8; the DM CLI/Web default
            # is CHARSET=gbk, so the fixture must say which codec it used.
            # (Before the dmdul/real alignment this path hard-coded utf-8
            # and silently ignored CHARSET=.)
            res = scan_file(path, COLS, charset="utf-8")
            self.assertEqual(8192, res["page_size"])
            self.assertEqual(3, len(res["rows"]))
            self.assertEqual(2, res["live"])
            self.assertEqual(1, res["deleted"])
            self.assertEqual("李四",
                             [r for r in res["rows"] if r["deleted"]][0]
                             ["values"][1])
        finally:
            os.unlink(path)

    def test_probe_rejects_garbage(self):
        self.assertIsNone(probe_page_size(b"\x00" * 65536))


def _cat_row(body: bytes) -> bytes:
    """Wrap a catalogue row body into a DM row (BE length word + trx tail)."""
    full = body + _trx_tail()
    return struct.pack(">H", len(full) + 2) + full


def _objs_row(name: str, objid: int, subtype: str = "UTAB") -> bytes:
    """SYSOBJECTS row: cluster key + objid + 03 00 marker + var strings."""
    key = bytes([0x00, 0x00, 0x0C, objid & 0xFF])
    vs = bytes([0x80 | len(name)]) + name.encode()
    vs += bytes([0x80 | 6]) + b"SCHOBJ"
    vs += bytes([0x80 | len(subtype)]) + subtype.encode()
    return _cat_row(key + struct.pack(">H", objid & 0xFFFF) +
                    b"\x03\x00" + vs)


def _cols_row(name: str, ctype: str, colid: int, length: int,
              objid: int, scale: int = 0) -> bytes:
    """SYSCOLUMNS row: cluster key + 03 00 + colid/length/scale + var strings."""
    key = bytes([0x00, 0x00, 0x0C, objid & 0xFF])
    vs = bytes([0x80 | len(name)]) + name.encode()
    vs += bytes([0x80 | len(ctype)]) + ctype.encode()
    body = key + b"\x03\x00" + struct.pack(">HH", colid, length) + \
        b"\x00\x00" + struct.pack(">H", scale) + vs
    return _cat_row(body)


def _user_row(ident: int, name: bytes) -> bytes:
    """User table row per spec [ID int4 (fixed), NAME varchar (var)]."""
    meta = b"\x00"
    fixed = struct.pack("<i", ident)
    var = bytes([0x80 | len(name)]) + name
    body = meta + fixed + var + _trx_tail()
    return struct.pack(">H", len(body) + 2) + body


class DmDictTest(unittest.TestCase):
    """Offline dictionary join: SYSTEM file -> table list -> spec -> rows."""

    def _mk_dict_file(self):
        import tempfile
        import os
        pages = _mk_page([_objs_row("EMP", 0x0C05)], page_no=0) + \
            _mk_page([_cols_row("ID", "INT", 1, 4, 0x0C05),
                      _cols_row("NAME", "VARCHAR", 2, 50, 0x0C05)],
                     page_no=1)
        fd, path = tempfile.mkstemp(suffix="_SYSTEM.DBF")
        os.write(fd, pages)
        os.close(fd)
        return path

    def test_dictionary_join_recovery(self):
        import tempfile
        import os
        dic_path = self._mk_dict_file()
        fd, data_path = tempfile.mkstemp(suffix=".dbf")
        os.write(fd, _mk_page([_user_row(1, b"zhang"),
                               _user_row(2, b"wang", )], page_no=0) +
                 _mk_page([_user_row(3, b"zhao", )], page_no=1))
        os.close(fd)
        try:
            from dmrec.dict import load_dictionary, spec_columns
            dic = load_dictionary(dic_path)
            self.assertIn("EMP", dic.table_names())
            rec = dic.find_table("emp")
            self.assertIsNotNone(rec)
            cols = spec_columns(rec)
            self.assertEqual(["ID", "NAME"], [c["name"] for c in cols])
            res = scan_file(data_path, cols)
            vals = [r["values"] for r in res["rows"] if not r["deleted"]]
            self.assertEqual([1, "zhang"], vals[0])

            # web layer: table browse + dictionary-join mining
            from web.api import ApiHandler
            h = ApiHandler()
            j = h.handle_dm_tables({"file": [dic_path]})
            self.assertEqual("EMP", j["tables"][0]["name"])
            self.assertEqual(["ID", "NAME"], j["tables"][0]["columns"])
            r = h.handle_dm_recover({"file": [data_path],
                                     "dict_file": [dic_path],
                                     "table": ["EMP"],
                                     "format": ["csv"]})
            self.assertEqual(3, r["rows"])
            self.assertEqual("zhang", r["preview"][0]["NAME"])
        finally:
            os.unlink(dic_path)
            os.unlink(data_path)


class DmOfflineCliTest(unittest.TestCase):
    """No instance, no backup, no redo, no SYSTEM tablespace in the target
    file: only a cold data file plus an offline SYSTEM.DBF dictionary."""

    def setUp(self):
        import os
        import tempfile
        fd, self.dict_path = tempfile.mkstemp(suffix="_SYSTEM.DBF")
        os.write(fd, _mk_page([_objs_row("EMP", 0x0C05)], page_no=0) +
                 _mk_page([_cols_row("ID", "INT", 1, 4, 0x0C05),
                           _cols_row("NAME", "VARCHAR", 2, 50, 0x0C05)],
                          page_no=1))
        os.close(fd)
        fd, self.data_path = tempfile.mkstemp(suffix=".dbf")
        os.write(fd, _mk_page([_user_row(1, b"zhang"),
                               _user_row(2, b"wang")], page_no=0) +
                 _mk_page([_user_row(3, b"zhao")], page_no=1))
        os.close(fd)
        self.tmp_out = []

    def tearDown(self):
        import os
        for p in [self.dict_path, self.data_path] + self.tmp_out:
            if os.path.exists(p):
                os.unlink(p)

    def _run(self, argv):
        import contextlib
        import io
        from cli.commands import CliRunner
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
            code = CliRunner(argv).run()
        return code, buf.getvalue()

    def test_scan_file_per_segment_spec(self):
        """One pass, per-segment column specs; unmatched segments are reported."""
        import os
        import struct
        import tempfile
        p0 = bytearray(_mk_page([_user_row(1, b"zhang")], page_no=0))
        p1 = bytearray(_mk_page([_user_row(2, b"wang")], page_no=1))
        struct.pack_into("<I", p0, 0x3A, 7)
        struct.pack_into("<I", p1, 0x3A, 9)
        fd, path = tempfile.mkstemp(suffix=".dbf")
        os.write(fd, bytes(p0) + bytes(p1))
        os.close(fd)
        try:
            from dmrec.dict import load_dictionary, spec_columns
            spec = spec_columns(load_dictionary(self.dict_path).tables[0])
            res = scan_file(path, [], layout="dmdul", cols_by_seg={7: spec})
            self.assertEqual(1, len(res["rows"]))
            self.assertEqual(7, res["rows"][0]["seg"])
            self.assertEqual("zhang", res["rows"][0]["values"][1])
            self.assertEqual([9], res["skipped_segs"])
        finally:
            os.unlink(path)

    def test_cli_dmtables_and_dictionary_join(self):
        """DICT= + TABLE= replaces hand-written COLS in the CLI."""
        import os
        code, out = self._run(["dmtables", self.dict_path])
        self.assertEqual(0, code)
        self.assertIn("EMP", out)
        self.assertIn("ID,NAME", out)

        target = self.data_path + ".joined.csv"
        self.tmp_out.append(target)
        code, out = self._run(["dmrecover", self.data_path,
                               "DICT=" + self.dict_path, "TABLE=EMP",
                               "LAYOUT=dmdul", "OUTPUT=" + target])
        self.assertEqual(0, code, out)
        self.assertIn("offline dictionary", out)
        self.assertTrue(os.path.exists(target))
        with open(target, encoding="utf-8") as fh:
            text = fh.read()
        self.assertIn("zhang", text)
        self.assertIn("zhao", text)

    def test_cli_auto_attribution(self):
        """AUTO=1 attributes segments to dictionary tables without COLS."""
        import glob
        base = self.data_path + ".auto"
        code, out = self._run(["dmrecover", self.data_path,
                               "DICT=" + self.dict_path, "AUTO=1",
                               "LAYOUT=dmdul", "OUTPUT=" + base])
        self.assertEqual(0, code, out)
        self.assertIn("EMP", out)
        self.assertIn("confidence=", out)
        # the storage id is part of the filename so reused table names
        # cannot overwrite each other (171 DM8 regression)
        matches = glob.glob(base + ".seg*.EMP.csv")
        self.tmp_out.extend(matches)
        self.assertEqual(1, len(matches))
        with open(matches[0], encoding="utf-8") as fh:
            self.assertIn("zhao", fh.read())

    def _run_auto(self, tmp, tables, segments, *options, layout="dmdul"):
        from pathlib import Path

        dictionary = [_objs_row(name, objid) for name, objid, _ in tables]
        columns = [_cols_row(column, kind, position, 50 if kind == "VARCHAR" else 4, objid)
                   for _, objid, spec in tables
                   for position, (column, kind) in enumerate(spec, 1)]
        Path(self.dict_path).write_bytes(_mk_page(dictionary, 0) + _mk_page(columns, 1))
        if len(segments) == 1:
            segments = [*segments, segments[0]]
        image = bytearray()
        for page_no, (seg, rows) in enumerate(segments):
            page = bytearray(_mk_page(rows, page_no))
            struct.pack_into("<I", page, 0x3A, seg)
            image.extend(page)
        Path(self.data_path).write_bytes(image)
        prefix = Path(tmp) / "rows"
        rc, out = self._run(["dmrecover", self.data_path, "DICT=" + self.dict_path,
                             "AUTO=1", "LAYOUT=" + layout, f"OUT={prefix}",
                             "CHARSET=utf-8", *options])
        self.assertEqual(Path(self.data_path).read_bytes(), image)
        return rc, out, {p.name: p.read_text() for p in prefix.parent.glob("rows.*")}

    def test_auto_recovers_omitted_fixed_null(self):
        import tempfile

        body = b"\x03\x81x" + _trx_tail()
        row = struct.pack(">H", len(body) + 2) + body
        with tempfile.TemporaryDirectory() as tmp:
            rc, out, files = self._run_auto(
                tmp, [("EMP", 0x0C05, [("ID", "INT"), ("NAME", "VARCHAR")])],
                [(7, [row])])
        self.assertEqual(rc, 0, out)
        self.assertIn(",x,0,False,", files["rows.seg7.EMP.csv"])
        self.assertIn("[1]", files["rows.seg7.EMP.csv"])

    def test_auto_reports_tied_catalogue_matches(self):
        import tempfile

        spec = [("ID", "INT"), ("NAME", "VARCHAR")]
        with tempfile.TemporaryDirectory() as tmp:
            rc, out, files = self._run_auto(
                tmp, [("EMP", 0x0C05, spec), ("DEPT", 0x0C06, spec)],
                [(7, [_user_row(1, b"alice")])])
        self.assertNotEqual(rc, 0, out)
        self.assertIn("ambiguous dictionary matches: DEPT, EMP", out)
        self.assertFalse(files)

    def test_auto_reuses_best_match_for_additional_segments(self):
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            rc, out, files = self._run_auto(
                tmp, [("EMP", 0x0C05, [("ID", "INT"), ("NAME", "VARCHAR")]),
                      ("BINARY_ROWS", 0x0C06, [("ID", "INT"), ("VAL", "VARBINARY")])],
                [(7, [_user_row(1, b"\xff")]),
                 (9, [_user_row(2, b"\xfe")])])
        self.assertEqual(rc, 0, out)
        self.assertEqual(set(files), {"rows.seg7.BINARY_ROWS.csv", "rows.seg9.BINARY_ROWS.csv"})
        self.assertIn("0xff", files["rows.seg7.BINARY_ROWS.csv"])
        self.assertIn("0xfe", files["rows.seg9.BINARY_ROWS.csv"])

    def test_auto_dmdul_does_not_attribute_real_only_layout(self):
        import tempfile

        # A prefixed row can be carved by adaptive real-layout decoding, but
        # the legacy decoder cannot consume its value area exactly.
        original = _user_row(1, b"alice")
        body = b"\x02\xaa" + original[2:]
        row = struct.pack(">H", len(body) + 2) + body
        tables = [("EMP", 0x0C05, [("ID", "INT"), ("NAME", "VARCHAR")])]
        segments = [(7, [row])]
        with tempfile.TemporaryDirectory() as tmp:
            rc, out, files = self._run_auto(tmp, tables, segments)
            self.assertNotEqual(rc, 0, out)
            self.assertIn("no dictionary match; rows skipped", out)
            self.assertNotIn("bad=1", out)
            self.assertFalse(files)
            rc, out, files = self._run_auto(tmp, tables, segments, layout="real")
            self.assertEqual(rc, 0, out)
            self.assertIn("alice", files["rows.seg7.EMP.csv"])

    def test_auto_keeps_good_exports_and_reports_incomplete_csv(self):
        import tempfile

        corrupt = bytearray(_user_row(2, b"bad"))
        corrupt[2] = 2  # unsupported bitmap state
        with tempfile.TemporaryDirectory() as tmp:
            rc, out, files = self._run_auto(
                tmp, [("EMP", 0x0C05, [("ID", "INT"), ("NAME", "VARCHAR")])],
                [(7, [_user_row(1, b"alice"), bytes(corrupt)]),
                 (9, [bytes(corrupt)])])
        self.assertNotEqual(rc, 0, out)
        self.assertIn("segment 9", out)
        self.assertIn("bad=1", out)
        self.assertIn("alice", files["rows.seg7.EMP.csv"])

    def test_auto_can_scope_recovery_to_one_storage_segment(self):
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            rc, out, files = self._run_auto(
                tmp, [("EMP", 0x0C05, [("ID", "INT"), ("NAME", "VARCHAR")])],
                [(7, [_user_row(1, b"alice")]), (9, [_user_row(2, b"bob")])],
                "--segment", "9")
        self.assertEqual(rc, 0, out)
        self.assertEqual(set(files), {"rows.seg9.EMP.csv"})
        self.assertIn("bob", files["rows.seg9.EMP.csv"])

    def test_auto_deleted_selection_keeps_dictionary_inference(self):
        import tempfile

        deleted = bytearray(_user_row(2, b"bob"))
        deleted[0] |= 0x80
        with tempfile.TemporaryDirectory() as tmp:
            rc, out, files = self._run_auto(
                tmp, [("EMP", 0x0C05, [("ID", "INT"), ("NAME", "VARCHAR")])],
                [(7, [_user_row(1, b"alice"), bytes(deleted)])], "--deleted-only")
        self.assertEqual(rc, 0, out)
        csv = files["rows.seg7.EMP.csv"]
        self.assertIn("bob", csv)
        self.assertNotIn("alice", csv)

    def test_suspect_dictionary_layout_is_flagged(self):
        """Heuristic column clusters that are clearly joined noise must be
        labelled, not silently offered as a reliable table schema."""
        from dmrec.dict import table_layout_suspect
        self.assertIsNone(table_layout_suspect(
            {"cols": [{"name": "ID"}, {"name": "NAME"}]}))
        self.assertIn("duplicate", table_layout_suspect(
            {"cols": [{"name": "X"}, {"name": "X"}]}) or "")
        self.assertIn("too-many", table_layout_suspect(
            {"cols": [{"name": "C%d" % i} for i in range(40)]}) or "")

    def test_segment_samples_with_cython_parser(self):
        """Packaged build regression: Cython parse_stream rejects mmap, so
        AUTO=1's sampler must feed it plain bytes (171 DM8 crash)."""
        from unittest import mock
        from cli.handlers import _dm_segment_samples
        from dmrec.carve import parse_stream as real_parse_stream

        class FakeCython:
            def __repr__(self):
                return "<cyfunction parse_stream at 0x1>"

            def __call__(self, data, ps, protected=False):
                assert isinstance(data, bytes), "cython parser needs bytes"
                return real_parse_stream(data, ps, protected)

        with mock.patch("dmrec.carve.parse_stream", FakeCython()):
            samples = _dm_segment_samples(self.data_path)
        self.assertIn(0, samples)
        self.assertEqual(3, len(samples[0]))

    def test_cli_without_layout_source_is_rejected(self):
        """Honest boundary: no COLS and no dictionary -> clear guidance."""
        code, out = self._run(["dmrecover", self.data_path])
        self.assertNotEqual(0, code)
        self.assertIn("DICT=<SYSTEM.DBF>", out)

    def test_typed_salvage_cli(self):
        import json
        from pathlib import Path

        def run(spec, payload, meta=0):
            body = bytes([meta])+payload+_trx_tail()
            image = _mk_page([struct.pack(">H", len(body)+2)+body])
            Path(self.data_path).write_bytes(image)
            rc,out = self._run(["dmrecover",self.data_path,"COLS="+spec,
                "LAYOUT=dmdul","CHARSET=utf-8","--salvage","--strict","--page-size","8192"])
            self.assertEqual(Path(self.data_path).read_bytes(),image)
            report = json.loads(out, parse_constant=lambda token: self.fail(token))
            self.assertEqual(len(report["rows"]),1,report)
            return rc,report["rows"][0]

        for spec,payload,expected in [
            ("a:int1,b:short,c:byte",struct.pack("<bhB",-128,-300,255),[-128,-300,255]),
            ("a:decimal,b:numeric",bytes.fromhex("84c202182e833e6466"),["123.45","-1"]),
            ("a:binary(3),b:varbinary",b"\0\xffA\x82\x80\0",[{"hex":"00ff41"},{"hex":"8000"}]),
            ("a:varchar:gbk,b:varchar",b"\x82"+"中".encode("gbk")+b"\x83"+"文".encode(),["中","文"]),
        ]:
            with self.subTest(spec=spec):
                rc,row = run(spec,payload)
                self.assertEqual(rc,0,row)
                self.assertEqual(row["values"],expected)

        for kind,payload,error,meta in [
            ("float8",struct.pack("<d",float("inf")),"nonfinite_float",0),
            ("decimal",bytes.fromhex("82c1ff"),"invalid_decimal",0),
            ("varchar",b"\x82ab","unresolved_lob",1),
            ("varchar",b"\x89ab","broken_varlen",0),
        ]:
            with self.subTest(error=error):
                # Fixed fields are stored before variable payloads.
                data = payload+b"*" if kind=="float8" else b"*"+payload
                rc,row = run("v:"+kind+",id:byte",data,meta)
                self.assertEqual(rc,1,row)
                self.assertEqual(row["values"][1],42)
                self.assertEqual(row["decode_warnings"][0]["error"],error)

        rc,row = run("a:varchar,b:varchar,c:varchar,d:int4",
                     struct.pack("<i", -900)+b"\x81X\x90bad")
        self.assertEqual(rc,1)
        self.assertEqual(row["values"][0],"X")
        self.assertEqual(row["values"][2],{"error":"unknown_boundary"})
        self.assertEqual(row["values"][3],-900)
        self.assertEqual(row["decode_warnings"][0]["column"],2)

    def test_real_layout_recovers_typed_fields_with_calibrated_tail(self):
        import json
        from pathlib import Path

        key = struct.pack("<i", 45)
        cases = (
            ("omitted null", "id:int4,name:varchar,note:varchar", 12,
             key + b"\x84note", [45, None, "note"], None),
            ("binary widths", "id:int4,fixed:binary(2),value:varbinary", 0,
             key + b"\xff\0\x82\x80\x00", [45, {"hex": "ff00"}, {"hex": "8000"}], None),
            ("column encoding", "id:int4,name:varchar:gbk,note:varchar", 0,
             key + b"\x82" + "中".encode("gbk") + b"\x83yes", [45, "中", "yes"], None),
            ("LOB locator", "id:int4,note:varchar", 4,
             key + b"\x82\x00\xff", [45, {"_lob": "00ff"}], "unresolved_lob"),
            ("invalid decimal", "id:int4,value:decimal", 0,
             key + bytes.fromhex("82c1ff"), [45, {"hex": "c1ff", "error": "invalid_decimal"}],
             "invalid_decimal"),
            ("transaction id", "id:int4", 0, key, [45], None),
            ("truncated variable value", "id:int4,name:varchar", 0,
             key + b"\x9fx", [45, {"hex": "9f78", "error": "broken_varlen"}], "broken_varlen"),
        )
        for name, spec, meta, payload, values, error in cases:
            with self.subTest(name=name):
                body = bytes([meta]) + payload + _trx_tail(0x123456789abc)
                row = struct.pack(">H", len(body)+2) + body
                image = _mk_page([row])
                Path(self.data_path).write_bytes(image)
                rc, out = self._run(["dmrecover", self.data_path, "COLS="+spec, "LAYOUT=real",
                                     "CHARSET=utf-8", "--salvage", "--strict", "--page-size", "8192"])
                self.assertEqual(Path(self.data_path).read_bytes(), image)
                result = json.loads(out)
                self.assertEqual(rc, int(bool(error)), result)
                self.assertEqual(len(result["rows"]), 1, result)
                recovered = result["rows"][0]
                self.assertEqual(recovered["values"], values)
                if name == "transaction id":
                    self.assertEqual(recovered["trx_id"], 0x123456789abc)
                if error:
                    self.assertEqual(recovered["decode_warnings"][0]["error"], error)

    def test_real_layout_excludes_heuristic_rows_from_sql_replay(self):
        from pathlib import Path
        import tempfile

        candidate = bytearray(_user_row(45, b"first"))
        candidate[-13] = 0x10  # This tail has no calibrated rollback sentinel.
        image = _mk_page([bytes(candidate)], 0) + _mk_page([_user_row(46, b"second")], 1)
        Path(self.data_path).write_bytes(image)
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp)/"recovery.sql"
            rc, out = self._run(["dmrecover", self.data_path, "COLS=id:int4,name:varchar",
                                 "LAYOUT=real", "FORMAT=sql", "TABLE=EMP", f"OUT={target}"])
            self.assertEqual(rc, 1, out)
            self.assertTrue(target.is_file(), out)
            sql = target.read_text()
            self.assertIn("layout_not_verified", sql)
            self.assertEqual(sql.count("INSERT INTO"), 1, sql)
            self.assertIn("VALUES (46, 'second')", sql)
        self.assertEqual(Path(self.data_path).read_bytes(), image)

    def test_verified_pages_skip_wrong_digest(self):
        import hashlib, json, tempfile
        from pathlib import Path
        good = _mk_page([_mk_row((17,"ok",1.5,"end"))], 1)
        with tempfile.TemporaryDirectory() as folder:
            manifest = Path(folder)/"pages.json"
            manifest.write_text(json.dumps(["0"*64, hashlib.sha256(good).hexdigest()]))
            Path(self.data_path).write_bytes(b"head"+good+good)
            rc, out = self._run(["dmrecover", self.data_path,
                "COLS=id:int4,name:varchar,salary:float8,note:varchar","LAYOUT=dmdul",
                "--salvage","--page-size","8192","--strict","--base-offset","4",
                "--page-hashes",str(manifest)])
            self.assertEqual(rc, 1)
            report = json.loads(out)
            self.assertEqual(report["unparsed_ranges"], [[0,1]])
            item, = report["rows"]
            self.assertEqual(item["file_offset"], 4+PS+64)

    def test_mapped_donors_cli(self):
        import hashlib, json, tempfile
        from pathlib import Path
        row = _mk_row((123, "中文", 8.5, "ok"))
        good = _mk_page([row], 0)
        mask = bytes([73])*PS
        parity = bytes(a^b for a,b in zip(good,mask))
        sectors = [good[i:i+512] for i in range(0,PS,512)]
        for mode, primary, donors, parts in [
            ("concat", good[:70], [b"xx"+good[120:],good[70:120]],
             [[0,0,70],[2,0,50],[1,2,PS-120]]),
            ("xor", b"", [mask,b"xxx"+parity], [[1,0,PS],[2,3,PS]]),
            ("stripe", b"", [b"".join(sectors[::2]),b"".join(sectors[1::2])],
             [[1,0,PS//2],[2,0,PS//2]]),
            ("sparse", b"", [good[:150]+good[-16:]], [[1,0,150,0],[1,150,16,PS-16]]),
            ("patch", good[:65]+b"X"*5+good[70:], [b"xx"+good[65:70]], [[1,2,5,65]]),
            ("prefix", good[:76], [bytes(76)+good[76:]], None),
        ]:
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as folder:
                root = Path(folder)
                hashes, mapping = root/"hashes", root/"map"
                hashes.write_text(json.dumps([hashlib.sha256(good).hexdigest()]))
                args = ["dmrecover", str(root/"0"),
                        "COLS=id:int4,name:varchar,salary:float8,note:varchar",
                        "LAYOUT=dmdul","CHARSET=utf-8","--salvage","--page-size","8192",
                        "--strict","--raw-rows","--page-hashes",str(hashes)]
                for i, data in enumerate([primary]+donors):
                    (root/str(i)).write_bytes(data)
                    if i:
                        args.extend(["--mirror",str(root/str(i))])
                if parts:
                    mapping.write_text(json.dumps({"0":dict(mode=mode,parts=parts)}))
                    args.extend(["--page-map",str(mapping)])
                rc, output = self._run(args)
                self.assertEqual(rc,0,output)
                report = json.loads(output)
                self.assertEqual(report["page_checks"][0]["method"], mode)
                item, = report["rows"]
                self.assertEqual(item["raw_hex"], row.hex())
                self.assertEqual(item["values"], [123,"中文",8.5,"ok"])
                hashes.write_text(json.dumps(["0"*64]))
                rc, output = self._run(args)
                self.assertEqual(rc,1)
                self.assertEqual(json.loads(output)["rows"],[])
                for i, data in enumerate([primary]+donors):
                    self.assertEqual((root/str(i)).read_bytes(),data)

    def test_extended_page_maps_cli(self):
        import hashlib
        import json
        import tempfile
        from pathlib import Path

        row = _mk_row((123, "中文", 8.5, "ok"))
        good = _mk_page([row], 0)
        block = 128
        lanes = [b"".join(good[i:i+block] for i in range(lane*block, PS, 2*block))
                 for lane in (0, 1)]
        cut, end = 65, 130
        mask = bytes([0xA3])*(end-cut)
        parity = bytes(a^b for a,b in zip(good[cut:end], mask))
        base = good[:cut] + bytes(end-cut) + good[end:]
        cases = {
            "recipe_fallback": (b"", [b"\xff"*150+good[:150], good[150:]], [
                dict(mode="concat", parts=[[1,0,150],[2,0,PS-150]]),
                dict(mode="concat", parts=[[1,150,150],[2,0,PS-150]])], "concat"),
            "stripe_width": (b"", lanes,
                dict(mode="stripe", stripe_bytes=block, parts=[[1,0,PS//2],[2,0,PS//2]]), "stripe"),
            "xor_patch": (base, [mask,parity],
                dict(mode="xor_patch", parts=[[1,0,end-cut,cut],[2,0,end-cut,cut]]), "xor_patch"),
            "sparse_overlap": (b"", [good[:120],good[100:150]+good[-16:]],
                dict(mode="sparse_overlap", parts=[[1,0,120,0],[2,0,50,100],[2,50,16,PS-16]]),
                "sparse_overlap"),
            "missing_mirror": (b"", [None,good], None, "mirror"),
        }
        for name, (primary, donors, recipe, method) in cases.items():
            with self.subTest(name=name), tempfile.TemporaryDirectory() as folder:
                root = Path(folder)
                hashes, mapping = root/"hashes", root/"map"
                args = ["dmrecover", str(root/"0"),
                        "COLS=id:int4,name:varchar,salary:float8,note:varchar",
                        "LAYOUT=dmdul","CHARSET=utf-8","--salvage","--page-size",str(PS),
                        "--strict","--raw-rows","--page-hashes",str(hashes)]
                for i, data in enumerate([primary]+donors):
                    if data is not None:
                        (root/str(i)).write_bytes(data)
                    if i:
                        args.extend(["--mirror",str(root/str(i))])
                if recipe:
                    mapping.write_text(json.dumps({"0":recipe}))
                    args.extend(["--page-map",str(mapping)])
                hashes.write_text(json.dumps([hashlib.sha256(good).hexdigest()]))
                rc, output = self._run(args)
                self.assertEqual(rc,0,output)
                report = json.loads(output)
                check, = report["page_checks"]
                self.assertEqual(check["method"], method)
                if name == "recipe_fallback":
                    self.assertEqual(check["recipe_index"], 1)
                if name == "missing_mirror":
                    self.assertEqual(check["inputs"], [2])
                    self.assertEqual(check["unavailable_mirrors"], [1])
                item, = report["rows"]
                self.assertEqual((item["raw_hex"],item["values"]),
                                 (row.hex(), [123,"中文",8.5,"ok"]))
                if name == "sparse_overlap":
                    (root/"2").write_bytes(bytes([donors[1][0]^1])+donors[1][1:])
                    rc, output = self._run(args)
                    self.assertNotEqual(rc, 0, output)
                    self.assertEqual(json.loads(output)["rows"], [])
                    (root/"2").write_bytes(donors[1])
                hashes.write_text(json.dumps(["0"*64]))
                rc, output = self._run(args)
                self.assertEqual(rc,1)
                self.assertEqual(json.loads(output)["rows"],[])
                for i, data in enumerate([primary]+donors):
                    if data is not None:
                        self.assertEqual((root/str(i)).read_bytes(),data)

    def test_verified_additional_sources_cli(self):
        import hashlib
        import json
        import tempfile
        from pathlib import Path

        row = _mk_row((123, "中文", 8.5, "ok"))
        good = _mk_page([row], 0)
        cut = 2187
        scenarios = (
            ("prefix", [b"X"*123+good[123:], good[:123]], None, [1, 0]),
            ("patch", [b"X"*PS, good[:123]+b"Y"*7000+good[7123:], good[123:7123]],
             [[2, 0, 7000, 123]], [1, 2]),
            ("runs", [good[:65]+b"X"*4300+good[4365:],
                      good[:4370]+b"Y"*(PS-4376)+good[-6:]], None, [0, 1]),
            ("torn_join", [good[:cut]+b"X"*(PS-cut), b"Y"*cut+good[cut:]], None, [0, 1]),
            ("dword_order", [b"".join(good[i:i+4][::-1] for i in range(0, PS, 4))], None, [0]),
        )
        for method, images, parts, inputs in scenarios:
            with self.subTest(method=method), tempfile.TemporaryDirectory() as folder:
                root = Path(folder)
                hashes, mapping = root/"hashes", root/"map"
                args = ["dmrecover", str(root/"0"),
                        "COLS=id:int4,name:varchar,salary:float8,note:varchar",
                        "LAYOUT=dmdul", "CHARSET=utf-8", "--salvage", "--page-size", str(PS),
                        "--strict", "--raw-rows", "--page-hashes", str(hashes)]
                for i, data in enumerate(images):
                    (root/str(i)).write_bytes(data)
                    if i:
                        args.extend(["--mirror", str(root/str(i))])
                if parts:
                    mapping.write_text(json.dumps({"0":dict(mode="patch", parts=parts)}))
                    args.extend(["--page-map", str(mapping)])
                hashes.write_text(json.dumps([hashlib.sha256(good).hexdigest()]))
                rc, output = self._run(args)
                self.assertEqual(rc, 0, output)
                report = json.loads(output)
                check, = report["page_checks"]
                self.assertTrue(check["verified"])
                self.assertEqual((check["method"], check["inputs"]), (method, inputs))
                if method == "torn_join":
                    self.assertEqual(check["cut"], cut)
                if method == "prefix":
                    self.assertEqual(check["prefix_bytes"], 123)
                if method == "patch":
                    self.assertEqual(check["base_copy"], 1)
                item, = report["rows"]
                self.assertEqual(item["raw_hex"], row.hex())
                self.assertEqual(item["values"], [123, "中文", 8.5, "ok"])
                hashes.write_text(json.dumps(["0"*64]))
                rc, output = self._run(args)
                self.assertEqual(rc, 1)
                self.assertEqual(json.loads(output)["rows"], [])
                self.assertEqual([(root/str(i)).read_bytes() for i in range(len(images))], images)

    def test_verified_dm_wrappers_and_donor_failures_cli(self):
        import hashlib
        import json
        import tempfile
        import zlib
        from pathlib import Path

        row = _mk_row((123, "中文", 8.5, "ok"))
        good = _mk_page([row], 1)
        digest = hashlib.sha256(good).hexdigest()
        for mode in ("wrapper_tail", "missing_alternative", "split_stream",
                     "rotated_mirror", "xor_tail"):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                primary, mirror, second, hashes, mapping = [
                    root/name for name in ("primary", "mirror", "second", "hashes", "mapping")]
                args = ["dmrecover", str(primary),
                        "COLS=id:int4,name:varchar,salary:float8,note:varchar",
                        "LAYOUT=dmdul", "CHARSET=utf-8", "--salvage", "--strict",
                        "--raw-rows", "--page-size", str(PS), "--page-hashes", str(hashes)]
                sources = {primary: bytes(PS)}
                spec = None
                if mode == "wrapper_tail":
                    sources[primary] = b"header" + good + b"archive footer"
                    args += ["--base-offset", "6", "--pages", "0:1"]
                    method = "primary"
                elif mode == "missing_alternative":
                    sources[mirror] = b"marker" + good
                    args += ["--mirror", str(mirror), "--mirror", str(second)]
                    spec = dict(mode="sparse_choices", parts=[[2, 0, PS, 0], [1, 6, PS, 0]])
                    method = "sparse_choices"
                elif mode == "split_stream":
                    payload = zlib.compress(good)
                    cut = len(payload)//2
                    sources[primary] = payload[:cut]
                    sources[mirror] = payload[cut:]
                    args += ["--mirror", str(mirror)]
                    spec = dict(mode="zlib", parts=[[0, 0, cut], [1, 0, len(payload)-cut]])
                    method = "zlib"
                elif mode == "rotated_mirror":
                    sources[mirror] = good[512:] + good[:512]
                    args += ["--mirror", str(mirror)]
                    method = "rotate"
                else:
                    cut = 512
                    tail = good[cut:]
                    sources[primary] = good[:cut+17]
                    sources[mirror] = bytes([231])*len(tail)
                    sources[second] = bytes(x ^ 231 for x in tail)
                    args += ["--mirror", str(mirror), "--mirror", str(second)]
                    spec = dict(mode="xor_patch", parts=[
                        [1, 0, len(tail), cut], [2, 0, len(tail), cut]])
                    method = "xor_patch"
                for path, data in sources.items():
                    path.write_bytes(data)
                if spec:
                    mapping.write_text(json.dumps({"0": spec}))
                    args += ["--page-map", str(mapping)]
                hashes.write_text(json.dumps([digest]))
                code, out = self._run(args)
                self.assertEqual(code, 0, out)
                result = json.loads(out)
                item, = result["rows"]
                self.assertEqual(item["raw_hex"], row.hex())
                check, = result["page_checks"]
                self.assertTrue(check["verified"])
                self.assertEqual(check["method"], method)
                if mode == "wrapper_tail":
                    self.assertEqual(result["source_bytes_after_manifest"], len(b"archive footer"))
                    code, out = self._run(args[:-2])
                    self.assertEqual(code, 1, out)
                    self.assertIn("manifest does not cover source", out)
                elif mode == "missing_alternative":
                    self.assertEqual(check["unavailable_parts"], [0])
                    self.assertEqual(check["inputs"], [1])
                elif mode == "rotated_mirror":
                    self.assertEqual(check["inputs"], [1])
                elif mode == "xor_tail":
                    self.assertEqual(check["base_prefix_bytes"], cut+17)
                hashes.write_text(json.dumps(["0"*64]))
                code, out = self._run(args)
                self.assertEqual(code, 1, out)
                self.assertEqual(json.loads(out)["rows"], [])
                for path, data in sources.items():
                    self.assertEqual(path.read_bytes(), data)

    def test_recover_incomplete_dm_captures_cli(self):
        import gzip
        import hashlib
        import json
        import tempfile
        import zlib
        from pathlib import Path

        row = _mk_row((123, "中文", 8.5, "ok"))
        good = _mk_page([row], 1)
        digest = hashlib.sha256(good).hexdigest()
        for mode in ("missing_primary", "sparse_digest", "patch", "sparse_choices", "gzip", "zlib"):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                primary, mirror, hashes, mapping = [root/n for n in ("primary", "mirror", "hashes", "map")]
                args = ["dmrecover", str(primary), "COLS=id:int4,name:varchar,salary:float8,note:varchar",
                        "LAYOUT=dmdul", "CHARSET=utf-8", "--salvage", "--page-size", str(PS),
                        "--strict", "--raw-rows", "--page-hashes", str(hashes)]
                sources = {}
                recipe = None
                manifest = [digest]
                if mode == "missing_primary":
                    sources[mirror] = b"wrap"+good
                    args += ["--mirror", str(mirror), "--base-offset", "4"]
                elif mode == "sparse_digest":
                    sources[primary] = _mk_page([_mk_row((999, "旧行", 0.0, "skip"))], 0)+good
                    manifest = [None, digest]
                    args += ["--pages", "1:2"]
                elif mode == "patch":
                    cut = PS//2
                    sources.update({primary: good[:cut], mirror: b"x"*17+good[cut:]})
                    recipe = dict(mode="patch", parts=[[1, 17, PS-cut, cut]])
                elif mode == "sparse_choices":
                    left = bytearray(good[:120])
                    left[110] ^= 1
                    sources.update({primary: bytes(left), mirror: good[100:180]+good[-16:]})
                    recipe = dict(mode="sparse_choices", parts=[
                        [0, 0, 120, 0], [1, 0, 80, 100], [1, 80, 16, PS-16]])
                else:
                    packed = (gzip.compress if mode == "gzip" else zlib.compress)(good)
                    sources[primary] = b"wrapped"+packed
                    recipe = dict(mode=mode, parts=[[0, 7, len(packed)]])

                for path, data in sources.items():
                    path.write_bytes(data)
                if recipe:
                    mapping.write_text(json.dumps({"0": recipe}))
                    args += ["--page-map", str(mapping)]
                    if mirror in sources:
                        args += ["--mirror", str(mirror)]
                hashes.write_text(json.dumps(manifest))
                code, output = self._run(args)
                self.assertEqual(code, 0, output[:500])
                report = json.loads(output)
                check, = report["page_checks"]
                self.assertTrue(check["verified"])
                item, = report["rows"]
                self.assertEqual(item["values"], [123, "中文", 8.5, "ok"])
                self.assertEqual(item["raw_hex"], row.hex())
                if mode == "missing_primary":
                    self.assertEqual(check["method"], "mirror")
                    self.assertTrue(report["primary_unavailable"])
                    self.assertFalse(primary.exists())
                elif mode == "sparse_digest":
                    self.assertEqual(item["page"], 1)
                    code, output = self._run(args[:-2])
                    self.assertEqual(code, 1, output[:500])
                    report = json.loads(output)
                    self.assertEqual(report["page_checks"][0]["method"], "missing_digest")
                    self.assertEqual([r["values"][0] for r in report["rows"]], [123])
                else:
                    self.assertEqual(check["method"], mode)
                    if mode == "patch":
                        self.assertEqual(check["base_prefix_bytes"], cut)
                    elif mode in ("gzip", "zlib"):
                        recipe["parts"][0][2] -= 1
                        mapping.write_text(json.dumps({"0": recipe}))
                        code, output = self._run(args)
                        self.assertEqual(code, 1, output[:500])
                        self.assertEqual(json.loads(output)["rows"], [])
                        recipe["parts"][0][2] += 1
                        mapping.write_text(json.dumps({"0": recipe}))
                manifest[-1] = "0"*64
                hashes.write_text(json.dumps(manifest))
                code, output = self._run(args)
                self.assertEqual(code, 1, output[:500])
                self.assertEqual(json.loads(output)["rows"], [])
                for path, data in sources.items():
                    self.assertEqual(path.read_bytes(), data)

    def test_mapped_range_validation(self):
        import hashlib, json, tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            hashes, mapping, src = root/"hashes", root/"map", root/"empty"
            src.write_bytes(b"")
            hashes.write_text(json.dumps([hashlib.sha256(bytes(PS)).hexdigest()]))
            def run(mode, parts):
                mapping.write_text(json.dumps({"0":dict(mode=mode,parts=parts)}))
                return scan_file(str(src), COLS, salvage=True, page_size=PS,
                                 page_hashes=str(hashes), page_map=str(mapping))
            for mode, parts in [
                ("concat", [[1,0,PS]]),
                ("patch", [[0,0,10,0],[0,10,2,9]]),
                ("sparse", [[0,0,10,PS-1]]),
                ("stripe", [[0,0,512],[0,512,PS-512]]),
                ("xor", [[0,0,PS-1],[0,0,PS]]),
            ]:
                with self.subTest(mode=mode), self.assertRaises(ValueError):
                    run(mode, parts)
            # A missing mapped byte must not become an implicit zero.
            report = run("sparse", [[0,0,1,0]])
            self.assertFalse(report["page_checks"][0]["verified"])
            self.assertEqual(report["unparsed_ranges"], [[0,1]])

    def test_verified_pages_cli(self):
        import hashlib, json, tempfile
        from pathlib import Path
        row = _mk_row((123, "中文", 8.5, "ok"))
        good = _mk_page([row], 0)
        def damage(*positions):
            data = bytearray(good)
            for pos, mask in positions:
                data[pos] ^= mask
            return bytes(data)
        for method, images in {
            "mirror": [good[:70], good],
            "sectors": [damage((67,1)), damage((PS-10,1))],
            "runs": [damage((67,1)), damage((71,1))],
            "bit_vote": [damage((67,m)) for m in (1,2,4)],
            "rotate": [good[512:]+good[:512]],
            "swap": [good[-512:]+good[512:-512]+good[:512]],
            "failed": [damage((67,1))],
        }.items():
            with self.subTest(method=method), tempfile.TemporaryDirectory() as folder:
                manifest = Path(folder)/"hashes.json"
                manifest.write_text(json.dumps([hashlib.sha256(good).hexdigest()]))
                files = [Path(folder)/str(i) for i in range(len(images))]
                args = ["dmrecover", str(files[0]),
                        "COLS=id:int4,name:varchar,salary:float8,note:varchar",
                        "LAYOUT=dmdul","CHARSET=utf-8","--salvage","--page-size","8192",
                        "--strict","--raw-rows","--page-hashes",str(manifest)]
                for i, path in enumerate(files):
                    path.write_bytes(images[i])
                    if i:
                        args.extend(["--mirror", str(path)])
                rc, out = self._run(args)
                self.assertEqual(rc, int(method=="failed"), out)
                self.assertEqual([p.read_bytes() for p in files], images)
                report = json.loads(out)
                self.assertEqual(report["page_checks"][0]["method"], method)
                if method == "failed":
                    self.assertEqual(report["rows"], [])
                    self.assertEqual(report["unparsed_ranges"], [[0,1]])
                else:
                    item, = report["rows"]
                    self.assertEqual(item["raw_hex"], row.hex())
                    self.assertEqual(item["values"], [123,"中文",8.5,"ok"])

    def test_heap_salvage_cli(self):
        import json
        from pathlib import Path
        rows = [_mk_row((i, "张三", 2.5, "end"), i == 1) for i in range(4)]
        width = len(rows[0])
        for mode in ("count", "short", "water", "little", "last", "gap", "missing"):
            with self.subTest(mode=mode):
                page = bytearray(_mk_page(rows))
                expected = [0, 1, 2, 3]
                if mode == "count":
                    struct.pack_into("<H", page, 0x24, 0)
                elif mode == "short":
                    del page[64+4*width:]
                elif mode == "water":
                    struct.pack_into("<H", page, 0x26, 64+width)
                elif mode in ("little", "last"):
                    pos = 64 + width * (1 if mode == "little" else 3)
                    page[pos:pos+2] = page[pos:pos+2][::-1]
                elif mode == "gap":
                    # Missing second slot and broken third row split the chain.
                    struct.pack_into("<H", page, PS-14, 0)
                    struct.pack_into(">H", page, 64+2*width, 0)
                    expected = [0, 1, 3]
                else:
                    struct.pack_into("<H", page, 0x2c, 5)
                Path(self.data_path).write_bytes(page)
                rc, out = self._run(["dmrecover", self.data_path,
                    "COLS=id:int4,name:varchar,salary:float8,note:varchar",
                    "LAYOUT=dmdul", "CHARSET=utf-8", "--salvage", "--page-size",
                    "8192", "--raw-rows", "--strict"])
                result = json.loads(out)
                self.assertEqual([r["values"][0] for r in result["rows"]], expected)
                self.assertEqual(result["deleted"], 1)
                self.assertEqual(rc, 1)
                self.assertTrue(result["damaged_pages"])
                for r in result["rows"]:
                    start = r["file_offset"]
                    self.assertEqual(r["raw_hex"], page[start:start+width].hex())
                self.assertEqual(Path(self.data_path).read_bytes(), page)

    def test_target_salvage(self):
        import json
        from pathlib import Path
        first = _mk_row((11,"a",1.0,"x"))
        second = _mk_row((22,"b",2.0,"y"), deleted=True)
        page = bytearray(_mk_page([second], 91))
        struct.pack_into("<I",page,0x3a,70001)
        image = _mk_page([first],7)+page
        for flag, extra, expected in [
                ("--base-offset",["5"],[11,22]),
                ("--pages",["1:2"],[22]),
                ("--segment",["70001"],[22]),
                ("--logical-page",["2:91"],[22]),
                ("--deleted-only",[],[22]),
                ("--raw-rows",[],[11,22]),
                ("--strict",[],[11,22])]:
            with self.subTest(flag=flag):
                data = (b"start" if flag == "--base-offset" else b"")+image
                if flag == "--strict":
                    data += bytes(PS)
                Path(self.data_path).write_bytes(data)
                rc,out = self._run(["dmrecover",self.data_path,
                    "COLS=id:int4,name:varchar,salary:float8,note:varchar",
                    "LAYOUT=dmdul","--salvage","--page-size","8192",flag,*extra])
                self.assertEqual(rc,int(flag=="--strict"),out)
                report = json.loads(out)
                self.assertEqual([r["values"][0] for r in report["rows"]],expected)
                last = report["rows"][-1]
                self.assertEqual(last["page_no"],91)
                off = last["file_offset"]
                self.assertEqual(data[off:off+last["length"]],second)
                if flag == "--raw-rows":
                    self.assertEqual(last["raw_hex"],second.hex())
                if flag == "--pages":
                    self.assertEqual(report["unparsed_ranges"],[])
                self.assertEqual(Path(self.data_path).read_bytes(),data)

    def test_ambiguous_logical_page(self):
        import json
        from pathlib import Path
        data = b"".join(_mk_page([_user_row(n,b"a")],91) for n in (1,2))
        Path(self.data_path).write_bytes(data)
        args = ["dmrecover",self.data_path,"COLS=id:int4,name:varchar",
                "LAYOUT=dmdul","--salvage","--page-size","8192","--strict",
                "--logical-page","2:91"]
        rc,out = self._run(args)
        self.assertEqual(rc,1,out)
        report = json.loads(out)
        self.assertTrue(report["ambiguous_address"])
        self.assertEqual([r["page"] for r in report["rows"]],[0,1])
        self.assertNotEqual(self._run(args+["--pages","1:3"])[0],0)
        self.assertNotEqual(self._run(args+["--base-offset","-1"])[0],0)

    def test_binary_business_fields_cli(self):
        import json
        from pathlib import Path
        cases = [
            ("uuid_be", bytes(range(16)), "00010203-0405-0607-0809-0a0b0c0d0e0f", None),
            ("epoch_ms_le", struct.pack("<q",-1), "1969-12-31T23:59:59.999Z", bytes([127])*8),
            ("ymd_le", struct.pack("<I",20240229), "2024-02-29", struct.pack("<I",20230229)),
            ("utf16le(6)", "达梦 ".encode("utf-16-le"), "达梦 ", bytes(5)+bytes([216])),
            ("bcd:2(4)", bytes.fromhex("0123456d"), "-1234.56", bytes.fromhex("01234a6d")),
            ("flag8", bytes([1]), 1, bytes([2])),
        ]
        for kind, payload, expected, damaged in cases:
            with self.subTest(kind=kind):
                def make(value):
                    body = bytes(1)+value+struct.pack("<i",-7)+bytes([130])+b"ok"+_trx_tail()
                    return struct.pack(">H",len(body)+2)+body
                rows = [make(payload)]
                if damaged:
                    rows.append(make(damaged))
                image = _mk_page(rows,0)
                Path(self.data_path).write_bytes(image)
                args = ["dmrecover",self.data_path,"COLS=x:"+kind+",n:int4,t:varchar",
                        "LAYOUT=dmdul","--salvage","--page-size","8192","--strict"]
                rc,out = self._run(args)
                report = json.loads(out)
                self.assertEqual(len(report["rows"]),len(rows),out)
                self.assertEqual(report["rows"][0]["values"],[expected,-7,"ok"])
                self.assertEqual(rc,int(bool(damaged)),out)
                if damaged:
                    item = report["rows"][1]
                    self.assertEqual(item["values"][1:],[-7,"ok"])
                    self.assertEqual(item["decode_warnings"][0]["hex"],damaged.hex())
                self.assertEqual(Path(self.data_path).read_bytes(),image)

    def test_business_null_and_scale(self):
        cols = [dict(type="uuid_be"), dict(type="bcd:3",size=2),dict(type="flag8")]
        for placeholder in (b"",bytes(16)):
            body = bytes([3])+placeholder+bytes.fromhex("007f00")+_trx_tail()
            self.assertEqual(decode_row(body,cols)["values"],[None,"0.007",0])
        from dmrec.rows import DmRowError
        for kind in ("bcd:4","bcd:-1","bcd:","utf16le"):
            with self.assertRaises(DmRowError):
                decode_row(bytes(4)+_trx_tail(),[dict(type=kind,size=1)])

    def test_cli_row_evidence(self):
        import json
        from pathlib import Path
        valid = _mk_row((None,None,37.5,"note"))
        invalid = _mk_row((1,bytes([255]),3.0,"ok"))
        bad = bytearray(valid)
        bad[2] = 2
        data = _mk_page([valid,valid,invalid,bytes(bad)],0)+bytes(PS)+b"end"
        Path(self.data_path).write_bytes(data)
        args = ["dmrecover",self.data_path,"COLS=id:int4,name:varchar,salary:float8,note:varchar",
                "LAYOUT=dmdul","CHARSET=utf-8","--salvage","--page-size","8192"]
        code,out = self._run(args)
        self.assertEqual(code,0,out)
        report = json.loads(out)
        self.assertEqual(report["rows"][0]["values"],[None,None,37.5,"note"])
        self.assertEqual(report["rows"][2]["decode_warnings"][0]["hex"],"ff")
        self.assertEqual(report["rejected_rows"][0]["raw_hex"],bad.hex())
        self.assertEqual(report["unparsed_ranges"],[[1,2]])
        self.assertEqual(report["trailing_bytes"],3)
        self.assertTrue(report["incomplete"])
        self.assertEqual(Path(self.data_path).read_bytes(),data)

    def test_preserve_multiplicity(self):
        from pathlib import Path
        values = (1,"abc",37.5,"test")
        row = _mk_row(values)
        Path(self.data_path).write_bytes(_mk_page([row,row],0)+_mk_page([_mk_row(values,True)],1))
        report = scan_file(self.data_path,COLS,page_size=PS)
        self.assertEqual((report["live"],report["deleted"]),(2,1))

        import csv
        output = self.data_path + ".dups.csv"
        self.tmp_out.append(output)
        code, out = self._run(["dmrecover",self.data_path,
            "COLS=id:int4,name:varchar,salary:float8,note:varchar",
            "LAYOUT=dmdul","OUTPUT="+output])
        self.assertEqual(code,0,out)
        with open(output, encoding="utf-8") as f:
            records = list(csv.DictReader(f))
        self.assertEqual([r["_deleted"] for r in records],["False","False","True"])

    def test_salvage_rowid_conflict(self):
        from unittest.mock import patch
        with patch("dmrec.carve.decode_row_real",return_value=dict(values=[99],clu_rowid=7)):
            result = scan_file(self.data_path,[COLS[0]],layout="real",page_size=PS,salvage=True)
        self.assertEqual(result["rows"][0]["values"],[99])
        self.assertEqual(result["rows"][0]["cluster_rowid_candidate"],7)
        self.assertEqual(result["id_fixed"],0)
        self.assertTrue(result["incomplete"])

    def test_cli_damage_evidence(self):
        import json
        from pathlib import Path
        data = DamageTest().broken()
        Path(self.data_path).write_bytes(data)
        args = ["dmrecover", self.data_path,
                "COLS=id:int4,name:varchar,salary:float8,note:varchar",
                "LAYOUT=dmdul", "CHARSET=utf-8"]
        code, out = self._run(args + ["--salvage", "--page-size", "8192"])
        self.assertEqual(code, 0, out)
        report = json.loads(out)
        self.assertEqual(report["rows"][0]["source"], "adjacent_slots")
        self.assertEqual(len(report["rows"]), 2)
        self.assertNotEqual(self._run(args + ["FORMAT=sql", "--salvage"])[0], 0)
        self.assertEqual(Path(self.data_path).read_bytes(), data)

    def test_lossless_exports(self):
        import csv, json, tempfile
        from pathlib import Path
        src = Path(self.data_path)
        for mode in ("order","binary","nulls","encoding","sql","deleted","lob","existing","sqlraw"):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as d:
                name = {"sqlraw":b"\xff\0","binary":b"\xff\0","nulls":None,"encoding":b"\xff",
                        "deleted":"a\nSELECT 1;","sql":"O'Brien"}.get(mode,"abc")
                row = bytearray(_mk_row((45,name,37.5,""),mode=="deleted"))
                if mode == "lob":
                    row[2] |= 4
                image = _mk_page([bytes(row)],0)+_mk_page([bytes(row)],1)
                src.write_bytes(image)
                sql = mode in ("sql","deleted","lob","sqlraw")
                target = Path(d)/"result"
                if mode == "existing":
                    target.hardlink_to(src)
                args = ["dmrecover",str(src),"TABLE=APP.EMP","CHARSET=utf-8",
                        "COLS=id:int4,name:"+("raw" if mode in ("binary","sqlraw") else "varchar")+",salary:float8,note:varchar",
                        "LAYOUT="+("real" if mode=="order" else "dmdul"),
                        "FORMAT="+("sql" if sql else "csv"),"OUTPUT="+str(target)]
                code, out = self._run(args)
                self.assertEqual(src.read_bytes(),image)
                if mode=="existing":
                    self.assertNotEqual(code,0)
                    continue
                if sql:
                    lines = target.read_text().splitlines()
                    if mode=="sqlraw":
                        self.assertEqual(code,0,out)
                        self.assertIn("HEXTORAW('ff00')",lines[1])
                    elif mode=="sql":
                        self.assertEqual(code,0,out)
                        self.assertIn('INSERT INTO "APP"."EMP" ("ID", "NAME", "SALARY", "NOTE") VALUES (45, \'O\'\'Brien\', 37.5, \'\');',lines)
                    else:
                        self.assertNotEqual(code,0)
                        self.assertIn("SQL review only",out)
                        self.assertTrue(all(line.startswith("--") for line in lines))
                        self.assertIn("616263" if mode=="lob" else "SELECT 1;",lines[1])
                    continue
                with target.open(newline="") as f:
                    item = next(csv.DictReader(f))
                if mode=="order":
                    self.assertEqual((item["name"],item["salary"]),("abc","37.5"))
                if mode=="binary":
                    self.assertEqual(item["name"],"0xff00")
                if mode=="nulls":
                    self.assertEqual(json.loads(item["_null_columns"]),[2])
                if mode=="encoding":
                    self.assertEqual(json.loads(item["_warnings"])[0]["hex"],"ff")

    def test_verified_export_selection_cli(self):
        import csv
        import json
        import tempfile
        from pathlib import Path
        from unittest.mock import patch

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            src = root/"copy.dbf"
            a = bytearray(_mk_page([_user_row(45, b"first")], 0))
            b = bytearray(_mk_page([_user_row(52, b"second")], 1))
            struct.pack_into("<I", a, 0x3A, 7)
            struct.pack_into("<I", b, 0x3A, 9)
            image = bytes(a+b)
            src.write_bytes(image)
            args = ["dmrecover",str(src),"LAYOUT=dmdul","COLS=id:int4,name:varchar"]
            with self.subTest(case="segment"):
                target = root/"result"
                rc, out = self._run(args+["OUTPUT="+str(target),"--segment","9"])
                self.assertEqual(rc, 0, out)
                with target.open() as stream:
                    self.assertEqual([r["id"] for r in csv.DictReader(stream)], ["52"])
                missing = root/"missing"
                rc, out = self._run(args+["OUTPUT="+str(missing),"--segment","11"])
                self.assertNotEqual(rc, 0, out)
                self.assertFalse(missing.exists())
                self.assertEqual(src.read_bytes(), image)

            with self.subTest(case="deleted_rows"):
                mixed = _mk_page([_mk_row((4,"live",1.0,"")), _mk_row((5,"dead",1.0,""), True)], 0)
                deleted_src = root/"deleted.dbf"
                deleted_src.write_bytes(mixed + _mk_page([_mk_row((6,"live",1.0,""))], 1))
                dead = root/"deleted"
                rc, out = self._run(["dmrecover",str(deleted_src),"LAYOUT=dmdul",
                                     "COLS=id:int4,name:varchar,salary:float8,note:varchar",
                                     "OUTPUT="+str(dead),"--deleted-only"])
                self.assertEqual(rc, 0, out)
                with dead.open() as stream:
                    self.assertEqual([r["id"] for r in csv.DictReader(stream)], ["5"])

            with self.subTest(case="quoted_name"):
                names = root/"names.sql"
                rc, out = self._run(["dmrecover",self.data_path,"LAYOUT=dmdul","COLS=id:int4,name:varchar",
                                     "FORMAT=sql",'TABLE="App.Group"."T.Name"',"OUT="+str(names)])
                self.assertEqual(rc, 0, out)
                self.assertIn('INSERT INTO "App.Group"."T.Name" ', names.read_text())

            with self.subTest(case="cluster_conflict"):
                candidate = root/"conflict.csv"
                with patch("dmrec.carve.decode_row_real",
                           side_effect=lambda *a, **kw: {"values":[45, "first"], "clu_rowid":7}):
                    rc, out = self._run(["dmrecover",str(src),"COLS=id:int4,name:varchar",
                                         "OUT="+str(candidate)])
                self.assertEqual(rc, 0, out)
                with candidate.open() as stream:
                    row = next(csv.DictReader(stream))
                self.assertEqual(row["id"], "45")
                self.assertEqual(json.loads(row["_warnings"])[0]["candidate"], 7)

            with self.subTest(case="dictionary_exact"):
                exact = root/"exact"
                rc, out = self._run(["dmrecover",self.data_path,"DICT="+self.dict_path,
                                     "LAYOUT=dmdul","TABLE=EM","OUT="+str(exact)])
                self.assertNotEqual(rc, 0, out)
                self.assertFalse(exact.exists())

            with self.subTest(case="inferred_sql"):
                auto = root/"auto"
                rc, out = self._run(["dmrecover",self.data_path,"DICT="+self.dict_path,
                                     "LAYOUT=dmdul","AUTO=1","FORMAT=sql","OUT="+str(auto)])
                self.assertNotEqual(rc, 0, out)
                review = list(root.glob("auto.*.sql"))
                self.assertEqual(len(review), 1, out)
                self.assertIn("inferred_table", review[0].read_text())
                self.assertNotIn("INSERT INTO", review[0].read_text())

            with self.subTest(case="invalid_format"):
                invalid = root/"invalid"
                rc, out = self._run(args+["FORMAT=jsn","OUT="+str(invalid)])
                self.assertNotEqual(rc, 0, out)
                self.assertFalse(invalid.exists())
                self.assertEqual(src.read_bytes(), image)

    def test_cli_legacy_cols_still_works(self):
        """The original hand-written COLS path is unchanged."""
        import os
        target = self.data_path + ".cols.csv"
        self.tmp_out.append(target)
        code, out = self._run(["dmrecover", self.data_path,
                               "COLS=id:int4,name:varchar", "LAYOUT=dmdul",
                               "OUTPUT=" + target])
        self.assertEqual(0, code, out)
        self.assertIn("written:", out)
        self.assertTrue(os.path.exists(target))


    def test_verified_acquisition_damage_recovery_cli(self):
        import hashlib
        import json
        import tempfile
        from pathlib import Path

        row_data = _mk_row((123, "中文", 8.5, "ok"))
        good = _mk_page([row_data], 0)
        rotated = good[23:] + good[:23]
        swapped = b"".join(good[i:i+2][::-1] for i in range(0, PS, 2))
        spoiled = good[:1024] + b"X"*512 + good[1536:]
        copies = []
        for mask in (1, 2, 4):
            damaged = bytearray(good)
            damaged[1500] ^= mask
            copies.append(bytes(damaged))
        copies[2] = copies[2][:2000]
        cases = (
            ("header_rotation", [rotated], [0]),
            ("word_order", [swapped], [0]),
            ("zero_sector", [spoiled], [0]),
            ("zero_tail", [good[:-7]], [0]),
            ("bit_vote_prefix", copies, [0, 1, 2]),
        )
        for method, captures, indexes in cases:
            with self.subTest(method=method), tempfile.TemporaryDirectory() as folder:
                root = Path(folder)
                hashes = root/"hashes"
                args = ["dmrecover", str(root/"0"),
                        "COLS=id:int4,name:varchar,salary:float8,note:varchar",
                        "LAYOUT=dmdul", "CHARSET=utf-8", "--salvage", "--page-size", str(PS),
                        "--strict", "--raw-rows", "--page-hashes", str(hashes)]
                for i, raw in enumerate(captures):
                    path = root/str(i)
                    path.write_bytes(raw)
                    if i:
                        args += ["--mirror", str(path)]
                hashes.write_text(json.dumps([hashlib.sha256(good).hexdigest()]))
                rc, output = self._run(args)
                self.assertEqual(rc, 0, output)
                report = json.loads(output)
                check, = report["page_checks"]
                self.assertTrue(check["verified"])
                self.assertEqual((check["method"], check["inputs"]), (method, indexes))
                if method == "header_rotation":
                    self.assertEqual(check["cut"], PS-23)
                if method == "zero_sector":
                    self.assertEqual(check["sector"], 2)
                if method == "zero_tail":
                    self.assertEqual(check["missing_bytes"], 7)
                recovered, = report["rows"]
                self.assertEqual((recovered["values"], recovered["raw_hex"]),
                                 ([123, "中文", 8.5, "ok"], row_data.hex()))
                hashes.write_text(json.dumps(["0"*64]))
                rc, output = self._run(args)
                self.assertEqual(rc, 1, output)
                self.assertEqual(json.loads(output)["rows"], [])
                self.assertEqual([(root/str(i)).read_bytes() for i in range(len(captures))],
                                 captures)


if __name__ == "__main__":                             # pragma: no cover
    unittest.main()
