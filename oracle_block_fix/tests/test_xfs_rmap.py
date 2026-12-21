import struct
import unittest

from linux_recovery.xfs_undelete import _crc32c
from linux_recovery.xfs_rmap import (
    RMAP_MAGIC, NULL_AGBLOCK, RmapError, walk_rmap_tree,
)

UUID = bytes.fromhex("00112233445566778899aabbccddeeff")
BLOCK_SIZE = 512


def seal(raw):
    raw[52:56] = bytes(4)
    struct.pack_into("<I", raw, 52, _crc32c(bytes(raw)))
    return bytes(raw)


def rmap_leaf(blockno=5, agno=0, records=((10, 3, 42, 0),),
              left=NULL_AGBLOCK, right=NULL_AGBLOCK):
    raw = bytearray(BLOCK_SIZE)
    raw[:4] = RMAP_MAGIC
    struct.pack_into(">HHII", raw, 4, 0, len(records), left, right)
    struct.pack_into(">QQ", raw, 16, blockno, 0)
    raw[32:48] = UUID
    struct.pack_into(">I", raw, 48, agno)
    for index, record in enumerate(records):
        struct.pack_into(">IIQQ", raw, 56 + index * 24, *record)
    return seal(raw)



def rmap_node(blockno=4, agno=0, child=5, key=(10, 42, 0)):
    raw = bytearray(BLOCK_SIZE)
    raw[:4] = RMAP_MAGIC
    struct.pack_into(">HHII", raw, 4, 1, 1, NULL_AGBLOCK, NULL_AGBLOCK)
    struct.pack_into(">QQ", raw, 16, blockno, 0)
    raw[32:48] = UUID
    struct.pack_into(">I", raw, 48, agno)
    capacity = (BLOCK_SIZE - 56) // 44
    struct.pack_into(">IQQ", raw, 56, *key)
    high_offset = 56 + capacity * 20
    struct.pack_into(">IQQ", raw, high_offset, *key)
    pointer_base = 56 + capacity * 40
    struct.pack_into(">I", raw, pointer_base, child)
    return seal(raw)


class XfsRmapTests(unittest.TestCase):
    def test_walks_and_decodes_inode_owner_ranges(self):
        leaf = rmap_leaf(records=((10, 3, 42, 0), (10, 3, 43, 0)))
        result = walk_rmap_tree(
            lambda agno, block: leaf, root=5, levels=1, agno=0,
            ag_length=100, block_size=BLOCK_SIZE, expected_uuid=UUID)
        self.assertEqual([item["owner"] for item in result], [42, 43])
        self.assertEqual(result[0]["startblock"], 10)
        self.assertEqual(result[0]["blockcount"], 3)

    def test_decodes_unwritten_and_attribute_fork_offset_flags(self):
        offset = (1 << 61) | (1 << 63) | 17
        leaf = rmap_leaf(records=((20, 2, 99, offset),))
        result = walk_rmap_tree(
            lambda agno, block: leaf, root=5, levels=1, agno=0,
            ag_length=100, block_size=BLOCK_SIZE, expected_uuid=UUID)
        self.assertEqual(result[0]["flags"], (1 << 61) | (1 << 63))
        self.assertEqual(result[0]["logical_offset"], 17)

    def test_identifies_special_cow_allocation_owner(self):
        cow_owner = (1 << 64) - 9
        leaf = rmap_leaf(records=((30, 2, cow_owner, 0),))
        result = walk_rmap_tree(
            lambda agno, block: leaf, root=5, levels=1, agno=0,
            ag_length=100, block_size=BLOCK_SIZE, expected_uuid=UUID)
        self.assertTrue(result[0]['cow_owner'])
    def test_rejects_corrupt_rmap_checksum(self):
        leaf = bytearray(rmap_leaf())
        leaf[100] ^= 1
        with self.assertRaisesRegex(RmapError, "CRC32C"):
            walk_rmap_tree(lambda agno, block: bytes(leaf), root=5, levels=1,
                           agno=0, ag_length=100, block_size=BLOCK_SIZE,
                           expected_uuid=UUID)

    def test_rejects_out_of_range_physical_extent(self):
        leaf = rmap_leaf(records=((99, 2, 42, 0),))
        with self.assertRaisesRegex(RmapError, "out-of-range"):
            walk_rmap_tree(lambda agno, block: leaf, root=5, levels=1,
                           agno=0, ag_length=100, block_size=BLOCK_SIZE,
                           expected_uuid=UUID)


    def test_walks_internal_node_with_low_and_high_keys(self):
        leaf = rmap_leaf(records=((10, 3, 42, 0),))
        node = rmap_node()
        blocks = {4: node, 5: leaf}
        result = walk_rmap_tree(
            lambda agno, block: blocks[block], root=4, levels=2, agno=0,
            ag_length=100, block_size=BLOCK_SIZE, expected_uuid=UUID)
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]['owner'], 42)

    def test_rejects_nonzero_reserved_rmap_offset_bits(self):
        leaf = rmap_leaf(records=((10, 3, 42, (1 << 60) | 0),))
        with self.assertRaisesRegex(RmapError, 'invalid, unordered'):
            walk_rmap_tree(lambda agno, block: leaf, root=5, levels=1,
                           agno=0, ag_length=100, block_size=BLOCK_SIZE,
                           expected_uuid=UUID)


if __name__ == "__main__":
    unittest.main()
