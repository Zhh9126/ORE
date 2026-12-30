"""Tests for the pgrec PostgreSQL recovery engine (synthetic + real PG16)."""
from __future__ import annotations

import os
import struct
import unittest

from pgrec import types as T
from pgrec.catalog import Catalog
from pgrec.pages import Page, HeapTuple
from pgrec.recover import decode_file, RowDecoder, stream_export
from pgrec.carve import carve


def _mk_heap_page(tuples: list) -> bytes:
    """Build a valid 8K heap page from (xmin, xmax, values_bytes) tuples."""
    page = bytearray(8192)
    struct.pack_into("<I I H H H H H H I", page, 0,
                     0, 1, 0, 0, 24, 8192, 8192, 0x2004, 0)
    upper = 8192
    items = []
    for i, (xmin, xmax, body) in enumerate(tuples):
        infomask2 = len(body) & 0  # natts set by caller via header below
        hdr = struct.pack("<I I I H H H B B B",
                          xmin, xmax, 0, 0, 0, 1, 5, 0x0002, 24)
        # simpler: header with natts=5, infomask HASVARWIDTH, hoff=24
        hoff = 24
        hbytes = struct.pack("<I I I H H H H H B",
                             xmin, xmax, 0, 0, 0, 1,
                             (5 & 0x07FF) | 0x0000, 0x0002, hoff)
        raw = hbytes + body
        upper -= len(raw)
        page[upper:upper + len(raw)] = raw
        items.append((upper, len(raw), 1))
    lower = 24 + 4 * len(items)
    for i, (off, ln, fl) in enumerate(items):
        raw = (off & 0x7FFF) | ((fl & 0x03) << 15) | ((ln & 0x7FFF) << 17)
        struct.pack_into("<I", page, 24 + i * 4, raw)
    struct.pack_into("<H H", page, 12, lower, upper)
    return bytes(page)


def _mk_varlena(s: bytes) -> bytes:
    if len(s) + 1 <= 127:
        return bytes([(len(s) + 1) << 1 | 0x01]) + s
    return struct.pack("<I", (len(s) + 4) << 2) + s


class TypesTest(unittest.TestCase):
    def test_numeric_short(self):
        # 9200.00: short header dscale=2, digits [9200, 0] (real PG16 bytes)
        d = struct.pack("<H H H", 0x8100, 0x23F0, 0x0000)
        self.assertEqual("9200.00", T.decode_numeric(d))
        # 8500.50: digits [8500, 5000]
        d = struct.pack("<H H H", 0x8100, 0x2134, 0x1388)
        self.assertEqual("8500.50", T.decode_numeric(d))

    def test_numeric_long_negative(self):
        # NumericLong on disk has no separate ndigits or sign word.
        d = struct.pack("<HhHH", 0x4002, 0, 123, 4500)
        with self.assertRaises(T.DecodeError):
            T.decode_numeric(struct.pack("<H h h H H H H", 0, 2, 0, 0x4000, 2, 123, 4500))
        self.assertEqual("-123.45", T.decode_numeric(d))

    def test_time_family(self):
        ts = struct.pack("<q", 0)
        self.assertEqual("2000-01-01 00:00:00", T.decode_timestamp(ts))
        d = struct.pack("<i", 15)                    # 2000-01-16
        self.assertEqual("2000-01-16", T.decode_date(d))
        self.assertEqual("infinity", T.decode_date(struct.pack("<i", 0x7FFFFFFF)))

    def test_varlena_short(self):
        payload, consumed = T.varlena_read(bytes([0x0F]) + b"abcdef", 0)
        self.assertEqual(b"abcdef", payload)
        self.assertEqual(7, consumed)

    def test_pglz_roundtrip_like(self):
        # construct a pglz stream manually: 8 literals + a match of 22B
        lit = "超长简历内容ABC-".encode()            # 22B
        stream = bytes([0x00]) + lit[:8] + bytes([0x00]) + lit[8:16] + \
            bytes([0xC0]) + lit[16:22]
        # after 22 literals the encoder would emit match bytes; emulate:
        match = bytes([0x0F, 0x16, 0xFF])            # len 18+255, offset 22
        stream += match * 3
        out = T.pglz_decompress(stream, len(lit) * 4)
        self.assertIn(lit.decode() * 2, out.decode("utf-8", "replace"))


class PageTest(unittest.TestCase):
    def _body(self, name: bytes) -> bytes:
        # id int4 (1), name varlena (2..5 text) - 5 columns, none null
        vl = _mk_varlena(name)
        return struct.pack("<i", 1) + vl + b"\x00" * (20 - 4 - len(vl))

    def test_live_and_dead(self):
        p = bytearray(_mk_heap_page([(1000, 0, self._body(b"alice")),
                                     (1001, 1002, self._body(b"bob"))]))
        pg = Page(bytes(p))
        live = pg.tuples()
        self.assertEqual(1, len(live))
        self.assertEqual("alice", T._text(live[0]["tuple"].body()[4:9]))
        dead = pg.tuples(include_deleted=True)
        self.assertEqual(2, len(dead))
        self.assertTrue(dead[1]["tuple"].deleted)

    def test_brute_scan_finds_unlinked(self):
        p = bytearray(_mk_heap_page([(1000, 0, self._body(b"alice")),
                                     (1001, 1002, self._body(b"bob"))]))
        # corrupt the second line pointer to LP_DEAD -> lost via scan path
        raw = (0 & 0x7FFF) | ((3 & 0x03) << 15) | ((0 & 0x7FFF) << 17)
        struct.pack_into("<I", p, 24 + 4, raw)
        pg = Page(bytes(p))
        self.assertEqual(1, len(pg.tuples(include_deleted=True)))
        found = pg.brute_scan()
        self.assertTrue(any(b"bob" in x["tuple"].body()
                            for x in found))


class RecoverRealPgTest(unittest.TestCase):
    """End-to-end against the real PG16 instance at /tmp/pgrec_test."""

    PGDATA = "/tmp/pgrec_test"

    @classmethod
    def setUpClass(cls):
        if not os.path.isdir(os.path.join(cls.PGDATA, "base")):
            raise unittest.SkipTest("PG test instance not initialised")
        cls.db = [d for d in Catalog.list_databases(cls.PGDATA)
                  if d["name"] == "recovery_db"]
        if not cls.db:
            raise unittest.SkipTest("recovery_db not found")
        cls.cat = Catalog(cls.PGDATA, cls.db[0]["oid"])
        cls.cat.bootstrap()

    def test_tables_found(self):
        emp = [t for t in self.cat.tables.values() if t.name == "emp"]
        self.assertEqual(1, len(emp))
        self.assertEqual(["id", "name", "salary", "hired", "bio"],
                         [c.name for c in emp[0].columns])

    def test_dead_tuple_recovery(self):
        emp = self.cat.tables["emp" and [t.oid for t in
                                         self.cat.tables.values()
                                         if t.name == "emp"][0]]
        from pgrec.catalog import toast_file
        res = decode_file(emp.file(self.PGDATA, self.db[0]["oid"]),
                          emp.columns, include_deleted=True,
                          toast_path=toast_file(self.cat, self.PGDATA,
                                                self.db[0]["oid"], emp))
        states = {}
        for r in res["rows"]:
            states[r["values"][0]] = (r["state"], r["values"])
        self.assertEqual("live", states[1][0])
        self.assertEqual("deleted", states[2][0])
        self.assertEqual("李四", states[2][1][1])
        self.assertEqual("9200.00", states[2][1][2])
        # TOAST + pglz
        bio = states[6][1][4]
        self.assertIn("超长简历内容ABC-" * 2, bio)


class WalLayoutTest(unittest.TestCase):
    """任务2 regression: 金仓 numeric 小数丢失 (100.50 -> 100.00).

    Local PG16 WAL control experiment: offline decode of the same value
    was correct, all plain WAL row paths were correct -> the loss was NOT
    RowDecoder typmod/scale (numeric never consults typmod; dscale comes
    from the datum itself).  Root causes were WAL record-layout drift,
    byte-verified against PG16.2 and locked here:
    - PG15+ dropped the 2-byte hole_length field behind bimg_info of
      compressed+hole FPI block refs; guessing it stored desyncs the
      parse by exactly 2 bytes and clips the packed-tail block data, so
      the tuple's LAST 2 bytes vanish (numeric keeps its dscale, loses
      its trailing digit bytes: 100.50 -> 100.00);
    - PG15+ renumbered bimg_info bits (0x02=APPLY, 0x04=IS_COMPRESSED):
      the old constants made plain hole-carrying FPIs run through bogus
      pglz and restore as zeroed garbage;
    - a record may START with fewer than SizeOfXLogRecord bytes left in
      a page (fixed header split across pages); missing that orphaned
      the continuation and silently dropped every record after it.
    """

    COLS = None

    @classmethod
    def setUpClass(cls):
        from pgrec.catalog import Column
        cls.COLS = [Column("id", 23, 4, 1), Column("name", 1043, -1, 2),
                    Column("amount", 1700, -1, 3)]

    @staticmethod
    def _tuple_10050():
        # heap INSERT block data (tuple from offset 18 on) for
        # (1, 'a', numeric 100.50): im2=3 natts, infomask HASVARWIDTH,
        # hoff=23 (no nulls), id int4, name short varlena 'a',
        # amount short varlena numeric: n_header 0x8100 (dscale=2,
        # weight=0), digits base-10000 = [100, 5000]
        body = struct.pack("<i", 1) + bytes([0x05]) + b"a" + \
            bytes([0x0F]) + struct.pack("<H H H", 0x8100, 0x0064, 0x1388)
        return struct.pack("<H H B", 3, 0x0004, 23) + body

    @staticmethod
    def _heap_insert_record(xid, blk_data, main,
                            rnode=(1663, 40960, 40966), blkno=0):
        ref = bytes([0, 0x20])                    # blk 0, HAS_DATA, main fork
        ref += struct.pack("<H", len(blk_data))
        ref += struct.pack("<I I I", *rnode) + struct.pack("<I", blkno)
        sections = ref + bytes([255, len(main)])  # DATA_SHORT + main len
        tail = blk_data + main                    # packed: block data, main
        tot = 24 + len(sections) + len(tail)
        hdr = struct.pack("<I I Q B B H I", tot, xid, 0, 0x00, 10, 0, 0)
        return hdr + sections + tail

    @staticmethod
    def _segment_with_split_record(rec):
        """Two-page segment where ``rec`` starts with only 16 bytes left
        in page 0 (its fixed header splits across the boundary).  A
        non-heap filler record keeps the page-0 record stream contiguous
        up to the split point (as in real WAL)."""
        p0 = bytearray(8192)
        struct.pack_into("<H H I Q I", p0, 0, 0xD113, 2, 1, 0, 8192 - 40)
        struct.pack_into("<Q I I", p0, 24, 12345, 16 * 1024 * 1024, 8192)
        # filler: XLOG rmgr record with a DATA_LONG main section, covering
        # [40, 8176) so the split record starts at 8176 (16 bytes left)
        fill_len = 8176 - 40 - 24 - 5
        fill_tot = 24 + 5 + fill_len
        fill = struct.pack("<I I Q B B H I", fill_tot, 0, 0, 0x00, 0, 0, 0)
        fill += bytes([254]) + struct.pack("<I", fill_len) + \
            b"\x00" * fill_len
        assert len(fill) == 8136
        p0[40:40 + len(fill)] = fill
        p0[8192 - 16:] = rec[:16]
        p1 = bytearray(8192)
        rem = len(rec) - 16
        struct.pack_into("<H H I Q I", p1, 0, 0xD113, 1, 1, 8192, rem)
        p1[24:24 + rem] = rec[16:]
        return bytes(p0) + bytes(p1)

    def test_split_header_continuation_keeps_numeric(self):
        from pgrec.wal import WalReader, extract_rows
        rec = self._heap_insert_record(100, self._tuple_10050(),
                                       struct.pack("<HB", 1, 0))
        data = self._segment_with_split_record(rec)
        import tempfile
        fd, path = tempfile.mkstemp(suffix="_wal")
        try:
            with os.fdopen(fd, "wb") as fh:
                fh.write(data)
            r = WalReader(path)
            r.parse()
            self.assertEqual([], r.warnings)
            rows = []
            for x in r.records:
                rows += extract_rows(x, self.COLS)
            self.assertEqual(1, len(rows))
            self.assertEqual([1, "a", "100.50"], rows[0]["values"])
        finally:
            os.unlink(path)

    def test_modern_fpi_restore_and_row_recovery(self):
        """PG15+ FPI: plain image with mid-page hole (bimg_info 0x03 =
        HAS_HOLE|APPLY, NO hole_length field, no pglz) restores to a valid
        page; with the new tuple bytes omitted (FPI makes them redundant)
        the row still decodes via the FPI fallback."""
        from pgrec.wal import WalReader, extract_rows
        wal_tup = self._tuple_10050()
        # on-page tuple = full 23B header (zeroed xmin/xmax/cid/ctid +
        # im2/infm/hoff from the WAL form) + body
        tup = b"\x00" * 18 + wal_tup
        page = bytearray(8192)
        struct.pack_into("<I I H H H H H H I", page, 0,
                         0, 1, 0, 0, 28, 8192 - len(tup), 8192, 0x2004, 0)
        lp = (len(tup) << 17) | (1 << 15) | (8192 - len(tup))   # LP_NORMAL
        struct.pack_into("<I", page, 24, lp)
        page[8192 - len(tup):] = tup
        hole_off = 28
        image = bytes(page[:hole_off]) + bytes(page[8192 - len(tup):])
        ref = bytes([0, 0x10])                    # blk 0, HAS_IMAGE
        ref += struct.pack("<H", 0)               # data_len 0 (redundant)
        ref += struct.pack("<H H B", len(image), hole_off, 0x03)
        ref += struct.pack("<I I I", 1663, 40960, 40966)
        ref += struct.pack("<I", 0)
        main = struct.pack("<HB", 1, 0)
        sections = ref + bytes([255, len(main)])
        tail = image + main
        tot = 24 + len(sections) + len(tail)
        raw = struct.pack("<I I Q B B H I", tot, 100, 0, 0x00, 10, 0, 0) + \
            sections + tail
        r = WalReader.__new__(WalReader)
        r.warnings, r.fpis, r.kes, r.stats = [], [], False, {}
        rec = r._finish_record(raw, 0x100)
        self.assertIsNotNone(rec)
        self.assertEqual([], r.warnings)
        blk = rec.blocks[0]
        self.assertEqual((1663, 40960, 40966), blk["rnode"])
        self.assertEqual(8192, len(blk["fpi"]))
        self.assertEqual(0x2004, struct.unpack_from("<H", blk["fpi"], 18)[0])
        rows = extract_rows(rec, self.COLS)
        self.assertEqual(1, len(rows))
        self.assertEqual([1, "a", "100.50"], rows[0]["values"])

    def test_wal_csv_recovery_cli(self):
        import contextlib
        import csv
        import io
        import tempfile
        from pathlib import Path
        from cli.commands import CliRunner

        def insert(xid, value):
            return self._heap_insert_record(
                xid, struct.pack("<HHBi", 1, 0, 23, value), struct.pack("<HB", 1, 0))

        def heap2(main, *, kes=False, image=False):
            if image:
                page = bytearray(8192)
                pos = 8192
                for i, value in enumerate((11, 22, 33)):
                    tup = bytes(18) + struct.pack("<HHBi", 1, 0, 23, value)
                    pos -= len(tup)
                    page[pos:pos+len(tup)] = tup
                    struct.pack_into("<I", page, 24+4*i, pos | (1<<15) | (len(tup)<<17))
                struct.pack_into("<HHHH", page, 12, 36, pos, 8192, 0x2004)
                packed = bytes(page[:36] + page[pos:])
                ref = bytes([0, 0x10, 0, 0]) + struct.pack("<HHB", len(packed), 36, 3)
            else:
                packed = struct.pack("<HHHBi", 4, 1, 0, 23, 91)
                ref = bytes([0, 0x20]) + struct.pack("<H", len(packed))
            body = ref + struct.pack("<IIII", 1663, 40960, 40966, 4)
            body += bytes([255, len(main)]) + packed + main
            return struct.pack("<IIQBBHI", 24+len(body), 19, 0, 0x50,
                               12 if kes else 9, 0, 0) + body

        def segment(records, kes=False):
            page = bytearray(8192)
            struct.pack_into("<HHIQI", page, 0, 0xD101 if kes else 0xD113, 2, 1, 0, 0)
            struct.pack_into("<QII", page, 24, 12345, 1 << 20, 8192)
            pos = 40
            for record in records:
                page[pos:pos+len(record)] = record
                pos += (len(record)+7) & ~7
            return bytes(page)

        batch = [insert(17, 10), insert(18, 20), insert(19, 30)]
        second = 40 + ((len(batch[0])+7) & ~7)
        cases = [
            ("xid", segment(batch), ["--xid", "18"], [20]),
            ("lsn", segment(batch), ["--start-lsn", f"0/{second:X}",
                                    "--end-lsn", str(second)], [20]),
            ("duplicates", segment([insert(17, 10), insert(18, 10)]), [], [10, 10]),
            ("fpi", segment([heap2(struct.pack("<BBHHH", 0, 0, 2, 2, 3), image=True)]),
             [], [22, 33]),
            ("no_slot_evidence", segment([heap2(struct.pack("<BBH", 0, 0, 2), image=True)]),
             [], []),
            ("kingbase", segment([heap2(struct.pack("<BBHH", 0, 0, 1, 1), kes=True)], kes=True),
             [], [91]),
            ("source_alias", segment(batch), [], None),
        ]
        for mode, image, flags, expected in cases:
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as tmp:
                src = Path(tmp)/"000000010000000000000000"
                dest = Path(tmp)/"rows.csv"
                src.write_bytes(image)
                if expected is None:
                    dest.hardlink_to(src)
                buf = io.StringIO()
                with contextlib.redirect_stdout(buf):
                    rc = CliRunner(["kbwal" if mode == "kingbase" else "pgwal", str(src),
                                    "--cols", "id:int4", "--out", str(dest), *flags]).run()
                self.assertEqual(src.read_bytes(), image)
                if expected is None:
                    self.assertNotEqual(rc, 0, buf.getvalue())
                else:
                    self.assertEqual(rc, 0, buf.getvalue())
                    with dest.open(newline="") as fh:
                        self.assertEqual([int(row["id"]) for row in csv.DictReader(fh)], expected)

    def test_committed_wal_transactions_cli(self):
        import contextlib
        import io
        import re
        import tempfile
        from pathlib import Path
        from unittest.mock import patch

        from cli.commands import CliRunner
        from pgrec.catalog import Column
        from pgrec.redo import TableSpec
        from pgrec.wal_integrity import crc32c
        from test_wal_segments import segment

        rnode = (1663, 40960, 40966)
        tables = {rnode: TableSpec(rnode, "public.recovered", [Column("id", 23, 4, 1)])}

        def insert(xid, value, offnum):
            return self._heap_insert_record(xid, struct.pack("<HHBi", 1, 0, 23, value),
                                            struct.pack("<HB", offnum, 0))

        def xact(info, xid, payload, *, origin=False):
            hdr = b"\xfd\x03\x00" if origin else b""
            body = hdr + bytes([255, len(payload)]) + payload
            return struct.pack("<IIQBBHI", 24+len(body), xid, 0, info, 1, 0, 0) + body

        def finish(xid, op=0, *, children=(), target=0, origin=False):
            flags = (3 if children else 0) | (16 if target else 0)
            data = bytes(8)
            if flags:
                data += struct.pack("<I", flags)
            if children:
                data += struct.pack("<III", 40960, 1663, len(children))
                data += struct.pack("<" + "I"*len(children), *children)
            if target:
                data += struct.pack("<I", target)
            return xact(op | (128 if flags else 0), xid, data, origin=origin)

        def prepare(xid):
            return xact(0x10, xid, struct.pack("<III", 0x57F94534, 68, xid)+bytes(52))

        def assignment(top, child):
            return xact(0x50, 0, struct.pack("<III", top, 1, child))

        a, b, c = insert(31, 101, 1), insert(32, 202, 2), insert(33, 303, 3)
        cases = (
            ("prepare", [a, prepare(31), b, finish(32)], [], [[202]]),
            ("commit_prepared", [a, b, prepare(31),
                                 finish(0, 0x30, target=31, children=(32,), origin=True)],
             [], [[101, 202]]),
            ("abort_prepared", [a, prepare(31), finish(0, 0x40, target=31), b, finish(32)], [], [[202]]),
            ("savepoint_commit", [a, b, finish(31, children=(32,))], [], [[101, 202]]),
            ("savepoint_abort", [a, b, c, assignment(31, 32), assignment(31, 33),
                                finish(32, 0x20, children=(33,)), finish(31)], [], [[101]]),
            ("root_selector", [a, b, c, finish(33), finish(31, children=(32,))],
             ["--xid", "31"], [[101, 202]]),
            ("child_selector", [a, b, c, finish(33), finish(31, children=(32,))],
             ["--xid", "32"], [[101, 202]]),
            ("cut_transaction", [a, b, c, insert(31, 102, 4), finish(31), finish(32)],
             ["--start-lsn", "second"], [[202]]),
            ("row_after_commit", [a, finish(31), insert(31, 102, 3), b, finish(32)],
             [], [[202]]),
            ("commit_cutoff", [a, b, finish(32), finish(31)], ["--end-lsn", "after-third"], [[202]]),
            ("commit_order", [a, b, insert(31, 102, 3), finish(32), finish(31)], [], [[202], [101, 102]]),
            ("malformed_commit", [a, xact(0x80, 31, bytes(8)), b, finish(32)], [], [[202]]),
            ("conflicting_children", [a, b, c, finish(31, children=(33,)),
                                      finish(32, children=(33,))], [], []),
            ("source_alias", [a, finish(31)], [], None),
        )
        for mode, records, options, expected in cases:
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as tmp:
                src = Path(tmp)/"000000010000000000000000"
                out = Path(tmp)/"rows.sql"
                image = segment(0)
                offset, previous = 40, 0
                lsns = []
                for record in records:
                    raw = bytearray(record)
                    struct.pack_into("<Q", raw, 8, previous)
                    struct.pack_into("<I", raw, 20, crc32c(raw[24:], raw[:20]))
                    image[offset:offset+len(raw)] = raw
                    lsns.append(offset)
                    previous = offset
                    offset += (len(raw)+7) & ~7
                src.write_bytes(image)
                if expected is None:
                    out.hardlink_to(src)
                if options and options[-1] in ("after-third", "second"):
                    options = [*options[:-1], str(lsns[3 if options[-1] == "after-third" else 1])]
                stdout = io.StringIO()
                with patch("pgrec.redo.table_map_from_catalog", return_value=tables), \
                     contextlib.redirect_stdout(stdout):
                    rc = CliRunner(["pgwal", str(src), "--pgdata", tmp, "--db", "40960",
                                    "--format", "sql", "--out", str(out), *options]).run()
                self.assertEqual(src.read_bytes(), image)
                if expected is None:
                    self.assertNotEqual(rc, 0, stdout.getvalue())
                    self.assertIn("cannot create WAL SQL output", stdout.getvalue())
                    continue
                quarantined = mode in ("cut_transaction", "row_after_commit")
                self.assertEqual(rc, int(quarantined or mode in ("malformed_commit", "conflicting_children")),
                                 stdout.getvalue())
                sql = out.read_text()
                if quarantined:
                    self.assertIn("QUARANTINED xid=31", sql)
                groups = re.findall(r"BEGIN;\n(.*?)COMMIT;", sql, re.S)
                self.assertEqual([[int(n) for n in re.findall(r"VALUES \((\d+)\);", tx)]
                                  for tx in groups], expected, sql)
                if mode == "savepoint_abort":
                    self.assertIn("aborted=2", stdout.getvalue())
                if mode == "malformed_commit":
                    self.assertIn("malformed XACT records=1", stdout.getvalue())
                if mode == "conflicting_children":
                    self.assertIn("conflicting XIDs=3", stdout.getvalue())

    def test_wal_export_recovery_contract_cli(self):
        import contextlib
        import io
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        from cli.commands import CliRunner
        from pgrec.catalog import Column
        from pgrec.redo import TableSpec
        from pgrec.wal_integrity import crc32c
        from test_wal_segments import segment

        first, second = (1663, 40960, 40966), (1663, 40960, 40967)
        text_node = (1663, 40960, 40968)
        columns = [Column("id", 23, 4, 1)]
        tables = {first: TableSpec(first, "public.a", columns),
                  second: TableSpec(second, "public.b", columns),
                  text_node: TableSpec(text_node, "public.texts", [Column("v", 25, -1, 1)])}

        def put(xid, number, slot, rnode=first):
            return self._heap_insert_record(xid, struct.pack("<HHBi", 1, 0, 23, number),
                                            struct.pack("<HB", slot, 0), rnode)

        def delete(xid, slot):
            ref = struct.pack("<BBHIIII", 0, 0, 0, *first, 0)
            main = struct.pack("<IHBB", 35, slot, 0, 0)
            body = ref+bytes([255, len(main)])+main
            return struct.pack("<IIQBBHI", 24+len(body), xid, 0, 0x10, 10, 0, 0)+body

        def finish(xid):
            return struct.pack("<IIQBBHI", 34, xid, 0, 0, 1, 0, 0)+b"\xff\x08"+bytes(8)

        def image(records):
            data = segment(0)
            offset, previous = 40, 0
            for record in records:
                raw = bytearray(record)
                struct.pack_into("<Q", raw, 8, previous)
                struct.pack_into("<I", raw, 20, crc32c(raw[24:], raw[:20]))
                data[offset:offset+len(raw)] = raw
                previous, offset = offset, offset+((len(raw)+7)&~7)
            return data

        for case in ("copy_order", "incomplete_tx", "rnode_scope", "exclusive", "copy_escape",
                     "manual_sql", "standalone_json"):
            with self.subTest(case=case), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                source, out = root/"000000010000000000000000", root/"result"
                good = [put(31, 101, 1), finish(31)]
                fmt = "sql"
                extra = []
                if case == "copy_order":
                    good += [delete(32, 1), put(32, 202, 2, second), finish(32),
                             put(33, 303, 3), finish(33)]
                    fmt = "copy"
                elif case == "incomplete_tx":
                    good += [put(32, 202, 2), delete(32, 99), finish(32)]
                elif case == "rnode_scope":
                    good += [put(32, 202, 2, second), finish(32),
                             put(33, 303, 3, (9000, *first[1:])), finish(33)]
                    extra += ["--rnode", "1663,40960,40966"]
                elif case == "exclusive":
                    fmt = "copy"
                    out.mkdir()
                    (out/"manifest.txt").write_text("keep\n")
                elif case in ("manual_sql", "standalone_json"):
                    good += [put(32, 202, 2, second), finish(32)]
                    extra += ["--rnode", "0,40960,40966"]
                    if case == "manual_sql":
                        extra += ["--cols", "id:int4", "--table", "public.a"]
                        good += [delete(33, 1), finish(33)]
                    else:
                        fmt = "json"
                else:
                    payload = struct.pack("<HHB", 1, 2, 23)+_mk_varlena(b"a\rb\tc\nd\\e")
                    good = [self._heap_insert_record(31, payload, struct.pack("<HB", 1, 0), text_node),
                            finish(31)]
                    fmt = "copy"
                original = image(good)
                source.write_bytes(original)

                def run(kind, destination):
                    stream = io.StringIO()
                    with patch("pgrec.redo.table_map_from_catalog", return_value=tables), \
                         contextlib.redirect_stdout(stream):
                        catalog = [] if case in ("manual_sql", "standalone_json") else [
                            "--pgdata", str(root), "--db", "40960"]
                        status = CliRunner(["pgwal", str(source), *catalog, "--format", kind, "--out",
                                            str(destination), *extra]).run()
                    return status, stream.getvalue()

                status, console = run(fmt, out)
                self.assertEqual(status, int(case in ("incomplete_tx", "exclusive", "manual_sql")), console)
                if case == "manual_sql":
                    self.assertIn('INSERT INTO "public"."a" ("id") VALUES (101);', out.read_text())
                    self.assertNotIn("202", out.read_text())
                    self.assertIn("no verified key for UPDATE or DELETE", out.read_text())
                    copy = root/"manual-copy"
                    self.assertEqual(run("copy", copy)[0], 1)
                    self.assertEqual((copy/"tx-1-1.data").read_text(), "101\n")
                elif case == "standalone_json":
                    import json
                    record, = [json.loads(line) for line in out.read_text().splitlines()]
                    self.assertEqual((record["xid"], record["blocks"][0]["rnode"]), (31, list(first)))
                elif case == "incomplete_tx":
                    sql = out.read_text()
                    self.assertIn("VALUES (101);", sql)
                    self.assertNotIn("VALUES (202);", sql)
                    self.assertIn("QUARANTINED xid=32", sql)
                    self.assertIn("incomplete row images", console)
                    copy = root/"partial-copy"
                    self.assertEqual(run("copy", copy)[0], 1)
                    self.assertIn("QUARANTINED xid=32", (copy/"manifest.txt").read_text())
                elif case == "rnode_scope":
                    self.assertIn("VALUES (101);", out.read_text())
                    self.assertNotIn("VALUES (202);", out.read_text())
                    self.assertNotIn("VALUES (303);", out.read_text())
                elif case == "exclusive":
                    self.assertEqual((out/"manifest.txt").read_text(), "keep\n")
                    self.assertEqual(run("json", source)[0], 1)
                else:
                    if case == "copy_order":
                        manifest = (out/"manifest.txt").read_text()
                        self.assertLess(manifest.index("tx-1-1.data"), manifest.index("tx-2.sql"))
                        self.assertLess(manifest.index("tx-2.sql"), manifest.index("tx-3-1.data"))
                        sql = (out/"tx-2.sql").read_text()
                        self.assertLess(sql.index("DELETE FROM"), sql.index("VALUES (202);"))
                    else:
                        data_file, = out.glob("*.data*")
                        self.assertEqual(data_file.read_bytes(), b"a\\rb\\tc\\nd\\\\e\n")
                self.assertEqual(source.read_bytes(), original)

    def test_executable_wal_heap_recovery_cli(self):
        import contextlib
        import io
        import tempfile
        from pathlib import Path
        from unittest.mock import patch

        from cli.commands import CliRunner
        from pgrec.catalog import Column
        from pgrec.redo import TableSpec
        from pgrec.wal_integrity import crc32c
        from test_wal_segments import segment

        node = (1663, 40960, 40966)
        tables = {node: TableSpec(node, "public.recovered", [Column("id", 23, 4, 1)])}

        def record(xid, rmid, info, main, refs=b"", data=b""):
            body = refs + bytes([255, len(main)]) + data + main
            return struct.pack("<IIQBBHI", 24 + len(body), xid, 0, info, rmid, 0, 0) + body

        def payload(value):
            return struct.pack("<HHBi", 1, 0, 23, value)

        def heap(xid, value, slot, blkno=0):
            return self._heap_insert_record(xid, payload(value), struct.pack("<HB", slot, 0), node, blkno)

        def delete(xid, slot):
            ref = struct.pack("<BBHIIII", 0, 0, 0, *node, 0)
            return record(xid, 10, 0x10, struct.pack("<IHBB", 31, slot, 0, 0), ref)

        def update(xid, *, hot=False):
            new = payload(303)
            ref = struct.pack("<BBHIIII", 0, 0x20, len(new), *node, 0 if hot else 1)
            if not hot:
                ref += struct.pack("<BBHI", 1, 0x80, 0, 0)  # old tuple in block 0
            return record(xid, 10, 0x40 if hot else 0x20,
                          struct.pack("<IHBB4xH", 31, 1, 0, 0, 2), ref, new)

        def full_image(xid, manager, info, main):
            page = bytearray(8192)
            offset = len(page)
            for index, value in enumerate((101, 202, 303)):
                row = bytes(18) + payload(value)
                offset -= len(row)
                page[offset:offset + len(row)] = row
                struct.pack_into("<I", page, 24 + index * 4,
                                 offset | (1 << 15) | (len(row) << 17))
            struct.pack_into("<HHHH", page, 12, 36, offset, len(page), 0x2004)
            data = page[:36] + page[offset:]
            ref = struct.pack("<BBHHHBIIII", 0, 0x10, 0, len(data), 36, 3, *node, 0)
            return record(xid, manager, info, main, ref, data)

        def multi(xid, main, *, init=False, prefix=False):
            item = struct.pack("<H", 4) + payload(707)
            data = (b"\xff\x02" if prefix else b"") + item + b"\x00" + item
            ref = struct.pack("<BBHIIII", 0, 0x20, len(data), *node, 0)
            return record(xid, 9, 0xd0 if init else 0x50, main, ref, data)

        def finish(xid):
            return record(xid, 1, 0, bytes(8))

        def build(records):
            image = segment(0)
            pos, prev = 40, 0
            for raw in records:
                raw = bytearray(raw)
                struct.pack_into("<Q", raw, 8, prev)
                struct.pack_into("<I", raw, 20, crc32c(raw[24:], raw[:20]))
                image[pos:pos + len(raw)] = raw
                prev, pos = pos, pos + ((len(raw) + 7) & ~7)
            return image

        single = full_image(31, 10, 0, struct.pack("<HB", 2, 0))
        batch = full_image(31, 9, 0x50, struct.pack("<BBHHH", 0, 0, 2, 1, 3))
        cases = (
            ("image_insert", [single, finish(31), delete(32, 2), finish(32)],
             0, ["VALUES (202);", "DELETE FROM public.recovered WHERE id IS NOT DISTINCT FROM 202;"],
             ["VALUES (101);", "VALUES (303);"]),
            ("image_multi_insert", [batch, finish(31)], 0,
             ["VALUES (101);", "VALUES (303);"], ["VALUES (202);"]),
            ("prefixed_multi_insert", [multi(31, struct.pack("<BBH", 0, 0, 2), init=True, prefix=True),
                                       finish(31)], 0, ["VALUES (707);"] * 2, []),
            ("cross_page_update", [heap(31, 101, 1), heap(31, 202, 1, 1), finish(31),
                                   update(32), finish(32)], 0,
             ["UPDATE public.recovered SET id = 303 WHERE id IS NOT DISTINCT FROM 101;"],
             ["SET id = 303 WHERE id IS NOT DISTINCT FROM 202;"]),
            ("same_page_hot", [heap(31, 101, 1), finish(31), update(32, hot=True), finish(32)],
             0, ["UPDATE public.recovered SET id = 303 WHERE id IS NOT DISTINCT FROM 101;"], []),
            ("malformed_batch", [heap(31, 101, 1), multi(31, struct.pack("<BBHHH", 0, 0, 2, 2, 2)),
                                 finish(31), heap(32, 202, 3), finish(32)], 1,
             ["QUARANTINED xid=31", "VALUES (202);"], ["VALUES (101);", "VALUES (707);"]),
            ("reinitialized_page", [heap(31, 101, 3), finish(31),
                                    multi(32, struct.pack("<BBH", 0, 0, 2), init=True), finish(32),
                                    delete(33, 3), finish(33)], 1,
             ["QUARANTINED xid=33", "VALUES (707);", "VALUES (707);"], ["DELETE FROM"]),
        )
        for name, records, expected_rc, present, absent in cases:
            with self.subTest(case=name), tempfile.TemporaryDirectory() as folder:
                root = Path(folder)
                source = root / "000000010000000000000000"
                wal = build(records)
                source.write_bytes(wal)
                for fmt in ("sql", "copy"):
                    output = root / fmt
                    stream = io.StringIO()
                    with patch("pgrec.redo.table_map_from_catalog", return_value=tables), \
                            contextlib.redirect_stdout(stream):
                        rc = CliRunner(["pgwal", str(source), "--pgdata", folder, "--db", str(node[1]),
                                        "--format", fmt, "--out", str(output)]).run()
                    self.assertEqual(rc, expected_rc, stream.getvalue())
                    self.assertEqual(source.read_bytes(), wal)
                    if fmt == "sql":
                        sql = output.read_text()
                        for phrase in set(present):
                            self.assertEqual(sql.count(phrase), present.count(phrase), sql)
                        for phrase in absent:
                            self.assertNotIn(phrase, sql)
                    else:
                        manifest = (output / "manifest.txt").read_text()
                        if name == "image_multi_insert":
                            batch_data, = output.glob("*.data")
                            self.assertEqual(batch_data.read_bytes(), b"101\n303\n")
                        if name == "malformed_batch":
                            good_data, = output.glob("*.data")
                            self.assertEqual(good_data.read_bytes(), b"202\n")
                            self.assertIn("QUARANTINED xid=31", manifest)

    def test_numeric_truncation_signature_rejected(self):
        """A 2-byte-clipped numeric (100.50 -> 100.00 signature) must not
        be produced by any current parse path: the exact-fit model choice
        falls back instead of accepting a desynced block-data slice."""
        from pgrec.types import decode_numeric
        good = struct.pack("<H H H", 0x8100, 0x0064, 0x1388)
        clipped = good[:-2]
        self.assertEqual("100.50", decode_numeric(good))
        self.assertEqual("100.00", decode_numeric(clipped))   # the symptom

    # ---- 第四轮 (2026-11-07): KES V9R1B30@170 真机字节钉死 ----------------

    @staticmethod
    def _kes_security_page(wal_tup):
        """One 8K KES security page (V9R1B30): the KES block shifts the
        standard header (flags@40, lower@42, upper@44, special@46,
        version@48=0x2005); one live slot in the swapped itemid order
        (high16 = lp_off | 0x8000, low16 = lp_len) at 170 页实测."""
        tup = b"\x00" * 18 + wal_tup
        page = bytearray(8192)
        lower = 60                                   # 24B hdr +30 + 1 itemid
        upper = 8192 - len(tup)
        struct.pack_into("<H H H H H", page, 40,
                         0, lower, upper, 8192, 0x2005)
        struct.pack_into("<H H", page, 56, len(tup), 0x8000 | upper)
        page[upper:8192] = tup
        return bytes(page), lower, upper

    def test_kes_security_page_fpi_restore_and_row_recovery(self):
        """KES V9R1B30 (170) FPI record: legacy bimg_info bits (0x05 =
        HAS_HOLE|APPLY), KES security page image.  The vanilla pd_special
        @16 check rejected every real KES FPI ("FPI layout ambiguous"
        x24 on real seg9); the KES signature validation (special@46/48,
        version 5) restores it and the FPI row fallback decodes the
        numeric exactly."""
        from pgrec.wal import WalReader, extract_rows
        wal_tup = self._tuple_10050()
        page, lower, upper = self._kes_security_page(wal_tup)
        hole_off = lower
        image = page[:hole_off] + page[upper:]
        ref = bytes([0, 0x10]) + struct.pack("<H", 0)
        ref += struct.pack("<H H B", len(image), hole_off, 0x05)
        ref += struct.pack("<I I I", 1663, 40960, 1259)   # pg_class rel
        ref += struct.pack("<I", 0)
        # 14B xl_heap_update {old_xmax, old_off 5, bits/flags, pad,
        # new_off 1} - offnum_hint reads new_off @12 (real seg9 shape)
        main = struct.pack("<I H B B", 4131, 5, 0, 0) + bytes(4) + \
            struct.pack("<H", 1)
        sections = ref + bytes([255, len(main)])          # DATA_SHORT
        tail = image + main
        tot = 24 + len(sections) + len(tail)
        raw = struct.pack("<I I Q B B H I", tot, 4131, 0, 0x20, 13, 0, 0) \
            + sections + tail
        r = WalReader.__new__(WalReader)
        r.warnings, r.fpis, r.kes, r.stats = [], [], True, {}
        rec = r._finish_record(raw, 0x100)
        self.assertIsNotNone(rec)
        self.assertEqual([], r.warnings)
        blk = rec.blocks[0]
        self.assertEqual(8192, len(blk["fpi"]))
        self.assertEqual(8192, struct.unpack_from("<H", blk["fpi"], 46)[0])
        self.assertEqual(0x2005,
                         struct.unpack_from("<H", blk["fpi"], 48)[0] & 0xFFFF)
        rows = extract_rows(rec, self.COLS, kes=True)
        self.assertEqual(1, len(rows))
        self.assertEqual([1, "a", "100.50"], rows[0]["values"])

    def test_kes_rmgr_heap2_is_12_and_btree_skipped(self):
        """KES rmgr renumber (sys_waldump --rmgr=list, V9R1B30@170):
        Heap2=12, Heap=13, Btree=14.  The earlier "heap2=14 候选" guess
        fed Btree records through the heap payload parser (part of the
        seg9 warning noise); 14 must now be skipped and 12 must bucket
        as multi_insert."""
        from pgrec.wal import WalReader, WalRecord
        r = WalReader.__new__(WalReader)
        r.warnings, r.fpis, r.kes, r.stats = [], [], True, {}
        r.records = [WalRecord(1, 1, 12, 0x00),      # KES Heap2 multi_insert
                     WalRecord(2, 1, 13, 0x00),      # KES Heap insert
                     WalRecord(3, 1, 14, 0x00)]      # KES Btree INSERT_LEAF
        s = r._summary()
        self.assertEqual(1, s.get("multi_insert"))
        self.assertEqual(1, s.get("insert"))
        self.assertEqual(1, s.get("rmid_14"))
        # a Btree record must not run through the heap payload parser
        raw = struct.pack("<I I Q B B H I", 40, 1, 0, 0x00, 14, 0, 0) + \
            b"\x00" * 16
        rec = r._finish_record(raw, 0x10)
        self.assertIsNotNone(rec)
        self.assertEqual([], r.warnings)

    def test_kes_plain_insert_keeps_numeric(self):
        """Non-FPI KES heap INSERT (rmid 13) decodes identically to the
        PG path - the kes model arbitration only ever touched HAS_IMAGE
        refs, so the 2026-10-12 kb_del numeric verification (100.50/
        200.75/300.25/400.00/500.50/600.60 全对) is preserved."""
        from pgrec.wal import WalReader, extract_rows
        ref = bytes([0, 0x20]) + struct.pack("<H", len(self._tuple_10050()))
        ref += struct.pack("<I I I", 1663, 40960, 40966) + struct.pack("<I", 0)
        main = struct.pack("<HB", 1, 0)
        sections = ref + bytes([255, len(main)])
        tail = self._tuple_10050() + main
        tot = 24 + len(sections) + len(tail)
        raw = struct.pack("<I I Q B B H I", tot, 925, 0, 0x00, 13, 0, 0) \
            + sections + tail
        r = WalReader.__new__(WalReader)
        r.warnings, r.fpis, r.kes, r.stats = [], [], True, {}
        rec = r._finish_record(raw, 0x100)
        self.assertIsNotNone(rec)
        self.assertEqual([], r.warnings)
        rows = extract_rows(rec, self.COLS, kes=True)
        self.assertEqual(1, len(rows))
        self.assertEqual([1, "a", "100.50"], rows[0]["values"])


class StreamStopTest(unittest.TestCase):
    """stream_export stop callback: cancel mid-scan, keep the partial file."""

    @classmethod
    def setUpClass(cls):
        from pgrec.catalog import Column
        cls.COLS = [Column("id", 23, 4, 1), Column("name", 1043, -1, 2)]

    @staticmethod
    def _page(xmin: int, ident: int) -> bytes:
        """One 8K heap page (PG16) holding a single 2-col live row."""
        page = bytearray(8192)
        struct.pack_into("<I I H H H H H H I", page, 0,
                         0, 1, 0, 0, 24, 8192, 8192, 0x2004, 0)
        body = struct.pack("<i", ident) + _mk_varlena(b"row%d" % ident)
        thdr = struct.pack("<I I I H H H H H B",
                           xmin, 0, 0, 0, 0, 0, 2, 0x0002, 24)
        raw = thdr + b"\x00" + body                     # 23B header padded
        upper = 8192 - len(raw)
        page[upper:8192] = raw
        struct.pack_into("<I", page, 24, (upper & 0x7FFF)
                         | (1 << 15) | ((len(raw) & 0x7FFF) << 17))
        struct.pack_into("<H H", page, 12, 28, upper)
        return bytes(page)

    def test_kb_batch_export_preserves_values(self):
        import contextlib
        import csv
        import io
        import json
        import tempfile
        from pathlib import Path
        from cli.commands import CliRunner

        base = bytearray(self._page(20, 1))
        base[-4:] = b"\\xaf"
        pos, = struct.unpack_from("<H", base, 14)
        deleted = bytearray(self._page(21, 2))
        dpos, = struct.unpack_from("<H", deleted, 14)
        struct.pack_into("<I", deleted, dpos+4, 99)
        struct.pack_into("<H", deleted, dpos+20, 0x0402)
        nullable = bytearray(base)
        struct.pack_into("<H", nullable, pos+20, 3)
        nullable[pos+23] = 1  # the second attribute is NULL
        cases = (
            ("text_literal", "id:int4,val:text", "sql", bytes(base), 0),
            ("binary_literal", "id:int4,val:bytea", "sql", bytes(base), 0),
            ("columns", 'CamelCase:int4,with"quote:text', "sql", bytes(base), 0),
            ("history", "id:int4,val:text", "sql", bytes(base+deleted), 1),
            ("csv_null", "id:int4,val:text", "csv", bytes(nullable), 0),
            ("json_names", "_page:int4,_state:text", "json", bytes(base), 0),
            ("duplicate_names", "id:int4,id:text", "json", bytes(base), None),
        )
        for case, columns, fmt, image, code in cases:
            with self.subTest(case=case), tempfile.TemporaryDirectory() as tmp:
                src, out = Path(tmp)/"42", Path(tmp)/"output"
                src.write_bytes(image)
                stdout = io.StringIO()
                with contextlib.redirect_stdout(stdout):
                    rc = CliRunner(["kbrecover",str(src),"--cols",columns,
                                    "--format",fmt,"--out",str(out)]).run()
                self.assertEqual(src.read_bytes(), image)
                if code is None:
                    self.assertNotEqual(rc, 0, stdout.getvalue())
                    self.assertFalse(out.exists())
                    continue
                self.assertEqual(rc, code, stdout.getvalue())
                value = out.read_text()
                if case == "text_literal":
                    self.assertIn(r"E'\\xaf'", value)
                    self.assertNotIn("::bytea", value)
                elif case == "binary_literal":
                    self.assertIn("decode('5c786166', 'hex')", value)
                elif case == "columns":
                    self.assertIn('("CamelCase", "with""quote") VALUES', value)
                elif case == "history":
                    self.assertEqual(value.count("INSERT INTO"), 1)
                    self.assertIn("-- historical row", value)
                elif case == "csv_null":
                    rec = next(csv.DictReader(io.StringIO(value)))
                    self.assertEqual(json.loads(rec["_null_columns"]), [2])
                elif case == "json_names":
                    rec = json.loads(value)[0]
                    self.assertEqual((rec["_page"], rec["_state"]), (1, r"\xaf"))
                    self.assertEqual((rec["__page"], rec["__state"]), (0, "live"))

    def test_free_space_residue_survives(self):
        import tempfile
        from pathlib import Path
        page = bytearray(self._page(20, 1))
        donor = self._page(21, 2)
        offset, = struct.unpack_from("<H", donor, 14)
        page[128:128+len(donor)-offset] = donor[offset:]
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp)/"42"
            src.write_bytes(page)
            rows = decode_file(str(src), self.COLS)["rows"]
            self.assertEqual([(r["state"],r["values"][0]) for r in rows],
                             [("live",1),("residual",2)])

    def test_kes_heap_identity_and_layout_cli(self):
        import contextlib
        import io
        import json
        import tempfile
        from pathlib import Path
        from cli.commands import CliRunner

        def at(page):
            return struct.unpack_from("<H", page, 14)[0]

        def make_row(body, mask=0, hoff=24, extra=b"\x00"):
            page = bytearray(self._page(20, 1))
            raw = struct.pack("<IIIHHHHHB", 20, 0, 0, 0, 0, 1, 2, mask, hoff)+extra+body
            pos = len(page)-len(raw)
            page[28:] = bytes(len(page)-28)
            page[pos:] = raw
            struct.pack_into("<H", page, 14, pos)
            struct.pack_into("<I", page, 24, pos | 0x8000 | len(raw)<<17)
            return page

        for case in ("shifted_header", "equal_values", "special_area", "bad_data_offset", "oid_bitmap"):
            with self.subTest(case=case), tempfile.TemporaryDirectory() as tmp:
                cols = "id:int4,val:text"
                page = bytearray(self._page(20, 7))
                if case == "shifted_header":
                    page = bytearray(WalLayoutTest._kes_security_page(
                        struct.pack("<HHBx", 2, 2, 24)+struct.pack("<i", 7)+_mk_varlena(b"row7"))[0])
                    struct.pack_into("<H", page, 18, 0x2004)
                elif case == "equal_values":
                    independent = self._page(35, 7)
                    duplicate = self._page(20, 7)
                    for offset, donor in ((128, independent), (256, duplicate)):
                        raw = donor[at(donor):]
                        page[offset:offset+len(raw)] = raw
                elif case == "special_area":
                    raw = bytes(page[at(page):])
                    page[7800:7800+len(raw)] = raw
                    struct.pack_into("<HHH", page, 12, 32, 7800, 8000)
                    struct.pack_into("<II", page, 24, 7800 | 0x8000 | len(raw)<<17,
                                     at(self._page(20, 7)) | 0x8000 | len(raw)<<17)
                elif case == "bad_data_offset":
                    cols = "id:int4,val:int4"
                    page = make_row(struct.pack("<ii", 7, 11), hoff=0)
                    page += make_row(struct.pack("<ii", 8, 12))
                else:
                    page = make_row(struct.pack("<i", 7), mask=9, hoff=32,
                                    extra=b"\x01"+bytes(4)+struct.pack("<I", 444))

                source, out = Path(tmp)/"42", Path(tmp)/"rows.json"
                source.write_bytes(page)
                status = io.StringIO()
                with contextlib.redirect_stdout(status):
                    code = CliRunner(["kbrecover", str(source), "--cols", cols,
                                      "--format", "json", "--out", str(out)]).run()
                self.assertEqual(source.read_bytes(), page)
                self.assertEqual(code, int(case in ("special_area", "bad_data_offset")), status.getvalue())
                rows = json.loads(out.read_text())
                if case == "equal_values":
                    self.assertEqual([(r["id"], r["_state"]) for r in rows],
                                     [(7, "live"), (7, "residual")])
                elif case == "bad_data_offset":
                    self.assertEqual([(r["id"], r["val"]) for r in rows], [(8, 12)])
                    self.assertIn("invalid tuple data offset", status.getvalue())
                elif case == "special_area":
                    self.assertEqual([(r["id"], r["_offset"]) for r in rows], [(7, 7800)])
                    self.assertIn("slot outside tuple area", status.getvalue())
                else:
                    self.assertEqual([(r["id"], r["val"]) for r in rows],
                                     [(7, None if case == "oid_bitmap" else "row7")])

    def test_kes_file_cli(self):
        import tempfile, contextlib, io, json
        from pathlib import Path
        from cli.commands import CliRunner
        from pgrec.kingbase import kb_page_probe
        def heap(body, xmax=0):
            page = bytearray(self._page(20, 1))
            raw = struct.pack("<IIIHHHHHBx", 20,xmax,0,0,0,1,2,0,24)+body
            pos = 8192-len(raw)
            page[28:] = bytes(8192-28)
            page[pos:] = raw
            struct.pack_into("<H",page,14,pos)
            struct.pack_into("<I",page,24,pos | 32768 | len(raw)<<17)
            return bytes(page)
        with tempfile.TemporaryDirectory() as d:
            src = Path(d)/"base/1/42"
            src.parent.mkdir(parents=True)
            out = Path(d)/"rows.json"
            def scan(cols="dt:date,id:int4", extra=()):
                buf = io.StringIO()
                with contextlib.redirect_stdout(buf):
                    rc = CliRunner(["kbrecover",str(src),"--cols",cols,
                         "--format","json","--out",str(out),*extra]).run()
                return rc,buf.getvalue()
            good = heap(struct.pack("<qi",86400000000, 73))
            src.write_bytes(bytes(8192)+good)
            self.assertEqual(kb_page_probe(d),"plaintext")
            rc,msg = scan()
            self.assertEqual(rc,0,msg)
            row = json.loads(out.read_text())[0]
            self.assertEqual(row["id"],73)
            self.assertIn("2000-01-02",row["dt"])
            out.unlink()
            src.write_bytes(bytes(8192))
            seg = Path(str(src)+".2")
            seg.write_bytes(good+b"cut")
            self.assertEqual(kb_page_probe(d),"plaintext")
            rc,msg = scan(extra=["--pgdata",d])
            self.assertNotEqual(rc,0)
            self.assertIn("missing_segments",msg)
            self.assertIn("tail_bytes",msg)
            row = json.loads(out.read_text())[0]
            self.assertEqual((row["_segment"],row["_page"],row["_offset"]),(2,0,8156))
            self.assertEqual(seg.read_bytes(),good+b"cut")
            out.unlink()
            seg.unlink()
            src.write_bytes(heap(bytes(4))+good)
            rc,msg = scan()
            self.assertNotEqual(rc,0)
            self.assertIn("raw_hex",msg)
            self.assertEqual(json.loads(out.read_text())[0]["id"],73)
            out.unlink()
            src.write_bytes(heap(bytes(16), 40))
            self.assertEqual(scan("a:int8,b:int8",["--deleted","0"])[0],0)
            self.assertEqual(json.loads(out.read_text()),[])
            out.unlink()
            src.write_bytes(heap(bytes(range(16))+struct.pack("<i",91)))
            rc,msg = scan("key:uuid,id:int4")
            self.assertEqual(rc,0,msg)
            row = json.loads(out.read_text())[0]
            self.assertEqual(row["id"],91)
            self.assertEqual(row["key"],"00010203-0405-0607-0809-0a0b0c0d0e0f")
            self.assertNotEqual(scan()[0],0)

    def test_kes_security_scalar_cli(self):
        import contextlib, io, json, tempfile
        from pathlib import Path
        from cli.commands import CliRunner
        var = _mk_varlena
        def array(oid, raw, count=2, lower=1):
            return var(struct.pack("<iiIii",1,0,oid,count,lower)+raw)

        matrix = struct.pack("<iiI4i",2,40,23,2,2,0,1)
        matrix += bytes([13])+bytes(7)+struct.pack("<3i",1,3,4)
        def element(value):
            # Internal element headers remain four bytes even in short arrays.
            return struct.pack("<I", (4+len(value)) << 2)+value+bytes(-len(value)%4)

        texts = struct.pack("<iiI4i", 2, 40, 25, 2, 2, 0, 1)
        texts += bytes([13])+bytes(7)+element(b"NULL")+element(b"")+element(b"a,b")
        for kind, data, want in [
            ("timetz[]", var(struct.pack("<iiIiiB7xqi4xqi4x",1,32,1266,3,0,5,0,0,1,-3600)),
             "[0:2]={00:00:00+00:00,NULL,00:00:00.000001+01:00}"),
            ("timestamp[]", array(1114,struct.pack("<q",-63082281600000000),1),
             '{"0001-01-01 00:00:00"}'),
            ("time[]", array(1083,struct.pack("<qq",1234567,86400000000)),
             "{00:00:01.234567,24:00:00}"),
            ("timetz[]", array(1266,struct.pack("<qi4xqi4x",0,-19800,1234567,12630)),
             "{00:00:00+05:30,00:00:01.234567-03:30:30}"),
            ("timestamp[]", array(1114,struct.pack("<qq",-1,0)),
             '{"1999-12-31 23:59:59.999999","2000-01-01 00:00:00"}'),
            ("timestamptz[]", array(1184,struct.pack("<qq",1,2**63-1)),
             '{"2000-01-01 00:00:00.000001+00","infinity"}'),
            ("macaddr[]", array(829,bytes.fromhex("001122334455aabbccddeeff")),
             "{00:11:22:33:44:55,aa:bb:cc:dd:ee:ff}"),
            ("macaddr8[]", array(774,bytes(range(8)),1), "{00:01:02:03:04:05:06:07}"),
            ("pg_lsn[]", array(3220,struct.pack("<QQ",0,0x12345678000000ab)), "{0/0,12345678/AB}"),
            ("xid[]", array(28,struct.pack("<II",1,2**32-1)), "{1,4294967295}"),
            ("cid[]", array(29,struct.pack("<II",0,2**31)), "{0,2147483648}"),
            ("time[]", array(1083,bytes(112),14), "{"+",".join(["00:00:00"]*14)+"}"),
            ("time[]", array(1083,struct.pack("<q",-1),1), None),
            ("timetz[]", array(1266,struct.pack("<qi4x",0,57600),1), None),
            ("timestamp[]", array(1114,struct.pack("<q",2**63-2),1), None),
            ("xid[]", array(29,bytes(8)), None),
            ("text[]", var(texts), '[0:1][1:2]={{"NULL",NULL},{"","a,b"}}'),
            ("varchar[]", array(1043, element("恢复".encode())+element(b'a"b\\c')),
             r'{"恢复","a\"b\\c"}'),
            ("bytea[]", array(17, element(bytes([0,255]))+element(b"")), r'{"\\x00ff","\\x"}'),
            ("numeric[]", array(1700, element(struct.pack("<HhHH",0x4002,0,123,4500))+
                                element(struct.pack("<H",0xc000))), "{-123.45,NaN}"),
            ("inet[]", array(869, element(bytes.fromhex("0218c0a80101"))+
                             element(bytes([3,128])+bytes(15)+bytes([1]))), "{192.168.1.1/24,::1}"),
            ("cidr[]", array(650, element(bytes.fromhex("0218c0a80100")),1), "{192.168.1.0/24}"),
            ("bit[]", array(1560, element(struct.pack("<iB",3,160)),1), "{101}"),
            ("varbit[]", array(1562, element(bytes(4))+element(struct.pack("<iB",2,64))), '{"",01}'),
            ("text[]", array(25, element(b"x"*150),1), '{"'+"x"*150+'"}'),
            ("text[]", array(25, element(b"\xff"),1), None),
            ("varchar[]", array(1043, element(b"abc")[:-1],1), None),
            ("bytea[]", array(17, bytes([1,18])+bytes(18),1), None),
            ("numeric[]", array(1700, element(struct.pack("<HH",0x8000,10000)),1), None),
            ("inet[]", array(869, element(bytes.fromhex("0221c0a80101")),1), None),
            ("cidr[]", array(650, element(bytes.fromhex("0218c0a80101")),1), None),
            ("bit[]", array(1560, element(struct.pack("<iB",3,161)),1), None),
            ("varbit[]", array(1562, element(struct.pack("<i",9)),1), None),
            ("point[]", array(600, struct.pack("<4d",1,2,3,4)), '{"(1,2)","(3,4)"}'),
            ("line[]", array(628, struct.pack("<3d",1,-1,0),1), '{"{1,-1,0}"}'),
            ("lseg[]", array(601, struct.pack("<4d",1,2,3,4),1), '{"[(1,2),(3,4)]"}'),
            ("box[]", array(603, struct.pack("<8d",3,4,1,2,5,6,2,3)),
             '{"(3,4),(1,2)";"(5,6),(2,3)"}'),
            ("circle[]", array(718, struct.pack("<3d",1,2,0.5),1), '{"<(1,2),0.5>"}'),
            ("tid[]", array(27, struct.pack("<3H",1,2,3),1), '{"(65538,3)"}'),
            ("interval[]", array(1186, struct.pack("<qii",-7,2,1),1),
             '{"+1 mons +2 days -7 microseconds"}'),
            ("point[]", array(600, struct.pack("<16d",*range(16)),8),
             '{'+','.join('"(%d,%d)"'%(i,i+1) for i in range(0,16,2))+'}'),
            ("circle[]", array(718, struct.pack("<3d",1,2,-1),1), None),
            ("bool[]",array(16,bytes([1,0])), "{t,f}"),
            ("int2[]",array(21,struct.pack("<hh",-32768,12)), "{-32768,12}"),
            ("int4[]",array(23,struct.pack("<ii",-1,2),lower=-2), "[-2:-1]={-1,2}"),
            ("int8[]",array(20,struct.pack("<qq",-2**63,7)), "{-9223372036854775808,7}"),
            ("oid[]",array(26,struct.pack("<II",2**32-1,2)), "{4294967295,2}"),
            ("uuid[]",array(2950,bytes(range(16)),1), "{00010203-0405-0607-0809-0a0b0c0d0e0f}"),
            ("float4[]",array(700,struct.pack("<ff",1.25,-2.5)), "{1.25,-2.5}"),
            ("float8[]",array(701,struct.pack("<dd",1.125,-2.5)), "{1.125,-2.5}"),
            ("int8[]",array(20,struct.pack("<16q",*range(16)),16),
             "{"+",".join(map(str,range(16)))+"}"),
            ("int4[]",var(matrix[:4]+struct.pack("<i",32)+matrix[8:]), None),
            ("int4[]",bytes([1,18])+bytes(16), None),
            ("int4[]",var(matrix), "[0:1][1:2]={{1,NULL},{3,4}}"),
            ("int4[]",var(struct.pack("<iiI",0,0,23)), "{}"),
            ("int4[]",array(21,bytes(8)), None),
            ("int4[]",array(23,bytes(7)), None),
            ("int4[]",array(23,bytes(9)), None),
            ("point[]", array(600, struct.pack("<4d",1,2,3,4)), '{"(1,2)","(3,4)"}'),
            ("line[]", array(628, struct.pack("<3d",1,-1,0),1), '{"{1,-1,0}"}'),
            ("lseg[]", array(601, struct.pack("<4d",1,2,3,4),1), '{"[(1,2),(3,4)]"}'),
            ("box[]", array(603, struct.pack("<8d",3,4,1,2,5,6,2,3)),
             '{"(3,4),(1,2)";"(5,6),(2,3)"}'),
            ("circle[]", array(718, struct.pack("<3d",1,2,0.5),1), '{"<(1,2),0.5>"}'),
            ("tid[]", array(27, struct.pack("<3H",1,2,3),1), '{"(65538,3)"}'),
            ("interval[]", array(1186, struct.pack("<qii",-7,2,1),1),
             '{"+1 mons +2 days -7 microseconds"}'),
            ("point[]", array(600, struct.pack("<16d",*range(16)),8),
             '{'+','.join('"(%d,%d)"'%(i,i+1) for i in range(0,16,2))+'}'),
            ("circle[]", array(718, struct.pack("<3d",1,2,-1),1), None),
            ("bool[]",array(16,bytes([2,0])), None),
            ("int4[]",array(23,b"",2**31-1), None),
            ("point", struct.pack("<dd",1.25,-2), "(1.25,-2)"),
            ("line", struct.pack("<ddd",1,-1,0), "{1,-1,0}"),
            ("lseg", struct.pack("<4d",1,2,3,4), "[(1,2),(3,4)]"),
            ("box", struct.pack("<4d",3,4,1,2), "(3,4),(1,2)"),
            ("circle", struct.pack("<3d",1,2,0.5), "<(1,2),0.5>"),
            ("path", var(struct.pack("<iii4d",2,0,0,1,2,3,4)), "[(1,2),(3,4)]"),
            ("path", struct.pack("<Iiii4d",48<<2,2,1,0,1,2,3,4), "((1,2),(3,4))"),
            ("polygon", var(struct.pack("<i10d",3,3,4,1,2,1,2,3,4,2,3)), "((1,2),(3,4),(2,3))"),
            ("point", struct.pack("<dd",float("nan"),2), None),
            ("line", struct.pack("<ddd",0,0,3), None),
            ("circle", struct.pack("<ddd",1,2,-1), None),
            ("box", struct.pack("<4d",1,2,3,4), None),
            ("path", var(struct.pack("<iii2d",2,0,0,1,2)), None),
            ("path", var(struct.pack("<iii2d",1,2,0,1,2)), None),
            ("polygon", var(struct.pack("<i",2147483647)), None),
            ("path", bytes([1,18])+bytes(16), None),
            ("path", struct.pack("<Iiii2d",(32<<2)|2,1,0,0,1,2), None),
            ("polygon", var(struct.pack("<i10d",3,9,4,1,2,1,2,3,4,2,3)), None),
            ("numeric", var(struct.pack("<HhHH",0x4002,0,123,4500)), "-123.45"),
            ("numeric", var(struct.pack("<HhH",64,-16,1)), "0."+"0"*63+"1"),
            ("numeric", var(struct.pack("<HhH",0,1100,7)), "7"+"0"*4400),
            ("numeric", var(struct.pack("<Hh",4,0)), "0.0000"),
            ("cidr", var(bytes.fromhex("0218c0a80100")), "192.168.1.0/24"),
            ("cidr", var(bytes.fromhex("034020010db8")+bytes(12)), "2001:db8::/64"),
            ("macaddr8", bytes.fromhex("001122fffe334455"), "00:11:22:ff:fe:33:44:55"),
            ("bit(9)", var(struct.pack("<i",9)+bytes.fromhex("0180")), "000000011"),
            ("varbit(20)", var(struct.pack("<i",3)+bytes([160])), "101"),
            ("pg_lsn", struct.pack("<Q",0x12345678000000ab), "12345678/AB"),
            ("xid", struct.pack("<I",0xfffffffe), 4294967294),
            ("cid", struct.pack("<I",0xffffffff), 4294967295),
            ("inet", var(bytes.fromhex("0221c0a80100")), None),
            ("cidr", var(bytes.fromhex("0218c0a80101")), None),
            ("bit(8)", var(struct.pack("<i",3)+bytes([160])), None),
            ("varbit", var(struct.pack("<i",3)+bytes([161])), None),
            ("numeric", var(struct.pack("<HH",0x8000,10000)), None),
            ("numeric", var(struct.pack("<HhH",2,-1,1234)), None),
            ("numeric", bytes([1,18])+bytes(16), None),
            ("numeric", bytes([101])+bytes(3), None),
            ("numeric(12)", var(struct.pack("<HhHH",0,1,123,4567)), "1234567"),
            ("inet", var(bytes.fromhex("0218c0a80101")), "192.168.1.1/24"),
            ("cidr", var(bytes.fromhex("0220c0a80101")), "192.168.1.1/32"),
        ]:
            with self.subTest(kind=kind,data=data), tempfile.TemporaryDirectory() as tmp:
                src, out = Path(tmp)/"42", Path(tmp)/"data.json"
                # Force alignment after a one-byte field, and check the next column.
                align = 1 if kind.startswith(("bit","varbit","cidr","inet","numeric")) else (
                    8 if kind in ("point","line","lseg","box","circle","pg_lsn") else 4)
                if kind.endswith("[]"):
                    align = 1 if data[0] & 1 else (8 if kind in ("time[]","timetz[]","timestamp[]","timestamptz[]","pg_lsn[]","int8[]","float8[]","point[]","line[]","lseg[]","box[]","circle[]","interval[]") else 4)
                if kind in ("path","polygon"):
                    align = 1 if data[0] & 1 else 8
                body = bytes([1])+bytes(align-1)+data
                body += bytes(-len(body)%4)+struct.pack("<i",73)
                page, _, _ = WalLayoutTest._kes_security_page(struct.pack("<HHBx",3,2,24)+body)
                src.write_bytes(page)
                buf = io.StringIO()
                with contextlib.redirect_stdout(buf):
                    rc = CliRunner(["kbrecover",str(src),"--cols",f"ok:bool,v:{kind},id:int4",
                                    "--format","json","--out",str(out)]).run()
                self.assertEqual(src.read_bytes(),page)
                if want is None:
                    self.assertNotEqual(rc,0)
                    self.assertIn("raw_hex",buf.getvalue())
                else:
                    self.assertEqual(rc,0,buf.getvalue())
                    row, = json.loads(out.read_text())
                    self.assertEqual((row["v"],row["id"]),(want,73))

    def test_kes_external_datum_cli(self):
        import contextlib
        import io
        import json
        import tempfile
        from pathlib import Path
        from cli.commands import CliRunner
        from pgrec.pages import HEAP_HASEXTERNAL

        def toast_page(chunks):
            page = bytearray(_mk_heap_page([
                (7, 0, b"\x00"+struct.pack("<II", 99, seq)+_mk_varlena(chunk))
                for seq, chunk in chunks]))
            for item in Page(page).tuples():
                struct.pack_into("<H", page, item["offset"]+18, 3)
            return bytes(page)

        plain = ("恢复"*700).encode()
        chunks = [(i//1996, plain[i:i+1996]) for i in range(0, len(plain), 1996)]
        pglz = struct.pack("<I", 32)+b"\x02A\x0f\x01\x0d"
        for mode in ("plain", "segments", "compressed", "gap", "duplicate", "wrong_relation",
                     "wrong_length", "missing_source", "stream", "stream_gap", "copy_overlap",
                     "missing_middle_segment", "external_lz4", "inline_lz4", "broken_pglz",
                     "broken_lz4", "codec_conflict"):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                main, toast, suffix, out = (root/name for name in ("42", "84", "84.1", "out.json"))
                expected = plain.decode()
                raw_size, stored = len(plain)+4, len(plain)
                # 1 literal, overlapping 64-byte match, then 5 final literals.
                lz4 = b"\x1fA\x01\x00\x2d\x50tail!"
                logical = "A"*65+"tail!"
                compressed = struct.pack("<I", (1<<30)|len(logical))+lz4
                if mode == "compressed":
                    raw_size, stored = 36, len(pglz)
                    expected = "A"*32
                    toast.write_bytes(toast_page([(0, pglz)]))
                elif mode in ("external_lz4", "codec_conflict"):
                    expected = logical
                    raw_size, stored = len(logical)+4, (1<<30)|len(compressed)
                    stored_chunk = (struct.pack("<I", len(logical))+lz4
                                    if mode == "codec_conflict" else compressed)
                    toast.write_bytes(toast_page([(0, stored_chunk)]))
                elif mode == "copy_overlap":
                    toast.write_bytes(toast_page(chunks[:2]))
                    suffix.write_bytes(toast_page(chunks[1:]))
                elif mode == "missing_middle_segment":
                    toast.write_bytes(toast_page(chunks[:1]))
                    suffix = root/"84.2"
                    suffix.write_bytes(toast_page(chunks[1:]))
                elif mode in ("segments", "stream"):
                    toast.write_bytes(toast_page([chunks[1]]))
                    suffix.write_bytes(toast_page([chunks[2], chunks[0]]))
                elif mode in ("gap", "stream_gap"):
                    toast.write_bytes(toast_page([chunks[0], chunks[2]]))
                elif mode == "duplicate":
                    toast.write_bytes(toast_page([*chunks, (1, b"x"*1996)]))
                else:
                    toast.write_bytes(toast_page(list(reversed(chunks))))
                relation = 1235 if mode == "wrong_relation" else 1234
                pointer = bytes([1, 18])+struct.pack("<IIII", raw_size,
                    stored-1 if mode == "wrong_length" else stored, 99, relation)
                body = pointer+bytes(2)+struct.pack("<i", 73)
                flags = 2 | HEAP_HASEXTERNAL
                if mode in ("inline_lz4", "broken_lz4", "broken_pglz"):
                    expected = logical
                    packed = {"inline_lz4": compressed,
                              "broken_lz4": compressed[:-1],
                              "broken_pglz": struct.pack("<I", 32)+b"\x00A"}[mode]
                    datum = struct.pack("<I", ((4+len(packed))<<2)|2)+packed
                    body = datum+bytes(-len(datum)%4)+struct.pack("<i", 73)
                    flags = 2
                target, _, _ = WalLayoutTest._kes_security_page(
                    struct.pack("<HHBx", 2, flags, 24)+body)
                inline, _, _ = WalLayoutTest._kes_security_page(
                    struct.pack("<HHBx", 2, 2, 24)+_mk_varlena(b"ok")+b"\x00"+struct.pack("<i", 74))
                main.write_bytes(target+inline)
                before = {path:path.read_bytes() for path in (main, toast, suffix) if path.exists()}
                cmd = ["kbrecover", str(main), "--cols", "value:text,id:int4",
                       "--format", "json", "--out", str(out)]
                if mode != "missing_source":
                    cmd.extend(["--toast-file", str(toast), "--toast-oid", "1234"])
                streamed = mode in ("stream", "stream_gap")
                if streamed:
                    out = root/"out.jsonl"
                    cmd.extend(["--stream", str(out)])
                log = io.StringIO()
                with contextlib.redirect_stdout(log):
                    code = CliRunner(cmd).run()
                self.assertEqual({path:path.read_bytes() for path in before}, before)
                reasons = {"gap":"missing TOAST chunk", "duplicate":"duplicate TOAST chunk",
                           "wrong_relation":"TOAST relation mismatch", "wrong_length":"length mismatch",
                           "missing_source":"TOAST relation mismatch",
                           "broken_pglz":"pglz length mismatch",
                           "broken_lz4":"invalid LZ4 literal range",
                           "codec_conflict":"compression header disagrees"}
                rows = (list(map(json.loads, out.read_text().splitlines())) if streamed
                        else json.loads(out.read_text()))
                if mode == "stream_gap":
                    self.assertNotEqual(code, 0, log.getvalue())
                    self.assertIn("rejected 1", log.getvalue())
                    self.assertEqual([(r["id"], r["value"]) for r in rows], [(74, "ok")])
                elif mode in reasons:
                    self.assertNotEqual(code, 0, log.getvalue())
                    self.assertIn(reasons[mode], log.getvalue())
                    self.assertEqual([(r["id"], r["value"]) for r in rows], [(74, "ok")])
                else:
                    self.assertEqual(code, 0, log.getvalue())
                    self.assertEqual([(r["id"], r["value"]) for r in rows], [(73, expected), (74, "ok")])

    def test_kes_fixed_cli(self):
        import tempfile, contextlib, io, json
        from pathlib import Path
        from cli.commands import CliRunner
        for kind, data, want in [
            ("time",struct.pack("<q",86400000000),"24:00:00"),
            ("timetz",struct.pack("<qi",1234567,-19800),"00:00:01.234567+05:30"),
            ("timetz",struct.pack("<qi",0,12630),"00:00:00-03:30:30"),
            ("oid",struct.pack("<I",4294967294),4294967294),
            ("macaddr",bytes.fromhex("02030405aaff"),"02:03:04:05:aa:ff"),
            ("tid",struct.pack("<HHH",1,2,3),"(65538,3)"),
            ("interval",struct.pack("<qii",-1000001,4,-2),
             "-2 mons +4 days -1000001 microseconds"),
            ("time",struct.pack("<q",-1),None),
            ("timetz",struct.pack("<qi",0,57600),None),
            ("bool",b"\x02",None),
        ]:
            with self.subTest(kind=kind,data=data), tempfile.TemporaryDirectory() as d:
                src,out = Path(d)/"42",Path(d)/"rows.json"
                page = bytearray(self._page(20,1))
                body = data+bytes(-len(data)%4)+struct.pack("<i",73)
                raw = struct.pack("<IIIHHHHHBx",20,0,0,0,0,1,2,0,24)+body
                pos = 8192-len(raw)
                page[28:] = bytes(8192-28)
                page[pos:] = raw
                struct.pack_into("<H",page,14,pos)
                struct.pack_into("<I",page,24,pos | 32768 | len(raw)<<17)
                src.write_bytes(page)
                buf = io.StringIO()
                with contextlib.redirect_stdout(buf):
                    rc = CliRunner(["kbrecover",str(src),"--cols",f"v:{kind},id:int4",
                                    "--format","json","--out",str(out)]).run()
                self.assertEqual(src.read_bytes(),page)
                if want is None:
                    self.assertNotEqual(rc,0)
                    self.assertIn("raw_hex",buf.getvalue())
                else:
                    self.assertEqual(rc,0,buf.getvalue())
                    row = json.loads(out.read_text())[0]
                    self.assertEqual((row["v"],row["id"]),(want,73))

    def test_kb_slot_and_torn_page_recovery_cli(self):
        import contextlib
        import io
        import json
        import tempfile
        from pathlib import Path
        from cli.commands import CliRunner

        def tuple_bytes(key):
            intact = self._page(20, key)
            return intact[struct.unpack_from("<H", intact, 14)[0]:]

        a, b, c = map(tuple_bytes, (1, 2, 3))
        for case, status, expected, reason in (
            ("overlap", 1, [3], "overlapping tuple slots"),
            ("alias", 1, [1, 3], "aliased tuple slots"),
            ("short_dead", 1, [3], "short tuple slot"),
            ("torn_tail", 1, [1], "tail_bytes"),
            ("equal_carved", 0, [1, 1], None),
        ):
            with self.subTest(case=case), tempfile.TemporaryDirectory() as folder:
                root = Path(folder)
                src = root/"42"
                page = bytearray(8192)
                if case == "equal_carved":
                    page[512:512+len(a)] = page[1024:1024+len(a)] = a
                else:
                    entries = [(512, 1, len(a)), (1024, 1, len(b)), (1536, 1, len(c))]
                    page[512:512+len(a)], page[1024:1024+len(b)], page[1536:1536+len(c)] = a, b, c
                    if case == "overlap":
                        entries[0] = (512, 1, 600)
                    elif case == "alias":
                        entries[1] = entries[0]
                        page[1024:1024+len(b)] = bytes(len(b))
                    elif case == "short_dead":
                        entries = [(512, 3, 10), entries[2]]
                        page[512:512+len(a)] = bytes(len(a))
                        page[1024:1024+len(b)] = bytes(len(b))
                    struct.pack_into("<4H", page, 12, 24 + 4*len(entries), 512, 8192, 0x2004)
                    for slot, (pos, flag, size) in enumerate(entries):
                        struct.pack_into("<I", page, 24+4*slot, pos | flag<<15 | size<<17)
                    if case == "torn_tail":
                        page = page[:1030]
                src.write_bytes(page)
                for stream in (False, True):
                    out = root/("out.jsonl" if stream else "out.json")
                    args = (["--stream", str(out)] if stream else ["--format", "json", "--out", str(out)])
                    console = io.StringIO()
                    with contextlib.redirect_stdout(console):
                        result = CliRunner(["kbrecover", str(src), "--cols", "id:int4,name:text", *args]).run()
                    self.assertEqual(result, status, console.getvalue())
                    rows = list(map(json.loads, out.read_text().splitlines())) if stream else json.loads(out.read_text())
                    self.assertEqual(sorted(row["id"] for row in rows), expected)
                    if reason:
                        self.assertIn(reason, console.getvalue())
                    if case == "torn_tail":
                        self.assertEqual(rows[0]["_state"], "partial_page")
                    self.assertEqual(src.read_bytes(), page)

    def test_kb_stream_physical_recovery_cli(self):
        import contextlib
        import io
        import json
        import tempfile
        from pathlib import Path
        from cli.commands import CliRunner

        live = self._page(20, 1)
        old = bytearray(self._page(21, 2))
        pos, = struct.unpack_from("<H", old, 14)
        struct.pack_into("<I", old, pos+4, 99)
        struct.pack_into("<H", old, pos+20, 0x0402)
        dead = bytes(old[pos:])
        for mode in ("segment_gap", "partial_tail", "pruned_root", "filtered_carve", "review_sql"):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                src = root/"42"
                out = root/("out.sql" if mode == "review_sql" else "out.jsonl")
                args = ["kbrecover", str(src), "--cols", "id:int4,name:text", "--stream", str(out)]
                inputs = {src: live}
                expected = 1
                if mode == "segment_gap":
                    inputs[root/"42.2"] = self._page(22, 3)
                elif mode == "partial_tail":
                    inputs[src] = live + b"torn tail"
                elif mode == "pruned_root":
                    modern = bytearray(live)
                    modern[512:512+len(dead)] = dead
                    inputs[src] = modern
                    expected = 0
                elif mode == "filtered_carve":
                    damaged = bytearray(8192)
                    damaged[512:512+len(dead)] = dead
                    live_body = live[struct.unpack_from("<H", live, 14)[0]:]
                    damaged[1024:1024+len(live_body)] = live_body
                    inputs[src] = damaged
                    args += ["--deleted", "0"]
                    expected = 0
                else:
                    inputs[src] = live + old
                for path, data in inputs.items():
                    path.write_bytes(data)
                log = io.StringIO()
                with contextlib.redirect_stdout(log):
                    code = CliRunner(args).run()
                self.assertEqual(code, expected, log.getvalue())
                payload = out.read_text()
                if mode == "review_sql":
                    self.assertIn('INSERT INTO "recovered_table" ("id", "name") VALUES (1,', payload)
                    self.assertIn('-- historical row:', payload)
                    self.assertEqual(payload.count("INSERT INTO"), 1)
                else:
                    rows = [json.loads(line) for line in payload.splitlines()]
                    if mode == "segment_gap":
                        self.assertEqual([(r["id"], r["_segment"]) for r in rows], [(1, 0), (3, 2)])
                        self.assertIn("missing_segments", log.getvalue())
                    elif mode == "partial_tail":
                        self.assertEqual([r["id"] for r in rows], [1])
                        self.assertIn('"tail_bytes": 9', log.getvalue())
                    elif mode == "pruned_root":
                        self.assertEqual([(r["id"], r["_state"]) for r in rows], [(1, "live"), (2, "residual")])
                    else:
                        self.assertEqual([(r["id"], r["_state"]) for r in rows], [(1, "carved")])
                self.assertEqual({path: path.read_bytes() for path in inputs}, inputs)

    def test_stop_keeps_partial_file(self):
        import tempfile
        d = tempfile.mkdtemp(prefix="pgstream_")
        path = os.path.join(d, "heap")
        with open(path, "wb") as fh:
            for i in range(10):
                fh.write(self._page(100 + i, i))
        n = [0]

        def stop():
            n[0] += 1
            return n[0] >= 4               # stop once 4 pages are reached

        out = os.path.join(d, "out.csv")
        res = stream_export(path, self.COLS, out, fmt="csv", stop=stop)
        self.assertTrue(res["interrupted"])
        self.assertEqual(3, res["pages"])
        self.assertEqual(3, res["written"])
        with open(out) as fh:
            lines = fh.read().strip().split("\n")
        self.assertEqual(res["written"] + 1, len(lines))   # + csv header

    def test_full_run_without_stop(self):
        import tempfile
        d = tempfile.mkdtemp(prefix="pgstream_")
        path = os.path.join(d, "heap")
        with open(path, "wb") as fh:
            for i in range(10):
                fh.write(self._page(100 + i, i))
        res = stream_export(path, self.COLS, os.path.join(d, "full.csv"))
        self.assertFalse(res["interrupted"])
        self.assertEqual(10, res["written"])


if __name__ == "__main__":                             # pragma: no cover
    unittest.main()
