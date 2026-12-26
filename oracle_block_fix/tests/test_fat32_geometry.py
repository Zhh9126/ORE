import struct
import unittest
from windows_recovery.fat32_geometry import parse_boot, verify_backup, inspect_chain, FAT32Error


def boot():
    b = bytearray(512)
    for offset, fmt, value in [(11,"H",512),(13,"B",1),(14,"H",32),(16,"B",2),
                               (32,"I",70000),(36,"I",600),(44,"I",2),(50,"H",6)]:
        struct.pack_into("<"+fmt,b,offset,value)
    b[510:512] = b"\x55\xaa"
    return b


class FAT32Tests(unittest.TestCase):
    def setUp(self):
        self.b = boot()
        self.size = 70000*512
        self.g = parse_boot(self.b,self.size)

    def reader(self, links, conflict=False):
        def read(offset,n):
            index, relative = divmod(offset-32*512,600*512)
            value = links[relative//4]
            if conflict and index == 1:
                value = 0
            return struct.pack("<I",value)
        return read

    def test_geometry(self):
        self.assertEqual(self.g.cluster_offset(2),1232*512)

    def test_truncated_volume(self):
        with self.assertRaisesRegex(FAT32Error,"volume_bounds"):
            parse_boot(self.b,self.size-1)

    def test_backup(self):
        self.assertEqual(verify_backup(self.b,self.b,self.size),self.g)
        other = boot()
        struct.pack_into("<I",other,44,3)
        with self.assertRaisesRegex(FAT32Error,"backup_mismatch"):
            verify_backup(self.b,other,self.size)

    def test_fragmented(self):
        self.assertEqual(inspect_chain(self.g,self.reader({2:0xf0000009,9:0xfffffff}),2,file_size=600),(2,9))

    def test_cycle(self):
        with self.assertRaisesRegex(FAT32Error,"chain_cycle"):
            inspect_chain(self.g,self.reader({2:9,9:2}),2)

    def test_mirror(self):
        with self.assertRaisesRegex(FAT32Error,"fat_mirror_conflict"):
            inspect_chain(self.g,self.reader({2:0xfffffff},True),2)

    def test_short_read(self):
        with self.assertRaisesRegex(FAT32Error,"fat_short_read"):
            inspect_chain(self.g,lambda o,n:b"",2)

    def test_bad_cluster(self):
        with self.assertRaisesRegex(FAT32Error,"invalid_link"):
            inspect_chain(self.g,self.reader({2:0xffffff7}),2)

    def test_length(self):
        with self.assertRaisesRegex(FAT32Error,"chain_length"):
            inspect_chain(self.g,self.reader({2:0xfffffff}),2,file_size=513)

    def test_active(self):
        struct.pack_into("<H",self.b,40,0x81)
        g = parse_boot(self.b,self.size)
        self.assertEqual(inspect_chain(g,lambda o,n: struct.pack("<I",0xfffffff) if o>=632*512 else b"",2),(2,))
