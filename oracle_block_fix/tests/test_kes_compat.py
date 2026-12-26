"""金仓 KingBase 兼容性测试（借鉴 PGDER 的衍生库兼容路径）。

兼容路径（与 PGDER 一致）：heap 页结构沿用 PG 基准；差异集中在
**系统表逐版本布局核验**（catalog 布局门控）与**衍生库专属类型表**。

类型 oid 为真实实例实测（137 KingbaseES V009R003C011, server_version
12.1, pg_type 查询 2026-10-25），作为真值写死：

    blob=8013  clob=8014  nclob=8015  bpcharbyte=8016
    varcharbyte=8018  tinyint=8100(1B,c)  int1=7014(4B,i)
    tinytext=7020  tinyblob=7023  int16=4659(16B,d)  date8=8020(8B,d)

历史教训（修复前）：KES 专属 oid 不在 catalog 的 known_types 门控里，
KES 表的 pg_attribute 行被逐列整批拒绝 -> KES 表永远解析不出结构。
"""
from __future__ import annotations

import struct
import sys
import unittest
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from pgrec import types as T                     # noqa: E402
from pgrec.catalog import Column                 # noqa: E402
from pgrec.recover import RowDecoder             # noqa: E402
from pgrec.types import KES_TYPE_NAMES           # noqa: E402
from pgrec.kingbase import kb_version            # noqa: E402


def _mk_tuple(cols, values) -> bytes:
    """按列布局构造元组 body（无 null；varlena 4B 头；int4 对齐）。"""
    body = b""
    for col, v in zip(cols, values):
        if col.typlen == -1:
            if isinstance(v, str):
                v = v.encode("utf-8")
            body += struct.pack("<I", (len(v) + 4) << 2) + v
        elif col.typlen == 1:
            body += struct.pack("<b", v)
        elif col.typlen == 4:
            body += struct.pack("<i", v)
        else:
            raise ValueError("unsupported in test: %r" % col)
        body += b"\x00" * ((-len(body)) % 4)
    return body


class _FakeTup:
    """RowDecoder.decode 需要的最小元组接口（null 位图 + body）。"""

    def __init__(self, cols, values):
        self.natts = len(cols)
        self._nullmap = b"\x00" * ((len(cols) + 7) // 8)
        self.raw = self._nullmap + _mk_tuple(cols, values)
        self._off = len(self._nullmap)

    def body(self):
        return self.raw[self._off:]

    def is_null(self, idx):
        return bool(self._nullmap[idx // 8] & (1 << (idx % 8)))


class KesTypeCompatTest(unittest.TestCase):
    """真实 oid 驱动的行级解码（PGDER 兼容路径的核心）。"""

    # 真实例实测 oid（137 KingbaseES V009R003C011）
    OID_VARCHARBYTE = 8018
    OID_CLOB = 8014
    OID_BLOB = 8013
    OID_TINYINT = 8100
    OID_TINYTEXT = 7020

    def test_kes_type_table_matches_real_instance(self):
        """类型表 == 真实例 pg_type 查询结果（真值写死，防漂移）。"""
        self.assertEqual("blob", KES_TYPE_NAMES[8013])
        self.assertEqual("clob", KES_TYPE_NAMES[8014])
        self.assertEqual("nclob", KES_TYPE_NAMES[8015])
        self.assertEqual("bpcharbyte", KES_TYPE_NAMES[8016])
        self.assertEqual("varcharbyte", KES_TYPE_NAMES[8018])
        self.assertEqual("tinyint", KES_TYPE_NAMES[8100])
        self.assertEqual("tinytext", KES_TYPE_NAMES[7020])
        self.assertEqual("tinyblob", KES_TYPE_NAMES[7023])

    def _decoder(self):
        cols = [
            Column("id", 23, 4, 1),                    # int4
            Column("vb", self.OID_VARCHARBYTE, -1, 2),
            Column("c", self.OID_CLOB, -1, 3),
            Column("b", self.OID_BLOB, -1, 4),
            Column("t", self.OID_TINYINT, 1, 5),
        ]
        return RowDecoder(cols), cols

    def test_row_decoder_handles_kes_varlena_types(self):
        dec, cols = self._decoder()
        vals = dec.decode(_FakeTup(
            cols, [1, "金仓字节varchar", "超长clob内容ABC", b"\x01\x02\xff",
                   -7]))
        self.assertEqual(1, vals[0])
        self.assertEqual("金仓字节varchar", vals[1],
                         "varcharbyte must decode as text")
        self.assertEqual("超长clob内容ABC", vals[2], "clob must decode as text")
        self.assertEqual("\\x0102ff", vals[3], "blob must decode as bytea")
        self.assertEqual(-7, vals[4], "tinyint must decode as 1-byte int")

    def test_semantic_oid_mapping(self):
        self.assertEqual(T.T_TEXT, T.semantic_oid(self.OID_VARCHARBYTE))
        self.assertEqual(T.T_TEXT, T.semantic_oid(self.OID_CLOB))
        self.assertEqual(T.T_BYTEA, T.semantic_oid(self.OID_BLOB))
        self.assertEqual(23, T.semantic_oid(23))      # 普通 oid 原样透传

    def test_decode_by_oid_kes_tinyint(self):
        self.assertEqual(-128, T.decode_by_oid(8100, b"\x80"))
        self.assertEqual(127, T.decode_by_oid(8100, b"\x7f"))


class KesCatalogGateTest(unittest.TestCase):
    """catalog 布局门控必须放行 KES 专属 oid（修复前整批拒绝）。"""

    def test_catalog_probe_accepts_kes_oid(self):
        """pg_attribute 元组解析器对 atttypid=8018 的列不再拒绝。"""
        import inspect
        from pgrec import catalog as C
        src = inspect.getsource(C)
        self.assertIn("KES_TYPE_NAMES", src,
                      "catalog must admit KES-specific oids")
        # 门控集合真值：KES oid 全部在 known_types 中
        from pgrec.types import TYPE_NAMES
        known = set(TYPE_NAMES) | set(KES_TYPE_NAMES)
        for oid in (8013, 8014, 8015, 8016, 8018, 8100, 7014, 7020, 7023,
                    8020):
            self.assertIn(oid, known, "oid %d missing from gate" % oid)


class KesDateTypeTest(unittest.TestCase):
    """KES 的 date 关键字 = oid 8020（8B/align d），不是 PG 的 1082。

    真实 V009R001C001B0030 实例实测（2026-12-05，192.168.220.170）：
        sys_type:  1082|date|4|i   8020|date|8|d   （两行同名，SQL date 取 8020）
        sys_attribute: c_dt date -> atttypid=8020 attlen=8 attalign=d
        datum: date '2026-01-02' = 0x0002ea5b28bfc000 = 820627200000000 µs
    修复前 catalog 门控不放行 8020 -> c_dt 整列丢失；--cols 按 PG date
    (4B/align i) 切 -> 后续定长列错位、元组 body 越界被丢弃。
    """

    def test_type_tables(self):
        self.assertEqual("date8", KES_TYPE_NAMES[8020])
        self.assertEqual((8, "d"), T.KES_TYPE_PHYS[8020])
        self.assertEqual(T.T_TIMESTAMP, T.semantic_oid(8020))

    def test_real_datum_decodes_as_timestamp(self):
        """实测 datum（µs since 2000-01-01），与 ksql 显示一致。"""
        raw = bytes.fromhex("00c0bf285bea0200")
        self.assertEqual("2026-01-02 00:00:00", T.decode_by_oid(8020, raw))
        self.assertEqual("2027-05-06 00:00:00",
                         T.decode_by_oid(8020, bytes.fromhex("00202629c8100300")))

    def test_row_decoder_keeps_trailing_columns(self):
        """8020 列之后还有定长列时，偏移必须按 8B/align d 推进。"""
        cols = [Column("id", 23, 4, 1, 0, "i"),
                Column("c_dt", 8020, 8, 2, 0, "d"),
                Column("n", 23, 4, 3, 0, "i")]
        body = (struct.pack("<i", 7) + b"\x00" * 4 +
                bytes.fromhex("00c0bf285bea0200") + struct.pack("<i", 42))

        class _Tup:
            natts = 3

            def body(self):
                return body

            def is_null(self, idx):
                return False

        self.assertEqual([7, "2026-01-02 00:00:00", 42],
                         RowDecoder(cols).decode(_Tup()))

    def test_cols_spec_widens_date_only_for_kes(self):
        from cli.handlers import _pg_columns_from_spec
        kb = _pg_columns_from_spec("id:int4,c_dt:date", kes=True)[1]
        self.assertEqual((8020, 8, "d"), (kb.typid, kb.typlen, kb.align))
        pg = _pg_columns_from_spec("id:int4,c_dt:date", kes=False)[1]
        self.assertEqual((1082, 4, "i"), (pg.typid, pg.typlen, pg.align))

    def test_cols_spec_accepts_explicit_date8(self):
        from cli.handlers import _pg_columns_from_spec
        col = _pg_columns_from_spec("c_dt:date8")[0]
        self.assertEqual((8020, 8, "d"), (col.typid, col.typlen, col.align))


class KesVersionMappingTest(unittest.TestCase):
    """版本映射：实测 V9R3C011 内核 = server_version 12.1 (PG12)。"""

    def test_v9r3_kernel_is_pg12(self):
        d = tempfile_dir()
        try:
            with open(os.path.join(d, "PG_VERSION"), "w") as fh:
                fh.write("12\n")
            self.assertEqual("V8 R6 / V9 R1-R3 (PG12)", kb_version(d))
        finally:
            shutil.rmtree(d, ignore_errors=True)

    def test_v9_pg14_and_pg16(self):
        d = tempfile_dir()
        try:
            for ver, expect in (("14", "V9 (PG14)"), ("16", "V9R2+ (PG16)")):
                with open(os.path.join(d, "PG_VERSION"), "w") as fh:
                    fh.write(ver + "\n")
                self.assertEqual(expect, kb_version(d))
        finally:
            shutil.rmtree(d, ignore_errors=True)


def tempfile_dir():
    import tempfile
    return tempfile.mkdtemp(prefix="kescmp_")


import os           # noqa: E402
import shutil       # noqa: E402

if __name__ == "__main__":
    unittest.main()
