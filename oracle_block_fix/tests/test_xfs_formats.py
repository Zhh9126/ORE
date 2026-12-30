"""Independent XFS inode/extent fixtures based on kernel xfs_format.h."""
import hashlib
import struct
import tempfile
import unittest
from pathlib import Path
from linux_recovery.xfs_undelete import (XfsInode, XfsUndelete, validate_inode_candidate)


def extent(logical, block, count=1, unwritten=False):
    # XFS packed bmbt_rec, with AG-encoded startblock.
    return struct.pack('>QQ', (int(unwritten) << 63) | (logical << 9) | (block >> 43),
                       ((block & ((1 << 43) - 1)) << 21) | count)


def inode(version=3, unwritten=False, large=False, bs=1024, inode_size=512):
    raw = bytearray(inode_size)
    struct.pack_into('>HHBB', raw, 0, 0x494e, 0x8180, version, 2)
    struct.pack_into('>I', raw, 16, 1)
    struct.pack_into('>Q', raw, 56, bs)
    struct.pack_into('>I', raw, 76, 1)  # independent literal offsets
    struct.pack_into('>H', raw, 80, 2)  # attribute count must not become nextents
    if version == 3:
        struct.pack_into('>Q', raw, 152, 17)
        if large:
            struct.pack_into('>Q', raw, 120, 1 << 4)
            struct.pack_into('>Q', raw, 24, 1)
            struct.pack_into('>I', raw, 76, 99)  # attr counter with NREXT64
    base = 176 if version == 3 else 100
    raw[base:base + 16] = extent(0, (1 << 4) | 3, unwritten=unwritten)
    return raw


def image(bs=1024, version=3, unwritten=False, large=False, inode_size=512):
    raw = bytearray(30 * bs)
    struct.pack_into('>IIQ', raw, 0, 0x58465342, bs, 30)
    struct.pack_into('>II', raw, 84, 10, 3)  # AG lengths are not powers of 2
    struct.pack_into('>HHHH', raw, 100, 5 if version == 3 else 4, 512, inode_size, bs // inode_size)
    raw[124] = 4
    raw[2 * bs:2 * bs + inode_size] = inode(version, unwritten, large, bs, inode_size)
    raw[13 * bs:14 * bs] = b'R' * bs  # correct AG1+3 linear location
    raw[19 * bs:20 * bs] = b'X' * bs  # wrong unconverted location
    return raw


class XfsFormatTests(unittest.TestCase):
    def open_image(self, raw):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name) / 'xfs.img'
        path.write_bytes(raw)
        reader = XfsUndelete(str(path))
        self.addCleanup(reader.close)
        return reader, path, Path(tmp.name) / 'out'

    def test_inode_versions_extent_fields_and_large_counts(self):
        for version, large in ((2, False), (3, False), (3, True)):
            with self.subTest(version=version, large=large):
                obj = XfsInode(0, inode(version, large=large))
                self.assertEqual(obj.nextents, 1)
                self.assertEqual(obj.forkoff, 0)

    def test_full_scan_export_content_and_source_unchanged(self):
        for bs in (1024, 4096, 65536):
            for version, large in ((2, False), (3, False), (3, True)):
                with self.subTest(bs=bs, version=version, large=large):
                    reader, path, out = self.open_image(image(bs, version, large=large))
                    before = hashlib.sha256(path.read_bytes()).digest()
                    results = reader.scan(str(out))
                    recovered = [r for r in results if r['recovered']]
                    self.assertEqual(len(recovered), 1, results)
                    self.assertEqual(Path(recovered[0]['output']).read_bytes(), b'R' * bs)
                    self.assertEqual(hashlib.sha256(path.read_bytes()).digest(), before)

    def test_unwritten_extent_is_zero_filled(self):
        reader, _, _ = self.open_image(image(unwritten=True))
        self.assertEqual(reader.read_file_data(XfsInode(0, inode(unwritten=True))), bytes(1024))

    def test_fork_boundary_rejects_attribute_bytes(self):
        reader, _, _ = self.open_image(image())
        raw = inode()
        raw[82] = 2  # 16 bytes relative to literal area, one record fits
        struct.pack_into('>I', raw, 76, 2)
        with self.assertRaisesRegex(ValueError, 'data fork'):
            reader.read_file_data(XfsInode(0, raw))

    def test_relative_fork_offset_accepts_one_extent(self):
        for version in (2, 3):
            with self.subTest(version=version):
                reader, _, _ = self.open_image(image(version=version))
                raw = inode(version=version)
                raw[82] = 2
                self.assertEqual(reader.read_file_data(XfsInode(0, raw)), b'R' * 1024)

    def test_extent_address_bounds(self):
        reader, _, _ = self.open_image(image())
        for block, count in ((3 << 4, 1), ((1 << 4) | 11, 1), ((1 << 4) | 9, 2)):
            with self.subTest(block=block, count=count), self.assertRaises(ValueError):
                reader._physical_block(block, count)

    def test_internal_log_address_and_containing_overlap(self):
        raw = image()
        struct.pack_into('>Q', raw, 48, (1 << 4) | 3)
        struct.pack_into('>I', raw, 96, 1)
        reader, _, _ = self.open_image(raw)
        self.assertEqual(reader.log_first, 13)
        self.assertTrue(reader._in_log_region(12, 3))
        with self.assertRaisesRegex(ValueError, 'log'):
            reader.read_file_data(XfsInode(0, inode()))

    def test_short_read_cannot_report_success(self):
        with self.assertRaisesRegex(ValueError, 'truncated'):
            self.open_image(image()[:13 * 1024 + 10])
        reader, path, _ = self.open_image(image())
        with path.open("r+b") as stream:
            stream.truncate(13 * 1024 + 10)
        with self.assertRaisesRegex(ValueError, 'truncated'):
            reader.read_file_data(XfsInode(0, inode()))

    def test_realtime_file_requires_its_device(self):
        reader, _, _ = self.open_image(image())
        raw = inode()
        struct.pack_into('>H', raw, 90, 1)
        with self.assertRaisesRegex(ValueError, 'realtime'):
            reader.read_file_data(XfsInode(0, raw))


class XfsBoundedIoTests(unittest.TestCase):
    def test_reject_invalid_block_and_byte_read_ranges(self):
        reader, _, _ = XfsFormatTests().open_image(image())
        for block, count in ((-1, 1), (0, 0), (True, 1), (0, True),
                             (30, 1), (29, 2)):
            with self.subTest(block=block, count=count), self.assertRaises(ValueError):
                reader.read_block(block, count)
        for off, size in ((-1, 1), (0, -1), (True, 1),
                          (reader.image_size, 1),
                          (reader.image_size + 1, 0)):
            with self.subTest(off=off, size=size), self.assertRaises(ValueError):
                reader.read_bytes(off, size)

    def test_read_block_returns_exact_full_block(self):
        reader, _, _ = XfsFormatTests().open_image(image())
        self.assertEqual(len(reader.read_block(13)), reader.block_size)
        with self.assertRaisesRegex(ValueError, "outside"):
            reader.read_block(reader.sb_dblocks, 1)

    def test_physical_block_rejects_invalid_numeric_types(self):
        reader, _, _ = XfsFormatTests().open_image(image())
        for block, count in ((True, 1), (-1, 1), (1, False), (1, 0),
                             (1.5, 1)):
            with self.subTest(block=block, count=count), self.assertRaises(ValueError):
                reader._physical_block(block, count)

    def test_superblock_rejects_invalid_block_geometry(self):
        for offset, value, fmt in ((4, 1000, ">I"), (4, 131072, ">I"),
                                   (8, 0, ">Q"), (84, 0, ">I")):
            raw = image()
            struct.pack_into(fmt, raw, offset, value)
            with self.subTest(offset=offset, value=value):
                tmp = tempfile.TemporaryDirectory()
                path = Path(tmp.name) / "bad.img"
                path.write_bytes(raw)
                with self.assertRaises(ValueError):
                    XfsUndelete(str(path))
                tmp.cleanup()

    def test_source_truncation_rejected_at_open(self):
        raw = image()[:-1]
        tmp = tempfile.TemporaryDirectory()
        path = Path(tmp.name) / "truncated.img"
        path.write_bytes(raw)
        with self.assertRaisesRegex(ValueError, "truncated XFS image"):
            XfsUndelete(str(path))
        tmp.cleanup()

    def test_logical_extent_overlap_rejected(self):
        reader, _, _ = XfsFormatTests().open_image(image())
        raw = inode()
        raw[176:208] = extent(0, (1 << 4) | 3) + extent(0, (1 << 4) | 4)
        struct.pack_into(">I", raw, 76, 2)
        with self.assertRaisesRegex(ValueError, "overlapping"):
            reader.read_file_data(XfsInode(0, raw))

    def test_extent_logical_overflow_rejected(self):
        reader, _, _ = XfsFormatTests().open_image(image())
        raw = inode()
        raw[176:192] = extent((1 << 54) - 1, (1 << 4) | 3, count=2)
        with self.assertRaisesRegex(ValueError, "logical extent"):
            reader.read_file_data(XfsInode(0, raw))


class XfsInodeCandidateValidationTests(unittest.TestCase):
    def test_accepts_supported_v2_and_v3_extent_inodes(self):
        for version in (2, 3):
            raw = inode(version=version)
            validate_inode_candidate(raw, len(raw))

    def test_rejects_bad_magic_and_version(self):
        raw = inode()
        raw[:2] = b"NO"
        with self.assertRaisesRegex(ValueError, "magic"):
            validate_inode_candidate(raw, len(raw))
        raw = inode()
        raw[4] = 4
        with self.assertRaisesRegex(ValueError, "version"):
            validate_inode_candidate(raw, len(raw))

    def test_rejects_unknown_fork_format(self):
        raw = inode()
        raw[5] = 9
        with self.assertRaisesRegex(ValueError, "fork format"):
            validate_inode_candidate(raw, len(raw))

    def test_rejects_attribute_fork_offset_outside_inode(self):
        raw = inode()
        raw[82] = 255
        with self.assertRaisesRegex(ValueError, "attribute fork"):
            validate_inode_candidate(raw, len(raw))

    def test_rejects_extent_count_past_data_fork(self):
        raw = inode()
        raw[82] = 2
        struct.pack_into(">I", raw, 76, 2)
        with self.assertRaisesRegex(ValueError, "extent count"):
            validate_inode_candidate(raw, len(raw))

    def test_rejects_local_payload_larger_than_inline_fork(self):
        raw = inode()
        raw[5] = 1
        struct.pack_into(">Q", raw, 56, 400)
        with self.assertRaisesRegex(ValueError, "local data"):
            validate_inode_candidate(raw, len(raw))

    def test_rejects_invalid_btree_root_geometry(self):
        raw = inode()
        raw[5] = 3
        struct.pack_into(">HH", raw, 176, 0, 1)
        with self.assertRaisesRegex(ValueError, "B-tree"):
            validate_inode_candidate(raw, len(raw))

    def test_rejects_link_count_and_size_limit_corruption(self):
        raw = inode()
        struct.pack_into(">I", raw, 16, 0)
        with self.assertRaisesRegex(ValueError, "link count"):
            validate_inode_candidate(raw, len(raw))
        raw = inode()
        struct.pack_into(">Q", raw, 56, 1025)
        with self.assertRaisesRegex(ValueError, "size limit"):
            validate_inode_candidate(raw, len(raw), max_size=1024)

    def test_rejects_truncated_or_wrong_declared_inode_size(self):
        raw = inode()
        with self.assertRaisesRegex(ValueError, "inode buffer"):
            validate_inode_candidate(raw[:-1], len(raw))
        with self.assertRaisesRegex(ValueError, "inode buffer"):
            validate_inode_candidate(raw, 256)


class XfsExtendedInodeSizeTests(unittest.TestCase):
    def test_candidate_accepts_1024_and_2048_byte_v5_inodes(self):
        for size in (1024, 2048):
            with self.subTest(inode_size=size):
                raw = inode(bs=4096, inode_size=size)
                validate_inode_candidate(raw, size)
    def test_candidate_rejects_unsupported_inode_size(self):
        raw = inode(bs=4096, inode_size=1024)
        with self.assertRaisesRegex(ValueError, "inode buffer"):
            validate_inode_candidate(raw, 768)
    def test_v5_superblock_accepts_extended_inode_sizes(self):
        for size in (1024, 2048):
            with self.subTest(inode_size=size):
                reader, _, _ = XfsFormatTests().open_image(image(bs=4096, inode_size=size))
                self.assertEqual(reader.sb_inodesize, size)
    def test_v4_superblock_accepts_extended_inode_sizes(self):
        for size in (1024, 2048):
            with self.subTest(inode_size=size):
                reader, _, _ = XfsFormatTests().open_image(
                    image(bs=4096, version=2, inode_size=size))
                self.assertEqual(reader.sb_inodesize, size)

    def test_v5_superblock_rejects_256_byte_inodes(self):
        raw = image(bs=4096, inode_size=256)
        tmp = tempfile.TemporaryDirectory()
        path = Path(tmp.name) / "v5-small-inode.img"
        path.write_bytes(raw)
        with self.assertRaisesRegex(ValueError, "v5 inode size"):
            XfsUndelete(str(path))
        tmp.cleanup()

    def test_superblock_rejects_inode_larger_than_half_block(self):
        raw = image(bs=2048, inode_size=2048)
        tmp = tempfile.TemporaryDirectory()
        path = Path(tmp.name) / "inode-too-large.img"
        path.write_bytes(raw)
        with self.assertRaisesRegex(ValueError, "inode size"):
            XfsUndelete(str(path))
        tmp.cleanup()
    def test_superblock_rejects_inopblock_mismatch(self):
        raw = image(bs=4096, inode_size=1024)
        struct.pack_into(">H", raw, 106, 2)
        tmp = tempfile.TemporaryDirectory()
        path = Path(tmp.name) / "bad-inopblock.img"
        path.write_bytes(raw)
        with self.assertRaisesRegex(ValueError, "inode size"):
            XfsUndelete(str(path))
        tmp.cleanup()
    def test_scan_exports_files_with_1024_and_2048_byte_inodes(self):
        for size in (1024, 2048):
            with self.subTest(inode_size=size):
                reader, _, out = XfsFormatTests().open_image(image(bs=4096, inode_size=size))
                results = reader.scan(str(out))
                hits = [item for item in results if item["recovered"]]
                self.assertEqual(len(hits), 1, results)
                self.assertEqual(Path(hits[0]["output"]).read_bytes(), b"R" * 4096)
    def test_extended_inode_attribute_fork_boundary(self):
        raw = inode(bs=4096, inode_size=2048)
        raw[82] = 2
        struct.pack_into(">I", raw, 76, 2)
        with self.assertRaisesRegex(ValueError, "inline data fork"):
            validate_inode_candidate(raw, 2048)
    def test_extended_inode_local_payload_bounds(self):
        raw = inode(bs=4096, inode_size=1024)
        raw[5] = 1
        struct.pack_into(">Q", raw, 56, 800)
        validate_inode_candidate(raw, 1024)
    def test_extended_inode_btree_root_capacity(self):
        raw = inode(bs=4096, inode_size=2048)
        raw[5] = 3
        struct.pack_into(">HH", raw, 176, 1, 1)
        validate_inode_candidate(raw, 2048)
