import io
import struct
import unittest

from linux_recovery.ext4_undelete import Ext4Undelete, EXTENT_MAGIC


def extent_header(entries, maximum, depth=0):
    return struct.pack("<HHHHI", EXTENT_MAGIC, entries, maximum, depth, 0)


def leaf_extent(logical, encoded_length, physical):
    return struct.pack("<IHHI", logical, encoded_length,
                       (physical >> 32) & 0xffff, physical & 0xffffffff)


class Ext4BoundedRecoveryTests(unittest.TestCase):
    def reader(self, data, blocks=16, block_size=4096):
        obj = object.__new__(Ext4Undelete)
        obj.f = io.BytesIO(data)
        obj.block_size = block_size
        obj.s_blocks_count = blocks
        return obj

    def test_rejects_negative_and_non_integer_block_ranges(self):
        r = self.reader(b"\0" * 4096)
        for block, count in ((-1, 1), (0, 0), (0, -1), (True, 1), (0, True)):
            with self.subTest(block=block, count=count), self.assertRaises(ValueError):
                r.read_block(block, count)

    def test_rejects_filesystem_block_range_overrun(self):
        r = self.reader(b"\0" * (16 * 4096), blocks=16)
        with self.assertRaisesRegex(ValueError, "filesystem"):
            r.read_block(15, 2)

    def test_rejects_image_byte_range_overrun(self):
        r = self.reader(b"\0" * (2 * 4096), blocks=16)
        with self.assertRaisesRegex(ValueError, "image"):
            r.read_block(1, 2)

    def test_rejects_truncated_extent_header(self):
        r = self.reader(b"")
        with self.assertRaisesRegex(ValueError, "truncated"):
            r._walk_extents(b"\0" * 11)

    def test_rejects_extent_entry_count_exceeding_capacity(self):
        r = self.reader(b"")
        with self.assertRaisesRegex(ValueError, "entry count"):
            r._walk_extents(extent_header(2, 4) + leaf_extent(0, 1, 1))

    def test_rejects_overlapping_logical_extents(self):
        r = self.reader(b"")
        node = (extent_header(2, 2) + leaf_extent(0, 3, 1) +
                leaf_extent(2, 1, 8))
        with self.assertRaisesRegex(ValueError, "overlapping"):
            r._walk_extents(node)

    def test_rejects_physical_extent_past_filesystem_end(self):
        r = self.reader(b"", blocks=16)
        node = extent_header(1, 1) + leaf_extent(0, 2, 15)
        with self.assertRaisesRegex(ValueError, "physical extent"):
            r._walk_extents(node)

    def test_rejects_cyclic_extent_child_reference(self):
        root = extent_header(1, 1, depth=1) + struct.pack(
            "<IIHH", 0, 1, 0, 0)
        child = extent_header(1, 1, depth=1) + struct.pack(
            "<IIHH", 0, 1, 0, 0)
        image = bytearray(4 * 4096)
        image[4096:4096+len(child)] = child
        r = self.reader(bytes(image), blocks=4)
        with self.assertRaisesRegex(ValueError, "cyclic"):
            r._walk_extents(root)

    def test_rejects_extent_tree_depth_above_ext4_limit(self):
        r = self.reader(b"")
        node = extent_header(0, 4, depth=6).ljust(60, b"\0")
        with self.assertRaisesRegex(ValueError, "depth"):
            r._walk_extents(node)


if __name__ == "__main__":
    unittest.main()
