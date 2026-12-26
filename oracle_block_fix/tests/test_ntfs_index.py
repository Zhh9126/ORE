import struct
import unittest

from windows_recovery.ntfs_index import (
    NtfsIndexError, reconstruct_directory_index,
)


def filename_key(name, parent=5):
    encoded = name.encode("utf-16-le")
    raw = bytearray(66 + len(encoded))
    struct.pack_into("<Q", raw, 0, parent | (1 << 48))
    raw[64] = len(name)
    raw[65] = 1
    raw[66:] = encoded
    return bytes(raw)


def index_entry(name, *, child_vcn=None, file_record=10):
    key = filename_key(name)
    flags = 1 if child_vcn is not None else 0
    length = (16 + len(key) + (8 if child_vcn is not None else 0) + 7) & ~7
    raw = bytearray(length)
    struct.pack_into("<QHHHH", raw, 0, file_record | (2 << 48), length, len(key), flags, 0)
    raw[16:16 + len(key)] = key
    if child_vcn is not None:
        struct.pack_into("<Q", raw, length - 8, child_vcn)
    return bytes(raw)


def last_entry(child_vcn=None):
    length = 24 if child_vcn is not None else 16
    raw = bytearray(length)
    struct.pack_into("<QHHHH", raw, 0, 0, length, 0, 2 | (1 if child_vcn is not None else 0), 0)
    if child_vcn is not None:
        struct.pack_into("<Q", raw, length - 8, child_vcn)
    return bytes(raw)


def index_root(entries, clusters_per_record=1):
    node = b"".join(entries)
    raw = bytearray(32 + len(node))
    struct.pack_into("<III", raw, 0, 0x30, 1, 1024)
    raw[12] = clusters_per_record & 0xFF
    struct.pack_into("<III", raw, 16, 16, 16 + len(node), 16 + len(node))
    raw[32:] = node
    return bytes(raw)


def indx_block(vcn, entries):
    raw = bytearray(1024)
    raw[:4] = b"INDX"
    struct.pack_into("<HHQ", raw, 4, 40, 3, 0)
    struct.pack_into("<Q", raw, 16, vcn)
    node = b"".join(entries)
    struct.pack_into("<III", raw, 24, 24, 16 + len(node), 16 + len(node))
    raw[48:48 + len(node)] = node
    sequence = b"\xaa\xbb"
    raw[40:42] = sequence
    raw[42:44] = b"\x01\x02"
    raw[44:46] = b"\x03\x04"
    for end in (512, 1024):
        raw[end - 2:end] = sequence
    return bytes(raw)


class NtfsDirectoryIndexTests(unittest.TestCase):
    def test_reconstructs_resident_index_root_leaf(self):
        root = index_root([index_entry("alpha"), last_entry()])
        result = reconstruct_directory_index(
            root, index_record_size=1024, cluster_size=1024)
        self.assertEqual([item["name"] for item in result["entries"]], ["alpha"])
        self.assertTrue(result["verified"])

    def test_walks_index_allocation_child_and_applies_fixups(self):
        root = index_root([index_entry("middle", child_vcn=0), last_entry()])
        allocation = indx_block(0, [index_entry("before"), last_entry()])
        result = reconstruct_directory_index(
            root, allocation, index_record_size=1024, cluster_size=1024)
        self.assertEqual([item["name"] for item in result["entries"]],
                         ["before", "middle"])
        self.assertEqual(result["visited_blocks"], 1)

    def test_subcluster_index_records_use_record_size_vcn_units(self):
        root = index_root([index_entry('middle', child_vcn=1), last_entry()],
                          clusters_per_record=-10)
        allocation = indx_block(0, [index_entry('unused'), last_entry()]) + indx_block(
            1, [index_entry('before'), last_entry()])
        result = reconstruct_directory_index(
            root, allocation, index_record_size=1024, cluster_size=4096)
        self.assertEqual([item['name'] for item in result['entries']],
                         ['before', 'middle'])
        self.assertEqual(result['visited_blocks'], 1)
    def test_rejects_missing_child_block(self):
        root = index_root([index_entry("middle", child_vcn=7), last_entry()])
        with self.assertRaisesRegex(NtfsIndexError, "missing INDX"):
            reconstruct_directory_index(
                root, index_record_size=1024, cluster_size=1024)

    def test_rejects_wrong_index_allocation_vcn(self):
        root = index_root([index_entry("middle", child_vcn=0), last_entry()])
        allocation = indx_block(2, [index_entry("before"), last_entry()])
        with self.assertRaisesRegex(NtfsIndexError, "VCN"):
            reconstruct_directory_index(
                root, allocation, index_record_size=1024, cluster_size=1024)


if __name__ == "__main__":
    unittest.main()
