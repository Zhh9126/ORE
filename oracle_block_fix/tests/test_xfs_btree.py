import struct
import unittest
from pathlib import Path
import test_xfs_formats as fixtures
from test_xfs_formats import image, inode, extent
from linux_recovery.xfs_undelete import XfsInode, _crc32c


class XfsBtreeTests(unittest.TestCase):
    open_image = fixtures.XfsFormatTests.open_image
    def tree(self, version=3, depth=1, unwritten=False, attr_fork=False):
        raw = image(version=version)
        bs = 1024
        core = inode(version=version, bs=bs)
        core[5] = 3
        base = 176 if version == 3 else 100
        core[base:] = bytes(512 - base)
        end = 256 if attr_fork else 512
        if attr_fork:
            core[82] = (end - base) // 8
        struct.pack_into('>HH', core, base, depth, 1)
        capacity = (end - base - 4) // 16
        struct.pack_into('>Q', core, base + 4 + capacity * 8, 20)  # AG1+4
        raw[2 * bs:2 * bs + 512] = core
        header = 72 if version == 3 else 24
        for index in range(depth):
            node = bytearray(bs)
            node[:4] = b'BMA3' if version == 3 else b'BMAP'
            level = depth - index - 1
            struct.pack_into('>HH', node, 4, level, 1)
            struct.pack_into('>QQ', node, 8, (1 << 64) - 1, (1 << 64) - 1)
            if level:
                cap = (bs - header) // 16
                struct.pack_into('>Q', node, header + cap * 8, 21 + index)
            else:
                node[header:header + 16] = extent(0, 19, unwritten=unwritten)
            physical = 14 + index
            if version == 3:
                struct.pack_into('>Q', node, 24, (1 << 4) | (physical - 10))
                node[40:56] = raw[32:48]
                struct.pack_into('>Q', node, 56, 17)
                struct.pack_into('<I', node, 64, 0)
                struct.pack_into('<I', node, 64, _crc32c(node))
            raw[physical * bs:(physical + 1) * bs] = node
        return raw, XfsInode(2 * bs, core)

    def test_v4_v5_and_multiple_levels_scan_and_export(self):
        for version in (2, 3):
            for depth in (1, 2, 3):
                with self.subTest(version=version, depth=depth):
                    raw, _ = self.tree(version, depth)
                    reader, path, out = self.open_image(raw)
                    before = path.read_bytes()
                    results = reader.scan(str(out))
                    hits = [r for r in results if r['recovered']]
                    self.assertEqual(len(hits), 1, results)
                    self.assertEqual(Path(hits[0]['output']).read_bytes(), b'R' * 1024)
                    self.assertEqual(path.read_bytes(), before)

    def test_root_capacity_respects_attribute_fork(self):
        raw, obj = self.tree(attr_fork=True)
        reader, _, _ = self.open_image(raw)
        self.assertEqual(reader.read_file_data(obj), b'R' * 1024)

    def test_unwritten_btree_extent_is_zero(self):
        raw, obj = self.tree(unwritten=True)
        reader, _, _ = self.open_image(raw)
        self.assertEqual(reader.read_file_data(obj), bytes(1024))

    def test_unwritten_prefix_keeps_separator_and_zero_fill(self):
        for depth in (1, 2):
            raw, obj = self.tree(version=2, depth=depth, unwritten=True)
            node = (13 + depth) * 1024
            struct.pack_into(">H", raw, node + 6, 2)
            raw[node + 40:node + 56] = extent(1, 19)
            core = bytearray(obj.raw)
            struct.pack_into(">Q", core, 56, 2048)
            struct.pack_into(">I", core, 76, 2)
            reader, _, _ = self.open_image(raw)
            self.assertEqual(reader.read_file_data(XfsInode(0, core)), bytes(1024) + b"R" * 1024)

    def test_unwritten_leaf_still_checks_separator(self):
        raw, obj = self.tree(version=2, unwritten=True)
        core = bytearray(obj.raw)
        struct.pack_into(">Q", core, 104, 3)
        reader, _, _ = self.open_image(raw)
        with self.assertRaisesRegex(ValueError, "separator"):
            reader.read_file_data(XfsInode(0, core))

    def test_bad_node_rejects_instead_of_exporting_zero_file(self):
        for change in ('magic', 'level', 'count', 'cycle', 'truncated'):
            with self.subTest(change=change):
                raw, obj = self.tree(depth=2)
                first = 14 * 1024
                if change == 'magic':
                    raw[first:first + 4] = b'JUNK'
                if change == 'level':
                    struct.pack_into('>H', raw, first + 4, 0)
                if change == 'count':
                    struct.pack_into('>H', raw, first + 6, 65535)
                if change == 'cycle':
                    capacity = (1024 - 72) // 16
                    struct.pack_into('>Q', raw, first + 72 + capacity * 8, 20)
                if change == 'truncated':
                    with self.assertRaisesRegex(ValueError, "truncated"):
                        self.open_image(raw[:first + 900])
                    continue
                reader, _, _ = self.open_image(raw)
                with self.assertRaises(ValueError):
                    reader.read_file_data(obj)


    def test_v5_bmap_rejects_wrong_physical_block_identity(self):
        raw, obj = self.tree(version=3)
        node = 14 * 1024
        struct.pack_into('>Q', raw, node + 24, (1 << 4) | 5)
        struct.pack_into('<I', raw, node + 64, 0)
        struct.pack_into('<I', raw, node + 64, _crc32c(raw[node:node + 1024]))
        reader, _, _ = self.open_image(raw)
        with self.assertRaisesRegex(ValueError, 'address identity'):
            reader.read_file_data(obj)

    def test_v5_bmap_rejects_uuid_mismatch(self):
        raw, obj = self.tree(version=3)
        raw[14 * 1024 + 40] ^= 0x01
        struct.pack_into('<I', raw, 14 * 1024 + 64, 0)
        struct.pack_into('<I', raw, 14 * 1024 + 64, _crc32c(raw[14 * 1024:15 * 1024]))
        reader, _, _ = self.open_image(raw)
        with self.assertRaisesRegex(ValueError, 'UUID'):
            reader.read_file_data(obj)

    def test_v5_bmap_rejects_wrong_owner_inode(self):
        raw, obj = self.tree(version=3)
        struct.pack_into('>Q', raw, 14 * 1024 + 56, 18)
        struct.pack_into('<I', raw, 14 * 1024 + 64, 0)
        struct.pack_into('<I', raw, 14 * 1024 + 64, _crc32c(raw[14 * 1024:15 * 1024]))
        reader, _, _ = self.open_image(raw)
        with self.assertRaisesRegex(ValueError, 'owner inode'):
            reader.read_file_data(obj)


    def test_crc32c_known_vector(self):
        self.assertEqual(_crc32c(b'123456789'), 0xE3069283)

    def test_v5_bmap_rejects_crc_corruption(self):
        raw, obj = self.tree(version=3)
        raw[14 * 1024 + 100] ^= 0x80
        reader, _, _ = self.open_image(raw)
        with self.assertRaisesRegex(ValueError, 'CRC32C'):
            reader.read_file_data(obj)


    def test_v5_bmap_rejects_broken_sibling_boundary(self):
        raw, obj = self.tree(version=3)
        node = 14 * 1024
        struct.pack_into('>Q', raw, node + 16, (1 << 4) | 6)
        struct.pack_into('<I', raw, node + 64, 0)
        struct.pack_into('<I', raw, node + 64, _crc32c(raw[node:node + 1024]))
        reader, _, _ = self.open_image(raw)
        with self.assertRaisesRegex(ValueError, 'sibling links'):
            reader.read_file_data(obj)


    def multi_leaf_tree(self):
        raw, obj = self.tree(version=3, depth=2)
        bs = 1024
        root = 14 * bs
        first = 15 * bs
        second = 16 * bs
        capacity = (bs - 72) // 16
        struct.pack_into('>H', raw, root + 6, 2)
        struct.pack_into('>QQ', raw, root + 72, 0, 1)
        struct.pack_into('>QQ', raw, root + 72 + capacity * 8, 21, 22)
        struct.pack_into('>Q', raw, first + 16, 22)
        raw[first + 72:first + 88] = extent(0, 19)
        leaf = bytearray(bs)
        leaf[:4] = b'BMA3'
        struct.pack_into('>HHQQ', leaf, 4, 0, 1, 21, (1 << 64) - 1)
        struct.pack_into('>Q', leaf, 24, 22)
        leaf[40:56] = raw[32:48]
        struct.pack_into('>Q', leaf, 56, 17)
        leaf[72:88] = extent(1, 23)
        raw[second:second + bs] = leaf
        for offset in (root, first, second):
            struct.pack_into('<I', raw, offset + 64, 0)
            struct.pack_into('<I', raw, offset + 64, _crc32c(raw[offset:offset + bs]))
        raw[17 * bs:18 * bs] = b'R' * bs
        obj.size = 2 * bs
        obj.nextents = 2
        return raw, obj

    def test_reconstructs_bmap_extents_across_multiple_leaf_nodes(self):
        raw, obj = self.multi_leaf_tree()
        reader, _, _ = self.open_image(raw)
        self.assertEqual(reader.read_file_data(obj), b'R' * 2048)

    def test_rejects_broken_sibling_chain_across_bmap_leaves(self):
        raw, obj = self.multi_leaf_tree()
        first = 15 * 1024
        struct.pack_into('>Q', raw, first + 16, (1 << 64) - 1)
        struct.pack_into('<I', raw, first + 64, 0)
        struct.pack_into('<I', raw, first + 64, _crc32c(raw[first:first + 1024]))
        reader, _, _ = self.open_image(raw)
        with self.assertRaisesRegex(ValueError, 'sibling links'):
            reader.read_file_data(obj)
