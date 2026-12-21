import unittest

from mysqlrec.sdi import SdiExtractor


class SdiExternalLobDiscoveryTests(unittest.TestCase):
    def test_discovers_large_object_columns_from_sdi_schema(self):
        extractor = SdiExtractor(data=b"", page_size=4096)
        table = {"columns": [
            {"name": "id", "type": 4, "is_nullable": False},
            {"name": "payload", "type": 24, "char_length": 65535},
            {"name": "document", "type": 31},
            {"name": "shape", "type": 30},
            {"name": "title", "type": 16, "char_length": 128},
        ]}
        self.assertEqual(
            extractor.external_lob_columns_for(table),
            ["payload", "document", "shape"])

    def test_empty_schema_has_no_external_candidates(self):
        extractor = SdiExtractor(data=b"", page_size=4096)
        self.assertEqual(extractor.external_lob_columns_for({"columns": []}), [])


if __name__ == "__main__":
    unittest.main()
