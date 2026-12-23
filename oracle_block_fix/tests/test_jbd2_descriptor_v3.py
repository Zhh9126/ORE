import struct
import unittest
from linux_recovery.jbd2_descriptor_v3 import inspect_descriptor_v3
from linux_recovery.jbd2_checksum_inspection import crc32c_raw
from linux_recovery.jbd2_preflight import MAGIC


class DescriptorV3Tests(unittest.TestCase):
    def parse(self, tags=((7, 0, 0, 123), (8, 11, 0, 456)),
              features=16, uuid=None, corrupt=False, limit=100):
        sb = bytearray(1024)
        struct.pack_into(">8I", sb, 0, MAGIC, 4, 0, 1024, 8, 1, 9, 2)
        struct.pack_into(">I", sb, 40, features)
        sb[48:64] = bytes(range(16))
        sb[80] = 4
        block = bytearray(1024)
        struct.pack_into(">3I", block, 0, MAGIC, 1, 9)
        pos = 12
        for tag in tags:
            struct.pack_into(">4I", block, pos, *tag)
            pos += 16
            if not tag[1] & 2:
                block[pos:pos+16] = sb[48:64] if uuid is None else uuid
                pos += 16
        struct.pack_into(">I", block, 1020, crc32c_raw(block, crc32c_raw(sb[48:64])))
        if corrupt:
            block[100] ^= 1
        return inspect_descriptor_v3(bytes(sb), 8192, bytes(block), 9, limit)

    def test_inventory(self):
        result = self.parse()
        self.assertEqual([t["target_block"] for t in result["tags"]], [7, 8])
        self.assertTrue(result["tags"][1]["escaped"])
        self.assertFalse(result["replay_authorized"])
        self.assertFalse(result["data_checksum_verified"])

    def test_64bit(self):
        self.assertEqual(self.parse(((7, 8, 1, 0),), features=18,
                                    limit=2**33)["tags"][0]["target_block"], 2**32+7)

    def test_high_without_feature(self):
        with self.assertRaisesRegex(ValueError, "unexpected-high"):
            self.parse(((7, 8, 1, 0),))

    def test_uuid(self):
        with self.assertRaisesRegex(ValueError, "tag-uuid-mismatch"):
            self.parse(uuid=bytes(16))

    def test_initial_uuid(self):
        with self.assertRaisesRegex(ValueError, "missing-initial"):
            self.parse(((7, 10, 0, 0),))

    def test_flags(self):
        for flag in (12, 24):
            with self.assertRaisesRegex(ValueError, "unsupported-tag-flags"):
                self.parse(((7, flag, 0, 0),))

    def test_bounds(self):
        with self.assertRaisesRegex(ValueError, "outside-filesystem"):
            self.parse(limit=8)

    def test_corruption(self):
        with self.assertRaisesRegex(ValueError, "checksum-mismatch"):
            self.parse(corrupt=True)

    def test_missing_last(self):
        with self.assertRaises(ValueError):
            self.parse(((7, 0, 0, 0),))

    def test_v2_rejected(self):
        with self.assertRaisesRegex(ValueError, "unsupported-tag-profile"):
            self.parse(features=8)
