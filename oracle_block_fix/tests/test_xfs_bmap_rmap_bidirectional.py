import unittest
from types import SimpleNamespace

from linux_recovery.xfs_undelete import XfsUndelete


class XfsBidirectionalRmapTests(unittest.TestCase):
    def reader(self, bmap_extents, rmap_records):
        reader = XfsUndelete.__new__(XfsUndelete)
        reader.sb_agblklog = 10
        reader.inode_extents = lambda ino: bmap_extents
        inode = SimpleNamespace(ino=42)
        inventory = {
            "enabled": True, "verified": True,
            "rmap_enabled": True, "rmap_verified": True,
            "records": [],
            "rmap_records": rmap_records,
        }
        return reader, inode, inventory

    def record(self, start, count, offset):
        return {"agno": 0, "startblock": start, "blockcount": count,
                "owner": 42, "logical_offset": offset, "flags": 0}

    def test_matching_bmap_and_rmap_pass_bidirectional_audit(self):
        reader, inode, inventory = self.reader(
            [(0, 10, 2)], [self.record(10, 2, 0)])
        result = reader.audit_reflink_extents(inode, inventory)
        self.assertTrue(result["verified"], result)
        self.assertEqual(result["rmap_cross_check"], "bidirectional")

    def test_bmap_extent_without_rmap_owner_fails(self):
        reader, inode, inventory = self.reader([(0, 10, 2)], [])
        result = reader.audit_reflink_extents(inode, inventory)
        self.assertFalse(result["verified"])
        self.assertTrue(result["owner_mismatches"])

    def test_cow_staging_overlap_fails_data_ownership_audit(self):
        reader, inode, inventory = self.reader(
            [(0, 10, 2)], [self.record(10, 2, 0)])
        inventory['records'] = [{'agno': 0, 'startblock': 10,
                                'blockcount': 2, 'refcount': 1,
                                'cow_staging': True}]
        result = reader.audit_reflink_extents(inode, inventory)
        self.assertFalse(result['verified'])
        self.assertTrue(result['cow_staging_mismatches'])
    def test_orphan_rmap_owner_not_present_in_bmap_fails(self):
        reader, inode, inventory = self.reader(
            [(0, 10, 2)], [self.record(10, 2, 0), self.record(30, 1, 8)])
        result = reader.audit_reflink_extents(inode, inventory)
        self.assertFalse(result["verified"])
        self.assertTrue(result["rmap_orphan_ranges"])


if __name__ == "__main__":
    unittest.main()
