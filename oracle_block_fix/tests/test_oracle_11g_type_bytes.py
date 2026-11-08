"""Real Oracle 11.2.0.4 byte evidence for scalar types and in-row LOBs.

The bytes below are NOT synthetic.  They were produced on 192.168.220.133
(``ora133``, ORCL11G 11.2.0.4, ZHS16GBK + AL16UTF16) by:

    create table ORE_CAL_TYPES (... binary_float, binary_double,
        interval year to month, interval day to second, ... clob, blob)
    tablespace ORE_CAL_TS;
    -- 4 rows of controlled values, commit + alter system checkpoint
    select dump(col,1016) from ORE_CAL_TYPES;
    -- copy ore_cal01.dbf and read the row pieces of data object 87970

Every constant here was cross-checked three ways: SQL literal,
``DUMP(col,1016)`` and the raw column bytes actually stored in block 132.
Note that ``DUMP`` on a SQL *literal* reports PL/SQL codes (187/189/190),
which are NOT the on-disk type codes; only table-column values are evidence.
"""
from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

from core import rowdata as R
from recovery.ddl import parse_ddl
from recovery.layout_infer import infer_column_types

# id=1..4, from the real row pieces of ore_cal01.dbf / block 132 / sid 87970
BF = [("bfc00000", "1.5"),
      ("3ebbffff", "-12.25"),
      ("80000000", "0.0"),
      ("d01502f9", "10000000000.0")]
BD = [("c00921f9f01b866e", "3.14159"),
      ("401fffffffffffff", "-0.5"),
      ("8000000000000000", "0.0"),
      ("d4b249ad2594c37d", "1e+100")]
IYM = [("800000013e", "+01-02"),
       ("7ffffffd35", "-03-07"),
       ("800000003c", "+00-00"),
       ("8000006347", "+99-11")]
IDS = [("800000013e3f40a1d95050", "+01 02:03:04.567890"),
       ("7ffffffe3938377ffffc18", "-02 03:04:05.000001"),
       ("800000003c3c3c80000000", "+00 00:00:00.000000"),
       ("80000063537777bb9ac618", "+99 23:59:59.999999")]

# 2026-11-08 12:30:45.123456 - on this Linux 11g file BlockIO probes '<',
# but the fraction field is still big-endian (075bca00 = 123456000 ns).
TS_REAL = "787e0b080d1f2e075bca00"
# NCHAR(4) is blank-padded; NVARCHAR2 is not.  Both are UTF-16 BE.
NCHAR_REAL = "4e2d658700200020"
NVARCHAR_REAL = "6570636e6062590d"
VARCHAR_GBK = "d6d0cec44131"
# 36-byte BASICFILE in-row locator + AL16UTF16 / raw payload
CLOB_LOCATOR = ("00540001020c800000020000000100000024d54d002a0900"
                "00000000001a0000000000010069006e006c0069006e0065"
                "002d0063006c006f0062002d0031")
BLOB_LOCATOR = ("00540001010c000000010000000100000024d54e00150900"
                "0000000000050000000000010102030405")

REAL_DDL = """CREATE TABLE ORE_CAL_TYPES (
 ID NUMBER, BF BINARY_FLOAT, BD BINARY_DOUBLE,
 IYM INTERVAL YEAR(4) TO MONTH, IDS INTERVAL DAY(2) TO SECOND(6),
 D DATE, TS TIMESTAMP(6), VC VARCHAR2(40), NC NCHAR(4),
 NVC NVARCHAR2(40), RB RAW(16), CL CLOB, CB BLOB
)"""


class Real11gScalarBytesTest(unittest.TestCase):
    def test_binary_float(self):
        for hx, want in BF:
            with self.subTest(hx=hx):
                raw = bytes.fromhex(hx)
                self.assertEqual(want, R.decode_binary_float(raw))
                self.assertEqual(want, R.decode_column_value(
                    raw, R.TYPE_BINARY_FLOAT, "<"))

    def test_binary_double(self):
        for hx, want in BD:
            with self.subTest(hx=hx):
                raw = bytes.fromhex(hx)
                self.assertEqual(want, R.decode_binary_double(raw))
                self.assertEqual(want, R.decode_column_value(
                    raw, R.TYPE_BINARY_DOUBLE, "<"))

    def test_interval_year_to_month(self):
        for hx, want in IYM:
            with self.subTest(hx=hx):
                raw = bytes.fromhex(hx)
                self.assertEqual(want, R.decode_interval_ym(raw))
                self.assertEqual(want, R.decode_column_value(
                    raw, R.TYPE_INTERVAL_YM, "<"))

    def test_interval_day_to_second(self):
        for hx, want in IDS:
            with self.subTest(hx=hx):
                raw = bytes.fromhex(hx)
                self.assertEqual(want, R.decode_interval_ds(raw))
                self.assertEqual(want, R.decode_column_value(
                    raw, R.TYPE_INTERVAL_DS, "<"))

    def test_wrong_width_never_produces_a_number(self):
        self.assertEqual("0xdead", R.decode_binary_float(b"\xde\xad"))
        self.assertEqual("0x8000", R.decode_interval_ym(b"\x80\x00"))
        self.assertEqual("0x80000001", R.decode_interval_ds(
            bytes.fromhex("80000001")))

    def test_timestamp_fraction_is_not_platform_byte_order(self):
        raw = bytes.fromhex(TS_REAL)
        want = "2026-11-08 12:30:45.123456"
        self.assertEqual(want, R.decode_column_value(
            raw, R.TYPE_TIMESTAMP, ">"))
        # A real 11g Linux datafile probes as '<'; passing that byte order
        # used to render .123456 as .013261.  Column scalars are fixed BE.
        self.assertEqual(want, R.decode_column_value(
            raw, R.TYPE_TIMESTAMP, "<"))
        self.assertEqual(want, R.decode_column_value(raw, 0, "<"))

    def test_al16utf16_is_big_endian(self):
        self.assertEqual("utf-16-be", R.resolve_charset("AL16UTF16"))
        self.assertEqual("utf-16-le", R.resolve_charset("AL16UTF16LE"))
        self.assertEqual("中文  ", R.decode_column_value(
            bytes.fromhex(NCHAR_REAL), R.TYPE_NCHAR,
            ncharset="utf-16-be"))
        self.assertEqual("数据恢复", R.decode_column_value(
            bytes.fromhex(NVARCHAR_REAL), R.TYPE_NVARCHAR2,
            ncharset="utf-16-be"))
        self.assertEqual("中文A1", R.decode_column_value(
            bytes.fromhex(VARCHAR_GBK), R.TYPE_VARCHAR2, charset="gbk"))


class Real11gInRowLobTest(unittest.TestCase):
    def test_clob_locator(self):
        self.assertEqual("inline-clob-1", R.decode_inline_lob(
            bytes.fromhex(CLOB_LOCATOR), R.TYPE_CLOB, ">"))

    def test_blob_locator(self):
        self.assertEqual("0x0102030405", R.decode_inline_lob(
            bytes.fromhex(BLOB_LOCATOR), R.TYPE_BLOB, ">"))

    def test_blob_limit_applies_to_locator(self):
        self.assertIn("truncated 2/5 bytes", R.decode_inline_lob(
            bytes.fromhex(BLOB_LOCATOR), R.TYPE_BLOB, ">", None, 2))

    def test_corrupt_length_falls_back_to_hex(self):
        bad = bytearray(bytes.fromhex(CLOB_LOCATOR))
        bad[29] = 0x7f                 # declared length != payload length
        self.assertTrue(R.decode_inline_lob(
            bytes(bad), R.TYPE_CLOB, ">").startswith("0x"))

    def test_legacy_synthetic_shape_still_works(self):
        import struct
        raw = struct.pack(">I", 5) + struct.pack(">I", 1) + b"hello"
        self.assertEqual("hello", R.decode_inline_lob(raw, R.TYPE_CLOB, ">"))


class Real11gLayoutTest(unittest.TestCase):
    def test_ddl_parses_all_new_type_codes(self):
        spec = parse_ddl(REAL_DDL)
        self.assertEqual(
            [R.TYPE_NUMBER, R.TYPE_BINARY_FLOAT, R.TYPE_BINARY_DOUBLE,
             R.TYPE_INTERVAL_YM, R.TYPE_INTERVAL_DS, R.TYPE_DATE,
             R.TYPE_TIMESTAMP, R.TYPE_VARCHAR2, R.TYPE_NCHAR,
             R.TYPE_NVARCHAR2, R.TYPE_RAW, R.TYPE_CLOB, R.TYPE_BLOB],
            spec["types"])

    def test_infer_does_not_guess_float_or_interval(self):
        layout = infer_column_types([[bytes.fromhex(hx)] for hx, _ in BF])
        self.assertEqual(R.TYPE_RAW, layout[0]["type"])
        self.assertIn("BINARY_FLOAT", layout[0]["reason"])
        self.assertIn("DDL=", layout[0]["reason"])
        # Applying the layout INFER actually proposes yields hex, never a
        # fabricated business value.  (Bare auto-detection has its own legacy
        # text fallback, which is why the layout type must be honoured.)
        self.assertEqual("0xbfc00000", R.decode_column_value(
            bytes.fromhex("bfc00000"), layout[0]["type"], ">"))


@unittest.skipUnless(os.environ.get("ORE_ORA11G_CAL_DBF"),
                     "set ORE_ORA11G_CAL_DBF to the real 11g calibration .dbf")
class Real11gBlockEndToEndTest(unittest.TestCase):
    """Full chain: real .dbf -> workflow -> decoded values == SQL truth."""

    def test_workflow_decodes_every_column(self):
        from web.api import ApiHandler
        path = os.environ["ORE_ORA11G_CAL_DBF"]
        with tempfile.TemporaryDirectory() as d:
            ddl = Path(d) / "cal.sql"
            ddl.write_text(REAL_DDL, encoding="utf-8")
            res = ApiHandler().handle("/api/oracle/workflow", {
                "FILE": [path], "OBJ": ["87970"], "DDL": [str(ddl)],
                "CHARSET": ["ZHS16GBK"], "NCHARSET": ["AL16UTF16"],
                "PREVIEW": ["1"], "PREVIEWLIMIT": ["10"]})
            self.assertTrue(res["ok"], res)
            rows = res["data"]["preview"]
            self.assertEqual(4, len(rows))
            first = rows[0]
            self.assertEqual("1.5", first["BF"])
            self.assertEqual("3.14159", first["BD"])
            self.assertEqual("+01-02", first["IYM"])
            self.assertEqual("+01 02:03:04.567890", first["IDS"])
            self.assertEqual("2026-11-08 12:30:45.123456", first["TS"])
            self.assertEqual("中文A1", first["VC"])
            self.assertEqual("中文  ", first["NC"])
            self.assertEqual("数据恢复", first["NVC"])
            self.assertEqual("inline-clob-1", first["CL"])
            self.assertEqual("0x0102030405", first["CB"])
            self.assertEqual("-03-07", rows[1]["IYM"])
            self.assertEqual("-02 03:04:05.000001", rows[1]["IDS"])
            self.assertEqual("+99 23:59:59.999999", rows[3]["IDS"])


if __name__ == "__main__":
    unittest.main()
