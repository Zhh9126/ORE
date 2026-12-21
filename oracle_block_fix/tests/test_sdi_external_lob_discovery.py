import json
import tempfile
import unittest
from pathlib import Path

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

    def test_sdi_row_export_streams_binary_lob_and_writes_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            extractor = SdiExtractor(data=b"", page_size=4096)
            extractor.iter_rows = lambda *args, **kwargs: iter([
                {"id": 1, "payload": b"\\x00\\xff"}
            ])
            target = root / "rows.jsonl"
            report = root / "acceptance.json"
            result = extractor.export_rows(str(target), table={"name": "t"},
                                           report_path=str(report))
            self.assertTrue(result["integrity_verified"])
            self.assertEqual(result["record_count"], 1)
            row = json.loads(target.read_text().splitlines()[0])
            self.assertEqual(row["payload"]["$binary_base64"], "AP8=")
            self.assertEqual(json.loads(report.read_text())["outputs_recovered"], 1)


if __name__ == "__main__":
    unittest.main()
