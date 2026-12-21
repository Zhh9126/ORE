import struct
import unittest

from linux_recovery.xfs_undelete import _crc32c
from linux_recovery.xfs_refcount import (
    AGF_MAGIC, REFCOUNT_MAGIC, NULL_AGBLOCK, parse_agf, walk_refcount_tree,
    RefcountError,
)


UUID = bytes.fromhex("00112233445566778899aabbccddeeff")
BLOCK_SIZE = 512


def seal(raw, offset):
    raw[offset:offset + 4] = bytes(4)
    struct.pack_into("<I", raw, offset, _crc32c(bytes(raw)))
    return bytes(raw)


def agf(root=5, levels=1, agno=0, length=100):
    raw = bytearray(512)
    struct.pack_into(">I", raw, 0, AGF_MAGIC)
    struct.pack_into(">III", raw, 4, 1, agno, length)
    raw[64:80] = UUID
    struct.pack_into(">II", raw, 88, root, levels)
    return seal(raw, 216)


def refcount_leaf(blockno=5, agno=0, records=((10, 3, 2),), left=NULL_AGBLOCK,
                  right=NULL_AGBLOCK):
    raw = bytearray(BLOCK_SIZE)
    raw[:4] = REFCOUNT_MAGIC
    struct.pack_into(">HHII", raw, 4, 0, len(records), left, right)
    struct.pack_into(">QQ", raw, 16, blockno, 0)
    raw[32:48] = UUID
    struct.pack_into(">I", raw, 48, agno)
    for index, record in enumerate(records):
        struct.pack_into(">III", raw, 56 + index * 12, *record)
    return seal(raw, 52)


def refcount_node(blockno=4, agno=0, child=5, key=10):
    raw = bytearray(BLOCK_SIZE)
    raw[:4] = REFCOUNT_MAGIC
    struct.pack_into(">HHII", raw, 4, 1, 1, NULL_AGBLOCK, NULL_AGBLOCK)
    struct.pack_into(">QQ", raw, 16, blockno, 0)
    raw[32:48] = UUID
    struct.pack_into(">I", raw, 48, agno)
    capacity = (BLOCK_SIZE - 56) // 8
    struct.pack_into(">I", raw, 56, key)
    struct.pack_into(">I", raw, 56 + capacity * 4, child)
    return seal(raw, 52)

def refcount_node_multi(blockno=4, agno=0, children=((5, 10), (6, 30))):
    raw = bytearray(BLOCK_SIZE)
    raw[:4] = REFCOUNT_MAGIC
    struct.pack_into('>HHII', raw, 4, 1, len(children), NULL_AGBLOCK, NULL_AGBLOCK)
    struct.pack_into('>QQ', raw, 16, blockno, 0)
    raw[32:48] = UUID
    struct.pack_into('>I', raw, 48, agno)
    capacity = (BLOCK_SIZE - 56) // 8
    for index, (child, key) in enumerate(children):
        struct.pack_into('>I', raw, 56 + index * 4, key)
        struct.pack_into('>I', raw, 56 + capacity * 4 + index * 4, child)
    return seal(raw, 52)

class XfsRefcountTests(unittest.TestCase):
    def test_agf_exposes_rmap_root_and_32_bit_level(self):
        raw = bytearray(512)
        struct.pack_into('>I', raw, 0, AGF_MAGIC)
        struct.pack_into('>III', raw, 4, 1, 0, 100)
        raw[64:80] = UUID
        struct.pack_into('>II', raw, 88, 5, 1)
        struct.pack_into('>II', raw, 24, 7, 0)
        struct.pack_into('>I', raw, 32, 2)
        parsed = parse_agf(seal(raw, 216), agno=0, expected_uuid=UUID,
                           sector_size=512, expected_length=100)
        self.assertEqual(parsed['rmap_root'], 7)
        self.assertEqual(parsed['rmap_levels'], 2)

    def test_    def test_agf_identity_crc_and_root(self):
        result = parse_agf(agf(), agno=0, expected_uuid=UUID,
                           sector_size=512, expected_length=100)
        self.assertEqual((result["root"], result["levels"]), (5, 1))

    def test_agf_crc_or_uuid_mismatch_rejected(self):
        raw = bytearray(agf())
        raw[100] ^= 1
        with self.assertRaisesRegex(RefcountError, "CRC32C"):
            parse_agf(raw, agno=0, expected_uuid=UUID, sector_size=512)
        with self.assertRaisesRegex(RefcountError, "UUID"):
            parse_agf(agf(), agno=0, expected_uuid=bytes(16), sector_size=512)

    def test_walks_leaf_and_decodes_shared_and_cow_extents(self):
        leaf = refcount_leaf(records=((10, 3, 2), (0x80000000 | 30, 2, 1)))
        result = walk_refcount_tree(
            lambda agno, block: leaf, root=5, levels=1, agno=0,
            ag_length=100, block_size=BLOCK_SIZE, expected_uuid=UUID)
        self.assertEqual(result[0]["refcount"], 2)
        self.assertFalse(result[0]["cow_staging"])
        self.assertTrue(result[1]["cow_staging"])
        self.assertEqual(result[1]["startblock"], 30)

    def test_walks_internal_node_and_child_separator(self):
        node = refcount_node()
        leaf = refcount_leaf()
        blocks = {4: node, 5: leaf}
        result = walk_refcount_tree(
            lambda agno, block: blocks[block], root=4, levels=2, agno=0,
            ag_length=100, block_size=BLOCK_SIZE, expected_uuid=UUID)
        self.assertEqual(result[0]["startblock"], 10)

    def test_rejects_bad_crc_owner_and_separator(self):
        leaf = bytearray(refcount_leaf())
        leaf[100] ^= 1
        with self.assertRaisesRegex(RefcountError, "CRC32C"):
            walk_refcount_tree(lambda *_: bytes(leaf), root=5, levels=1, agno=0,
                               ag_length=100, block_size=BLOCK_SIZE, expected_uuid=UUID)
        bad_owner = bytearray(refcount_leaf())
        struct.pack_into(">I", bad_owner, 48, 1)
        bad_owner = seal(bad_owner, 52)
        with self.assertRaisesRegex(RefcountError, "owner"):
            walk_refcount_tree(lambda *_: bytes(bad_owner), root=5, levels=1, agno=0,
                               ag_length=100, block_size=BLOCK_SIZE, expected_uuid=UUID)
        node = refcount_node(key=11)
        blocks = {4: node, 5: refcount_leaf()}
        with self.assertRaisesRegex(RefcountError, "separator"):
            walk_refcount_tree(lambda agno, block: blocks[block], root=4, levels=2,
                               agno=0, ag_length=100, block_size=BLOCK_SIZE,
                               expected_uuid=UUID)


    def test_maps_inode_physical_extents_to_verified_shared_ranges(self):
        from linux_recovery.xfs_undelete import XfsUndelete
        reader = XfsUndelete.__new__(XfsUndelete)
        reader.sb_agblklog = 5
        reader.inode_extents = lambda ino: [(0, (1 << 5) | 12, 8)]
        inventory = {"enabled": True, "verified": True, "records": [
            {"agno": 1, "startblock": 10, "blockcount": 4, "refcount": 2, "cow_staging": False},
            {"agno": 1, "startblock": 20, "blockcount": 2, "refcount": 1, "cow_staging": True},
        ]}
        shared = reader.shared_extent_ranges(object(), inventory)
        self.assertEqual(shared, [{"logical_block": 0, "agno": 1,
                                   "startblock": 12, "blockcount": 2,
                                   "refcount": 2}])

    def test_does_not_use_partial_refcount_inventory(self):
        from linux_recovery.xfs_undelete import XfsUndelete
        reader = XfsUndelete.__new__(XfsUndelete)
        reader.sb_agblklog = 5
        reader.inode_extents = lambda ino: [(0, (1 << 5) | 12, 8)]
        inventory = {"enabled": True, "verified": False, "records": [
            {"agno": 1, "startblock": 10, "blockcount": 4, "refcount": 2, "cow_staging": False}]}
        self.assertEqual(reader.shared_extent_ranges(object(), inventory), [])


    def test_walks_multiple_leaf_nodes_and_validates_sibling_chain(self):
        node = refcount_node_multi()
        first = refcount_leaf(records=((10, 3, 2),), right=6)
        second = refcount_leaf(blockno=6, records=((30, 2, 3),), left=5)
        blocks = {4: node, 5: first, 6: second}
        result = walk_refcount_tree(
            lambda agno, block: blocks[block], root=4, levels=2, agno=0,
            ag_length=100, block_size=BLOCK_SIZE, expected_uuid=UUID)
        self.assertEqual([item['startblock'] for item in result], [10, 30])

    def test_rejects_broken_refcount_leaf_sibling_chain(self):
        node = refcount_node_multi()
        first = refcount_leaf(records=((10, 3, 2),), right=NULL_AGBLOCK)
        second = refcount_leaf(blockno=6, records=((30, 2, 3),), left=5)
        blocks = {4: node, 5: first, 6: second}
        with self.assertRaisesRegex(RefcountError, 'sibling chain'):
            walk_refcount_tree(lambda agno, block: blocks[block], root=4,
                               levels=2, agno=0, ag_length=100,
                               block_size=BLOCK_SIZE, expected_uuid=UUID)


    def test_validates_encoded_fsblock_for_nonzero_allocation_group(self):
        leaf = refcount_leaf(blockno=(1 << 5) | 5, agno=1)
        result = walk_refcount_tree(
            lambda agno, block: leaf, root=5, levels=1, agno=1,
            ag_length=100, block_size=BLOCK_SIZE, expected_uuid=UUID, agblklog=5)
        self.assertEqual(result[0]['agno'], 1)


    def test_scans_all_ag_refcount_metadata_through_xfs_reader(self):
        from linux_recovery.xfs_undelete import XfsUndelete
        reader = XfsUndelete.__new__(XfsUndelete)
        reader.reflink_enabled = True
        reader.sb_agcount = 1
        reader.sb_agblocks = 100
        reader.sb_dblocks = 100
        reader.block_size = BLOCK_SIZE
        reader.sb_sectsize = 512
        reader.sb_uuid = UUID
        reader.sb_agblklog = 7
        reader.read_bytes = lambda offset, length: agf()
        reader._physical_block = lambda fsblock: fsblock
        reader.read_block = lambda block: refcount_leaf()
        inventory = reader.scan_refcount_btrees()
        self.assertTrue(inventory['verified'], inventory)
        self.assertEqual(inventory['allocation_groups_checked'], 1)
        self.assertEqual(inventory['records'][0]['refcount'], 2)

    def test_ag_corruption_marks_full_inventory_unverified(self):
        from linux_recovery.xfs_undelete import XfsUndelete
        reader = XfsUndelete.__new__(XfsUndelete)
        reader.reflink_enabled = True
        reader.sb_agcount = 1
        reader.sb_agblocks = 100
        reader.sb_dblocks = 100
        reader.block_size = BLOCK_SIZE
        reader.sb_sectsize = 512
        reader.sb_uuid = UUID
        reader.sb_agblklog = 7
        bad_agf = bytearray(agf())
        bad_agf[100] ^= 1
        reader.read_bytes = lambda offset, length: bytes(bad_agf)
        inventory = reader.scan_refcount_btrees()
        self.assertFalse(inventory['verified'])
        self.assertIn('CRC32C', inventory['errors'][0]['reason'])


if __name__ == "__main__":
    unittest.main()
