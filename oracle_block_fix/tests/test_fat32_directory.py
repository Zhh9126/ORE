import struct
import unittest
from windows_recovery.fat32_geometry import Geometry, FAT32Error
from windows_recovery.fat32_directory import inventory, checksum, long_name, read_directory

G = Geometry(512,1,32,1,600,70000,69368,2,0,True,6)
RAW = b"DATA    DBF"

def short(raw=RAW, cluster=3, size=100):
    p = bytearray(32)
    p[:11] = raw
    p[11] = 32
    struct.pack_into("<H",p,26,cluster)
    struct.pack_into("<I",p,28,size)
    return bytes(p)

def lfn(name):
    units = list(struct.unpack("<"+"H"*(len(name.encode("utf-16-le"))//2),name.encode("utf-16-le")))
    if len(units)%13:
        units.append(0)
        units.extend([65535]*((-len(units))%13))
    parts = []
    for i in range(len(units)//13):
        p = bytearray(32)
        p[0] = i+1
        p[11] = 15
        p[13] = checksum(RAW)
        b = struct.pack("<13H",*units[i*13:(i+1)*13])
        p[1:11],p[14:26],p[28:32] = b[:10],b[10:22],b[22:]
        parts.append(p)
    parts[-1][0] |= 64
    return list(reversed(parts))

class DirectoryTests(unittest.TestCase):
    def test_multisegment(self):
        name = "database backup 2026.dbf"
        entries, orphan = inventory(G,b"".join(lfn(name))+short())
        self.assertEqual(entries[0].long_name,name)
        self.assertEqual(orphan,())

    def test_exact(self):
        self.assertEqual(long_name(lfn("abcdefghijklm"),RAW),"abcdefghijklm")

    def test_checksum(self):
        parts = lfn("database.dbf")
        parts[0][13] ^= 1
        entries, orphan = inventory(G,b"".join(parts)+short())
        self.assertIsNone(entries[0].long_name)
        self.assertEqual(orphan,(0,))

    def test_ordinal(self):
        parts = lfn("database backup.dbf")
        parts[1][0] = 2
        with self.assertRaisesRegex(FAT32Error,"lfn_binding"):
            long_name(parts,RAW)

    def test_padding(self):
        parts = lfn("a")
        parts[0][28:30] = b"A\0"
        with self.assertRaisesRegex(FAT32Error,"lfn_padding"):
            long_name(parts,RAW)

    def test_deleted(self):
        entries, orphan = inventory(G,b"".join(lfn("a"))+short(b"\xe5"+RAW[1:]))
        self.assertTrue(entries[0].deleted)
        self.assertIsNone(entries[0].long_name)
        self.assertEqual(orphan,(0,))

    def test_end_marker(self):
        self.assertEqual(inventory(G,bytes(32)+short()),((),()))

    def test_truncated(self):
        with self.assertRaisesRegex(FAT32Error,"directory_bounds"):
            inventory(G,b"x")

    def test_missing_cluster(self):
        self.assertIn("missing_cluster",inventory(G,short(cluster=0))[0][0].issues)

    def test_short_read(self):
        def read(offset,n):
            return struct.pack("<I",0xfffffff) if n==4 else b""
        with self.assertRaisesRegex(FAT32Error,"directory_short_read"):
            read_directory(G,read,2)
