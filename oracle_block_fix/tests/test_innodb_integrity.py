import struct
import unittest

from mysqlrec.innodb import (
    F_LSN, F_PAGE_NO, F_PAGE_TYPE, F_SPACE_ID, FIL_PAGE_INDEX, write_checksum,
)
from mysqlrec.innodb_integrity import (
    TablespaceInspectionError, inspect_tablespace,
)


def make_page(number, space_id=7, page_type=FIL_PAGE_INDEX, lsn=None, size=16384):
    page = bytearray(size)
    struct.pack_into(">I", page, F_PAGE_NO, number)
    struct.pack_into(">I", page, F_SPACE_ID, space_id)
    struct.pack_into(">Q", page, F_LSN, lsn if lsn is not None else number + 100)
    struct.pack_into(">H", page, F_PAGE_TYPE, page_type)
    write_checksum(page, size)
    struct.pack_into(">I", page, size - 4,
                     struct.unpack_from(">I", page, F_LSN)[0] & 0xFFFFFFFF)
    return bytes(page)


class InnoDBTablespaceIntegrityTests(unittest.TestCase):
    def test_valid_two_page_inventory(self):
        result = inspect_tablespace(make_page(0) + make_page(1))
        self.assertEqual(result["pages_total"], 2)
        self.assertEqual(result["tail_bytes"], 0)
        self.assertEqual(result["bad_checksums"], [])
        self.assertTrue(result["structural_inventory_complete"])
        self.assertFalse(result["restore_authorized"])

    def test_truncated_tail_is_not_padded(self):
        result = inspect_tablespace(make_page(0) + b"tail")
        self.assertEqual(result["pages_total"], 1)
        self.assertEqual(result["tail_bytes"], 4)
        self.assertIn("truncated-tail", result["findings"])

    def test_bad_page_checksum_is_reported(self):
        page = bytearray(make_page(0))
        page[500] ^= 0x01
        result = inspect_tablespace(page)
        self.assertEqual(len(result["bad_checksums"]), 1)
        self.assertIn("page-checksum-mismatch", result["findings"])

    def test_trailer_lsn_mismatch_is_reported(self):
        page = bytearray(make_page(0))
        struct.pack_into(">I", page, len(page) - 4, 0xDEADBEEF)
        result = inspect_tablespace(page)
        self.assertTrue(any("trailer_lsn_low" in row
                            for row in result["trailer_mismatches"]))
        self.assertIn("page-trailer-mismatch", result["findings"])

    def test_trailer_checksum_mismatch_is_reported(self):
        page = bytearray(make_page(0))
        struct.pack_into(">I", page, len(page) - 8, 0xDEADBEEF)
        result = inspect_tablespace(page)
        self.assertTrue(any("trailer_checksum" in row
                            for row in result["trailer_mismatches"]))

    def test_page_number_mismatch_and_duplicate_are_reported(self):
        result = inspect_tablespace(make_page(9) + make_page(9))
        self.assertEqual(len(result["page_number_mismatches"]), 2)
        self.assertEqual(len(result["duplicate_page_numbers"]), 1)
        self.assertIn("duplicate-page-number", result["findings"])

    def test_mixed_and_expected_space_ids_are_reported(self):
        result = inspect_tablespace(make_page(0, 7) + make_page(1, 8),
                                    expected_space_id=7)
        self.assertTrue(result["mixed_space_ids"])
        self.assertEqual(result["space_id_mismatches"], [{"space_id": 8, "pages": 1}])
        self.assertIn("unexpected-space-id", result["findings"])

    def test_page_type_inventory_and_unknown_types(self):
        result = inspect_tablespace(make_page(0, page_type=FIL_PAGE_INDEX) +
                                    make_page(1, page_type=0xBEEF))
        self.assertEqual(result["page_types"]["INDEX"], 1)
        self.assertEqual(len(result["unknown_page_types"]), 1)
        self.assertIn("unknown-page-type", result["findings"])

    def test_empty_pages_are_counted_without_corruption_claim(self):
        result = inspect_tablespace(bytes(16384) + make_page(1))
        self.assertEqual(result["pages_empty"], 1)
        self.assertEqual(result["empty_page_ordinals"], [0])
        self.assertEqual(result["bad_checksums"], [])

    def test_invalid_input_geometry_is_rejected(self):
        for size in (512, 10000, True):
            with self.subTest(size=size), self.assertRaises(TablespaceInspectionError):
                inspect_tablespace(b"x" * 16384, page_size=size)
        with self.assertRaises(TablespaceInspectionError):
            inspect_tablespace("not bytes")
        with self.assertRaises(TablespaceInspectionError):
            inspect_tablespace(b"x" * 16384, expected_space_id=-1)


if __name__ == "__main__":
    unittest.main()
