import unittest

from windows_recovery.ntfs_index import NtfsIndexError, apply_index_bitmap


class NtfsIndexBitmapTests(unittest.TestCase):
    def index(self):
        return {
            "verified": True,
            "entries": [{"name": "db.ibd", "file_record": 42}],
            "index_block_vcns": [0, 4],
            "referenced_block_vcns": [0, 4],
        }

    def test_binds_referenced_index_blocks_to_bitmap_bits(self):
        result = apply_index_bitmap(
            self.index(), bytes((0b00010001,)),
            index_record_size=4096, cluster_size=4096)
        self.assertTrue(result["bitmap_verified"])
        self.assertEqual(result["bitmap"]["allocated_bits"], [0, 4])

    def test_rejects_tree_reference_to_bitmap_free_block(self):
        with self.assertRaisesRegex(NtfsIndexError, "marked free"):
            apply_index_bitmap(
                self.index(), bytes((0b00000001,)),
                index_record_size=4096, cluster_size=4096)

    def test_rejects_bitmap_that_does_not_cover_index_vcn(self):
        index = self.index()
        index['index_block_vcns'] = [9]
        index['referenced_block_vcns'] = [9]
        with self.assertRaisesRegex(NtfsIndexError, 'does not cover'):
            apply_index_bitmap(index, bytes((1,)),
                               index_record_size=4096, cluster_size=4096)
    def test_maps_subcluster_index_records_to_record_number_bitmap_bits(self):
        index = self.index()
        index["index_block_vcns"] = [0, 1]
        index["referenced_block_vcns"] = [1]
        result = apply_index_bitmap(
            index, bytes((0b00000011,)),
            index_record_size=1024, cluster_size=4096)
        self.assertTrue(result["bitmap_verified"])
        self.assertEqual(result["bitmap"]["vcn_unit"], "index-record")
        self.assertEqual(result["bitmap"]["referenced_bits"], [1])
        self.assertEqual(result["bitmap"]["allocated_bits"], [0, 1])
        self.assertEqual(result["bitmap"]["unreferenced_allocated_bits"], [0])


if __name__ == "__main__":
    unittest.main()
