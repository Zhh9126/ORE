import struct
import unittest

from linux_recovery.xfs_undelete import (
    XFS_SB_MAGIC, XFS_SB_FEAT_RO_COMPAT_REFLINK, decode_superblock_features,
)


class XfsReflinkFeatureTests(unittest.TestCase):
    def superblock(self, version=5, features=0):
        raw = bytearray(512)
        struct.pack_into(">I", raw, 0, XFS_SB_MAGIC)
        struct.pack_into(">H", raw, 100, version)
        struct.pack_into(">I", raw, 212, features)
        return bytes(raw)

    def test_v5_reflink_feature_requires_refcount_btree_validation(self):
        result = decode_superblock_features(
            self.superblock(features=XFS_SB_FEAT_RO_COMPAT_REFLINK))
        self.assertTrue(result["reflink_enabled"])
        self.assertTrue(result["refcount_btree_required"])
        self.assertFalse(result["refcount_btree_verified"])

    def test_v5_without_reflink_does_not_require_refcount_tree(self):
        result = decode_superblock_features(self.superblock())
        self.assertFalse(result["reflink_enabled"])
        self.assertFalse(result["refcount_btree_required"])

    def test_v4_ignores_v5_feature_word(self):
        result = decode_superblock_features(
            self.superblock(version=4, features=XFS_SB_FEAT_RO_COMPAT_REFLINK))
        self.assertFalse(result["reflink_enabled"])

    def test_invalid_superblock_rejected(self):
        with self.assertRaisesRegex(ValueError, "superblock"):
            decode_superblock_features(bytes(512))


if __name__ == "__main__":
    unittest.main()
