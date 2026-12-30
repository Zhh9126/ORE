import hashlib
import struct
import unittest

from pgrec.catalog import Column
from pgrec.sector_rows import recover


def make(profile):
    page = bytearray(8192)
    row = struct.pack("<IIIHHHHHBxi", 33, 0, 0, 0, 1, 1, 1, 0, 24, 42)
    page[8000:8000+len(row)] = row
    if profile == "kes":
        struct.pack_into("<5H", page, 40, 0, 60, 8000, 8192, 0x2005)
        struct.pack_into("<HH", page, 56, len(row), 0x8000 | 8000)
    else:
        struct.pack_into("<4H", page, 12, 44, 8000, 8192, 0x2005)
        struct.pack_into("<I", page, 40, 8000 | (1 << 15) | (len(row) << 17))
    return bytes(page)


class SectorRows(unittest.TestCase):
    cols = [Column("id", 23, 4, 1)]

    def test_complementary_damage(self):
        for profile in ("kes", "astore"):
            raw = make(profile)
            a, b = bytearray(raw), bytearray(raw)
            a[8024] ^= 1
            b[42] ^= 1
            result = recover([(0, bytes(a)), (0, bytes(b))], hashlib.sha256(raw).hexdigest(),
                             profile, self.cols)
            self.assertEqual(result["page"], raw)
            self.assertEqual(result["rows"][0]["values"], [42])
            self.assertEqual(result["sector_sources"][-1], [1])

    def test_slices(self):
        raw = make("kes")
        result = recover([(0, raw[:4100]), (4090, raw[4090:])],
                         hashlib.sha256(raw).hexdigest(), "kes", self.cols)
        self.assertEqual(result["rows"][0]["xmin"], 33)

    def test_gap(self):
        with self.assertRaisesRegex(ValueError, "missing sectors"):
            recover([(0, make("astore")[:-1])], "0"*64, "astore", self.cols)

    def test_wrong_digest(self):
        with self.assertRaisesRegex(ValueError, "digest mismatch"):
            recover([(0, make("kes"))], "0"*64, "kes", self.cols)
