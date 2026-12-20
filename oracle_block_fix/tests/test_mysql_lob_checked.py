import struct
import unittest

from mysqlrec.lob import LobError, PT_BLOB, read_lob_checked


class Scanner:
    def __init__(self, pages):
        self.pages = pages
        self.calls = []

    def page(self, number):
        self.calls.append(number)
        if number not in self.pages:
            raise KeyError(number)
        return self.pages[number]


def blob_page(payload, next_page=0xFFFFFFFF, size=None, page_size=4096):
    raw = bytearray(page_size)
    struct.pack_into(">H", raw, 24, PT_BLOB)
    struct.pack_into(">I", raw, 38, len(payload) if size is None else size)
    struct.pack_into(">I", raw, 42, next_page)
    raw[46:46 + len(payload)] = payload
    return bytes(raw)


def reference(page_no, length):
    return struct.pack(">3LQ", 9, page_no, 0, length)


class CheckedLobReaderTests(unittest.TestCase):
    def test_reads_complete_legacy_blob(self):
        payload = b"verified-payload"
        scanner = Scanner({5: blob_page(payload)})
        self.assertEqual(read_lob_checked(
            scanner, reference(5, len(payload)), page_size=4096), payload)

    def test_rejects_short_page(self):
        scanner = Scanner({5: b"x" * 100})
        with self.assertRaisesRegex(LobError, "short or oversized"):
            read_lob_checked(scanner, reference(5, 3), page_size=4096)

    def test_rejects_incomplete_chain(self):
        scanner = Scanner({5: blob_page(b"abc")})
        with self.assertRaisesRegex(LobError, "incomplete LOB"):
            read_lob_checked(scanner, reference(5, 5), page_size=4096)

    def test_enforces_page_read_budget(self):
        scanner = Scanner({
            5: blob_page(b"a" * 10, next_page=6),
            6: blob_page(b"b" * 10, next_page=7),
            7: blob_page(b"c" * 10),
        })
        with self.assertRaisesRegex(LobError, "read budget"):
            read_lob_checked(scanner, reference(5, 30),
                             page_size=4096, max_pages=2)

    def test_rejects_oversized_declared_lob(self):
        with self.assertRaisesRegex(LobError, "configured limit"):
            read_lob_checked(Scanner({}), reference(5, 100),
                             page_size=4096, max_lob_bytes=99)

    def test_requires_exact_reference_length(self):
        with self.assertRaisesRegex(LobError, "exactly 20"):
            read_lob_checked(Scanner({}), b"x" * 19, page_size=4096)

    def test_rejects_invalid_page_size_and_budget(self):
        with self.assertRaisesRegex(LobError, "unsupported page size"):
            read_lob_checked(Scanner({}), reference(5, 0), page_size=1234)
        with self.assertRaisesRegex(LobError, "max_pages"):
            read_lob_checked(Scanner({}), reference(5, 0),
                             page_size=4096, max_pages=True)

    def test_zero_length_lob_is_empty_without_page_io(self):
        scanner = Scanner({})
        self.assertEqual(read_lob_checked(
            scanner, reference(5, 0), page_size=4096), b"")
        self.assertEqual(scanner.calls, [])


if __name__ == "__main__":
    unittest.main()
