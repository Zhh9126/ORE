import struct
import unittest

from mysqlrec.innodb import InnoDBError, InnodbScanner


class InnoDBPageSafetyTests(unittest.TestCase):
    def scanner_for(self, raw):
        scanner = InnodbScanner.__new__(InnodbScanner)
        scanner.page_size = len(raw)
        scanner.page = lambda number: raw
        return scanner

    def test_corrupt_transparent_compressed_page_fails_closed(self):
        raw = bytearray(4096)
        struct.pack_into(">H", raw, 24, 0x000E)
        raw[26] = 1
        struct.pack_into(">H", raw, 27, 0x45BF)
        struct.pack_into(">H", raw, 29, 2048)
        struct.pack_into(">H", raw, 31, 8)
        raw[38:46] = b"not-zlib"
        with self.assertRaisesRegex(InnoDBError, "corrupt or unsupported"):
            self.scanner_for(bytes(raw)).view_page(0)

    def test_encrypted_page_is_not_returned_as_decodable_plaintext(self):
        raw = bytearray(4096)
        struct.pack_into(">H", raw, 24, 0x000F)
        with self.assertRaisesRegex(InnoDBError, "encrypted"):
            self.scanner_for(bytes(raw)).view_page(0)


if __name__ == "__main__":
    unittest.main()
