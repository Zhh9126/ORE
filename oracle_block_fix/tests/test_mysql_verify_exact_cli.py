"""Exercise MySQL recovery verification through the standalone CLI."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


PROJECT = Path(__file__).resolve().parents[1]


class MySQLVerifyExactCliTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.source = Path(directory.name) / "source.jsonl"
        self.target = Path(directory.name) / "target.jsonl"

    def run_verify(self, source, target):
        self.source.write_bytes(source)
        if target is None:
            os.link(self.source, self.target)
        else:
            self.target.write_bytes(target)
        result = subprocess.run(
            [sys.executable, "-m", "mysqlrec", "mysql-verify", str(self.source),
             str(self.target), "PK=id"],
            cwd=PROJECT, capture_output=True, text=True, timeout=15)
        self.assertEqual(self.source.read_bytes(), source)
        self.assertEqual(self.target.read_bytes(), source if target is None else target)
        return result

    def test_decimal_changes_are_never_rounded_to_a_match(self):
        result = self.run_verify(
            b'{"id":1,"amount":9007199254740992.0000000000000001}\n',
            b'{"id":1,"amount":9007199254740992.0000000000000002}\n')
        self.assertEqual(result.returncode, 1, result.stdout)
        report = json.loads(result.stdout)
        self.assertEqual(report["row_mismatch"], 1)
        self.assertNotEqual(report["source"]["sha256"], report["target"]["sha256"])
        result = self.run_verify(b'{"id":0.123456789012345678901}\n{"id":1.250}\n',
                                 b'{"id":0.123456789012345678902}\n{"id":125e-2}\n')
        self.assertEqual(result.returncode, 1, result.stdout)
        report = json.loads(result.stdout)
        self.assertEqual(report["missing_in_target"], 1)
        self.assertEqual(report["extra_in_target"], 1)
        self.assertEqual(report["mismatches"], [
            {"type": "missing_in_target", "primary_key": [{"$decimal": "0.123456789012345678901"}]},
            {"type": "extra_in_target", "primary_key": [{"$decimal": "0.123456789012345678902"}]},
        ])

    def test_binary_values_do_not_match_json_objects_mimicking_internal_tags(self):
        binary = b'{"id":1,"v":{"$binary_base64":"YQ=="}}\n'
        ordinary_object = {"id": 1, "v": {"__ore_binary__": [
            1, hashlib.sha256(b"a").hexdigest()]}}
        result = self.run_verify(binary, json.dumps(ordinary_object).encode() + b"\n")
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertEqual(json.loads(result.stdout)["row_mismatch"], 1)

    def test_empty_exports_report_exact_missing_and_extra_rows(self):
        data = b'{"id":10,"v":"a"}\n{"id":20,"v":"b"}\n'
        for source, target, kind in (
            (b"", data, "extra_in_target"), (data, b"", "missing_in_target"),
        ):
            with self.subTest(kind=kind):
                result = self.run_verify(source, target)
                self.assertEqual(result.returncode, 1, result.stdout)
                report = json.loads(result.stdout)
                self.assertEqual(report[kind], 2)
                self.assertEqual(report["columns"], ["id", "v"])
                self.assertFalse(report["column_sets_verified"])
        result = self.run_verify(b"", b"")
        self.assertEqual(result.returncode, 0, result.stdout)
        report = json.loads(result.stdout)
        self.assertTrue(report["equal"])
        self.assertFalse(report["column_sets_verified"])

    def test_same_file_through_hard_link_is_rejected(self):
        result = self.run_verify(b'{"id":1}\n', None)
        self.assertEqual(result.returncode, 2, result.stdout)
        self.assertIn("different files", result.stdout)

    def test_utf8_bom_and_crlf_are_accepted(self):
        row = '{"id":1,"name":"客户"}'.encode()
        result = self.run_verify(b"\xef\xbb\xbf" + row + b"\r\n", row + b"\n")
        self.assertEqual(result.returncode, 0, result.stdout)
        report = json.loads(result.stdout)
        self.assertTrue(report["equal"])
        self.assertTrue(report["column_sets_verified"])
