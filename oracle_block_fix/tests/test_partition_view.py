import tempfile
import unittest
from pathlib import Path
from linux_recovery.partition_view import PartitionView

class PartitionViewTests(unittest.TestCase):
    def test_bounds_and_source(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "disk"
            original = b"prefix" + b"abcdef" + b"suffix"
            p.write_bytes(original)
            v = PartitionView(p, 6, 6)
            try:
                self.assertEqual(v.tell(), 0)
                self.assertEqual(v.read(100), b"abcdef")
                self.assertEqual(v.read(1), b"")
                self.assertEqual(v.seek(-2, 2), 4)
                self.assertEqual(v.tell(), 4)
                self.assertEqual(v.read(), b"ef")
                v.seek(100)
                self.assertEqual(v.read(), b"")
                with self.assertRaises(ValueError):
                    v.seek(-1)
            finally:
                v.close()
            with self.assertRaises(ValueError):
                v.tell()
            self.assertEqual(p.read_bytes(), original)
            for offset, length in ((-1, 1), (0, 0), (6, 100)):
                with self.assertRaises(ValueError):
                    PartitionView(p, offset, length)

    def test_truncation(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "disk"
            p.write_bytes(b"x" * 32)
            v = PartitionView(p, 8, 16)
            try:
                p.write_bytes(b"x" * 10)
                with self.assertRaises(OSError):
                    v.read(16)
            finally:
                v.close()
