"""Regression tests for destructive block writes."""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core.blockio import BlockIO
from core import constants as C


class BlockBackupSafetyTests(unittest.TestCase):
    def test_backup_contains_preimage(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "data.copy"
            original = b"A" * 4096
            replacement = b"B" * 4096
            path.write_bytes(original * 3)
            with BlockIO(path, block_size=4096) as io:
                io.write_block(2, replacement)
                self.assertEqual(io.read_raw(2), replacement)
                backups = list(io.bakdir.glob("*.bin"))
                self.assertEqual(len(backups), 1)
                self.assertEqual(backups[0].read_bytes(), original)

    def test_out_of_range_write_does_not_extend_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "data.copy"
            original = b"A" * 4096 * 3
            path.write_bytes(original)
            with BlockIO(path, block_size=4096) as io:
                for backup in (True, False):
                    for block in (-1, 3):
                        with self.assertRaises(C.ObfIOError):
                            io.write_block(block, b"B" * 4096, backup=backup)
                self.assertFalse(io.bakdir.exists())
            self.assertEqual(path.read_bytes(), original)

    def test_same_timestamp_backups_are_distinct(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "data.copy"
            path.write_bytes(b"A" * 4096 * 3)
            with BlockIO(path, block_size=4096) as io:
                with patch("core.blockio.time.time", return_value=123):
                    first = io.backup_block(2, b"A" * 4096)
                    second = io.backup_block(2, b"B" * 4096)
                self.assertNotEqual(first, second)
                self.assertEqual(Path(first).read_bytes(), b"A" * 4096)
                self.assertEqual(Path(second).read_bytes(), b"B" * 4096)


if __name__ == "__main__":
    unittest.main()
