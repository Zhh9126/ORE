import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from disk_recovery.verify_deleted import compare, fingerprint, verify
from test_ntfs_volume import volume_image


class DeletedAcceptance(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.original = self.root / "original"
        self.original.write_bytes(b"resident bytes")
        self.image = self.root / "volume.img"

    def test_ntfs_deleted_records_and_wrong_original(self):
        for sector in (512, 4096):
            disk, payload = volume_image(sector)
            self.image.write_bytes(disk)
            external = self.root / "data"
            external.write_bytes(payload)
            originals = [(1, self.original), (2, external)]
            report = verify("ntfs", self.image, originals)
            self.assertTrue(report["passed"], report)
            self.assertEqual(report["matched"], 2)
            self.assertEqual(self.image.read_bytes(), disk)
            external.write_bytes(b"wrong")
            report = verify("ntfs", self.image, originals)
            self.assertFalse(report["passed"])
            self.assertEqual(report["results"][1]["status"], "mismatch")

    def test_xfs_live_file_cannot_pass_as_deleted(self):
        expected = {42: fingerprint(self.original)}
        row = dict(inode=42, recovered=True, output=str(self.original), source="disk")
        def status(rows):
            return compare("xfs", expected, rows, self.root)[0]["status"]
        self.assertEqual(status([row]), "missing")
        log = dict(row, source="log")
        self.assertEqual(status([row, log]), "matched")
        self.assertEqual(status([log, log]), "ambiguous")
        self.assertEqual(status([dict(log, inode=43)]), "missing")

    def test_ext4_journal_requires_identified_inode(self):
        expected = {9: fingerprint(self.original)}
        row = dict(inode=9, recovered=True, output=str(self.original), source="journal")
        for source, status in (("journal", "matched"), ("main", "matched"), ("carve", "missing")):
            result = compare("ext4", expected, [dict(row, source=source)], self.root)
            self.assertEqual(result[0]["status"], status)

    def test_mutation_cannot_pass(self):
        self.image.write_bytes(b"before")
        def changed(fs, image, out):
            image.write_bytes(b"after")
            target = out / "file"
            target.write_bytes(self.original.read_bytes())
            return [dict(source="log", inode=9, output=str(target), recovered=True)]
        with patch("disk_recovery.verify_deleted.scan", changed):
            report = verify("xfs", self.image, [(9, self.original)])
        self.assertEqual(report["matched"], 1)
        self.assertFalse(report["source_unchanged"])
        self.assertFalse(report["passed"])
