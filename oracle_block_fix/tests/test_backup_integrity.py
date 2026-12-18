"""Synthetic backup integrity regression tests."""
import hashlib
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core.backup_integrity import BackupIntegrityError, verify_backup


class BackupIntegrityTests(unittest.TestCase):
    def test_integrity_and_faults(self):
        data = b"A" * (1024 * 1024 + 17)
        digest = hashlib.sha256(data).hexdigest()
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "backup.bin"
            path.write_bytes(data)
            self.assertEqual(verify_backup(path, len(data), digest), digest)
            for damaged in (data[:-1], b"B" + data[1:], data + b"B"):
                path.write_bytes(damaged)
                with self.assertRaises(BackupIntegrityError):
                    verify_backup(path, len(data), digest)
                self.assertEqual(path.read_bytes(), damaged)
            path.write_bytes(data)
            with patch("core.backup_integrity.os.open", side_effect=OSError("EIO")):
                with self.assertRaises(BackupIntegrityError):
                    verify_backup(path, len(data), digest)
            with self.assertRaises(BackupIntegrityError):
                verify_backup(path, len(data), "invalid")
            with self.assertRaises(BackupIntegrityError):
                verify_backup(Path(tmp) / "missing", len(data), digest)
            with self.assertRaises(BackupIntegrityError):
                verify_backup(Path(tmp), len(data), digest)


if __name__ == "__main__":
    unittest.main()
