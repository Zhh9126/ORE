import hashlib
import os
from pathlib import Path
import struct
import tempfile
import unittest
import zlib

from mysqlrec.zip_extract import extract, find_value

VALUE = b"ABonemiddleend"
DIGEST = hashlib.sha256(VALUE).hexdigest()


def image(bits=14):
    if __package__:
        from .test_mysql_lob_checked import CheckedLobReaderTests
    else:
        from test_mysql_lob_checked import CheckedLobReaderTests
    root, frag, ref = CheckedLobReaderTests().shared()
    frag[25] = 28
    head = bytearray(1024)
    head[25] = 8
    struct.pack_into(">I", head, 54, 35 | ((bits-9) << 6 if bits != 14 else 0))
    leaf = bytearray(1024)
    for off, value in [(24, 0x45bf), (38, 2), (40, 166), (42, 32771), (54, 1), (1022, 127)]:
        struct.pack_into(">H", leaf, off, value)
    struct.pack_into(">I", leaf, 4, 7)
    struct.pack_into(">Q", leaf, 66, 1234)
    compressor = zlib.compressobj(wbits=bits)
    packed = (compressor.compress(bytes([9,27,127,1])) + compressor.flush(zlib.Z_BLOCK)
              + compressor.compress(bytes([22,192])+b"key1AB") + compressor.flush())
    leaf[94:94+len(packed)] = packed
    leaf[-35:-15] = ref
    return head + bytes(4096) + root + frag + leaf


class ZipExtract(unittest.TestCase):
    def test_sizes(self):
        for bits in (12,13,14):
            value, report = find_value(image(bits), DIGEST)
            self.assertEqual(value, VALUE)
            self.assertEqual((report["logical"], report["index_id"]), (1 << bits, 1234))

    def test_scope(self):
        for digest, index in [(DIGEST, 10), ("0"*64, 1234)]:
            with self.assertRaisesRegex(ValueError, "no verified"):
                find_value(image(), digest, index)

    def test_export(self):
        with tempfile.TemporaryDirectory() as folder:
            src, dest = Path(folder)/"t.ibd", Path(folder)/"blob"
            src.write_bytes(image())
            extract(src, DIGEST, dest)
            self.assertEqual(dest.read_bytes(), VALUE)
            with self.assertRaises(FileExistsError):
                extract(src, DIGEST, dest)
            self.assertEqual(src.read_bytes(), image())

    def test_wrong_space(self):
        data = image()
        data[41] = 1
        with self.assertRaisesRegex(ValueError, "space ID"):
            find_value(data, DIGEST)

    @unittest.skipUnless(os.getenv("ORE_ZLOB_IBD"), "requires real compressed tablespace")
    def test_real_capture(self):
        with tempfile.TemporaryDirectory() as folder:
            extract(os.environ["ORE_ZLOB_IBD"], os.environ["ORE_ZLOB_SHA256"], Path(folder)/"out")
