import unittest

from recovery.scenario_planner import (
    normalize_engine, normalize_scenario, plan_recovery,
)


class RecoveryScenarioPlannerTests(unittest.TestCase):
    def test_engine_aliases_cover_six_database_families(self):
        self.assertEqual(normalize_engine("pg"), "postgresql")
        self.assertEqual(normalize_engine("DM"), "dameng")
        self.assertEqual(normalize_engine("KES"), "kingbase")
        self.assertEqual(normalize_engine("openGauss"), "opengauss")
        self.assertEqual(normalize_engine("oracle"), "oracle")
        self.assertEqual(normalize_engine("mysql"), "mysql")

    def test_scenario_aliases_normalize_common_incidents(self):
        self.assertEqual(normalize_scenario("DELETE"), "delete_rows")
        self.assertEqual(normalize_scenario("drop table"), "drop_table")
        self.assertEqual(normalize_scenario("TRUNCATE"), "truncate_table")
        self.assertEqual(normalize_scenario("corrupt-block"), "data_corruption")

    def test_unknown_engine_and_scenario_fail_closed(self):
        with self.assertRaisesRegex(ValueError, "unsupported database engine"):
            plan_recovery("sqlite", "delete", {})
        with self.assertRaisesRegex(ValueError, "unsupported recovery scenario"):
            plan_recovery("mysql", "flashback_magic", {})

    def test_mysql_binlog_is_recommended_only_when_evidence_exists(self):
        result = plan_recovery("mysql", "delete", {"binlog": True})
        self.assertEqual(result["status"], "ready")
        self.assertEqual(result["recommended_strategy"], "mysql_binlog_flashback")
        self.assertFalse(result["execution_started"])
        self.assertFalse(result["source_mutation"])

    def test_postgresql_wal_path_requires_explicit_wal_evidence(self):
        absent = plan_recovery("postgres", "delete", {"online": True})
        self.assertEqual(absent["status"], "insufficient_evidence")
        present = plan_recovery("postgres", "delete", {"wal": True})
        self.assertEqual(present["recommended_strategy"], "pg_wal_reconstruction")

    def test_oracle_flashback_has_priority_over_offline_mining(self):
        result = plan_recovery(
            "oracle", "update", {"online": True, "undo": True,
                                 "datafile": True, "dictionary": True})
        self.assertEqual(result["recommended_strategy"], "oracle_flashback_versions")
        self.assertEqual(result["candidates"][0]["readiness"], "implemented")

    def test_drop_table_and_truncate_are_distinct_scenarios(self):
        drop = plan_recovery("mysql", "drop_table", {"datafile": True})
        truncate = plan_recovery("mysql", "truncate_table", {"datafile": True})
        self.assertEqual(drop["scenario"], "drop_table")
        self.assertEqual(truncate["scenario"], "truncate_table")
        self.assertNotEqual(drop["candidates"][1]["label"], truncate["candidates"][1]["label"])

    def test_partial_paths_are_never_automatically_recommended(self):
        result = plan_recovery("opengauss", "update", {"online": True, "undo": True})
        self.assertEqual(result["status"], "evidence_only")
        self.assertIsNone(result["recommended_strategy"])
        self.assertTrue(any(c["eligible"] and c["readiness"] == "planned"
                            for c in result["candidates"]))

    def test_missing_evidence_is_reported_per_candidate(self):
        result = plan_recovery("dameng", "delete", {"datafile": True})
        dbf = next(c for c in result["candidates"] if c["id"] == "dm_dbf_mining")
        self.assertEqual(dbf["missing_evidence"], ["dictionary"])
        self.assertFalse(dbf["eligible"])

    def test_invalid_evidence_types_are_rejected(self):
        with self.assertRaisesRegex(TypeError, "must be booleans"):
            plan_recovery("mysql", "delete", {"binlog": "yes"})
        with self.assertRaisesRegex(TypeError, "must be a mapping"):
            plan_recovery("mysql", "delete", None)

    def test_unknown_evidence_keys_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "unknown evidence keys"):
            plan_recovery("mysql", "delete", {"binlog": True, "password": True})

    def test_every_supported_engine_has_seven_incident_scenarios(self):
        engines = ("oracle", "mysql", "postgresql", "dameng", "kingbase", "opengauss")
        scenarios = ("delete", "update", "drop_table", "truncate_table",
                     "drop_database", "data_corruption", "datafile_loss")
        for engine in engines:
            for scenario in scenarios:
                result = plan_recovery(engine, scenario, {})
                self.assertEqual(result["status"], "insufficient_evidence")
                self.assertTrue(result["candidates"], (engine, scenario))


class RecoveryPlannerEntryPointTests(unittest.TestCase):
    def test_web_api_returns_plan_without_starting_recovery(self):
        from web.api import ApiHandler
        response = ApiHandler().handle("/api/recovery/plan", {
            "engine": ["mysql"], "scenario": ["delete"], "binlog": ["true"],
        })
        self.assertTrue(response["ok"], response)
        self.assertEqual(response["data"]["recommended_strategy"],
                         "mysql_binlog_flashback")
        self.assertFalse(response["data"]["execution_started"])
        self.assertFalse(response["data"]["source_mutation"])

    def test_web_api_rejects_non_boolean_evidence(self):
        from web.api import ApiHandler
        response = ApiHandler().handle("/api/recovery/plan", {
            "engine": ["mysql"], "scenario": ["delete"], "binlog": ["yes"],
        })
        self.assertFalse(response["ok"])
        self.assertIn("true or false", response["message"])

    def test_cli_recovery_plan_command_is_registered_and_runnable(self):
        import contextlib
        import io
        import json
        from cli.commands import CliRunner
        from core import constants as C

        output = io.StringIO()
        runner = CliRunner(argv=["recovery-plan", "mysql", "delete", "binlog=true"])
        with contextlib.redirect_stdout(output):
            code = runner.run()
        self.assertEqual(code, C.EXIT_OK)
        result = json.loads(output.getvalue())
        self.assertEqual(result["recommended_strategy"], "mysql_binlog_flashback")
        self.assertFalse(result["execution_started"])

    def test_cli_rejects_invalid_evidence_boolean(self):
        from cli.commands import CliRunner
        from core import constants as C
        runner = CliRunner(argv=["recovery-plan", "mysql", "delete", "binlog=yes"])
        self.assertEqual(runner.run(), C.EXIT_ARG)


if __name__ == "__main__":
    unittest.main()
