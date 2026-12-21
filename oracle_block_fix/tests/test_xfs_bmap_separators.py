import json
import tempfile
import unittest
from pathlib import Path

import test_xfs_btree as fixtures


class XfsBmapSeparatorTests(unittest.TestCase):
    open_image = fixtures.XfsBtreeTests.open_image
    tree = fixtures.XfsBtreeTests.tree

    def test_rejects_root_separator_that_disagrees_with_child(self):
        raw, obj = self.tree(version=3, depth=2)
        root = 2 * 1024
        # The fixture has a single root key for a child whose first extent is VCN 0.
        raw[root + 176 + 4:root + 176 + 12] = (1).to_bytes(8, "big")
        reader, _, _ = self.open_image(raw)
        with self.assertRaisesRegex(ValueError, "root separator key"):
            reader.read_file_data(obj)

    def test_rejects_leaf_extents_out_of_logical_order(self):
        raw, obj = self.tree(version=3, depth=1)
        node = 14 * 1024
        header = 72
        struct.pack_into(">H", raw, node + 6, 2)
        raw[node + header:node + header + 16] = fixtures.extent(2, 19)
        raw[node + header + 16:node + header + 32] = fixtures.extent(1, 20)
        from linux_recovery.xfs_undelete import _crc32c
        raw[node + 64:node + 68] = bytes(4)
        raw[node + 64:node + 68] = _crc32c(raw[node:node + 1024]).to_bytes(4, "little")
        reader, _, _ = self.open_image(raw)
        with self.assertRaisesRegex(ValueError, "leaf extents overlap or are out of order"):
            reader.read_file_data(obj)

    def test_xfs_scan_exports_sha256_and_acceptance_report(self):
        raw, _ = self.tree(version=3, depth=2)
        reader, _, out = self.open_image(raw)
        report_path = Path(out).parent / "xfs-acceptance.json"
        results = reader.scan(str(out), report_path=str(report_path))
        recovered = [item for item in results if item.get("recovered")]
        self.assertEqual(len(recovered), 1)
        self.assertTrue(recovered[0]["integrity_verified"])
        self.assertEqual(len(recovered[0]["sha256"]), 64)
        report = json.loads(report_path.read_text())
        self.assertEqual(report["outputs_recovered"], 1)
        self.assertTrue(report["files"][0]["integrity_verified"])


if __name__ == "__main__":
    unittest.main()
