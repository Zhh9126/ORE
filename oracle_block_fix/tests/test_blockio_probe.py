"""Regression tests for strict real-Oracle datafile header probing."""
import struct
import tempfile
import unittest
from pathlib import Path

from core import constants as C
from core.blockio import BlockIO
from core.header import DatafileHeader
from core.oracle import OracleBlock


def make_oracle_file(block_size=8192, endian="<", rfile=3,
                     block2_rdba=None, frmt=None, header_size=None):
    data = bytearray(block_size * 3)
    start = block_size
    data[start] = C.KCBH_TYPE_FILE_HEADER
    data[start + 1] = C.frmt_for_block_size(block_size) if frmt is None else frmt
    struct.pack_into(endian + "I", data, start + 4, (rfile << 22) | 1)
    struct.pack_into(endian + "I", data, start + 48,
                     block_size if header_size is None else header_size)
    if block2_rdba is None:
        block2_rdba = (rfile << 22) | 2
    struct.pack_into(endian + "I", data, 2 * block_size + 4, block2_rdba)
    return bytes(data)


class OracleDatafileProbeTests(unittest.TestCase):
    def probe(self, raw):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "source.dbf"
            path.write_bytes(raw)
            io = BlockIO(path)
            try:
                io.open()
                return io.probe()
            finally:
                io.close()

    def test_detects_4k_8k_16k_and_32k_little_endian(self):
        for size in C.BLOCK_SIZES:
            with self.subTest(size=size):
                self.assertEqual(self.probe(make_oracle_file(size, "<")),
                                 (size, "<", "oracle"))

    def test_detects_big_endian_header(self):
        self.assertEqual(self.probe(make_oracle_file(8192, ">")),
                         (8192, ">", "oracle"))

    def test_accepts_missing_block2_only_when_block1_is_self_consistent(self):
        self.assertEqual(self.probe(make_oracle_file(8192, "<", block2_rdba=0)),
                         (8192, "<", "oracle"))

    def test_rejects_wrong_block2_file_number(self):
        raw = make_oracle_file(8192, "<", rfile=3, block2_rdba=(4 << 22) | 2)
        self.assertNotEqual(self.probe(raw)[2], "oracle")

    def test_rejects_wrong_block2_number(self):
        raw = make_oracle_file(8192, "<", rfile=3, block2_rdba=(3 << 22) | 7)
        self.assertNotEqual(self.probe(raw)[2], "oracle")

    def test_rejects_kcvfh_block_size_mismatch(self):
        raw = make_oracle_file(8192, "<", header_size=4096)
        self.assertNotEqual(self.probe(raw)[2], "oracle")

    def test_rejects_kcbh_format_size_mismatch(self):
        raw = make_oracle_file(8192, "<", frmt=C.frmt_for_block_size(4096))
        self.assertNotEqual(self.probe(raw)[2], "oracle")

    def test_rejects_invalid_relative_file_number(self):
        raw = make_oracle_file(8192, "<", rfile=0)
        self.assertNotEqual(self.probe(raw)[2], "oracle")


    def test_real_datafile_header_requires_matching_block_size_format_and_rfile(self):
        valid = make_oracle_file(8192, "<", rfile=3)
        block = OracleBlock(valid[8192:16384], 8192, "<", "oracle")
        self.assertTrue(DatafileHeader(block, "oracle").is_valid_header())

        cases = (
            ("block_size", make_oracle_file(8192, "<", header_size=4096)),
            ("format", make_oracle_file(8192, "<", frmt=C.frmt_for_block_size(4096))),
            ("rfile_zero", make_oracle_file(8192, "<", rfile=0)),
            ("wrong_block", make_oracle_file(8192, "<", block2_rdba=0)),
        )
        for name, raw in cases:
            with self.subTest(case=name):
                # Corrupt the header's RDBA for the wrong-block case rather
                # than using block 2 as a header-field proxy.
                data = bytearray(raw)
                if name == "wrong_block":
                    struct.pack_into("<I", data, 8192 + 4, (3 << 22) | 2)
                parsed = OracleBlock(bytes(data[8192:16384]), 8192, "<", "oracle")
                self.assertFalse(DatafileHeader(parsed, "oracle").is_valid_header())

    def test_real_datafile_header_rejects_wrong_type(self):
        raw = bytearray(make_oracle_file(8192, "<"))
        raw[8192] = 0x06
        block = OracleBlock(bytes(raw[8192:16384]), 8192, "<", "oracle")
        self.assertFalse(DatafileHeader(block, "oracle").is_valid_header())

    def test_rejects_truncated_kcvfh_header(self):
        raw = bytearray(make_oracle_file(8192, "<"))
        raw[8192 + 48:8192 + 52] = b""
        del raw[-8192:]
        self.assertNotEqual(self.probe(bytes(raw))[2], "oracle")


if __name__ == "__main__":
    unittest.main()
