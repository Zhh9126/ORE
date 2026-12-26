import struct
import unittest

from mysqlrec.innodb import Column, InnoDBError, InnodbScanner
from mysqlrec.lob import PT_BLOB


def blob_page(payload, page_size=4096, next_page=0xFFFFFFFF):
    page = bytearray(page_size)
    struct.pack_into(">H", page, 24, PT_BLOB)
    struct.pack_into(">I", page, 38, len(payload))
    struct.pack_into(">I", page, 42, next_page)
    page[46:46 + len(payload)] = payload
    return bytes(page)


def reference(page_no, size):
    return struct.pack(">3LQ", 7, page_no, 0, size)


class InnoDBOffPageLobIntegrationTests(unittest.TestCase):
    def scanner(self, payload, next_page=0xFFFFFFFF, second_payload=None):
        data = bytes(4096) + blob_page(payload, next_page=next_page)
        if second_payload is not None:
            data += blob_page(second_payload)
        return InnodbScanner.from_bytes(data, page_size=4096)

    def test_resolves_explicit_binary_blob_reference(self):
        payload = b"\x00large-binary\xff"
        scanner = self.scanner(payload)
        columns = [Column("payload", "blob", size=4096, collation_id=63)]
        row = {"id": 1, "payload": reference(1, len(payload))}
        result = scanner.resolve_lob_columns(row, columns, ["payload"])
        self.assertEqual(result["payload"], payload)
        self.assertEqual(result["id"], 1)

    def test_rejects_reference_length_mismatch(self):
        scanner = self.scanner(b"payload")
        columns = [Column("payload", "blob", size=4096, collation_id=63)]
        with self.assertRaisesRegex(InnoDBError, "20-byte reference"):
            scanner.resolve_lob_columns(
                {"payload": b"short"}, columns, ["payload"])

    def test_rejects_incomplete_lob_chain(self):
        scanner = self.scanner(b"short")
        columns = [Column("payload", "blob", size=4096, collation_id=63)]
        with self.assertRaisesRegex(InnoDBError, "external LOB recovery failed"):
            scanner.resolve_lob_columns(
                {"payload": reference(1, 99)}, columns, ["payload"])

    def test_requires_explicit_column_selection(self):
        scanner = self.scanner(b"payload")
        columns = [Column("payload", "blob", size=4096, collation_id=63)]
        with self.assertRaisesRegex(InnoDBError, "explicit external_columns"):
            scanner.resolve_lob_columns(
                {"payload": reference(1, 7)}, columns, [])

    def test_rejects_non_lob_column_selection(self):
        scanner = self.scanner(b"payload")
        columns = [Column("id", "int", size=4)]
        with self.assertRaisesRegex(InnoDBError, "not LOB-compatible"):
            scanner.resolve_lob_columns(
                {"id": reference(1, 7)}, columns, ["id"])

    def test_enforces_lob_read_budget(self):
        scanner = self.scanner(b"a", next_page=2, second_payload=b"b")
        columns = [Column("payload", "blob", size=4096, collation_id=63)]
        with self.assertRaisesRegex(InnoDBError, "read budget"):
            scanner.resolve_lob_columns(
                {"payload": reference(1, 2)}, columns, ["payload"],
                max_lob_pages=1)


if __name__ == "__main__":
    unittest.main()
