"""Real KingBaseES V009R003C011 ``int16`` (oid 4659) byte evidence.

Established on 192.168.220.171 (:54321, database ``test``) with::

    create table ore_kes_cal (id int, v int16);
    insert into ore_kes_cal values (1,0),(2,1),(3,-1),
        (4,170141183460469231731687303715884105727),
        (5,-170141183460469231731687303715884105728),
        (6,123456789012345678901234567890);
    checkpoint;
    select id, v::text, pg_column_size(v) from ore_kes_cal order by id;
    select attnum,attname,attlen,attalign,attbyval,atttypid from pg_attribute ...
    -- 1|id|4|i|t|23 ; 2|v|16|d|f|4659
    -- relfilenode base/12896/122980, copied read-only to
    -- .lx_work/cal171/ore_kes_cal.heap (md5 de59f191bc8ff25ef1062b65b203f890)

The hex strings below are the real 16-byte datums from that heap page, not
synthetic.  Before this change oid 4659 had a name in ``KES_TYPE_NAMES`` but
no decoder branch, so every int16 column fell back to ``\\x...`` hex.
"""
from __future__ import annotations

import os
import unittest

from pgrec import types as T

# (real 16-byte heap datum, SQL truth from `select v::text`)
INT16_REAL = [
    ("00000000000000000000000000000000", 0),
    ("01000000000000000000000000000000", 1),
    ("ffffffffffffffffffffffffffffffff", -1),
    ("ffffffffffffffffffffffffffffff7f",
     170141183460469231731687303715884105727),
    ("00000000000000000000000000000080",
     -170141183460469231731687303715884105728),
    ("d20a3f4eeee073c3f60fe98e01000000",
     123456789012345678901234567890),
]


class RealKesInt16BytesTest(unittest.TestCase):
    def test_decode_int16_matches_sql_truth(self):
        for hx, want in INT16_REAL:
            with self.subTest(hx=hx):
                self.assertEqual(want, T.decode_int16(bytes.fromhex(hx)))

    def test_decode_by_oid_dispatches_int16(self):
        for hx, want in INT16_REAL:
            with self.subTest(hx=hx):
                self.assertEqual(want, T.decode_by_oid(
                    T.T_INT16, bytes.fromhex(hx)))

    def test_type_registry_knows_int16(self):
        self.assertEqual(4659, T.T_INT16)
        self.assertEqual("int16", T.TYPE_NAMES[T.T_INT16])
        self.assertEqual("int16", T.KES_TYPE_NAMES[T.T_INT16])
        # No semantic remapping: 4659 really is a fixed 16-byte datum.
        self.assertEqual(4659, T.semantic_oid(T.T_INT16))

    def test_short_datum_is_not_padded_into_a_number(self):
        self.assertEqual("\\x0102", T.decode_int16(b"\x01\x02"))
        self.assertEqual("\\x0102", T.decode_by_oid(T.T_INT16, b"\x01\x02"))


@unittest.skipUnless(os.environ.get("ORE_KES_INT16_HEAP"),
                     "set ORE_KES_INT16_HEAP to the real KES calibration heap")
class RealKesHeapEndToEndTest(unittest.TestCase):
    """Full chain: real KES heap page -> Page -> RowDecoder -> SQL truth."""

    def test_row_decoder_decodes_all_six_rows(self):
        from pgrec.catalog import Column
        from pgrec.pages import Page
        from pgrec.recover import RowDecoder

        with open(os.environ["ORE_KES_INT16_HEAP"], "rb") as fh:
            page = Page(fh.read())
        dec = RowDecoder([
            Column("id", T.T_INT4, 4, 1, align="i"),
            Column("v", T.T_INT16, 16, 2, align="d"),
        ])
        rows = [dec.decode(item["tuple"])
                for item in page.tuples(include_deleted=True)]
        self.assertEqual(6, len(rows))
        for i, (hx, want) in enumerate(INT16_REAL):
            with self.subTest(hx=hx):
                self.assertEqual([i + 1, want], rows[i])


if __name__ == "__main__":
    unittest.main()
