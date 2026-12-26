import unittest
from struct import pack_into
from oracle_block_fix.windows_recovery.exfat_geometry import (
    ExfatError, boot_checksum, parse_boot, inspect_chain, cluster_offset,
)


def fixture(s=512, fats=1):
    b = bytearray(12*s)
    b[:11] = b"\xeb\x76\x90EXFAT   "
    volume = (1<<20)//s
    length = 16
    heap = 24+length*fats
    pack_into("<QIIIII", b, 72, volume, 24, length, heap, volume-heap, 2)
    pack_into("<H", b, 104, 0x100)
    b[108:111] = bytes((s.bit_length()-1, 0, fats))
    b[510:512] = b"\x55\xaa"
    for i in range(1, 9):
        b[(i+1)*s-4:(i+1)*s] = b"\x00\x00\x55\xaa"
    b[11*s:] = boot_checksum(b[:11*s]).to_bytes(4,"little")*(s//4)
    return b


class ExfatGeometryTests(unittest.TestCase):
    def test_sector_sizes(self):
        for s in (512, 1024, 2048, 4096):
            g = parse_boot(fixture(s), s, 1<<20)
            self.assertEqual(cluster_offset(g, 2), g.heap*s)

    def test_checksum_damage(self):
        b = fixture()
        b[-1] ^= 1
        with self.assertRaisesRegex(ExfatError, "boot_checksum"):
            parse_boot(b, 512, 1<<20)

    def test_truncated_image(self):
        with self.assertRaisesRegex(ExfatError, "volume_bounds"):
            parse_boot(fixture(), 512, (1<<20)-1)

    def test_backup_dual_fat(self):
        g = parse_boot(fixture(fats=2), 512, 1<<20, backup=True)
        self.assertIsNone(g.active)
        with self.assertRaisesRegex(ExfatError, "active_fat_unknown"):
            inspect_chain(g, b"", b"", 2, 1)

    def test_chain_faults(self):
        g = parse_boot(fixture(), 512, 1<<20)
        fat = bytearray((g.count+2)*4)
        bitmap = bytes([255])*((g.count+7)//8)
        pack_into("<II", fat, 8, 3, 0xffffffff)
        self.assertEqual(inspect_chain(g, fat, bitmap, 2, 2), (2,3))
        for link, error in [(2,"chain_cycle"), (0xfffffff7,"bad_cluster"),
                            (0,"invalid_link"), (0xffffffff,"chain_short")]:
            pack_into("<I", fat, 8, link)
            with self.assertRaisesRegex(ExfatError, error):
                inspect_chain(g, fat, bitmap, 2, 2)
        with self.assertRaisesRegex(ExfatError, "bitmap_truncated"):
            inspect_chain(g, fat, b"", 2, 2)
