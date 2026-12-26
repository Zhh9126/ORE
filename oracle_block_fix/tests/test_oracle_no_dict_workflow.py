"""v2.2j: Oracle no-SYSTEM workflow (DDL-driven unload + segment registry).

The article scenario: the instance is down, SYSTEM is gone, only business
.dbf files and the original CREATE TABLE statements remain.
"""
from __future__ import annotations

import contextlib
import csv
import io
import struct
import types
import unittest
from pathlib import Path

from core import constants as C
from core.rowdata import (TYPE_BLOB, decode_inline_lob, decode_text,
                          resolve_charset)
from recovery.ddl import parse_ddl
from tests import make_datafile, make_temp_dir
from tests.test_rowdata import build_table_block, put_block


class DdlParseTest(unittest.TestCase):
    def test_schema_quoted_precision_constraints_timestamps(self):
        ddl = '''-- customer DDL (not necessarily final)
        CREATE TABLE "APP"."MIME_TYPES" (
          EXT VARCHAR2(20),
          FLAG_A VARCHAR2(1),
          CREATED DATE DEFAULT SYSDATE NOT NULL,
          TS TIMESTAMP(6) WITH LOCAL TIME ZONE,
          BF BINARY_FLOAT,
          CONSTRAINT PK_MIME PRIMARY KEY (EXT),
          PRIMARY KEY (EXT)
        ) TABLESPACE USERS;'''
        spec = parse_ddl(ddl)
        self.assertEqual("MIME_TYPES", spec["name"])
        self.assertEqual(["EXT", "FLAG_A", "CREATED", "TS", "BF"],
                         spec["columns"])
        # BINARY_FLOAT now has a real, 11.2.0.4-calibrated type code (100).
        # It used to fall back to AUTO (0) and emit an unsupported warning.
        self.assertEqual([1, 1, 12, 231, 100], spec["types"])
        self.assertEqual([], spec["warnings"])

    def test_plain_ddl_and_long_raw(self):
        spec = parse_ddl(
            "CREATE TABLE T (ID NUMBER(19,2), NAME VARCHAR2(400), "
            "D DATE, B BLOB, R RAW(16), LR LONG RAW);")
        self.assertEqual(["ID", "NAME", "D", "B", "R", "LR"],
                         spec["columns"])
        self.assertEqual([2, 1, 12, 113, 23, 24], spec["types"])
        self.assertEqual([], spec["warnings"])

    def test_no_columns_is_rejected(self):
        with self.assertRaises(C.ArgError):
            parse_ddl("CREATE TABLE T ();")
        with self.assertRaises(C.ArgError):
            parse_ddl("not a ddl at all")

    def test_ddl_file_path(self):
        p = make_temp_dir() / "t.sql"
        p.write_text("CREATE TABLE T (A NUMBER(10), B CHAR(1));",
                     encoding="utf-8")
        try:
            spec = parse_ddl(str(p))
            self.assertEqual(["A", "B"], spec["columns"])
            self.assertEqual([2, 96], spec["types"])
        finally:
            p.unlink()
            p.parent.rmdir()


class CharsetTest(unittest.TestCase):
    def test_oracle_names_and_forced_decode(self):
        self.assertEqual("gbk", resolve_charset("ZHS16GBK"))
        self.assertEqual("utf-8", resolve_charset("AL32UTF8"))
        self.assertIsNone(resolve_charset(""))
        gbk = "中文".encode("gbk")
        self.assertEqual("中文", decode_text(gbk, "gbk"))
        self.assertEqual("中文", decode_text(gbk))
        self.assertNotIn("中文", decode_text(gbk, "ascii"))

    def test_unknown_charset_rejected(self):
        with self.assertRaises(ValueError):
            resolve_charset("NO_SUCH_CHARSET")

    def test_blob_hex_truncation(self):
        payload = struct.pack(">I", 10) + bytes(range(10))
        full = decode_inline_lob(payload, TYPE_BLOB, ">", None, 0)
        short = decode_inline_lob(payload, TYPE_BLOB, ">", None, 4)
        self.assertIn("00010203040506070809", full)
        self.assertIn("00010203", short)
        self.assertIn("truncated 4/10 bytes", short)


class NoDictCliTest(unittest.TestCase):
    def setUp(self):
        self.dir = make_temp_dir()
        self.file = make_datafile(self.dir / "cold.dbf", tsname="USERS",
                                  fno=7)
        put_block(self.file, 2, build_table_block(
            sid=555, block_no=2,
            table_rows=[[[b"\xc3\x02\x18\x2e",
                          "中文".encode("gbk")]]]))
        put_block(self.file, 3, build_table_block(
            sid=556, block_no=3, table_rows=[[[b"X", b"Y", b"Z"]]]))
        # a parsable table block with zero rows - must be registered as
        # NO_ROWS instead of silently disappearing
        put_block(self.file, 4, build_table_block(
            sid=557, block_no=4, table_rows=[[]]))
        self.tmp_out = []

    def tearDown(self):
        import shutil
        shutil.rmtree(self.dir, ignore_errors=True)

    def _run(self, argv):
        from cli.commands import CliRunner
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
            code = CliRunner(argv).run()
        return code, buf.getvalue()

    def _out(self, name="out.csv"):
        p = str(self.dir / name)
        self.tmp_out.append(p)
        return p

    def test_cols_now_controls_the_header(self):
        """COLS= used to be silently ignored - the article's core gap."""
        out = self._out()
        code, text = self._run(["unload", "table", str(self.file),
                                "ALL=1", "COLS=ID,NAME",
                                "OUTPUT=" + out])
        self.assertEqual(C.EXIT_OK, code, text)
        with open(out, encoding="utf-8") as fh:
            head = fh.readline().strip()
        self.assertTrue(head.startswith("ROWID,ID,NAME"), head)

    def test_ddl_supplies_names_and_types(self):
        ddl = self.dir / "t.sql"
        ddl.write_text("CREATE TABLE T (ID NUMBER(10), NAME VARCHAR2(50));",
                       encoding="utf-8")
        out = self._out("ddl.csv")
        code, text = self._run(["unload", "table", str(self.file),
                                "ALL=1", "DDL=" + str(ddl),
                                "OUTPUT=" + out])
        self.assertEqual(C.EXIT_OK, code, text)
        self.assertIn("ddl: T (2 columns)", text)
        with open(out, encoding="utf-8") as fh:
            head = fh.readline().strip()
        self.assertTrue(head.startswith("ROWID,ID,NAME"), head)

    def test_charset_forced_and_bad_charset_rejected(self):
        out = self._out("cs.csv")
        code, text = self._run(["unload", "table", str(self.file),
                                "ALL=1", "CHARSET=ZHS16GBK",
                                "OUTPUT=" + out])
        self.assertEqual(C.EXIT_OK, code, text)
        self.assertIn("charset: gbk (forced", text)
        with open(out, encoding="utf-8") as fh:
            self.assertIn("中文", fh.read())
        code, text = self._run(["unload", "table", str(self.file),
                                "ALL=1", "CHARSET=BOGUS",
                                "OUTPUT=" + self._out("bad.csv")])
        self.assertEqual(C.EXIT_ARG, code)
        self.assertIn("unknown charset", text)

    def test_layout_mismatch_is_reported(self):
        out = self._out("mm.csv")
        code, text = self._run(["unload", "table", str(self.file),
                                "ALL=1", "COLS=A,B,C,D,E,F",
                                "OUTPUT=" + out])
        self.assertEqual(C.EXIT_OK, code, text)
        self.assertIn("column count different", text)

    def test_segments_registry_and_samples(self):
        out = self._out("seg.csv")
        code, text = self._run(["unload", "table", str(self.file),
                                "ALL=1", "SEGMENTS=1", "OUTPUT=" + out])
        self.assertEqual(C.EXIT_OK, code, text)
        self.assertIn("dataobj# 555", text)
        seg_path = str(self.dir / "seg.segments.csv")
        smp_path = str(self.dir / "seg.samples.csv")
        self.assertTrue(Path(seg_path).exists())
        self.assertTrue(Path(smp_path).exists())
        with open(seg_path, encoding="utf-8", newline="") as fh:
            segs = list(csv.DictReader(fh))
        by_objd = {int(s["objd"]): s for s in segs}
        self.assertEqual("OK", by_objd[555]["status"])
        self.assertEqual("2", by_objd[555]["cols"])
        self.assertEqual("1", by_objd[555]["rows"])
        self.assertEqual("3", by_objd[556]["cols"])
        with open(smp_path, encoding="utf-8") as fh:
            self.assertIn("中文", fh.read())
        # blank table blocks must be registered as NO_ROWS, not dropped
        self.assertEqual("NO_ROWS", by_objd[557]["status"], segs)
        self.assertEqual("0", by_objd[557]["rows"])

    def test_sqlldr_has_trailing_nullcols(self):
        out = self._out("ldr.csv")
        code, text = self._run(["unload", "table", str(self.file),
                                "ALL=1", "FORMAT=sqlldr", "OUTPUT=" + out])
        self.assertEqual(C.EXIT_OK, code, text)
        ctl = (self.dir / "ldr.ctl").read_text(encoding="utf-8")
        self.assertIn("TRAILING NULLCOLS", ctl)

    def test_info_directory_inventory(self):
        (self.dir / "not_a_dbf.txt").write_text("hello", encoding="utf-8")
        code, text = self._run(["info", str(self.dir)])
        self.assertEqual(C.EXIT_OK, code, text)
        self.assertIn("physical datafile inventory", text)
        self.assertIn("cold.dbf", text)
        self.assertIn("USERS", text)
        self.assertIn("no-dictionary direct unload", text)

    def test_ctl_diff_reports_missing_and_extra(self):
        from cli.handlers import _ctl_diff
        cf = types.SimpleNamespace(
            datafiles=[(1, "/oradata/system01.dbf"),
                       (7, "E:\\db\\pgder_data01.dbf")],
            tempfiles=[], logfiles=[], tablespaces=[])
        target = self.dir / "ctl_dir"
        target.mkdir()
        (target / "pgder_data01.dbf").write_bytes(b"x")
        (target / "stray.dbf").write_bytes(b"x")
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            _ctl_diff(cf, str(target))
        text = buf.getvalue()
        self.assertIn("MISSING (1)", text)
        self.assertIn("system01.dbf", text)
        self.assertIn("EXTRA (1)", text)
        self.assertIn("stray.dbf", text)


if __name__ == "__main__":                             # pragma: no cover
    unittest.main()
