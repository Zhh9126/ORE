"""On-disk ext4 fixtures for recovery across filesystem feature combinations."""
import io
import struct
import tempfile
import unittest
from pathlib import Path
from linux_recovery.ext4_undelete import Ext4Undelete, EXTENT_MAGIC


def superblock(block_size=4096, feature64=False, ro=0, desc_size=64):
    sb = bytearray(1024)
    struct.pack_into('<I', sb, 0, 8)
    struct.pack_into('<I', sb, 4, 64)
    struct.pack_into('<I', sb, 20, int(block_size == 1024))
    struct.pack_into('<I', sb, 24, block_size.bit_length() - 11)
    struct.pack_into('<I', sb, 32, 64)
    struct.pack_into('<I', sb, 40, 8)
    struct.pack_into('<H', sb, 56, 0xEF53)
    struct.pack_into('<H', sb, 88, 256)
    struct.pack_into('<I', sb, 96, 0x40 | (0x80 if feature64 else 0))
    struct.pack_into('<I', sb, 100, ro)
    struct.pack_into('<H', sb, 254, desc_size if feature64 else 0)
    return sb


class Ext4FormatTests(unittest.TestCase):
    def parser(self, sb):
        reader = object.__new__(Ext4Undelete)
        reader._parse_superblock_bytes(sb)
        return reader

    def test_restore_file_across_block_sizes_and_descriptor_formats(self):
        for bs in (1024, 2048, 4096, 65536):
            for feature64, ro in ((False, 0), (False, 0x10), (False, 0x400),
                                  (True, 0), (True, 0x400)):
                with self.subTest(block_size=bs, feature64=feature64, ro=ro):
                    sb = superblock(bs, feature64, ro)
                    data = bytearray(16 * bs)
                    data[1024:2048] = sb
                    gdt = (2 if bs == 1024 else 1) * bs
                    struct.pack_into('<III', data, gdt, 3, 4, 5)
                    # inode 1 references a live initialized extent at block 8.
                    off = 5 * bs
                    payload = b'Linux filesystem recovery\x00\xff'
                    struct.pack_into('<H', data, off, 0x8180)
                    struct.pack_into('<I', data, off + 4, len(payload))
                    struct.pack_into('<H', data, off + 26, 1)
                    struct.pack_into('<I', data, off + 32, 0x80000)
                    struct.pack_into('<HHHHI', data, off + 40, EXTENT_MAGIC, 1, 4, 0, 0)
                    struct.pack_into('<IHHI', data, off + 52, 0, 1, 0, 8)
                    data[8 * bs:8 * bs + len(payload)] = payload
                    with tempfile.TemporaryDirectory() as tmp:
                        path = Path(tmp) / 'ext4.img'
                        path.write_bytes(data)
                        reader = Ext4Undelete(str(path))
                        try:
                            self.assertEqual(reader.desc_size, 64 if feature64 else 32)
                            self.assertEqual(reader.read_file_data(reader.read_inode(1)), payload)
                        finally:
                            reader.f.close()

    def test_64bit_block_count(self):
        sb = superblock(feature64=True)
        struct.pack_into('<I', sb, 0x150, 3)
        self.assertEqual(self.parser(sb).s_blocks_count, (3 << 32) | 64)

    def test_reserved_high_count_ignored_without_64bit(self):
        sb = superblock()
        struct.pack_into('<I', sb, 0x150, 3)
        self.assertEqual(self.parser(sb).s_blocks_count, 64)

    def test_descriptor_high_addresses_use_all_32_bits(self):
        reader = self.parser(superblock(feature64=True))
        raw = bytearray(64)
        for lowoff, highoff, low, high in ((0, 32, 5, 0x12345678),
                                          (4, 36, 6, 0x23456789),
                                          (8, 40, 7, 0x3456789A)):
            struct.pack_into('<I', raw, lowoff, low)
            struct.pack_into('<I', raw, highoff, high)
        reader.f = io.BytesIO(bytes(4096) + raw)
        self.assertEqual(reader._group_descriptor_from(1, 0), {
            'block_bitmap': (0x12345678 << 32) | 5,
            'inode_bitmap': (0x23456789 << 32) | 6,
            'inode_table': (0x3456789A << 32) | 7})

    def test_invalid_64bit_descriptor_sizes(self):
        for size in (0, 32, 8192):
            with self.subTest(size=size), self.assertRaises(ValueError):
                self.parser(superblock(feature64=True, desc_size=size))

    def test_initialized_and_unwritten_extent_boundary(self):
        reader = object.__new__(Ext4Undelete)
        for encoded, length, initialized in ((32767, 32767, True),
                                             (32768, 32768, True),
                                             (32769, 1, False),
                                             (65535, 32767, False)):
            with self.subTest(length=encoded):
                raw = struct.pack('<HHHHIIHHI', EXTENT_MAGIC, 1, 4, 0, 0,
                                  0, encoded, 0, 42)
                self.assertEqual(reader._walk_extents(raw), [(0, length, 42, initialized)])
