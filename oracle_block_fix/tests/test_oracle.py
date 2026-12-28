"""Unit tests: tailchk / checksum / rdba / SCN algorithms + block structure.

Sample blocks are constructed programmatically (8K big-endian by default,
plus a little-endian variant) - no real Oracle files needed.
"""
from __future__ import annotations

import struct
import unittest

from core import constants as C
from core.header import DatafileHeader
from core.oracle import OracleBlock


def make_block(blocksize=8192, endian=">", block_no=5, rfile=1, btype=0x02,
               seq=1, flg=0, bas=100, wrp=0, seed=b""):
    data = bytearray(b"\x00" * blocksize)
    data[0] = btype                  # type_kcbh (kcbh.h: type@0)
    data[1] = 2                      # frmt_kcbh (KCBH_FRMT8)
    struct.pack_into(endian + "I", data, 4, (rfile << 22) | block_no)  # rdba
    struct.pack_into(endian + "I", data, 8, bas)                        # bas
    struct.pack_into(endian + "H", data, 12, wrp)                       # wrp
    data[14] = seq
    data[15] = flg
    if seed:
        data[20:20 + len(seed)] = seed
    ob = OracleBlock(bytes(data), blocksize, endian)
    ob.fix_tailchk()
    ob.fix_checksum()
    return ob.data


class OracleBlockTest(unittest.TestCase):
    def setUp(self):
        self.bs = 8192
        self.endian = ">"
        self.data = make_block(self.bs, self.endian)
        self.ob = OracleBlock(self.data, self.bs, self.endian)

    def test_parse_header(self):
        self.assertEqual(self.ob.type, 0x02)   # kcbh.h: type@0
        self.assertEqual(self.ob.frmt, 2)      # kcbh.h: frmt@1 (FRMT8)
        self.assertEqual(self.ob.rdba, (1 << 22) | 5)
        self.assertEqual(self.ob.bas, 100)
        self.assertEqual(self.ob.seq, 1)
        self.assertEqual(self.ob.flg, C.KCBHF_CKV)  # set by fix_checksum

    def test_tailchk_value(self):
        # DSI401: tail = SCN base low 16 bits + type + seq (big-endian u32)
        expected = ((100 & 0xFFFF) << 16) | (0x02 << 8) | 1
        self.assertEqual(self.ob.tailchk_value(), expected)
        self.assertTrue(self.ob.check_tailchk())

    def test_tailchk_corrupt_and_fix(self):
        bad = bytearray(self.data)
        bad[-4:] = struct.pack(self.endian + "I", 0xDEADBEEF)
        ob = OracleBlock(bytes(bad), self.bs, self.endian)
        self.assertFalse(ob.check_tailchk())
        ob.fix_tailchk()
        self.assertTrue(ob.check_tailchk())

    def test_checksum(self):
        self.assertTrue(self.ob.check_checksum())
        computed = self.ob.compute_checksum()
        # flip one data byte -> checksum must change
        bad = bytearray(self.data)
        bad[20] ^= 0xFF
        ob = OracleBlock(bytes(bad), self.bs, self.endian)
        self.assertFalse(ob.check_checksum())
        computed_after = ob.compute_checksum()
        self.assertNotEqual(computed, computed_after)
        ob.fix_checksum()
        self.assertTrue(ob.check_checksum())

    def test_checksum_skips_self(self):
        # changing chkval bytes must not alter the computed value
        ob = OracleBlock(self.data, self.bs, self.endian)
        before = ob.compute_checksum()
        mod = bytearray(self.data)
        mod[16] ^= 0xFF
        mod[17] ^= 0xFF
        ob2 = OracleBlock(bytes(mod), self.bs, self.endian)
        self.assertEqual(before, ob2.compute_checksum())

    def test_rdba(self):
        self.assertEqual(self.ob.expected_rdba(1, 5), (1 << 22) | 5)
        self.assertTrue(self.ob.check_rdba(1, 5))
        self.assertFalse(self.ob.check_rdba(2, 5))
        # parse: rfile = rdba >> 22, block = rdba & 0x3FFFFF
        self.assertEqual(self.ob.rdba >> 22, 1)
        self.assertEqual(self.ob.rdba & 0x3FFFFF, 5)

    def test_rdba_fix(self):
        bad = bytearray(self.data)
        struct.pack_into(self.endian + "I", bad, 4, 0xFFFFFFFF)
        ob = OracleBlock(bytes(bad), self.bs, self.endian)
        self.assertFalse(ob.check_rdba(1, 5))
        ob.fix_rdba(1, 5)
        self.assertTrue(ob.check_rdba(1, 5))

    def test_scn(self):
        self.assertEqual(self.ob.scn(), (0 << 32) | 100)
        ob = OracleBlock(self.data, self.bs, self.endian)
        ob.bas = 0x12345678
        ob.wrp = 0xABCD
        self.assertEqual(ob.scn(), (0xABCD << 32) | 0x12345678)

    def test_little_endian(self):
        data = make_block(8192, "<", block_no=9, rfile=3)
        ob = OracleBlock(data, 8192, "<")
        self.assertTrue(ob.check_tailchk())
        self.assertTrue(ob.check_checksum())
        self.assertTrue(ob.check_rdba(3, 9))

    def test_4k_block(self):
        data = make_block(4096, ">", block_no=2, rfile=1)
        ob = OracleBlock(data, 4096, ">")
        self.assertTrue(ob.check_tailchk())
        self.assertTrue(ob.check_checksum())

    def test_getters(self):
        self.assertEqual(self.ob.get_u32(4), self.ob.rdba)
        self.assertEqual(self.ob.get_u16(16), self.ob.chkval)


class DatafileHeaderTest(unittest.TestCase):
    def _make_header_block(self, endian=">", blocksize=8192, dbname="ORCL",
                           tsname="SYSTEM", fno=1, rfn=1, tsn=0, dbi=0x12345678,
                           csc=123456789):
        b1 = bytearray(b"\x00" * blocksize)
        b1[0] = 0x0B                      # kcbh type: file header
        b1[1] = 2                         # kcbh frmt (KCBH_FRMT8)
        struct.pack_into(endian + "I", b1, C.KCBH_OFFSETS["rdba"], (1 << 22) | 1)
        struct.pack_into(endian + "I", b1, C.KCBH_OFFSETS["bas"], 1)
        b1[C.KCBH_OFFSETS["seq"]] = 1
        off = C.KCVFH_OFFSETS
        struct.pack_into(endian + "I", b1, off["acid"][0], 1)
        struct.pack_into(endian + "I", b1, off["bsz"][0], blocksize)
        struct.pack_into(endian + "I", b1, off["csq"][0], 7)
        struct.pack_into(endian + "H", b1, off["typ"][0], 0x06)
        struct.pack_into(endian + "H", b1, off["fno"][0], fno)
        struct.pack_into(endian + "I", b1, off["cvn"][0], 0x0C000000)
        struct.pack_into(endian + "I", b1, off["dbi"][0], dbi)
        b1[off["dbnx"][0]:off["dbnx"][0] + 8] = dbname.encode()[:8].ljust(8, b"\x00")
        struct.pack_into(endian + "I", b1, off["fsz"][0], 99)
        struct.pack_into(endian + "H", b1, off["rfn"][0], rfn)
        struct.pack_into(endian + "H", b1, off["tsn"][0], tsn)
        b1[off["tnm"][0]:off["tnm"][0] + 30] = tsname.encode()[:30].ljust(30, b"\x00")
        struct.pack_into(endian + "Q", b1, off["csc"][0], csc)
        struct.pack_into(endian + "I", b1, off["cpc_time"][0], 42)
        ob = OracleBlock(bytes(b1), blocksize, endian)
        ob.fix_tailchk()
        ob.fix_checksum()
        return ob.data

    def test_parse_fields(self):
        data = self._make_header_block()
        ob = OracleBlock(data, 8192, ">")
        hdr = DatafileHeader(ob)
        self.assertTrue(hdr.is_valid_header())
        self.assertEqual(hdr.acid, 1)
        self.assertEqual(hdr.bsz, 8192)
        self.assertEqual(hdr.csq, 7)
        self.assertEqual(hdr.fno, 1)
        self.assertEqual(hdr.dbi, 0x12345678)
        self.assertEqual(hdr.dbnx, "ORCL")
        self.assertEqual(hdr.tnm, "SYSTEM")
        self.assertEqual(hdr.fsz, 99)
        self.assertEqual(hdr.rfn, 1)
        self.assertEqual(hdr.tsn, 0)
        self.assertEqual(hdr.csc, 123456789)
        self.assertEqual(hdr.cpc_time, 42)

    def test_invalid_header(self):
        data = bytearray(b"\x00" * 8192)
        ob = OracleBlock(bytes(data), 8192, ">")
        hdr = DatafileHeader(ob)
        self.assertFalse(hdr.is_valid_header())

    def test_set_field_and_checksum(self):
        data = self._make_header_block()
        ob = OracleBlock(data, 8192, ">")
        hdr = DatafileHeader(ob)
        hdr.set_field("dbname", "NEWDB")
        self.assertEqual(hdr.dbnx, "NEWDB")
        self.assertTrue(hdr.block.check_checksum())
        hdr.set_field("fsz", 1234)
        self.assertEqual(hdr.fsz, 1234)
        self.assertTrue(hdr.block.check_checksum())

    def test_to_dict(self):
        data = self._make_header_block()
        ob = OracleBlock(data, 8192, ">")
        hdr = DatafileHeader(ob)
        d = hdr.to_dict()
        self.assertEqual(d["dbnx"], "ORCL")
        self.assertIn("crt_str", d)


class HelperTest(unittest.TestCase):
    def test_hexdump_format(self):
        data = bytes(range(32))
        lines = C.format_hexdump(data)
        self.assertEqual(len(lines), 2)
        self.assertRegex(lines[0], r"^0000000  ")
        self.assertRegex(lines[0], r"  \.")

    def test_oracle_time(self):
        # epoch + 0 seconds = 1988-01-01
        self.assertIn("1988-01-01", C.oracle_time_str(0))

    def test_parse_int_hex(self):
        self.assertEqual(C.parse_int("0x10"), 16)
        self.assertEqual(C.parse_int("10"), 10)

    def test_parsenum_example(self):
        # Oracle NUMBER: c2 02 = 1 * 100^1 = 100 (the Go baseline reported 2,
        # which was off by the digit+1 encoding and the exponent index).
        self.assertEqual(C.decode_oracle_number(bytes.fromhex("c202")), 100.0)
        # c1 03 = 2, c2 4a 46 = 7369 (value seen in a real EMP dump)
        self.assertEqual(C.decode_oracle_number(bytes.fromhex("c103")), 2.0)
        self.assertEqual(C.decode_oracle_number(bytes.fromhex("c24a46")), 7369.0)

    def test_scn_split_join(self):
        scn = (0xABCD << 32) | 0x12345678
        bas, wrp = C.scn_split(scn)
        self.assertEqual(bas, 0x12345678)
        self.assertEqual(wrp, 0xABCD)
        self.assertEqual(C.scn_join(bas, wrp), scn)

    def test_parse_size(self):
        self.assertEqual(C.parse_size("8K"), 8192)
        self.assertEqual(C.parse_size("1M"), 1024 * 1024)
        self.assertEqual(C.parse_size("4096"), 4096)



class OracleBlockBoundaryValidationTest(unittest.TestCase):
    def test_rejects_short_and_oversized_block_buffers(self):
        for raw in (bytes(4095), bytes(4097)):
            with self.assertRaises(C.ObfIOError):
                OracleBlock(raw, 4096, ">")

    def test_rejects_unsupported_block_sizes(self):
        for size in (0, 1024, 2048, 8193, -4096):
            with self.assertRaises(C.ObfIOError):
                OracleBlock(bytes(max(size, 20)), size, ">")

    def test_rejects_unknown_byte_order_and_layout(self):
        with self.assertRaises(C.ObfIOError):
            OracleBlock(bytes(4096), 4096, "!")
        with self.assertRaises(C.ObfIOError):
            OracleBlock(bytes(4096), 4096, ">", layout="guess")

    def test_normalizes_mutable_input_to_immutable_bytes(self):
        raw = bytearray(make_block(4096))
        ob = OracleBlock(raw, 4096, ">")
        raw[20] ^= 0xff
        self.assertIsInstance(ob.data, bytes)
        self.assertTrue(ob.check_checksum())

    def test_rejects_rfile_outside_ten_bit_field(self):
        ob = OracleBlock(make_block(4096), 4096, ">")
        for rfile in (-1, 1024):
            with self.assertRaises(C.ObfIOError):
                ob.expected_rdba(rfile, 1)
            self.assertFalse(ob.check_rdba(rfile, 1))

    def test_rejects_block_number_outside_22_bit_field(self):
        ob = OracleBlock(make_block(4096), 4096, ">")
        for number in (-1, 0x400000):
            with self.assertRaises(C.ObfIOError):
                ob.expected_rdba(1, number)
            self.assertFalse(ob.check_rdba(1, number))

    def test_invalid_rdba_repair_does_not_mutate_buffer(self):
        ob = OracleBlock(make_block(4096), 4096, ">")
        before = ob.data
        with self.assertRaises(C.ObfIOError):
            ob.fix_rdba(1024, 0)
        self.assertEqual(ob.data, before)

    def test_rdba_repair_refreshes_parsed_header(self):
        ob = OracleBlock(make_block(4096, block_no=5), 4096, ">")
        ob.fix_rdba(2, 17)
        self.assertEqual(ob.rdba, (2 << 22) | 17)
        self.assertTrue(ob.check_rdba(2, 17))



    def test_rejects_non_integer_block_size_without_truncation(self):
        for size in (4096.5, "4096", True):
            with self.assertRaises(C.ObfIOError):
                OracleBlock(bytes(4096), size, ">")

    def test_rejects_non_integer_rdba_fields_without_truncation(self):
        ob = OracleBlock(make_block(4096), 4096, ">")
        for rfile, number in ((1.5, 1), (1, 2.5), (True, 1), (1, False)):
            with self.assertRaises(C.ObfIOError):
                ob.expected_rdba(rfile, number)

    def test_rejects_zero_relative_file_number(self):
        ob = OracleBlock(make_block(4096), 4096, ">")
        with self.assertRaises(C.ObfIOError):
            ob.expected_rdba(0, 1)
        self.assertFalse(ob.check_rdba(0, 1))

if __name__ == "__main__":
    unittest.main()
