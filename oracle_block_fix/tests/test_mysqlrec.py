"""Tests for the mysqlrec package (MySQL binlog / flashback / PITR / InnoDB).

Everything here is offline: no MySQL server, no fixtures.  The encodings that
are exercised were calibrated byte-by-byte against a real MySQL 8.0.46
instance (see the module docstrings for the verified layouts).
"""
from __future__ import annotations

import os
import struct
import unittest

from mysqlrec.binlog import (_decimal, _read_lenenc, _sint, _u24, _u48,
                             BinlogError, BinlogReader, decode_value,
                             TYPE_DATETIME2, TYPE_LONG, TYPE_VARCHAR)
from mysqlrec.flashback import (build_delete, build_insert, build_update,
                                escape, sql_literal, stats, undo_sql)
from mysqlrec.innodb import (Column, FIL_NULL, InnoDBError, InnodbScanner,
                             _decode_datetime, _decode_int, decode_value
                             as idecode, parse_columns, crc32c,
                             write_checksum, page_checksum,
                             page_stored_checksum, page_report,
                             decimal_storage_size)
from mysqlrec.carve import iter_pages, carve, CarveResult
from mysqlrec.pitr import (DdlHit, binlog_chain, build_plan, classify,
                           render_plan, render_script)


class FakeEvent:
    """Minimal stand-in for a decoded row event."""

    def __init__(self, kind, table="`db`.`t`", schema="db", rows=(),
                 columns=(), start_pos=0):
        self.kind = kind
        self.table = table
        self.schema = schema
        self.rows = list(rows)
        self.columns = list(columns)
        self.start_pos = start_pos
        self.when = "2026-01-01 00:00:00"

    def is_row_event(self):
        return self.kind in ("insert", "update", "delete")


# ---------------------------------------------------------------------------
# binlog primitives
# ---------------------------------------------------------------------------
class TestBinlogPrimitives(unittest.TestCase):
    def test_lenenc(self):
        self.assertEqual(_read_lenenc(b"\x05abc", 0), (5, 1))
        self.assertEqual(_read_lenenc(b"\xfb", 0), (None, 1))
        self.assertEqual(_read_lenenc(b"\xfc\x01\x02", 0), (0x0201, 3))
        self.assertEqual(_read_lenenc(b"\xfd\x01\x02\x03", 0), (0x030201, 4))
        self.assertEqual(_read_lenenc(b"\xfe" + b"\x01" * 8, 0),
                         (0x0101010101010101, 9))

    def test_u48_does_not_overrun(self):
        # 6-byte table_id followed by unrelated bytes must stay 6 bytes wide
        buf = b"\x01\x02\x03\x04\x05\x06\xff\xff"
        self.assertEqual(_u48(buf), 0x060504030201)
        self.assertNotEqual(_u48(buf), struct.unpack("<Q", buf)[0])

    def test_u24_sint(self):
        self.assertEqual(_u24(b"\x01\x02\x03"), 0x030201)
        self.assertEqual(_sint(b"\xff\xff\xff"), -1)
        self.assertEqual(_sint(b"\x01\x00\x00\x00"), 1)

    def test_decode_long_and_varchar(self):
        self.assertEqual(decode_value(TYPE_LONG, b"", b"\x01\x00\x00\x00", 0),
                         (1, 4))
        self.assertEqual(decode_value(TYPE_LONG, b"",
                                      b"\xff\xff\xff\xff", 0), (-1, 4))
        # varchar(20): 1-byte length prefix
        self.assertEqual(decode_value(TYPE_VARCHAR, struct.pack("<H", 20),
                                      b"\x03abc", 0), ("abc", 4))
        # varchar(500): 2-byte length prefix
        self.assertEqual(decode_value(TYPE_VARCHAR, struct.pack("<H", 500),
                                      b"\x03\x00abc", 0), ("abc", 5))

    def test_decode_datetime2_matches_server_encoding(self):
        # 2024-03-04 08:09:10 as stored by MySQL 8.0.46
        raw = bytes([0x99, 0xB2, 0xC8, 0x82, 0x4A])
        self.assertEqual(decode_value(TYPE_DATETIME2, b"\x00", raw, 0)[0],
                         "2024-03-04 08:09:10")

    def test_decimal(self):
        # DECIMAL(10,0): one leading digit byte + one 9-digit group (4 bytes)
        self.assertEqual(_decimal(bytes([0x80, 0, 0, 0, 1]), 10, 0), "1")
        # sign bit cleared -> negative
        self.assertEqual(_decimal(bytes([0x00, 0, 0, 0, 1]), 10, 0), "-1")

    def test_reader_rejects_non_binlog(self, ):
        import tempfile
        with tempfile.NamedTemporaryFile(suffix=".bin", delete=False) as fh:
            fh.write(b"NOTBINLOG" * 4)
            name = fh.name
        try:
            with self.assertRaises(BinlogError):
                BinlogReader(name).open()
        finally:
            os.unlink(name)


# ---------------------------------------------------------------------------
# flashback
# ---------------------------------------------------------------------------
class TestFlashback(unittest.TestCase):
    def test_literals(self):
        self.assertEqual(sql_literal(None), "NULL")
        self.assertEqual(sql_literal(5), "5")
        self.assertEqual(sql_literal("o'clock"), "'o''clock'")
        self.assertEqual(escape("a\\b"), "a\\\\b")

    def test_insert_uses_names_when_known(self):
        s = build_insert("`db`.`t`", [1, "a"], ["id", "name"])
        self.assertEqual(s, "INSERT IGNORE INTO `db`.`t` (`id`,`name`) VALUES (1, 'a');")

    def test_insert_positional_without_names(self):
        s = build_insert("`db`.`t`", [1, "a"], [])
        self.assertEqual(s, "INSERT IGNORE INTO `db`.`t` VALUES (1, 'a');")

    def test_delete_needs_column_names(self):
        self.assertTrue(build_delete("`db`.`t`", [1], []).startswith("-- SKIP"))
        self.assertEqual(
            build_delete("`db`.`t`", [1, None], ["id", "name"]),
            "DELETE FROM `db`.`t` WHERE `id` <=> 1 AND `name` <=> NULL;")

    def test_update_restores_before_image(self):
        s = build_update("`db`.`t`", [1, "old"], [1, "new"], ["id", "name"])
        self.assertEqual(
            s, "UPDATE `db`.`t` SET `id` = 1, `name` = 'new' "
               "WHERE `id` <=> 1 AND `name` <=> 'old';")

    def test_undo_delete_becomes_insert(self):
        ev = FakeEvent("delete", rows=[([1, "a"], None)])
        stmts = undo_sql([ev], cols=["id", "name"], header=False)
        self.assertEqual(len(stmts), 2)
        self.assertEqual(stmts[1],
                         "INSERT IGNORE INTO `db`.`t` (`id`,`name`) VALUES (1, 'a');")

    def test_undo_processes_events_in_reverse_order(self):
        e1 = FakeEvent("insert", rows=[(None, [1, "a"])], start_pos=10)
        e2 = FakeEvent("delete", rows=[([2, "b"], None)], start_pos=20)
        stmts = undo_sql([e1, e2], cols=["id", "name"], header=False)
        # newest first: the DELETE (pos 20) is undone before the INSERT
        self.assertIn("pos 20", stmts[0])
        self.assertIn("pos 10", stmts[2])

    def test_stats(self):
        evs = [FakeEvent("insert", rows=[(None, [1])]),
               FakeEvent("delete", rows=[([1], None)] * 2)]
        st = stats(evs)
        self.assertEqual((st["insert"], st["delete"]), (1, 2))


# ---------------------------------------------------------------------------
# PITR
# ---------------------------------------------------------------------------
class TestPitr(unittest.TestCase):
    def test_classify_truncate(self):
        info = classify("TRUNCATE TABLE emp", "db")
        self.assertEqual((info["action"], info["schema"], info["table"]),
                         ("TRUNCATE", "db", "emp"))

    def test_classify_drop_qualified(self):
        info = classify("DROP TABLE `db`.`emp`", "")
        self.assertEqual((info["action"], info["schema"], info["table"]),
                         ("DROP", "db", "emp"))

    def test_classify_drop_database(self):
        info = classify("DROP DATABASE shop", "")
        self.assertEqual((info["action"], info["object"], info["table"]),
                         ("DROP", "database", ""))

    def test_classify_ignores_plain_dml(self):
        self.assertIsNone(classify("DELETE FROM emp WHERE id=1", "db"))

    def test_plan_stops_before_the_ddl(self):
        hit = DdlHit("/tmp/mysql-bin.000002", 500, 600, 0, "TRUNCATE", "db",
                     "emp", "TRUNCATE TABLE emp")
        plan = build_plan(hit, ["/tmp/mysql-bin.000001",
                                "/tmp/mysql-bin.000002"],
                          backup_sql="/tmp/full.sql", start_pos=4)
        self.assertEqual(plan["stop_position"], 500)
        self.assertEqual(len(plan["files"]), 2)
        self.assertIn("--stop-position=500", plan["commands"][-1])
        self.assertIn("--start-position=4", plan["commands"][-1])

    def test_plan_warns_without_backup(self):
        hit = DdlHit("/tmp/mysql-bin.000001", 100, 200, 0, "DROP", "db",
                     "emp", "DROP TABLE `emp`")
        plan = build_plan(hit, ["/tmp/mysql-bin.000001"])
        text = render_plan(plan)
        self.assertIn("NO BACKUP GIVEN", text)
        self.assertIn("myscan", text)
        self.assertIn("--stop-position=100", text)

    def test_plan_honours_backup_start_file(self):
        hit = DdlHit("/log/mysql-bin.000003", 900, 999, 0, "DROP", "db",
                     "emp", "DROP TABLE `emp`")
        plan = build_plan(hit, ["/log/mysql-bin.000001",
                                "/log/mysql-bin.000002",
                                "/log/mysql-bin.000003"],
                          backup_sql="/tmp/full.sql", start_pos=200,
                          start_file="mysql-bin.000002")
        self.assertEqual(len(plan["files"]), 2)
        self.assertEqual(plan["start_file"], "mysql-bin.000002")

    def test_script_is_rendered(self):
        hit = DdlHit("/log/mysql-bin.000001", 100, 200, 0, "TRUNCATE", "db",
                     "emp", "TRUNCATE TABLE emp")
        plan = build_plan(hit, ["/log/mysql-bin.000001"])
        script = render_script(plan)
        self.assertTrue(script.startswith("#!/usr/bin/env bash"))
        self.assertIn("mysqlbinlog", script)

    def test_pitr_rejects_missing_or_discontinuous_chain(self):
        hit = DdlHit("/log/mysql-bin.000003", 100, 200, 0, "DROP",
                     "db", "emp", "DROP TABLE emp")
        with self.assertRaises(ValueError):
            build_plan(hit, ["/log/mysql-bin.000001"])
        with self.assertRaises(ValueError):
            build_plan(hit, ["/log/mysql-bin.000001", hit.path])
        with self.assertRaises(ValueError):
            build_plan(hit, [hit.path], start_file="mysql-bin.000002")
        with self.assertRaises(ValueError):
            build_plan(hit, [hit.path], start_pos=101)

    def test_pitr_quotes_paths_and_enables_pipefail(self):
        hit = DdlHit("/log dir/mysql-bin.000001", 100, 200, 0,
                     "DROP", "db", "emp", "DROP TABLE emp")
        plan = build_plan(hit, [hit.path], backup_sql="/backup dir/full.sql")
        self.assertIn("'/backup dir/full.sql'", plan["commands"][0])
        self.assertIn("'/log dir/mysql-bin.000001'", plan["commands"][-1])
        self.assertIn("set -euo pipefail", render_script(plan))

    def test_binlog_chain_from_index(self):
        import tempfile
        d = tempfile.mkdtemp()
        try:
            for n in ("000001", "000002"):
                open(os.path.join(d, "mysql-bin.%s" % n), "wb").close()
            with open(os.path.join(d, "mysql-bin.index"), "w") as fh:
                fh.write("./mysql-bin.000001\n./mysql-bin.000002\n")
            chain = binlog_chain(os.path.join(d, "mysql-bin.000002"))
            self.assertEqual(len(chain), 2)
        finally:
            for f in os.listdir(d):
                os.unlink(os.path.join(d, f))
            os.rmdir(d)


# ---------------------------------------------------------------------------
# InnoDB salvage
# ---------------------------------------------------------------------------
class TestInnodb(unittest.TestCase):
    def test_parse_columns_types(self):
        cols = parse_columns("id:int4!,name:varchar(20),note:varchar(500),"
                             "created:datetime,ts:timestamp,d:date")
        self.assertEqual([c.kind for c in cols],
                         ["int", "varchar", "varchar", "datetime",
                          "timestamp", "date"])
        self.assertEqual(cols[0].nullable, False)
        self.assertEqual(cols[1].nullable, True)
        self.assertEqual(cols[2].size, 500)

    def test_datetime_is_not_swallowed_by_date_prefix(self):
        cols = parse_columns("created:datetime")
        self.assertEqual(cols[0].kind, "datetime")
        self.assertEqual(cols[0].fixed_size, 5)

    def test_sign_flipped_integer(self):
        self.assertEqual(_decode_int(bytes([0x80, 0x00, 0x00, 0x01])), 1)
        self.assertEqual(_decode_int(bytes([0x7F, 0xFF, 0xFF, 0xFF])), -1)
        self.assertEqual(_decode_int(bytes([0x82])), 2)

    def test_datetime_packing(self):
        # verified against MySQL 8.0.46: 2024-03-04 08:09:10
        self.assertEqual(_decode_datetime(bytes([0x99, 0xB2, 0xC8, 0x82,
                                                 0x4A])),
                         "2024-03-04 08:09:10")
        # 2024-01-01 10:00:00
        self.assertEqual(_decode_datetime(bytes([0x99, 0xB2, 0x42, 0xA0,
                                                 0x00])),
                         "2024-01-01 10:00:00")

    def test_decode_value_varchar(self):
        col = parse_columns("name:varchar(20)")[0]
        self.assertEqual(idecode(col, b"hello"), "hello")

    def test_scanner_rejects_tiny_file(self):
        import tempfile
        with tempfile.NamedTemporaryFile(delete=False) as fh:
            fh.write(b"\x00" * 100)
            name = fh.name
        try:
            with self.assertRaises(InnoDBError):
                InnodbScanner(name)
        finally:
            os.unlink(name)

    def test_scanner_on_synthetic_page(self):
        """Build a minimal FIL_PAGE_INDEX page holding one record."""
        ps = 16384
        pg = bytearray(ps)
        struct.pack_into(">H", pg, 24, 0x45BF)      # FIL_PAGE_INDEX
        struct.pack_into(">H", pg, 54, 1)           # PAGE_N_RECS
        struct.pack_into(">H", pg, 64, 0)           # PAGE_LEVEL (leaf)
        # a record needs room in front of its data for
        # [varlen][null bitmap][5 extra bytes], so the first user record
        # starts at 120 + 1 + 1 + 5 = 127
        origin = 127
        # infimum (origin 99) -> user record (127) -> supremum (112) -> end
        pg[94:97] = ((1 << 16) | (0 << 3) | 2).to_bytes(3, "big")
        pg[97:99] = (origin - 99).to_bytes(2, "big", signed=True)
        pg[99:107] = b"infimum\0"
        pg[107:110] = ((1 << 16) | (1 << 3) | 3).to_bytes(3, "big")
        pg[110:112] = (0).to_bytes(2, "big", signed=True)
        pg[112:120] = b"supremum"
        pg[120] = len("abc")                        # varlen length
        pg[121] = 0x00                              # null bitmap: not null
        # extra bytes: 3-byte field at origin-5, next at origin-2
        field = (2 << 3) | 0                        # heap_no 2, ordinary
        pg[origin - 5:origin - 2] = field.to_bytes(3, "big")
        pg[origin - 2:origin] = (112 - origin).to_bytes(2, "big", signed=True)
        # row: id = 1 (sign flipped), trx+roll (13), name = 'abc'
        body = bytes([0x80, 0x00, 0x00, 0x01]) + bytes(13) + b"abc"
        pg[origin:origin + len(body)] = body
        write_checksum(pg, ps)
        import tempfile
        with tempfile.NamedTemporaryFile(delete=False, suffix=".ibd") as fh:
            fh.write(bytes(pg))
            name = fh.name
        try:
            sc = InnodbScanner(name)
            self.assertEqual(sc.index_pages(), [0])
            rows = sc.scan(parse_columns("id:int4!,name:varchar(20)"),
                           pk_count=1)
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["id"], 1)
            self.assertEqual(rows[0]["name"], "abc")
        finally:
            os.unlink(name)


def _leaf_page(page_no: int, prev: int, nxt: int, name: bytes = b"abc"
               ) -> bytes:
    """One FIL_PAGE_INDEX leaf holding a single record (id=1, name)."""
    ps = 16384
    pg = bytearray(ps)
    struct.pack_into(">I", pg, 4, page_no)          # FIL_PAGE_OFFSET
    struct.pack_into(">I", pg, 8, prev)             # FIL_PAGE_PREV
    struct.pack_into(">I", pg, 12, nxt)             # FIL_PAGE_NEXT
    struct.pack_into(">H", pg, 24, 0x45BF)          # FIL_PAGE_INDEX
    struct.pack_into(">H", pg, 54, 1)               # PAGE_N_RECS
    struct.pack_into(">H", pg, 64, 0)               # leaf
    origin = 127
    pg[94:97] = ((1 << 16) | (0 << 3) | 2).to_bytes(3, "big")
    pg[97:99] = (origin - 99).to_bytes(2, "big", signed=True)
    pg[99:107] = b"infimum\0"
    pg[107:110] = ((1 << 16) | (1 << 3) | 3).to_bytes(3, "big")
    pg[110:112] = (0).to_bytes(2, "big", signed=True)
    pg[112:120] = b"supremum"
    pg[120] = len(name)
    pg[121] = 0x00
    pg[origin - 5:origin - 2] = ((2 << 3) | 0).to_bytes(3, "big")
    pg[origin - 2:origin] = (112 - origin).to_bytes(2, "big", signed=True)
    body = bytes([0x80, 0x00, 0x00, 0x01]) + bytes(13) + name
    pg[origin:origin + len(body)] = body
    write_checksum(pg, ps)
    return bytes(pg)


class TestStalePageDedup(unittest.TestCase):
    """A page outside the FIL sibling chain holds stale copies, not new rows.

    Real case (192.168.220.170, aidbm_uat.t_my, 2026-12-05): a leaf left
    behind by a page split still carried ids 918-1000, so the export held 935
    rows for 858 real ones - 72 duplicated ids.  The page is still scanned
    (deleted-row images survive there) but shared rows must be emitted once.
    """

    def _scan(self, pages):
        import tempfile
        with tempfile.NamedTemporaryFile(delete=False, suffix=".ibd") as fh:
            fh.write(b"".join(pages))
            name = fh.name
        try:
            sc = InnodbScanner(name)
            rows = sc.scan(parse_columns("id:int4!,name:varchar(20)"),
                           pk_count=1)
            return sc, rows
        finally:
            os.unlink(name)

    def test_dangling_page_duplicate_is_suppressed(self):
        sc, rows = self._scan([_leaf_page(0, FIL_NULL, FIL_NULL),
                               _leaf_page(1, 0, FIL_NULL)])
        self.assertEqual({0}, sc.chained_pages())
        self.assertEqual(1, len(rows))
        self.assertEqual(0, rows[0]["_page"], "chained copy must win")

    def test_dangling_page_unique_row_is_kept(self):
        sc, rows = self._scan([_leaf_page(0, FIL_NULL, FIL_NULL),
                               _leaf_page(1, 0, FIL_NULL, name=b"xyz")])
        self.assertEqual({0}, sc.chained_pages())
        self.assertEqual(2, len(rows), "salvage must not drop unique rows")
        self.assertEqual(["abc", "xyz"], [r["name"] for r in rows])

    def test_consistent_chain_marks_both_pages(self):
        sc, rows = self._scan([_leaf_page(0, FIL_NULL, 1),
                               _leaf_page(1, 0, FIL_NULL, name=b"xyz")])
        self.assertEqual({0, 1}, sc.chained_pages())
        self.assertEqual(2, len(rows))


class TestMyscanRaw(unittest.TestCase):
    """No SDI, no COLS: raw record evidence instead of a hard refusal."""

    def setUp(self):
        import tempfile
        ps = 16384
        pg = bytearray(ps)
        struct.pack_into(">H", pg, 24, 0x45BF)      # FIL_PAGE_INDEX
        struct.pack_into(">H", pg, 54, 1)           # PAGE_N_RECS
        struct.pack_into(">H", pg, 64, 0)           # leaf
        origin = 127
        pg[94:97] = ((1 << 16) | (0 << 3) | 2).to_bytes(3, "big")
        pg[97:99] = (origin - 99).to_bytes(2, "big", signed=True)
        pg[99:107] = b"infimum\0"
        pg[107:110] = ((1 << 16) | (1 << 3) | 3).to_bytes(3, "big")
        pg[110:112] = (0).to_bytes(2, "big", signed=True)
        pg[112:120] = b"supremum"
        pg[120] = 3
        pg[121] = 0
        field = (2 << 3) | 0
        pg[origin - 5:origin - 2] = field.to_bytes(3, "big")
        pg[origin - 2:origin] = (112 - origin).to_bytes(2, "big", signed=True)
        body = bytes([0x80, 0, 0, 1]) + bytes(13) + b"abc"
        pg[origin:origin + len(body)] = body
        write_checksum(pg, ps)
        fd, self.path = tempfile.mkstemp(suffix=".ibd")
        os.write(fd, bytes(pg))
        os.close(fd)
        fd, self.out = tempfile.mkstemp(suffix=".csv")
        os.close(fd)

    def tearDown(self):
        for p in (self.path, self.out):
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

    def test_raw_mode_without_dictionary(self):
        import csv
        code, text = self._run(["myscan", self.path, "RAW=1",
                                "OUT=" + self.out])
        self.assertEqual(0, code, text)
        self.assertIn("raw records: 1", text)
        with open(self.out, encoding="utf-8", newline="") as fh:
            rows = list(csv.DictReader(fh))
        self.assertEqual(1, len(rows))
        self.assertIn("abc", rows[0]["_text"])
        self.assertTrue(rows[0]["_hex"])

    def test_no_layout_still_reports_options(self):
        code, text = self._run(["myscan", self.path])
        self.assertNotEqual(0, code)
        self.assertIn("RAW=1", text)


# ---------------------------------------------------------------------------
# InnoDB health check + page carving (offline, no MySQL server)
# ---------------------------------------------------------------------------
class TestCarveAndCheck(unittest.TestCase):
    PS = 16384

    def _index_page(self, page_no=4, space_id=10, index_id=170):
        pg = bytearray(self.PS)
        struct.pack_into(">H", pg, 24, 0x45BF)     # FIL_PAGE_INDEX
        struct.pack_into(">I", pg, 4, page_no)     # page number
        struct.pack_into(">I", pg, 34, space_id)   # space id
        struct.pack_into(">H", pg, 64, 0)          # level 0 (leaf)
        struct.pack_into(">Q", pg, 66, index_id)   # index id
        return pg

    def test_crc32c_check_value(self):
        # standard CRC-32C (Castagnoli) check value
        self.assertEqual(crc32c(b"123456789"), 0xE3069283)

    def test_checksum_roundtrip(self):
        pg = self._index_page()
        write_checksum(pg, self.PS)
        self.assertEqual(page_checksum(bytes(pg), self.PS),
                         page_stored_checksum(bytes(pg), self.PS))
        rep = page_report(bytes(pg), self.PS)
        self.assertTrue(rep["ok"])
        self.assertEqual(rep["type_name"], "INDEX")
        self.assertFalse(rep["empty"])

    def test_checksum_mismatch_detected(self):
        pg = self._index_page()
        write_checksum(pg, self.PS)
        pg[20] ^= 0xFF                               # corrupt a header byte
        rep = page_report(bytes(pg), self.PS)
        self.assertFalse(rep["ok"])
        self.assertEqual(rep["reason"], "checksum mismatch")

    def test_unknown_type_is_not_corruption(self):
        # a page whose type is just unrecognised must NOT be flagged "bad"
        pg = self._index_page()
        struct.pack_into(">H", pg, 24, 0x0017)      # LOB_DATA, valid checksum
        write_checksum(pg, self.PS)
        rep = page_report(bytes(pg), self.PS)
        self.assertTrue(rep["ok"])
        self.assertEqual(rep["type_name"], "LOB_DATA")

    def test_fix_page_rewrites_checksum(self):
        import tempfile
        pg = self._index_page()
        write_checksum(pg, self.PS)
        pg[20] ^= 0xFF                               # corrupt -> checksum stale
        with tempfile.NamedTemporaryFile(delete=False, suffix=".ibd") as fh:
            fh.write(bytes(pg))
            name = fh.name
        try:
            sc = InnodbScanner(name, page_size=self.PS)
            self.assertFalse(sc.page_report(0)["ok"])
            fixed = sc.fix_page(0)
            self.assertTrue(page_report(fixed, self.PS)["ok"])
        finally:
            os.unlink(name)

    def test_carve_finds_unaligned_page(self):
        import tempfile
        pg = self._index_page(index_id=170)
        write_checksum(pg, self.PS)
        junk = b"\x00" * 4096                       # push page off the 16K grid
        image = junk + bytes(pg) + junk
        with tempfile.NamedTemporaryFile(delete=False, suffix=".img") as fh:
            fh.write(image)
            path = fh.name
        try:
            pages = list(iter_pages(path, page_size=self.PS, step=512))
            self.assertEqual(len(pages), 1)
            off, data, rep = pages[0]
            self.assertEqual(off, 4096)
            self.assertEqual(rep["type_name"], "INDEX")
            self.assertEqual(rep["index_id"], 170)
        finally:
            os.unlink(path)

    def test_carve_groups_by_index_id(self):
        import tempfile
        p1 = self._index_page(page_no=4, index_id=170)
        p2 = self._index_page(page_no=5, index_id=171)
        write_checksum(p1, self.PS)
        write_checksum(p2, self.PS)
        with tempfile.NamedTemporaryFile(delete=False, suffix=".img") as fh:
            fh.write(bytes(p1) + bytes(p2))
            path = fh.name
        try:
            res = carve(path, page_size=self.PS, step=512)
            self.assertEqual(res.count, 2)
            self.assertEqual(set(res.index_ids()), {170, 171})
        finally:
            os.unlink(path)

    # ---- 第四轮 (2026-11-07): 记录级雕刻（页头丢失场景） ----------------

    PS_RECORDS_ORIGIN0 = 8300

    @staticmethod
    def _records_page(n: int, origin0: int = 8300, ps: int = 16384):
        """A compact leaf page holding ``n`` uniform records, first one at
        ``origin0`` (put them in the page's UPPER half to model a densely
        filled page whose front half is about to be destroyed)."""
        pg = bytearray(ps)
        pg[99:107] = b"infimum\0"
        pg[107:110] = ((1 << 16) | (1 << 3) | 2).to_bytes(3, "big")
        pg[112:120] = b"supremum"
        span = 5 + 1 + 1 + 4 + 13 + 3          # extra+varlen+null+id+trx+name
        for i in range(n):
            o = origin0 + i * span
            heap = i + 2
            pg[o - 5:o - 2] = ((heap << 3) | 0).to_bytes(3, "big")
            if i + 1 < n:
                nxt = origin0 + (i + 1) * span
            else:
                nxt = 112                       # last record -> supremum
            pg[o - 2:o] = (nxt - o).to_bytes(2, "big", signed=True)
            pg[o - 7] = 3                       # varlen len('nXX')
            pg[o - 6] = 0x00                    # null bitmap: not null
            body = bytes([0x80, 0x00, 0x00, i + 1]) + bytes(13) + \
                ("n%02d" % (i + 1)).encode()
            pg[o:o + len(body)] = body
        return pg, span

    def test_record_carve_recovers_upper_half(self):
        """Front 8 KB zeroed on a densely filled leaf: the FIL header, page
        directory and every low-origin record are physically gone, but the
        records stored above 8 KB are intact - record carving must recover
        exactly them (真机对照: w3_cdc_edge.ibd 92/92)."""
        from mysqlrec.carve import record_carve
        cols = parse_columns("id:int4!,name:varchar(20)")
        pg, _span = self._records_page(30, origin0=8300, ps=self.PS)
        pg[0:8192] = b"\x00" * 8192             # destroy front half
        rows = record_carve(bytes(pg), cols, 1, self.PS)
        ids = [r[1]["id"] for r in rows]
        self.assertEqual(len(ids), 30)
        self.assertEqual(ids, list(range(1, 31)))
        self.assertEqual(rows[0][1]["name"], "n01")

    def test_record_carve_honest_zero_when_gone(self):
        """Records living BELOW the destroyed region are physically gone -
        carving must return 0 rows, not fabricate any (真机对照:
        t_orders_big 188 行全部位于页下半区, 前 8KB 清零 -> 如实 0 行)."""
        from mysqlrec.carve import record_carve
        cols = parse_columns("id:int4!,name:varchar(20)")
        pg, _span = self._records_page(30, origin0=127, ps=self.PS)
        pg[0:8192] = b"\x00" * 8192
        rows = record_carve(bytes(pg), cols, 1, self.PS)
        self.assertEqual(rows, [])

    def test_deep_iter_and_recover(self):
        """iter_pages(deep=True) yields the header-lost page and
        recover_rows(deep=True) decodes it end to end."""
        import tempfile
        from mysqlrec.carve import iter_pages, recover_rows
        cols = parse_columns("id:int4!,name:varchar(20)")
        pg, _span = self._records_page(20, origin0=8300, ps=self.PS)
        pg[0:8192] = b"\x00" * 8192
        with tempfile.NamedTemporaryFile(delete=False, suffix=".ibd") as fh:
            fh.write(bytes(pg))
            path = fh.name
        try:
            pages = list(iter_pages(path, page_size=self.PS, step=512,
                                    deep=True))
            self.assertEqual([r.get("deep") for _o, _p, r in pages],
                             [True])
            res = carve(path, page_size=self.PS, step=512, deep=True)
            rows = recover_rows(res, cols, pk_count=1, deep=True)
            self.assertEqual(sorted(r["id"] for r in rows),
                             list(range(1, 21)))
            self.assertTrue(all(r.get("_deep") for r in rows))
        finally:
            os.unlink(path)


# ---------------------------------------------------------------------------
# column specification parsing
# ---------------------------------------------------------------------------
class TestColumnSpec(unittest.TestCase):
    def test_decimal_with_comma_in_parens(self):
        cols = parse_columns("id:int4!,amt:decimal(10,2),name:varchar(20)")
        self.assertEqual(cols[0].kind, "int")
        self.assertEqual(cols[1].kind, "decimal")
        self.assertEqual(cols[1].precision, 10)
        self.assertEqual(cols[1].scale, 2)
        self.assertEqual(cols[1].fixed_size, 5)        # 8 intg digits + 2 frac
        self.assertEqual(cols[2].kind, "varchar")

    def test_decimal_storage_size(self):
        self.assertEqual(decimal_storage_size(10, 2), 5)
        self.assertEqual(decimal_storage_size(8, 0), 4)
        self.assertEqual(decimal_storage_size(18, 4), 9)

    def test_datetime_not_swallowed_by_date(self):
        cols = parse_columns("created:datetime")
        self.assertEqual(cols[0].kind, "datetime")


class SdiTablesEndpointTest(unittest.TestCase):
    """/api/mysql/tables: list tables embedded in an .ibd (SDI browse)."""

    @staticmethod
    def _mk_sdi_ibd() -> str:
        import json
        import tempfile
        import zlib
        dd = {"dd_object_type": "Table",
              "dd_object": {"name": "dept", "engine": "InnoDB",
                            "schema_ref": "scott",
                            "columns": [
                                {"name": "id", "hidden": 0,
                                 "column_type_utf8": "int"},
                                {"name": "dname", "hidden": 0,
                                 "column_type_utf8": "varchar(50)"},
                                {"name": "DB_TRX_ID", "hidden": 2,
                                 "column_type_utf8": ""}]}}
        ps = 16384
        data = bytearray(ps * 2)
        sdi = bytearray(ps)
        struct.pack_into(">H", sdi, 24, 0x45BD)      # FIL_PAGE_SDI
        blob = zlib.compress(json.dumps(dd).encode()) + b"\x00\x00"
        sdi[100:100 + len(blob)] = blob
        data[ps:2 * ps] = sdi
        fd, path = tempfile.mkstemp(suffix=".ibd")
        os.write(fd, bytes(data))
        os.close(fd)
        return path

    def test_tables_listed_and_system_cols_filtered(self):
        path = self._mk_sdi_ibd()
        try:
            from web.api import ApiHandler
            res = ApiHandler().handle_mysql_tables({"file": [path]})
            self.assertEqual(1, res["count"])
            t = res["tables"][0]
            self.assertEqual("scott", t["schema"])
            self.assertEqual("dept", t["name"])
            self.assertEqual(["id", "dname"], [c["name"] for c in t["cols"]])
            self.assertIn("dept", t["ddl"])
        finally:
            os.unlink(path)

    def test_no_sdi_reports_hint(self):
        import tempfile
        fd, path = tempfile.mkstemp(suffix=".ibd")
        os.write(fd, b"\x00" * 16384 * 2)
        os.close(fd)
        try:
            from web.api import ApiHandler
            res = ApiHandler().handle_mysql_tables({"file": [path]})
            self.assertFalse(res["sdi"])
            self.assertIn("SDI", res["note"])
        finally:
            os.unlink(path)


if __name__ == "__main__":                                   # pragma: no cover
    unittest.main()
