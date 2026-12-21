import unittest

from mysqlrec.rowfmt import describe_row_format
from mysqlrec.sdi import SdiError, SdiExtractor


class InnoDBRowFormatTests(unittest.TestCase):
    def test_dynamic_uses_compact_record_header_and_external_lob_path(self):
        result = describe_row_format(bytes(4096), "Dynamic")
        self.assertEqual(result["row_format"], "DYNAMIC")
        self.assertEqual(result["record_header_format"], "compact")
        self.assertTrue(result["dynamic_off_page_lob"])
        self.assertTrue(result["ordinary_page_decode_supported"])

    def test_compressed_is_identified_but_not_misdecoded_as_plain_index_page(self):
        result = describe_row_format(bytes(4096), 2)
        self.assertEqual(result["row_format"], "COMPRESSED")
        self.assertTrue(result["compressed_page_layout"])
        self.assertTrue(result["page_zip_required"])
        self.assertFalse(result["page_zip_decoder_supported"])
        self.assertFalse(result["ordinary_page_decode_supported"])
        self.assertIn("page-zip", result["reason"])

    def test_numeric_sdi_redundant_zero_is_not_lost_to_truthiness(self):
        result = describe_row_format(bytes(4096), 0)
        self.assertEqual(result["row_format"], "REDUNDANT")
        self.assertEqual(result["record_header_format"], "redundant")

    def test_numeric_sdi_dynamic_enum_is_detected(self):
        result = describe_row_format(bytes(4096), 3)
        self.assertEqual(result["row_format"], "DYNAMIC")
        self.assertTrue(result["dynamic_off_page_lob"])

    def test_unknown_sdi_row_format_is_not_guessed(self):
        result = describe_row_format(bytes(4096), "future-format")
        self.assertEqual(result["row_format"], "UNKNOWN")
        self.assertFalse(result["dynamic_off_page_lob"])

    def test_sdi_extractor_rejects_unsupported_compressed_page_decode(self):
        extractor = SdiExtractor(data=bytes(8192), page_size=4096)
        table = {"row_format": "COMPRESSED",
                 "columns": [{"name": "id", "type": 4, "is_nullable": False}]}
        with self.assertRaisesRegex(SdiError, "page-zip"):
            list(extractor.iter_rows(table))


if __name__ == "__main__":
    unittest.main()
