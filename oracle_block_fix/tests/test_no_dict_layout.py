"""v2.2k++ recovery capability: national charset + no-DDL layout inference.

All fixtures are synthetic Oracle data blocks, but the bytes are the real
internal representations (NUMBER / DATE / TIMESTAMP / AL16UTF16 NCHAR).  The
national charset bytes are UTF-16 **BE**, matching real 11.2.0.4 NCHAR
columns (``中文`` -> ``4e 2d 65 87``); an earlier LE fixture had validated a
wrong codec mapping against itself.  A decoding regression therefore shows
up as wrong business values, not just a stack trace.
"""
from __future__ import annotations

import contextlib
import csv
import io
import shutil
import unittest
from pathlib import Path

from core import constants as C
from core.rowdata import (TYPE_NVARCHAR2, TYPE_NUMBER, TYPE_VARCHAR2,
                          decode_column_value, decode_ntext, resolve_charset)
from recovery.layout_infer import (format_layout, infer_column_types,
                                   type_agreement)
from recovery.workflow import match_segments
from tests import make_datafile, make_temp_dir
from tests.test_rowdata import build_table_block, put_block
from web.api import ApiHandler

NUMBER_123 = b"\xc3\x02\x18\x2e"          # Oracle NUMBER internal bytes
DATE_2026 = bytes([120, 126, 8, 15, 12, 30, 45])
TIMESTAMP_2026 = DATE_2026 + b"\x28\x77\x35\x08"
UTF16_CN = "中文".encode("utf-16-be")


class NationalCharsetTest(unittest.TestCase):
    def test_ncharset_is_independent_of_db_charset(self):
        self.assertEqual("utf-16-be", resolve_charset("AL16UTF16"))
        self.assertEqual("中文", decode_ntext(UTF16_CN, "utf-16-be"))
        good = decode_column_value(UTF16_CN, TYPE_NVARCHAR2,
                                   ncharset="utf-16-be")
        self.assertEqual("中文", good)
        # historical behaviour (no NCHARSET) must not change silently
        legacy = decode_column_value(UTF16_CN, TYPE_NVARCHAR2, charset="gbk")
        self.assertNotEqual("中文", legacy)

    def test_al16utf16le_variant_still_supported(self):
        # Only the LE variant is little-endian; do not break callers that
        # explicitly name it.
        self.assertEqual("utf-16-le", resolve_charset("AL16UTF16LE"))
        self.assertEqual("中文", decode_ntext(
            "中文".encode("utf-16-le"), "utf-16-le"))

    def test_unknown_ncharset_is_rejected(self):
        from core.rowdata import resolve_charset as rc
        with self.assertRaises(ValueError):
            rc("NO_SUCH_NCHARSET")

    def setUp(self):
        self.dir = make_temp_dir()
        self.file = make_datafile(self.dir / "n.dbf", tsname="USERS", fno=7)
        put_block(self.file, 2, build_table_block(
            sid=555, block_no=2,
            table_rows=[[[NUMBER_123, UTF16_CN]]]))
        self.ddl = self.dir / "t.sql"
        self.ddl.write_text("CREATE TABLE T (ID NUMBER(10), "
                            "NAME NVARCHAR2(50));", encoding="utf-8")

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def _cli(self, argv):
        from cli.commands import CliRunner
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
            code = CliRunner(argv).run()
        return code, buf.getvalue()

    def _rows(self, path):
        with open(path, encoding="utf-8") as fh:
            return list(csv.reader(fh))

    def test_cli_ncharset_decodes_nvarchar2(self):
        out = str(self.dir / "n.csv")
        code, text = self._cli(["unload", "table", str(self.file),
                                "OBJ=555", "DDL=" + str(self.ddl),
                                "NCHARSET=AL16UTF16", "OUTPUT=" + out])
        self.assertEqual(C.EXIT_OK, code, text)
        self.assertIn("ncharset: utf-16-be", text)
        self.assertEqual("中文", self._rows(out)[1][2])

    def test_missing_ncharset_warns_instead_of_silent_garbage(self):
        out = str(self.dir / "plain.csv")
        code, text = self._cli(["unload", "table", str(self.file),
                                "OBJ=555", "DDL=" + str(self.ddl),
                                "OUTPUT=" + out])
        self.assertEqual(C.EXIT_OK, code, text)
        self.assertIn("NCHARSET=", text)
        self.assertIn("warning:", text)
        self.assertNotEqual("中文", self._rows(out)[1][2])

    def test_web_workflow_ncharset_matches_cli(self):
        out = str(self.dir / "web.csv")
        res = ApiHandler().handle("/api/oracle/workflow", {
            "FILE": [str(self.file)], "OBJ": ["555"],
            "DDL": [str(self.ddl)], "NCHARSET": ["AL16UTF16"],
            "OUTPUT": [out]})
        self.assertTrue(res["ok"], res)
        self.assertEqual("中文", self._rows(out)[1][2])

    def test_web_unload_ncharset_matches_cli(self):
        out = str(self.dir / "web_unload.csv")
        res = ApiHandler().handle("/api/unload", {
            "file": [str(self.file)], "mode": ["table"],
            "OBJ": ["555"], "DDL": [str(self.ddl)],
            "NCHARSET": ["AL16UTF16"], "OUTPUT": [out]})
        self.assertTrue(res["ok"], res)
        self.assertEqual("中文", self._rows(out)[1][2])

    def test_bad_ncharset_is_rejected(self):
        code, text = self._cli(["unload", "table", str(self.file),
                                "OBJ=555", "NCHARSET=BOGUS",
                                "OUTPUT=" + str(self.dir / "bad.csv")])
        self.assertEqual(C.EXIT_ARG, code)
        self.assertIn("unknown charset", text)


class LayoutInferenceTest(unittest.TestCase):
    def test_text_number_date_timestamp(self):
        layout = infer_column_types([
            [b"NAME", NUMBER_123, DATE_2026, TIMESTAMP_2026],
            [b"OTHER", b"\xc2\x03", DATE_2026, TIMESTAMP_2026],
            [b"THIRD", b"\x80", DATE_2026, TIMESTAMP_2026],
        ])
        self.assertEqual([TYPE_VARCHAR2, TYPE_NUMBER, 12, 180],
                         [x["type"] for x in layout])
        self.assertTrue(all(float(x["confidence"]) >= 0.75 for x in layout))
        self.assertIn("col", format_layout(layout))

    def test_ascii_digits_are_text_not_number(self):
        # 0x31 also fits Oracle's negative NUMBER exponent range; without
        # this guard an ID stored as text would be decoded as a huge number.
        layout = infer_column_types([[b"123"], [b"456"], [b"789"]])
        self.assertEqual(TYPE_VARCHAR2, layout[0]["type"])

    def test_gbk_text_and_binary(self):
        layout = infer_column_types([
            ["中文".encode("gbk"), b"\x01\x02\xff\x00\xfe"],
            ["数据".encode("gbk"), b"\x03\x04\xfd\x01\xff"],
        ])
        self.assertEqual(TYPE_VARCHAR2, layout[0]["type"])
        self.assertIn("RAW", layout[1]["type_name"])

    def test_nulls_and_empty_input(self):
        self.assertEqual([], infer_column_types([]))
        layout = infer_column_types([[None, b""], [None, b""]])
        self.assertEqual(0, layout[0]["type"])
        self.assertEqual(0.0, float(layout[0]["confidence"]))

    def test_inline_lob_stays_on_auto_detection(self):
        payload = b"\x00\x00\x00\x03ABC"       # u32 len=3 + 3 bytes
        layout = infer_column_types([[payload], [payload]])
        self.assertEqual(0, layout[0]["type"])
        self.assertIn("LOB", layout[0]["reason"])

    def test_type_agreement_ignores_unknown_evidence(self):
        layout = [{"type": TYPE_VARCHAR2, "confidence": 0.9},
                  {"type": 0, "confidence": 0.0}]
        self.assertEqual({"score": 1.0, "compared": 1, "matched": 1},
                         type_agreement(layout, [TYPE_VARCHAR2, TYPE_NUMBER]))
        self.assertEqual(0.0, type_agreement([], [1])["score"])


class InferWorkflowTest(unittest.TestCase):
    def setUp(self):
        self.dir = make_temp_dir()
        self.file = make_datafile(self.dir / "cold.dbf", tsname="USERS",
                                  fno=7)
        put_block(self.file, 2, build_table_block(
            sid=555, block_no=2,
            table_rows=[[[NUMBER_123, b"ALPHA"],
                         [b"\xc2\x03", b"BETA"],
                         [b"\x80", b"GAMMA"]]]))
        self.ddl = self.dir / "t.sql"
        self.ddl.write_text("CREATE TABLE T (ID NUMBER(10), "
                            "NAME VARCHAR2(50));", encoding="utf-8")

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def _cli(self, argv):
        from cli.commands import CliRunner
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
            code = CliRunner(argv).run()
        return code, buf.getvalue()

    def _web(self, params):
        return ApiHandler().handle("/api/oracle/workflow",
                                   {k: [v] for k, v in params.items()})

    def test_infer_matches_explicit_ddl(self):
        inferred = self._web({"FILE": str(self.file), "OBJ": "555",
                              "INFER": "1", "PREVIEW": "1"})
        self.assertTrue(inferred["ok"], inferred)
        layout = inferred["data"]["inferred_layout"]
        self.assertEqual([TYPE_NUMBER, TYPE_VARCHAR2],
                         [x["type"] for x in layout])
        self.assertTrue(any("INFER=1" in w
                            for w in inferred["data"]["warnings"]))
        self.assertFalse(inferred["data"]["written"])

        explicit = self._web({"FILE": str(self.file), "OBJ": "555",
                              "DDL": str(self.ddl), "PREVIEW": "1"})
        self.assertTrue(explicit["ok"], explicit)
        # column labels differ (DDL names vs COL_n) but every decoded value
        # must agree - that is the point of inferring the type layout
        self.assertEqual([list(r.values())
                          for r in explicit["data"]["preview"]],
                         [list(r.values())
                          for r in inferred["data"]["preview"]])
        self.assertEqual([], explicit["data"]["inferred_layout"])

    def test_explicit_types_beat_inference(self):
        res = self._web({"FILE": str(self.file), "OBJ": "555",
                         "INFER": "1", "TYPES": "1,1", "PREVIEW": "1"})
        self.assertTrue(res["ok"], res)
        self.assertTrue(res["data"]["inferred_layout"])
        self.assertFalse(any("INFER=1: column types inferred" in w
                             for w in res["data"]["warnings"]))

    def test_cli_prints_inferred_layout(self):
        code, text = self._cli(["workflow", "FILE=" + str(self.file),
                                "OBJ=555", "INFER=1", "PREVIEW=1"])
        self.assertEqual(C.EXIT_OK, code, text)
        self.assertIn("inferred layout", text)
        self.assertIn("NUMBER", text)
        self.assertIn("VARCHAR2", text)

    def test_infer_exports_without_ddl(self):
        out = str(self.dir / "inferred.csv")
        res = self._web({"FILE": str(self.file), "OBJ": "555",
                         "INFER": "1", "OUTPUT": out})
        self.assertTrue(res["ok"], res)
        with open(out, encoding="utf-8") as fh:
            rows = list(csv.reader(fh))
        self.assertEqual("ROWID,COL_0,COL_1", ",".join(rows[0]))
        self.assertIn("ALPHA", rows[1])

    def test_match_uses_byte_shape_evidence(self):
        spec = {"name": "T", "columns": ["A", "B"],
                "types": [TYPE_VARCHAR2, TYPE_VARCHAR2], "warnings": []}
        segs = [{"objd": 1, "cols": 2, "rows": 3},
                {"objd": 2, "cols": 2, "rows": 3}]
        good = [{"type": TYPE_VARCHAR2}, {"type": TYPE_VARCHAR2}]
        bad = [{"type": TYPE_NUMBER}, {"type": TYPE_NUMBER}]
        out = match_segments(segs, [spec], {1: good, 2: bad})
        self.assertEqual(["AMBIGUOUS", "AMBIGUOUS"],
                         [m["status"] for m in out])
        self.assertEqual([1.0, 0.0],
                         [m["type_agreement"] for m in out])
        self.assertTrue(out[0]["preferred"])
        self.assertFalse(out[1]["preferred"])
        # equal evidence -> no arbitrary winner
        tied = match_segments(segs, [spec], {1: good, 2: good})
        self.assertFalse(any(m["preferred"] for m in tied))


if __name__ == "__main__":
    unittest.main()
