import struct
import unittest
from linux_recovery.jbd2_checksum_inspection import crc32c_raw, inspect_checksum_block
from linux_recovery.jbd2_preflight import MAGIC


class ChecksumTests(unittest.TestCase):
    def fixture(self, kind=1, flags=17):
        sb = bytearray(1024)
        struct.pack_into(">8I", sb, 0, MAGIC, 4, 0, 1024, 8, 1, 9, 2)
        struct.pack_into(">I", sb, 40, flags)
        sb[48:64] = bytes(range(16))
        sb[80] = 4
        block = bytearray(1024)
        struct.pack_into(">3I", block, 0, MAGIC, kind, 9)
        offset = 16 if kind == 2 else 1020
        struct.pack_into(">I", block, offset, crc32c_raw(block, crc32c_raw(sb[48:64])))
        return bytes(sb), bytes(block)

    def test_vector(self):
        self.assertEqual(crc32c_raw(b"123456789") ^ 0xffffffff, 0xe3069283)

    def test_metadata(self):
        for flags in (9, 17):
            for kind in (1, 2, 5):
                sb, block = self.fixture(kind, flags)
                result = inspect_checksum_block(sb, 8192, block, 9, kind)
                self.assertTrue(result["checksum_matches"])
                self.assertFalse(result["replay_authorized"])
                self.assertFalse(result["superblock_checksum_verified"])

    def test_corruption(self):
        sb, block = self.fixture()
        bad = bytearray(block)
        bad[100] ^= 1
        self.assertFalse(inspect_checksum_block(sb, 8192, bytes(bad), 9, 1)["checksum_matches"])

    def test_uuid(self):
        sb, block = self.fixture()
        bad = bytearray(sb)
        bad[48] ^= 1
        self.assertFalse(inspect_checksum_block(bytes(bad), 8192, block, 9, 1)["checksum_matches"])

    def test_short_and_sequence(self):
        sb, block = self.fixture()
        for data, seq in ((block[:-1], 9), (block, 10)):
            with self.assertRaises(ValueError):
                inspect_checksum_block(sb, 8192, data, seq, 1)

    def test_unsupported(self):
        for flags in (1, 25, 49):
            sb, block = self.fixture(flags=flags)
            with self.assertRaises(ValueError):
                inspect_checksum_block(sb, 8192, block, 9, 1)

    def test_revoke_disabled(self):
        sb, block = self.fixture(kind=5, flags=16)
        with self.assertRaises(ValueError):
            inspect_checksum_block(sb, 8192, block, 9, 5)
