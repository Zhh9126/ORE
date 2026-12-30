"""Synthetic InnoDB pages exercising scalar values through the recovery CLI."""
import unittest

import test_mysql_myscan_physical as physical
import test_mysql_pagezip as pagezip


class ScalarRecoveryCliTests(unittest.TestCase):
    def verify_myscan(self, kind, values, expected):
        records = [
            physical.compact(160 + 60 * i, i + 1, value, nulls=b"\0")
            for i, value in enumerate(values)
        ]
        records.append(physical.compact(160 + 60 * len(records), len(records) + 1,
                               b"", nulls=b"\x01"))
        rows, _ = physical.PhysicalMyscanTests.scan(self, physical.index_page(records),
                                         "id:int!,v:" + kind)
        self.assertEqual([(row["v"], row["_null_columns"]) for row in rows],
                         [(value, "[]") for value in expected] + [("", "[2]")])

    def test_myscan_recovers_zero_and_incomplete_date(self):
        self.verify_myscan("date", [bytes.fromhex("800000"),
                                   (0x800000 + (2024 << 9) + (3 << 5)).to_bytes(3, "big")],
                           ["0000-00-00", "2024-03-00"])

    def test_myscan_recovers_incomplete_datetime_with_fraction(self):
        partial = ((2024 * 13) << 22) | (5 << 17) | (17 << 12) | (30 << 6) | 1
        self.verify_myscan("datetime(3)",
                           [bytes.fromhex("80000000000000"),
                            ((1 << 39) | partial).to_bytes(5, "big") + (4560).to_bytes(2, "big")],
                           ["0000-00-00 00:00:00.000", "2024-00-05 17:30:01.456"])

    def test_myscan_recovers_zero_timestamp_without_epoch_conversion(self):
        self.verify_myscan("timestamp(6)", [bytes(7)], ["0000-00-00 00:00:00.000000"])

    def test_myscan_distinguishes_year_zero_from_sql_null(self):
        self.verify_myscan("year", [b"\0", b"\x7c"], ["0", "2024"])

    def test_pagezip_recovers_mysql_latin1_punctuation(self):
        import contextlib
        import io
        import json
        from pathlib import Path
        import tempfile

        from cli.commands import CliRunner

        # One NOT NULL variable field follows the clustered key and TRX data.
        payload = b"\x80\x93Hi\x94\x81"
        fixture = pagezip.ClusteredTest()
        frame = fixture.frame(slots=(126,), records=1, heap_top=143+len(payload),
                              descriptor=bytes([9, 27, 127, 1]),
                              stream=bytes([len(payload)]) + b"\x80\0\0\x07" + payload)
        image = bytes(7168) + frame
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "latin1.ibd"
            path.write_bytes(image)
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                code = CliRunner(["mysql-recover", "recover", str(path), "PAGEZIP=1",
                                  "PAGESIZE=1024", "INDEX_ID=1234", "SPACE_ID=0",
                                  "COLS=id:int4!,v:varchar(20)!", "CHARSET=latin1"]).run()
            self.assertEqual(path.read_bytes(), image)
        self.assertEqual(code, 0, output.getvalue())
        row, stats = map(json.loads, output.getvalue().splitlines())
        self.assertEqual(stats["errors"], 0)
        self.assertEqual(row["values"], {"id": 7, "v": "€“Hi”\x81"})
