import struct
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core.blockio import BlockIO


class BlockIOReopenTests(unittest.TestCase):
    def test_reopen_redetects_size_and_endian(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "data.copy"
            io = BlockIO(path)
            for size, endian in ((4096, ">"), (8192, "<")):
                data = bytearray(size * 3)
                struct.pack_into(endian + "II", data, size, 1, size)
                path.write_bytes(data)
                with io:
                    self.assertEqual(io.block_size, size)
                    self.assertEqual(io.endian, endian)
                    self.assertEqual(io.layout, "legacy")

    def test_reopen_preserves_explicit_configuration(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "data.copy"
            path.write_bytes(bytes(8192 * 3))
            io = BlockIO(path, block_size=8192, endian="<", layout="oracle")
            for _ in range(2):
                with io:
                    self.assertEqual(io.block_size, 8192)
                    self.assertEqual(io.endian, "<")
                    self.assertEqual(io.layout, "oracle")


if __name__ == "__main__":
    unittest.main()
