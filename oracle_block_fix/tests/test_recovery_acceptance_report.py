import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from disk_recovery.recovery_report import (build_recovery_report, write_recovery_report,
                                           compare_table_manifests, build_table_manifest,
                                           build_database_manifest)


class RecoveryAcceptanceReportTests(unittest.TestCase):
    def test_builds_deterministic_streaming_table_manifest(self):
        schema = {'columns': [{'name': 'id', 'type': 'int'},
                             {'name': 'payload', 'type': 'blob'}]}
        rows = iter([{'id': 1, 'payload': b'abc'},
                     {'payload': b'\\x00\\xff', 'id': 2}])
        manifest = build_table_manifest('app.items', rows, schema=schema, order_by='PRIMARY KEY (id)')
        self.assertEqual(manifest['record_count'], 2)
        self.assertEqual(len(manifest['sha256']), 64)
        self.assertEqual(len(manifest['schema_sha256']), 64)
        self.assertEqual(manifest['canonicalization'], 'ore-json-row-v1')

    def test_table_manifest_requires_stable_ordering_and_mapping_rows(self):
        with self.assertRaisesRegex(ValueError, 'order_by'):
            build_table_manifest('t', [], schema={}, order_by='')
        with self.assertRaisesRegex(ValueError, 'mappings'):
            build_table_manifest('t', [1], schema={}, order_by='id')

    def test_database_manifest_compares_source_and_target_table_data(self):
        schema = {'columns': ['id', 'value']}
        source = build_database_manifest({'t': {'rows': [{'id': 1, 'value': 'x'}],
                                                  'schema': schema, 'order_by': 'id'}})
        target = build_database_manifest({'t': {'rows': [{'value': 'x', 'id': 1}],
                                                  'schema': schema, 'order_by': 'id'}})
        result = compare_table_manifests(source['tables'], target['tables'])
        self.assertTrue(result['passed'])

    def test_report_verifies_outputs_and_aggregates_failures(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "recovered.bin"
            payload = b"database-page-data"
            path.write_bytes(payload)
            entries = [
                {"record": 7, "recovered": True, "output": str(path),
                 "size": len(payload)},
                {"record": 8, "recovered": False, "error": "extent mapping gap"},
            ]
            report = build_recovery_report("ntfs", "disk.img", entries,
                                           records_seen=9)
            self.assertEqual(report["records_seen"], 9)
            self.assertEqual(report["outputs_recovered"], 1)
            self.assertEqual(report["outputs_failed"], 1)
            self.assertEqual(report["files"][0]["sha256"],
                             hashlib.sha256(payload).hexdigest())
            self.assertTrue(report["files"][0]["integrity_verified"])
            self.assertEqual(report["errors"][0]["reason"], "extent mapping gap")

    def test_report_detects_output_size_mismatch(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "recovered.bin"
            path.write_bytes(b"short")
            report = build_recovery_report(
                "xfs", "disk.img",
                [{"recovered": True, "output": str(path), "size": 100}])
            self.assertEqual(report["outputs_failed"], 1)
            self.assertFalse(report["files"][0]["integrity_verified"])

    def test_report_is_atomically_persisted_as_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "reports" / "acceptance.json"
            report = build_recovery_report("mysql", "table.ibd", [], records_seen=0)
            write_recovery_report(path, report)
            self.assertEqual(json.loads(path.read_text())["format"],
                             "ore-recovery-acceptance-v1")
            self.assertFalse(path.with_name(path.name + ".tmp").exists())


    def test_compares_table_record_counts_and_sha256(self):
        digest = 'a' * 64
        result = compare_table_manifests(
            {'db.t': {'record_count': 10, 'sha256': digest}},
            {'db.t': {'record_count': 10, 'sha256': digest.upper()}})
        self.assertTrue(result['passed'])
        self.assertEqual(result['tables_passed'], 1)

    def test_reports_row_count_digest_schema_and_missing_table_failures(self):
        result = compare_table_manifests(
            {'a': {'record_count': 10, 'sha256': 'a' * 64, 'schema_sha256': 'x'},
             'b': {'record_count': 5, 'sha256': 'b' * 64}},
            {'a': {'record_count': 9, 'sha256': 'a' * 64, 'schema_sha256': 'y'},
             'b': {'record_count': 5, 'sha256': 'c' * 64},
             'c': {'record_count': 1, 'sha256': 'd' * 64}})
        self.assertFalse(result['passed'])
        reasons = {item['reason'] for item in result['tables']}
        self.assertEqual(reasons, {'table record count mismatch', 'table SHA-256 mismatch',
                                   'table missing from source or target manifest'})

    def test_recovery_report_distinguishes_file_only_from_data_acceptance(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / 'output.bin'
            output.write_bytes(b'data')
            entry = {'recovered': True, 'output': str(output), 'size': 4}
            file_only = build_recovery_report('mysql', 'source', [entry])
            self.assertEqual(file_only['acceptance_level'], 'file-integrity-only')
            self.assertIsNone(file_only['acceptance_passed'])
            validation = compare_table_manifests(
                {'t': {'record_count': 1, 'sha256': 'a' * 64}},
                {'t': {'record_count': 1, 'sha256': 'a' * 64}})
            complete = build_recovery_report('mysql', 'source', [entry],
                                             data_validation=validation)
            self.assertEqual(complete['acceptance_level'], 'data-and-file')
            self.assertTrue(complete['data_validation_passed'])


    def test_any_failed_output_prevents_acceptance_pass(self):
        report = build_recovery_report('ntfs', 'disk.img',
            [{'recovered': False, 'output': '', 'error': 'bad extent'}])
        self.assertFalse(report['file_integrity_passed'])
        self.assertFalse(report['acceptance_passed'])
        self.assertEqual(report['acceptance_level'], 'failed')


    def test_report_surfaces_unverified_xfs_refcount_metadata_warning(self):
        report = build_recovery_report('xfs', 'volume.img',
            [{'recovered': False, 'error': 'data not carved', 'reflink_enabled': True,
              'refcount_btree_verified': False,
              'refcount_errors': [{'agno': 1, 'reason': 'CRC32C mismatch'}]}])
        self.assertTrue(any('not fully verified' in item['reason'] for item in report['warnings']))
        self.assertTrue(any('CRC32C mismatch' in item['reason'] for item in report['warnings']))


if __name__ == "__main__":
    unittest.main()
