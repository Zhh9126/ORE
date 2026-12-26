import unittest

from disk_recovery.recovery_report import (
    build_dbapi_database_manifest, compare_database_manifests,
    build_unified_acceptance_report,
)


class FakeCursor:
    def __init__(self, schema_rows, data_rows):
        self.schema_rows = schema_rows
        self.data_rows = data_rows
        self.description = None
        self.rows = []
        self.closed = False

    def execute(self, sql, params=()):
        if sql.startswith("SCHEMA"):
            self.description = [("column_name",), ("data_type",)]
            self.rows = list(self.schema_rows)
        else:
            self.description = [("id",), ("payload",)]
            self.rows = list(self.data_rows)

    def fetchall(self):
        return list(self.rows)

    def fetchmany(self, size):
        batch, self.rows = self.rows[:size], self.rows[size:]
        return batch

    def close(self):
        self.closed = True


class FakeConnection:
    def __init__(self, schema_rows, data_rows):
        self.schema_rows = schema_rows
        self.data_rows = data_rows

    def cursor(self):
        return FakeCursor(self.schema_rows, self.data_rows)


class UnifiedAcceptanceTests(unittest.TestCase):
    def manifest(self, rows):
        connection = FakeConnection(
            [("id", "integer"), ("payload", "blob")], rows)
        return build_dbapi_database_manifest(connection, {
            "public.items": {
                "schema_sql": "SCHEMA items",
                "data_sql": "SELECT id, payload FROM items ORDER BY id",
                "order_by": "PRIMARY KEY (id)",
            }
        }, fetch_size=1)

    def test_dbapi_manifest_streams_rows_and_compares_source_target(self):
        source = self.manifest([(1, b"alpha"), (2, b"\x00\xff")])
        target = self.manifest([(1, b"alpha"), (2, b"\x00\xff")])
        comparison = compare_database_manifests(source, target)
        self.assertTrue(comparison["passed"])
        self.assertEqual(comparison["tables_total"], 1)
        self.assertEqual(source["tables"]["public.items"]["record_count"], 2)

    def test_dbapi_manifest_detects_target_row_change(self):
        source = self.manifest([(1, b"alpha")])
        target = self.manifest([(1, b"beta")])
        comparison = compare_database_manifests(source, target)
        self.assertFalse(comparison["passed"])
        self.assertEqual(comparison["tables_failed"], 1)

    def test_unified_report_requires_all_four_engines_and_both_databases(self):
        engine_reports = {
            name: {"acceptance_passed": True, "acceptance_level": "verified"}
            for name in ("mysql", "postgresql", "ntfs", "xfs")
        }
        databases = {
            name: {"passed": True, "tables_total": 3, "tables_passed": 3,
                   "tables_failed": 0, "tables": [{"passed": True}] * 3}
            for name in ("mysql", "postgresql")
        }
        result = build_unified_acceptance_report(engine_reports, databases)
        self.assertTrue(result["acceptance_passed"])
        self.assertEqual(result["acceptance_level"], "full-end-to-end")
        del engine_reports["xfs"]
        result = build_unified_acceptance_report(engine_reports, databases)
        self.assertFalse(result["acceptance_passed"])

    def test_unified_report_fails_when_one_database_table_differs(self):
        engine_reports = {
            name: {"acceptance_passed": True}
            for name in ("mysql", "postgresql", "ntfs", "xfs")
        }
        databases = {
            "mysql": {"passed": True, "tables_total": 2, "tables_passed": 2,
                      "tables_failed": 0, "tables": [{"passed": True}] * 2},
            "postgresql": {"passed": False, "tables_total": 2, "tables_passed": 1,
                           "tables_failed": 1, "tables": [{"passed": True}, {"passed": False}]},
        }
        self.assertFalse(build_unified_acceptance_report(
            engine_reports, databases)["acceptance_passed"])


if __name__ == "__main__":
    unittest.main()
