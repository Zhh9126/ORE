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
        return mock.patch("recovery.ora_online._sqlplus_cmd",
                          return_value=(["sqlplus"], "connect test/test@//db")),
               mock.patch("recovery.ora_online._run_sqlplus", side_effect=run)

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
