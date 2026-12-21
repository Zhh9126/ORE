import unittest
from types import SimpleNamespace

from linux_recovery.xfs_undelete import XfsUndelete


class XfsCowSparseReadTests(unittest.TestCase):
    def reader(self, extents, *, size=1536):
        reader = XfsUndelete.__new__(XfsUndelete)
        reader.block_size = 512
        reader.sb_agblklog = 10
        reader.inode_extents = lambda ino, nextents=None: extents
        reader._physical_block = lambda start, count: start
        reader._in_log_region = lambda start, count: False
        reader.read_bytes = lambda offset, length: (
            b"A" * length if offset == 10 * 512 else b"C" * length)
        ino = SimpleNamespace(raw=bytes(256), size=size, ino=42)
        return reader, ino

    def test_sparse_holes_are_zero_filled_between_physical_extents(self):
        reader, ino = self.reader([(0, 10, 1), (2, 12, 1)])
        data = reader.read_file_data(ino)
        self.assertEqual(data, b"A" * 512 + bytes(512) + b"C" * 512)

    def test_cow_staging_is_not_returned_as_inode_file_data(self):
        reader, ino = self.reader([(0, 10, 1)], size=512)
        inventory = {"records": [{
            "agno": 0, "startblock": 10, "blockcount": 1,
            "refcount": 1, "cow_staging": True,
        }]}
        with self.assertRaisesRegex(ValueError, "COW staging"):
            reader.read_file_data(ino, refcount_inventory=inventory)

    def test_unrelated_cow_staging_does_not_block_regular_extent(self):
        reader, ino = self.reader([(0, 10, 1)], size=512)
        inventory = {"records": [{
            "agno": 0, "startblock": 20, "blockcount": 1,
            "refcount": 1, "cow_staging": True,
        }]}
        self.assertEqual(reader.read_file_data(ino, refcount_inventory=inventory),
                         b"A" * 512)


if __name__ == "__main__":
    unittest.main()
