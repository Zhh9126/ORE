import struct
import unittest

from mysqlrec.innodb import FIL_PAGE_SDI
from mysqlrec.sdi import SdiError, SdiExtractor


def page(number, page_type, space_id):
    raw = bytearray(4096)
    struct.pack_into(">I", raw, 4, number)
    struct.pack_into(">H", raw, 24, page_type)
    struct.pack_into(">I", raw, 34, space_id)
    return bytes(raw)


class SdiLayoutInventoryTests(unittest.TestCase):
    def test_counts_complete_pages_and_sdi_pages(self):
        data = page(0, FIL_PAGE_SDI, 7) + page(1, 0x45BF, 7)
        report = SdiExtractor(data=data, page_size=4096).inspect_layout()
        self.assertEqual(report["complete_pages"], 2)
        self.assertEqual(report["sdi_page_numbers"], [0])
        self.assertEqual(report["page_type_counts"]["0x45BD"], 1)

    def test_reports_truncated_tail_without_padding(self):
        data = page(0, FIL_PAGE_SDI, 7) + b"tail"
        report = SdiExtractor(data=data, page_size=4096).inspect_layout()
        self.assertTrue(report["truncated_tail"])
        self.assertEqual(report["trailing_bytes"], 4)
        self.assertEqual(report["complete_pages"], 1)

    def test_detects_physical_page_number_mismatch(self):
        report = SdiExtractor(
            data=page(3, 0x45BF, 7), page_size=4096).inspect_layout()
        self.assertEqual(report["page_number_mismatches"], [
            {"physical_page": 0, "header_page_number": 3}])

    def test_detects_multiple_space_ids(self):
        report = SdiExtractor(
            data=page(0, 0x45BF, 7) + page(1, 0x45BF, 8),
            page_size=4096).inspect_layout()
        self.assertTrue(report["multiple_space_ids"])
        self.assertEqual(report["space_id_counts"], {"7": 1, "8": 1})

    def test_reports_page_type_histogram(self):
        report = SdiExtractor(
            data=page(0, 0x45BF, 7) + page(1, 0x45BF, 7),
            page_size=4096).inspect_layout()
        self.assertEqual(report["page_type_counts"], {"0x45BF": 2})

    def test_rejects_unsupported_page_size(self):
        with self.assertRaisesRegex(SdiError, "unsupported InnoDB page size"):
            SdiExtractor(data=b"x" * 4096, page_size=1234).inspect_layout()

    def test_rejects_empty_image(self):
        with self.assertRaisesRegex(SdiError, "empty tablespace"):
            SdiExtractor(data=b"", page_size=4096).inspect_layout()

    def test_report_never_authorizes_export(self):
        report = SdiExtractor(
            data=page(0, FIL_PAGE_SDI, 7), page_size=4096).inspect_layout()
        self.assertFalse(report["export_authorized"])
        self.assertTrue(report["limitations"])


if __name__ == "__main__":
    unittest.main()
