"""Regression guard for CLI/Web, cross-engine and codec "alignment" fixes.

The point of this file is that a *drift* becomes a failing test: a capability
that exists in code but not in the matrix, a KEY=VALUE accepted by the CLI but
not forwarded by Web, a charset honoured by one decoder path but not the
other, or a CLI help text that forgets a supported parameter.
"""
from __future__ import annotations

import inspect
import os
import tempfile
import unittest

from core import capabilities as CAP
from core import dual as D


def _cap(cid):
    return next(c for c in CAP.CAPABILITIES if c["id"] == cid)


class CapabilityMatrixAlignmentTest(unittest.TestCase):
    """core/capabilities.py calls itself the single source of truth."""

    def test_oracle_unload_documents_outrow_lob(self):
        desc = _cap("oracle.unload")["desc"]
        self.assertIn("out-of-row", desc)
        self.assertIn("BASICFILE", desc)
        self.assertIn("LOB 索引", desc)

    def test_oracle_unload_cmd_lists_workflow_options(self):
        cmd = _cap("oracle.unload")["cmd"]
        for key in ("TYPES=", "NCHARSET=", "BLOBMAX=", "INFER=1",
                    "MATCH=1", "PREVIEWLIMIT=", "FORMAT="):
            self.assertIn(key, cmd)

    def test_kingbase_documents_int16(self):
        desc = _cap("kingbase.auto")["desc"]
        self.assertIn("int16(4659", desc)
        self.assertIn("不再回退 hex", desc)

    def test_dm_charset_default_agrees_with_cli(self):
        self.assertIn("CHARSET=gbk", _cap("dm.recover")["cmd"])
        from cli import commands as C
        src = inspect.getsource(C)
        self.assertIn('default="gbk"', src)

    def test_workflow_help_covers_every_workflow_key(self):
        from cli import commands as C
        from recovery.workflow import WORKFLOW_KW
        src = inspect.getsource(C)
        for key in sorted(WORKFLOW_KW):
            with self.subTest(key=key):
                self.assertIn(key + "=", src)


class ParameterParityTest(unittest.TestCase):
    """Structural parity alone cannot see a lost KEY=VALUE."""

    def test_no_parameter_drift(self):
        rep = D.parameter_report()
        self.assertEqual([], rep["drift"], rep)
        self.assertTrue(rep["ok"])
        self.assertIn("oracle.unload", rep["groups"])
        self.assertIn("dm.dmrecover", rep["groups"])

    def test_parity_report_exposes_parameter_check(self):
        rep = D.parity_report()
        self.assertTrue(rep["ok"], rep)
        self.assertTrue(rep["parameters_ok"])
        self.assertEqual([], rep["parameter_drift"])

    def test_a_lost_forward_key_is_detected(self):
        from web import api as A
        original = A.UNLOAD_FORWARD_KEYS
        A.UNLOAD_FORWARD_KEYS = tuple(k for k in original
                                      if k != "NCHARSET")
        try:
            rep = D.parameter_report()
            self.assertFalse(rep["ok"])
            self.assertTrue(any("NCHARSET" in line
                                for line in rep["drift"]), rep)
            self.assertEqual(["NCHARSET"],
                             rep["groups"]["oracle.unload"]["only_cli"])
        finally:
            A.UNLOAD_FORWARD_KEYS = original


class DmCharsetAlignmentTest(unittest.TestCase):
    """LAYOUT=real and LAYOUT=dmdul must honour the same CHARSET=."""

    COLS = [{"name": "ID", "type": "int4", "size": 0},
            {"name": "NAME", "type": "varchar", "size": 0}]
    NAME = "李四"
    GBK = NAME.encode("gbk")

    def _datafile(self):
        from tests.test_dmrec import _mk_page, _user_row
        # probe_page_size needs >= 2 monotonic pages before it accepts a
        # page size, so mirror the existing DM fixtures exactly.
        data = (_mk_page([_user_row(1, self.GBK)], page_no=0)
                + _mk_page([_user_row(2, b"plain")], page_no=1))
        fd, path = tempfile.mkstemp(suffix=".dbf")
        os.write(fd, data)
        os.close(fd)
        return path

    @staticmethod
    def _names(res):
        return [row["values"][1] for row in res["rows"]]

    def test_decode_row_honours_explicit_charset(self):
        from dmrec.rows import decode_row
        from tests.test_dmrec import _mk_row, COLS
        raw = _mk_row((1, self.GBK, 1.0, "b"))
        self.assertEqual(self.NAME,
                         decode_row(raw[2:], COLS, "gbk")["values"][1])
        # The legacy default stays utf-8 for direct callers (documented).
        self.assertNotEqual(self.NAME,
                            decode_row(raw[2:], COLS)["values"][1])

    def test_both_layouts_decode_the_same_charset(self):
        from dmrec.carve import scan_file
        path = self._datafile()
        try:
            for layout in ("real", "dmdul"):
                with self.subTest(layout=layout):
                    res = scan_file(path, self.COLS, layout=layout,
                                    charset="gbk")
                    self.assertEqual(2, len(res["rows"]))
                    self.assertIn(self.NAME, self._names(res))
        finally:
            os.unlink(path)

    def test_web_direct_scan_forwards_charset_and_layout(self):
        from web.api import ApiHandler
        path = self._datafile()
        try:
            for layout in ("real", "dmdul"):
                with self.subTest(layout=layout):
                    res = ApiHandler().handle_dm_recover({
                        "file": [path],
                        "cols": ["ID:int4,NAME:varchar"],
                        "LAYOUT": [layout], "CHARSET": ["gbk"]})
                    self.assertIn(self.NAME,
                                  [p["NAME"] for p in res["preview"]])
        finally:
            os.unlink(path)


class MysqlCodecAlignmentTest(unittest.TestCase):
    """InnoDB and binlog must share one charset-name -> codec table."""

    def test_strict_and_lenient_share_the_codec_table(self):
        from mysqlrec.decoders import (charset_for_collation, decode_text,
                                       decode_text_strict)
        raw = "中文".encode("gbk")
        self.assertEqual("gbk", charset_for_collation(28))
        self.assertEqual("中文", decode_text_strict(raw, "gbk"))
        self.assertIsNone(decode_text_strict(raw, "utf-8"))
        self.assertEqual("中文", decode_text(raw, "gbk"))

    def test_utf16_direction_mapping(self):
        from mysqlrec.decoders import charset_for_collation, decode_text_strict
        self.assertEqual("utf-16-be", charset_for_collation(54))   # utf16
        self.assertEqual("utf-16-le", charset_for_collation(62))   # utf16le
        self.assertEqual("中文", decode_text_strict(
            "中文".encode("utf-16-be"), "utf-16-be"))

    def test_binlog_text_uses_the_shared_charset(self):
        from mysqlrec import binlog as B
        raw = "中文".encode("gbk")
        self.assertEqual("中文", B._as_text(raw, "gbk"))
        self.assertEqual(raw, B._as_text(raw))          # strict: keep bytes
        self.assertEqual("中文", B._json_scalar(
            b"\x0c" + bytes([len(raw)]) + raw, "gbk"))
        reader = B.BinlogReader("unused", charset="gbk")
        self.assertEqual("gbk", reader.charset)
        self.assertEqual("中文", B.decode_value(
            B.TYPE_VARCHAR, b"\x32\x00", bytes([len(raw)]) + raw, 0,
            "gbk")[0])


if __name__ == "__main__":
    unittest.main()
