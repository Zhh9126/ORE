import unittest
from unittest import mock

from recovery.ora_online import probe_oracle_recovery_evidence


class OracleHistoryEvidenceTests(unittest.TestCase):
    def _run_with_rows(self, mapping, failures=()):
        def run(_cmd, script, timeout=45):
            for token, output in mapping.items():
                if token in script:
                    return output
            for token in failures:
                if token in script:
                    raise RuntimeError("ORA-00942: table or view does not exist")
            return ""
        return (
            mock.patch("recovery.ora_online._sqlplus_cmd",
                       return_value=(["sqlplus"], "connect test/test@//db")),
            mock.patch("recovery.ora_online._run_sqlplus", side_effect=run),
        )

    def test_probe_parses_undo_flashback_redo_archive_and_recyclebin(self):
        mapping = {
            "FROM v$database": "DATABASE~|~ORCL~|~12345~|~900001~|~NO",
            "FROM v$parameter": "UNDO~|~1800",
            "FROM v$undostat": "UNDOSTAT~|~1500~|~900~|~2026-12-26 12:00:00",
            "FROM v$flashback_database_log": "FLASHLOG~|~0~|~~|~0~|~0",
            "FROM v$archived_log": (
                "ARCHIVE~|~1~|~99~|~1~|~10~|~8\n"
                "ARCHIVE~|~2~|~99~|~1~|~8~|~8"),
            "FROM v$log": "REDO~|~3~|~1~|~1",
            "FROM dba_recyclebin": "RECYCLEBIN~|~4",
            "FROM all_tab_columns": "DICTIONARY~|~1",
            "FROM dba_flashback_archive": "FLASHARCHIVE~|~2",
        }
        p1, p2 = self._run_with_rows(mapping)
        with p1, p2:
            result = probe_oracle_recovery_evidence(
                "sys", "secret", "//db:1521/orcl", as_sysdba=True)
        self.assertEqual(result["database"]["current_scn"], 900001)
        self.assertEqual(result["undo"]["tuned_retention_seconds"], 1500)
        self.assertTrue(result["evidence"]["undo_activity_observed"])
        self.assertTrue(result["evidence"]["archived_redo"])
        self.assertTrue(result["archive_ranges"][0]["gap_suspected"])
        self.assertFalse(result["evidence"]["flashback_database"])
        self.assertEqual(result["recyclebin"]["items"], 4)
        self.assertFalse(result["source_mutation"])
        self.assertFalse(result["recovery_started"])

    def test_os_authenticated_sysdba_probe_and_restore_point_only_state(self):
        calls = []
        def run(cmd, script, timeout=45):
            calls.append(cmd)
            if "FROM v$database" in script:
                return "DATABASE~|~ORCL~|~10~|~20~|~RESTORE POINT ONLY"
            if "FROM v$parameter" in script:
                return "UNDO~|~300"
            if "FROM v$undostat" in script:
                return "UNDOSTAT~|~200~|~30~|~"
            if "FROM v$log" in script:
                return "REDO~|~2~|~1~|~0"
            return ""
        with mock.patch("recovery.orchestrator._sqlplus", return_value="sqlplus"), \
             mock.patch("recovery.ora_online._run_sqlplus", side_effect=run):
            result = probe_oracle_recovery_evidence("", "", "orcl", as_sysdba=True)
        self.assertTrue(calls)
        self.assertEqual(calls[0], ["sqlplus", "-S", "/ as sysdba"])
        self.assertTrue(result["evidence"]["flashback_database"])
        self.assertEqual(result["database"]["flashback_database_state"], "RESTORE POINT ONLY")

    def test_missing_dynamic_view_is_a_warning_not_a_total_probe_failure(self):
        mapping = {
            "FROM v$database": "DATABASE~|~ORCL~|~12345~|~900001~|~NO",
            "FROM v$parameter": "UNDO~|~900",
            "FROM v$undostat": "UNDOSTAT~|~0~|~0~|~",
            "FROM v$log": "REDO~|~2~|~1~|~0",
            "FROM user_recyclebin": "RECYCLEBIN_USER~|~0",
            "FROM all_tab_columns": "DICTIONARY~|~1",
        }
        p1, p2 = self._run_with_rows(mapping, failures=(
            "FROM v$flashback_database_log", "FROM dba_recyclebin",
            "FROM dba_flashback_archive"))
        with p1, p2:
            result = probe_oracle_recovery_evidence(
                "app", "secret", "db:1521/svc")
        self.assertTrue(result["evidence"]["online"])
        self.assertFalse(result["evidence"]["undo_activity_observed"])
        self.assertTrue(result["evidence"]["redo"])
        self.assertTrue(result["warnings"])
        self.assertFalse(result["recovery_started"])

    def test_orchestrator_plan_uses_measured_undo_evidence(self):
        from recovery.orchestrator import DBConn, ProbeResult, plan, _probe_dict
        target = DBConn(kind="oracle", user="app", host="db", port=1521, sid="orcl")
        positive = ProbeResult(db_online=True, db_kind="oracle",
                               recovery_evidence={
                                   "evidence": {"undo_activity_observed": True},
                                   "undo": {"tuned_retention_seconds": 600},
                               })
        selected = plan(target, "delete", positive)
        self.assertIn("Flashback Query", selected.steps[0])
        self.assertTrue(any("estimate" in w for w in selected.warnings))
        self.assertIn("recovery_evidence", _probe_dict(positive))

        negative = ProbeResult(db_online=True, db_kind="oracle",
                               recovery_evidence={"evidence": {}, "undo": {}})
        cautious = plan(target, "delete", negative)
        self.assertIn("do not generate inverse SQL", cautious.steps[1])
        self.assertTrue(cautious.warnings)

    def test_probe_sql_is_read_only_and_does_not_return_credentials(self):
        seen = []
        def run(_cmd, script, timeout=45):
            seen.append(script)
            if "FROM v$database" in script:
                return "DATABASE~|~ORCL~|~1~|~2~|~NO"
            if "FROM v$parameter" in script:
                return "UNDO~|~300"
            if "FROM v$undostat" in script:
                return "UNDOSTAT~|~100~|~10~|~"
            if "FROM v$log" in script:
                return "REDO~|~2~|~1~|~0"
            if "FROM all_tab_columns" in script:
                return "DICTIONARY~|~1"
            return ""
        with mock.patch("recovery.ora_online._sqlplus_cmd",
                        return_value=(["sqlplus"], "connect sys/hidden@//db")), \
             mock.patch("recovery.ora_online._run_sqlplus", side_effect=run):
            result = probe_oracle_recovery_evidence(
                "sys", "hidden", "//db:1521/orcl", as_sysdba=True)
        combined = "\n".join(seen).upper()
        self.assertNotIn("INSERT ", combined)
        self.assertNotIn("UPDATE ", combined)
        self.assertNotIn("DELETE ", combined)
        self.assertNotIn("HIDDEN", str(result).upper())


if __name__ == "__main__":
    unittest.main()
