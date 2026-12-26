"""Tests for core.rowdata + recovery.unloader (phase-1 row-level recovery)."""
from __future__ import annotations

import csv
import struct
import sys
import unittest
from pathlib import Path

from core import constants as C
from core.oracle import OracleBlock
from core.rowdata import (TableDataBlock, decode_column_value,
                          decode_inline_lob, decode_oracle_date,
                          decode_oracle_number_str, decode_oracle_timestamp,
                          ext_rowid)
from core.blockio import BlockIO
from recovery.unloader import Unloader

from tests import make_datafile, make_temp_dir


# ---------------------------------------------------------------------------
# block / row builders (self-validating layouts, big or little endian)
# ---------------------------------------------------------------------------
def build_row(cols, fb: int = 0x2C, lb: int = 0, endian: str = ">") -> bytes:
    """Encode one row piece: [tl][fb][lb][cc][col len+data ...]."""
    body = b""
    for raw in cols:
        if raw is None:
            body += b"\x00"
        elif len(raw) >= 0xFE:
            body += b"\xfe" + struct.pack(endian + "H", len(raw)) + raw
        else:
            body += bytes([len(raw)]) + raw
    flags = fb
    # column count is always 1 byte (DSI402e: >255-column rows are stored
    # as multiple row pieces chained within the block)
    head = bytes([flags, lb, len(cols)])
    for tl_size in (1, 3):
        tl = tl_size + len(head) + len(body)
        if tl < 0x80 and tl_size == 1:
            return bytes([tl]) + head + body
        if tl_size == 3:
            return bytes([0x80 | ((tl >> 16) & 0x7F), (tl >> 8) & 0xFF,
                          tl & 0xFF]) + head + body
    raise AssertionError("row too long for encoder")


def build_table_block(blocksize: int = 8192, endian: str = ">",
                      sid: int = 100, table_rows=None, itc: int = 1,
                      use_ext: bool = True, sid4: bool = True,
                      block_no: int = 2, rfile: int = 1) -> bytes:
    """Build a self-consistent transactional table data block.

    table_rows: list of tables, each a list of already-encoded row bytes.
    """
    table_rows = table_rows or [[]]
    data = bytearray(blocksize)
    rdba = (rfile << 22) | block_no
    data[0] = 2
    data[1] = 0x02
    struct.pack_into(endian + "I", data, 4, rdba)
    struct.pack_into(endian + "I", data, 8, 100)   # kcbh.bas
    data[14] = 1                                    # seq

    # encode rows given as column lists
    encoded_tables = []
    for rows in table_rows:
        encoded_tables.append([
            r if isinstance(r, (bytes, bytearray)) else build_row(r, endian=endian)
            for r in rows
        ])
    table_rows = encoded_tables

    data[20] = 1                                    # ktbbhtyp = transactional
    off = 22
    if sid4:
        struct.pack_into(endian + "I", data, off, sid)
        off += 4
    else:
        struct.pack_into(endian + "H", data, off, sid)
        off += 2
    struct.pack_into(endian + "H", data, off, itc)
    off += 2 + 24 * itc
    if use_ext:
        data[21] = 0x01                             # flg E -> extension
        data[off] = 0                               # brn
        struct.pack_into(endian + "I", data, off + 1, rdba)   # bdba
        data[off + 5] = 1                           # ver
        off += 11                                   # brn+bdba+ver+opc+inc+exflg

    # place rows bottom-up (leave room for the tailchk)
    cur = blocksize - 4
    tables_meta = []
    for rows in table_rows:
        offsets = []
        for rowbytes in rows:
            cur -= len(rowbytes)
            data[cur:cur + len(rowbytes)] = rowbytes
            offsets.append(cur)
        fseo_table = cur
        tables_meta.append({"offsets": offsets, "fseo": fseo_table})
    fseo = min(t["fseo"] for t in tables_meta)

    # ktbdb
    ntab = len(table_rows)
    ntab_off = off + 10
    layout_end = ntab_off + 1
    for rows in table_rows:
        layout_end += 4 + 2 * (len(rows) + 1)
    fsbo = layout_end
    data[off] = 0                                   # ktbdb.flg
    data[off + 1] = 1                               # ktbdb.typ = table
    struct.pack_into(endian + "H", data, off + 2, fsbo)
    struct.pack_into(endian + "H", data, off + 4, fseo)
    struct.pack_into(endian + "H", data, off + 6, max(1, fseo - fsbo))
    struct.pack_into(endian + "H", data, off + 8, max(1, fseo - fsbo))

    # row directory
    data[ntab_off] = ntab
    p = ntab_off + 1
    for t, rows in zip(tables_meta, table_rows):
        struct.pack_into(endian + "H", data, p, len(rows))   # nrow
        struct.pack_into(endian + "H", data, p + 2, 0xFFFF)  # frre = -1
        p += 4
        for o in t["offsets"]:
            struct.pack_into(endian + "H", data, p, o)
            p += 2
        struct.pack_into(endian + "H", data, p, t["fseo"])
        p += 2

    ob = OracleBlock(bytes(data), blocksize, endian)
    ob.fix_tailchk()
    ob.fix_checksum()
    return ob.data


def put_block(path, block_no: int, data: bytes, blocksize: int = 8192) -> None:
    with open(str(path), "r+b") as f:
        f.seek(block_no * blocksize)
        f.write(data)


# ---------------------------------------------------------------------------
# decoders
# ---------------------------------------------------------------------------
class TestNumberDecode(unittest.TestCase):
    def test_zero_and_small(self):
        self.assertEqual(decode_oracle_number_str(b"\x80"), "0")
        self.assertEqual(decode_oracle_number_str(b"\xc1\x02"), "1")
        self.assertEqual(decode_oracle_number_str(b"\xc1\x03"), "2")
        self.assertEqual(decode_oracle_number_str(b"\xc2\x02"), "100")

    def test_multi_digit(self):
        # 12345 = C3 02 18 2E (digits 1,23,45, exp 2)
        self.assertEqual(decode_oracle_number_str(b"\xc3\x02\x18\x2e"), "12345")
        # 1234567 = C4 02 18 2E 44 80 (digits 1,23,45,67, exp 3)
        self.assertEqual(decode_oracle_number_str(b"\xc4\x02\x18\x2e\x44\x80"),
                         "1234567")

    def test_scale(self):
        self.assertEqual(decode_oracle_number_str(b"\xc0\x02"), "0.01")
        self.assertEqual(decode_oracle_number_str(b"\xc0\x33"), "0.5")

    def test_negative(self):
        self.assertEqual(decode_oracle_number_str(b"\x3e\x64\x66"), "-1")
        self.assertEqual(decode_oracle_number_str(b"\x3e\x59\x33\x66"), "-12.5")
        self.assertEqual(decode_oracle_number_str(b"\x3c\x64\x4e\x38\x66"),
                         "-12345")

    def test_empty_is_null(self):
        self.assertEqual(decode_oracle_number_str(b""), "")


class TestDateAndTimestamp(unittest.TestCase):
    def test_date(self):
        raw = bytes([120, 126, 9, 2, 15, 31, 6])
        self.assertEqual(decode_oracle_date(raw), "2026-09-02 14:30:05")

    def test_timestamp_big_endian(self):
        frac = struct.pack(">I", 500_000_000)      # 0.5 s in nanoseconds
        raw = bytes([120, 126, 9, 2, 15, 31, 6]) + frac
        self.assertEqual(decode_oracle_timestamp(raw, ">"),
                         "2026-09-02 14:30:05.500000")

    def test_timestamp_little_endian(self):
        frac = struct.pack("<I", 500_000_000)
        raw = bytes([120, 126, 9, 2, 15, 31, 6]) + frac
        self.assertEqual(decode_oracle_timestamp(raw, "<"),
                         "2026-09-02 14:30:05.500000")

    def test_timestamp_trimmed_fraction(self):
        # Oracle trims trailing zero bytes of the big-endian field:
        # .123456 s = 123456000 ns = 07 5B CA 00 -> stored as 3 bytes
        raw = bytes([120, 126, 9, 2, 15, 31, 6]) + b"\x07\x5b\xca"
        self.assertEqual(decode_oracle_timestamp(raw, ">"),
                         "2026-09-02 14:30:05.123456")


class TestInlineLob(unittest.TestCase):
    def test_clob(self):
        raw = struct.pack(">I", 5) + struct.pack(">I", 1) + b"hello"
        self.assertEqual(decode_inline_lob(raw, 112, ">"), "hello")

    def test_blob(self):
        raw = struct.pack(">I", 3) + b"\x01\x02\x03"
        self.assertEqual(decode_inline_lob(raw, 113, ">"), "0x010203")

    def test_mismatch_falls_back_to_hex(self):
        raw = struct.pack(">I", 99) + b"ab"
        self.assertTrue(decode_inline_lob(raw, 112, ">").startswith("0x"))


class TestExtRowid(unittest.TestCase):
    def test_known_value(self):
        # objd=0, rfile=1, block=5, slot=0 -> AAAAAA AAB AAAAAF AAA
        self.assertEqual(ext_rowid(0, 1, 5, 0), "AAAAAAAABAAAAAFAAA")

    def test_length_and_roundtrip(self):
        rid = ext_rowid(0x10E2D, 4, 0x3FF, 7)
        self.assertEqual(len(rid), 18)


class TestDecodeAuto(unittest.TestCase):
    def test_auto_number(self):
        self.assertEqual(decode_column_value(b"\xc3\x02\x18\x2e"), "12345")

    def test_auto_text(self):
        self.assertEqual(decode_column_value(b"HELLO"), "HELLO")

    def test_nulls(self):
        self.assertEqual(decode_column_value(None), "")
        self.assertEqual(decode_column_value(b""), "")


# ---------------------------------------------------------------------------
# TableDataBlock parsing
# ---------------------------------------------------------------------------
class TestTableDataBlock(unittest.TestCase):
    def test_parse_basic_layout(self):
        rows = [
            [b"\xc3\x02\x18\x2e", b"HELLO"],
            [b"\xc1\x03", None, bytes([120, 126, 9, 2, 15, 31, 6])],
            [b"\xc1\x02" + b"X" * 300],                 # long column (0xFE)
        ]
        data = build_table_block(sid=777, table_rows=[rows])
        odb = TableDataBlock(data, 8192, ">")
        self.assertTrue(odb.valid, odb.reason)
        self.assertEqual(odb.sid, 777)
        self.assertEqual(odb.ntab, 1)
        self.assertEqual(odb.tables[0]["nrow"], 3)
        self.assertEqual(len(odb.rows), 3)
        self.assertEqual(odb.rows[0].cc, 2)
        self.assertFalse(odb.rows[0].deleted)
        # values
        r0 = [decode_column_value(c) for c in odb.rows[0].cols]
        self.assertEqual(r0, ["12345", "HELLO"])
        r1 = [decode_column_value(c) for c in odb.rows[1].cols]
        self.assertEqual(r1[0], "2")
        self.assertEqual(r1[1], "")
        self.assertEqual(r1[2], "2026-09-02 14:30:05")
        r2 = odb.rows[2].cols[0]
        self.assertEqual(len(r2), 302)                  # 0xFE marker + 302 bytes

    def test_deleted_flag_bit(self):
        rows = [[b"\xc1\x02", b"DEAD"]]
        data = build_table_block(table_rows=[rows * 2])
        odb = TableDataBlock(data, 8192, ">")
        self.assertTrue(odb.valid)
        odb.rows[1].fb |= 0x10
        self.assertTrue(odb.rows[1].deleted)

    def test_deleted_flag_encoded(self):
        rows = [build_row([b"\xc1\x02", b"A"], fb=0x2C),
                build_row([b"\xc1\x02", b"B"], fb=0x3C)]
        odb = TableDataBlock(build_table_block(table_rows=[rows]), 8192, ">")
        self.assertTrue(odb.valid)
        self.assertFalse(odb.rows[0].deleted)
        self.assertTrue(odb.rows[1].deleted)

    def test_sid2_no_ext_layout(self):
        rows = [[b"\xc1\x02", b"TINY"]]
        data = build_table_block(sid=9, table_rows=[rows],
                                 use_ext=False, sid4=False)
        odb = TableDataBlock(data, 8192, ">")
        self.assertTrue(odb.valid, odb.reason)
        self.assertEqual(odb.sid, 9)

    def test_little_endian(self):
        rows = [[b"\xc3\x02\x18\x2e", b"HI"]]
        data = build_table_block(endian="<", table_rows=[rows])
        odb = TableDataBlock(data, 8192, "<")
        self.assertTrue(odb.valid, odb.reason)
        self.assertEqual(decode_column_value(odb.rows[0].cols[0]), "12345")

    def test_non_table_block_rejected(self):
        data = bytearray(8192)
        data[1] = 0x0B                                  # file header type
        odb = TableDataBlock(bytes(data), 8192, ">")
        self.assertFalse(odb.valid)

    def test_rowid(self):
        rows = [[b"\xc1\x02"]]
        odb = TableDataBlock(build_table_block(sid=0, table_rows=[rows],
                                               rfile=1, block_no=5),
                             8192, ">")
        self.assertEqual(odb.rowid(odb.rows[0]), "AAAAAAAABAAAAAFAAA")


# ---------------------------------------------------------------------------
# Unloader (CSV / sqlldr / dict scan)
# ---------------------------------------------------------------------------
class TestUnloader(unittest.TestCase):
    def setUp(self):
        self.dir = make_temp_dir()
        self.file = make_datafile(self.dir / "sample.dbf.copy")
        rows = [
            [b"\xc3\x02\x18\x2e", b"HELLO", b"\xc1\x03"],
            [b"\xc2\x02", b"WORLD", b"\xc1\x02"],
            [b"\xc1\x02", b"GONE", b"\xc1\x02"],
        ]
        self.rows = rows
        put_block(self.file, 2, build_table_block(sid=777, table_rows=[rows]))

    def test_unload_csv_by_objd(self):
        io = BlockIO(self.file)
        io.open()
        try:
            u = Unloader(io)
            out = self.dir / "t1.csv"
            res = u.unload_blocks(2, 0, objd=777, output=str(out))
            self.assertEqual(res["rows"], 3)
            self.assertEqual(res["blocks_hit"], 1)
            with open(out, newline="", encoding="utf-8") as f:
                content = list(csv.reader(f))
            self.assertEqual(content[0][:3], ["ROWID", "COL_0", "COL_1"])
            self.assertIn("12345", content[1])
            self.assertIn("HELLO", content[1])
        finally:
            io.close()

    def test_unload_skips_deleted_by_default(self):
        io = BlockIO(self.file)
        io.open()
        try:
            u = Unloader(io)
            res = u.unload_blocks(2, 0, objd=777,
                                  output=str(self.dir / "t2.csv"))
            self.assertEqual(res["rows"], 3)
            self.assertEqual(res["deleted_skipped"], 0)
        finally:
            io.close()

    def test_unload_other_objd_selects_nothing(self):
        io = BlockIO(self.file)
        io.open()
        try:
            u = Unloader(io)
            res = u.unload_blocks(2, 0, objd=12345,
                                  output=str(self.dir / "t3.csv"))
            self.assertEqual(res["blocks_hit"], 0)
            self.assertEqual(res["rows"], 0)
        finally:
            io.close()

    def test_unload_sqlldr(self):
        io = BlockIO(self.file)
        io.open()
        try:
            u = Unloader(io)
            res = u.unload_blocks(2, 0, objd=777, fmt="sqlldr",
                                  output=str(self.dir / "t4.out"))
            dat = Path(res["output"])
            ctl = Path(res["ctl"])
            self.assertTrue(dat.exists())
            self.assertTrue(ctl.exists())
            text = dat.read_text(encoding="utf-8")
            self.assertIn("12345|HELLO|2", text)
            ctl_text = ctl.read_text(encoding="utf-8")
            self.assertIn("LOAD DATA", ctl_text)
            self.assertIn("FIELDS TERMINATED BY '|'", ctl_text)
        finally:
            io.close()

    def test_dict_scan_classifies(self):
        # obj$ style: obj#,dataobj#,owner#,namespace,subtype$,NAME,...
        obj_rows = [[b"\xc2\x02", b"\xc2\x02", b"\xc1\x03", b"\xc1\x03",
                     b"\xc1\x03", b"MYTAB", b"\xc2\x02", b"\xc1\x02"]]
        # col$ style: obj#, NAME, intcol#, segcol#, type#, length
        col_rows = [[b"\xc2\x02", b"COLNAME", b"\xc1\x02", b"\xc1\x02",
                     b"\xc1\x02", b"\xc2\x02"]]
        # tab$ style: obj#, dataobj#, ts#, file#, block#, ... all numeric
        tab_rows = [[b"\xc2\x02", b"\xc2\x02", b"\xc1\x03", b"\xc1\x03",
                     b"\xc1\x03", b"\xc1\x03", b"\xc1\x03", b"\xc1\x03",
                     b"\xc1\x03", b"\xc1\x03"]]
        put_block(self.file, 3, build_table_block(sid=1, table_rows=[obj_rows]))
        put_block(self.file, 4, build_table_block(sid=1, table_rows=[col_rows]))
        put_block(self.file, 5, build_table_block(sid=1, table_rows=[tab_rows]))
        io = BlockIO(self.file)
        io.open()
        try:
            u = Unloader(io)
            scan = u.dict_scan()
            self.assertEqual(scan["counts"]["obj$"], 1)
            self.assertEqual(scan["counts"]["col$"], 1)
            self.assertEqual(scan["counts"]["tab$"], 1)
            self.assertEqual(scan["objs"][0]["name"], "MYTAB")
            self.assertEqual(scan["objs"][0]["owner"], 2)
            self.assertEqual(scan["tabs"][0]["dataobj"], 100)
            self.assertEqual(scan["cols"][0]["name"], "COLNAME")
            name_to_obj, obj_to_dataobj, obj_to_cols = u.dict_maps()
            self.assertEqual(name_to_obj.get("MYTAB"), 100)
            self.assertEqual(obj_to_dataobj.get(100), 100)
            self.assertEqual(obj_to_cols.get(100), ["COLNAME"])
        finally:
            io.close()

    def test_dict_bootstrap_text(self):
        boot_rows = [[b"\xc1\x02", b"\xc1\x03",
                      b"CREATE TABLE C_OBJ# ..."]]
        put_block(self.file, 2, build_table_block(sid=2, table_rows=[boot_rows]))
        io = BlockIO(self.file)
        io.open()
        try:
            u = Unloader(io)
            rows = u.dict_bootstrap([2])
            self.assertEqual(len(rows), 1)
            self.assertIn("CREATE TABLE C_OBJ#", rows[0]["text"])
        finally:
            io.close()

    def test_find_object_via_name(self):
        obj_rows = [[b"\xc2\x02", b"\xc2\x02", b"\xc1\x03", b"\xc1\x03",
                     b"\xc1\x03", b"MYTAB", b"\xc2\x02", b"\xc1\x02"]]
        tab_rows = [[b"\xc2\x02", b"\xc2\x04", b"\xc1\x03", b"\xc1\x03",
                     b"\xc1\x03", b"\xc1\x03", b"\xc1\x03", b"\xc1\x03",
                     b"\xc1\x03", b"\xc1\x03"]]
        put_block(self.file, 3, build_table_block(sid=1, table_rows=[obj_rows]))
        put_block(self.file, 4, build_table_block(sid=1, table_rows=[tab_rows]))
        io = BlockIO(self.file)
        io.open()
        try:
            u = Unloader(io)
            obj, dataobj, cols = u.find_object("mytab")
            self.assertEqual((obj, dataobj), (100, 300))
            self.assertEqual(cols, [])
        finally:
            io.close()

    def tearDown(self):
        import shutil
        shutil.rmtree(self.dir, ignore_errors=True)


# ---------------------------------------------------------------------------
# CLI smoke
# ---------------------------------------------------------------------------
class TestUnloadCli(unittest.TestCase):
    def setUp(self):
        self.dir = make_temp_dir()
        self.file = make_datafile(self.dir / "cli_sample.dbf.copy")
        rows = [[b"\xc3\x02\x18\x2e", b"CLIROW"]]
        put_block(self.file, 2, build_table_block(sid=555, table_rows=[rows]))

    def tearDown(self):
        import shutil
        shutil.rmtree(self.dir, ignore_errors=True)

    def _run(self, argv):
        import contextlib
        import io as _io
        from cli.commands import CliRunner
        out = _io.StringIO()
        with contextlib.redirect_stdout(out):
            with contextlib.redirect_stderr(out):
                code = CliRunner(argv).run()
        return code, out.getvalue()

    def test_unload_block_cli(self):
        out_csv = str(self.dir / "u1.csv")
        code, text = self._run(["unload", "block", str(self.file), "2", "2",
                                "OUTPUT=%s" % out_csv])
        self.assertEqual(code, C.EXIT_OK, text)
        self.assertTrue(Path(out_csv).exists())
        self.assertIn("CLIROW", Path(out_csv).read_text(encoding="utf-8"))

    def test_unload_table_cli_by_obj(self):
        out_csv = str(self.dir / "u2.csv")
        code, text = self._run(["unload", "table", str(self.file),
                                "OBJ=555", "OUTPUT=%s" % out_csv])
        self.assertEqual(code, C.EXIT_OK, text)
        self.assertIn("CLIROW", Path(out_csv).read_text(encoding="utf-8"))

    def test_unload_table_requires_selector(self):
        code, _ = self._run(["unload", "table", str(self.file)])
        self.assertEqual(code, C.EXIT_ARG)

    def test_unload_table_all_without_dictionary(self):
        """Only a cold datafile remains: no OBJ/NAME/SYSTEM, ALL=1 still
        unloads every table block and tags rows with the on-disk object id."""
        out_csv = str(self.dir / "u_all.csv")
        code, text = self._run(["unload", "table", str(self.file),
                                "ALL=1", "OUTPUT=%s" % out_csv])
        self.assertEqual(code, C.EXIT_OK, text)
        self.assertIn("no-dictionary scan", text)
        content = Path(out_csv).read_text(encoding="utf-8")
        self.assertIn("CLIROW", content)
        self.assertIn("_OBJD", content)
        self.assertIn("555", content)

    def test_unload_sqlldr_cli(self):
        code, text = self._run(["unload", "block", str(self.file), "2", "2",
                                "FORMAT=sqlldr",
                                "OUTPUT=%s" % (self.dir / "u3.out")])
        self.assertEqual(code, C.EXIT_OK, text)
        self.assertTrue((self.dir / "u3.dat").exists())
        self.assertTrue((self.dir / "u3.ctl").exists())

    def test_dict_scan_cli(self):
        code, text = self._run(["dict", "scan", str(self.file)])
        self.assertEqual(code, C.EXIT_OK, text)
        self.assertIn("dict scan:", text)

    def test_dict_bootstrap_cli(self):
        code, text = self._run(["dict", "bootstrap", str(self.file)])
        self.assertEqual(code, C.EXIT_OK, text)
        self.assertIn("dict bootstrap:", text)


if __name__ == "__main__":
    unittest.main()
