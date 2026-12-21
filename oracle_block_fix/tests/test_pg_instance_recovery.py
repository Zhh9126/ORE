import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import subprocess

from pgrec.instance_recovery import (
    TimelineError, parse_timeline_history, prepare_recovery_instance,
    validate_timeline_history_file, validate_timeline_history_chain,
    start_recovery_instance, stop_recovery_instance, inspect_recovery_instance,
    write_instance_recovery_report,
)


class TimelineHistoryTests(unittest.TestCase):
    def test_parses_parent_chain_and_switchpoints(self):
        result = parse_timeline_history(
            "# PostgreSQL timeline history\n1 0/1000000 first fork\n2 0/2000000 second fork\n",
            target_timeline=3)
        self.assertEqual([row["parent_timeline"] for row in result["ancestry"]], [1, 2])
        self.assertEqual(result["parent_timeline"], 2)
        self.assertEqual(result["switch_lsn"], "0/2000000")

    def test_rejects_nonmonotonic_duplicate_and_future_parent(self):
        for content, target, reason in (
            ("1 0/2000000 fork\n2 0/1000000 fork\n", 3, "monotonic"),
            ("1 0/1000000 fork\n1 0/2000000 fork\n", 3, "repeated"),
            ("4 0/1000000 fork\n", 3, "precede"),
            ("bad line\n", 3, "invalid"),
        ):
            with self.subTest(content=content), self.assertRaisesRegex(TimelineError, reason):
                parse_timeline_history(content, target_timeline=target)

    def test_history_filename_must_match_target(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "00000003.history"
            path.write_text("1 0/1000000 fork\n", encoding="utf-8")
            self.assertEqual(validate_timeline_history_file(path)["target_timeline"], 3)
            with self.assertRaisesRegex(TimelineError, "filename"):
                validate_timeline_history_file(path, target_timeline=4)


class NativeRecoveryPreparationTests(unittest.TestCase):
    def make_backup(self, root):
        backup = root / "base"
        (backup / "global").mkdir(parents=True)
        (backup / "PG_VERSION").write_text("16\n", encoding="ascii")
        (backup / "global" / "pg_control").write_bytes(b"control")
        (backup / "postgresql.auto.conf").write_text("# existing\n", encoding="utf-8")
        return backup

    def test_prepares_separate_native_replay_instance_without_source_mutation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            backup = self.make_backup(root)
            original = (backup / "postgresql.auto.conf").read_bytes()
            target = root / "recovery"
            result = prepare_recovery_instance(
                backup, target, restore_command="cp /archive/%f %p",
                target_lsn="0/ABCDEF", target_timeline="latest", port=55439)
            self.assertTrue((target / "recovery.signal").is_file())
            config = (target / "postgresql.auto.conf").read_text(encoding="utf-8")
            self.assertIn("recovery_target_lsn = '0/ABCDEF'", config)
            self.assertIn("recovery_target_action = 'pause'", config)
            self.assertIn("listen_addresses = ''", config)
            self.assertEqual((backup / "postgresql.auto.conf").read_bytes(), original)
            self.assertFalse(result["promoted"])
            self.assertFalse(result["source_modified"])
            self.assertEqual(result["replay_engine"], "postgresql-native")

    def test_rejects_overwrite_and_invalid_targets(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            backup = self.make_backup(root)
            target = root / "recovery"
            target.mkdir()
            with self.assertRaisesRegex(TimelineError, "already exists"):
                prepare_recovery_instance(backup, target, restore_command="cp %f %p")
            for kwargs, reason in (
                ({"target_lsn": "bad"}, "LSN"),
                ({"target_lsn": "0/1", "target_time": "2026-01-01"}, "exactly one"),
                ({"target_action": "promote", "target_lsn": "0/1"}, "pause or shutdown"),
                ({"port": 80, "target_lsn": "0/1"}, "port"),
                ({"restore_command": "cp %f %p\nrm -rf /", "target_lsn": "0/1"}, "single line"),
            ):
                with self.subTest(kwargs=kwargs), self.assertRaisesRegex(TimelineError, reason):
                    prepare_recovery_instance(
                        backup, root / ("target-" + str(len(kwargs))), **{
                            "restore_command": kwargs.pop("restore_command", "cp %f %p"),
                            **kwargs})


    def test_start_uses_pg_ctl_native_replay_and_never_promotes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            backup = self.make_backup(root)
            target = root / 'recovery'
            prepare_recovery_instance(backup, target, restore_command='cp %f %p', target_lsn='0/ABCDEF')
            version = subprocess.CompletedProcess([], 0, 'pg_ctl (PostgreSQL) 16.4', '')
            started = subprocess.CompletedProcess([], 0, 'server started', '')
            status = subprocess.CompletedProcess([], 0, 'server is running', '')
            with patch('pgrec.instance_recovery.shutil.which', return_value='/usr/bin/pg_ctl'), \
                 patch('pgrec.instance_recovery.os.path.isfile', return_value=True), \
                 patch('pgrec.instance_recovery.subprocess.run', side_effect=[version, started, status]) as run:
                result = start_recovery_instance(target)
            self.assertTrue(result['server_started'])
            self.assertEqual(result['wal_replay_engine'], 'postgresql-native')
            self.assertFalse(result['promoted'])
            self.assertEqual(run.call_count, 3)
            self.assertIn('start', run.call_args_list[1].args[0])

    def test_stop_is_scoped_to_explicit_recovery_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            backup = self.make_backup(root)
            target = root / 'recovery'
            prepare_recovery_instance(backup, target, restore_command='cp %f %p', target_lsn='0/ABCDEF')
            (target / 'ore-recovery.log').write_text('', encoding='utf-8')
            (target / 'PG_VERSION').write_text('16', encoding='ascii')
            version = subprocess.CompletedProcess([], 0, 'pg_ctl (PostgreSQL) 16.4', '')
            stopped = subprocess.CompletedProcess([], 0, 'server stopped', '')
            with patch('pgrec.instance_recovery.shutil.which', return_value='/usr/bin/pg_ctl'), \
                 patch('pgrec.instance_recovery.os.path.isfile', return_value=True), \
                 patch('pgrec.instance_recovery.subprocess.run', side_effect=[version, stopped]) as run:
                result = stop_recovery_instance(target)
            self.assertTrue(result['server_stopped'])
            self.assertIn(str(target), run.call_args.args[0])


    def test_validates_full_timeline_history_chain(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / '00000002.history').write_text('1 0/1000000 fork-2\n', encoding='utf-8')
            (root / '00000003.history').write_text('1 0/1000000 fork-2\n2 0/2000000 fork-3\n', encoding='utf-8')
            result = validate_timeline_history_chain(
                root, target_timeline=3, base_timeline=1)
            self.assertTrue(result['validated'])
            self.assertEqual([item['target_timeline'] for item in result['history_chain']], [3, 2])

    def test_rejects_timeline_history_prefix_mismatch(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / '00000002.history').write_text('1 0/1100000 wrong\n', encoding='utf-8')
            (root / '00000003.history').write_text('1 0/1000000 fork-2\n2 0/2000000 fork-3\n', encoding='utf-8')
            with self.assertRaisesRegex(TimelineError, 'prefix mismatch'):
                validate_timeline_history_chain(root, target_timeline=3, base_timeline=1)

    def test_rejects_symlinked_tablespace_in_base_backup(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            backup = self.make_backup(root)
            external = root / 'external-tablespace'
            external.mkdir()
            (backup / 'pg_tblspc').mkdir()
            (backup / 'pg_tblspc' / '1').symlink_to(external, target_is_directory=True)
            with self.assertRaisesRegex(TimelineError, 'symlinks'):
                prepare_recovery_instance(backup, root / 'isolated', restore_command='cp %f %p')


    def test_writes_postgres_native_replay_report_with_data_validation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            digest = 'a' * 64
            validation = {"passed": True, "tables_total": 1, "tables_passed": 1,
                          "tables_failed": 0, "tables": []}
            report = write_instance_recovery_report(
                root / 'pg-recovery.json',
                {"target_data_directory": str(root / 'target'),
                 "server_started": True, "wal_replay_engine": "postgresql-native",
                 "promoted": False},
                source_backup=root / 'base', data_validation=validation)
            self.assertEqual(report['acceptance_level'], 'data-and-instance')
            self.assertFalse(report['instance_recovery']['promoted'])
            self.assertIsNone(report['records_seen'])
            self.assertEqual(report['records_seen_kind'], 'wal-records-replayed')
            self.assertTrue((root / 'pg-recovery.json').is_file())


    def test_inspects_paused_replay_lsn_and_read_only_handoff(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / 'recovery'
            target.mkdir()
            (target / 'PG_VERSION').write_text('16', encoding='ascii')
            (target / 'ore-recovery.log').write_text('', encoding='utf-8')
            completed = subprocess.CompletedProcess([], 0, 't|0/ABCDEF|paused\n', '')
            with patch('pgrec.instance_recovery.shutil.which', return_value='/usr/bin/psql'), \
                 patch('pgrec.instance_recovery.os.path.isfile', return_value=True), \
                 patch('pgrec.instance_recovery.subprocess.run', return_value=completed) as run:
                result = inspect_recovery_instance(target, port=55439)
            self.assertTrue(result['in_recovery'])
            self.assertEqual(result['replay_lsn'], '0/ABCDEF')
            self.assertEqual(result['replay_pause_state'], 'paused')
            self.assertTrue(result['read_only_handoff_ready'])
            self.assertFalse(result['write_handoff_ready'])
            self.assertIn('pg_is_in_recovery()', run.call_args.args[0][-1])
            self.assertIn('pg_get_wal_replay_pause_state()', run.call_args.args[0][-1])

    def test_rejects_malformed_replay_status(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / 'recovery'
            target.mkdir()
            (target / 'PG_VERSION').write_text('16', encoding='ascii')
            (target / 'ore-recovery.log').write_text('', encoding='utf-8')
            completed = subprocess.CompletedProcess([], 0, 'unknown', '')
            with patch('pgrec.instance_recovery.shutil.which', return_value='/usr/bin/psql'), \
                 patch('pgrec.instance_recovery.os.path.isfile', return_value=True), \
                 patch('pgrec.instance_recovery.subprocess.run', return_value=completed):
                with self.assertRaisesRegex(TimelineError, 'malformed output'):
                    inspect_recovery_instance(target)


    def test_requires_exactly_one_recovery_target(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            backup = self.make_backup(root)
            with self.assertRaisesRegex(TimelineError, 'exactly one recovery target'):
                prepare_recovery_instance(backup, root / 'no-target', restore_command='cp %f %p')
            with self.assertRaisesRegex(TimelineError, 'exactly one recovery target'):
                prepare_recovery_instance(backup, root / 'two-targets',
                                          restore_command='cp %f %p',
                                          target_lsn='0/1', target_name='consistent-point')


    def test_refuses_pg_ctl_major_version_mismatch(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            backup = self.make_backup(root)
            target = root / 'recovery'
            prepare_recovery_instance(backup, target, restore_command='cp %f %p', target_lsn='0/ABCDEF')
            version = subprocess.CompletedProcess([], 0, 'pg_ctl (PostgreSQL) 15.8', '')
            with patch('pgrec.instance_recovery.shutil.which', return_value='/usr/bin/pg_ctl'), \
                 patch('pgrec.instance_recovery.os.path.isfile', return_value=True), \
                 patch('pgrec.instance_recovery.subprocess.run', return_value=version):
                with self.assertRaisesRegex(TimelineError, 'major version'):
                    start_recovery_instance(target)


    def test_active_wal_replay_is_not_marked_stable_for_read_only_handoff(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / 'recovery'
            target.mkdir()
            (target / 'PG_VERSION').write_text('16', encoding='ascii')
            (target / 'ore-recovery.log').write_text('', encoding='utf-8')
            completed = subprocess.CompletedProcess([], 0, 't|0/ABCDEF|not paused\n', '')
            with patch('pgrec.instance_recovery.shutil.which', return_value='/usr/bin/psql'), \
                 patch('pgrec.instance_recovery.os.path.isfile', return_value=True), \
                 patch('pgrec.instance_recovery.subprocess.run', return_value=completed):
                result = inspect_recovery_instance(target)
            self.assertFalse(result['read_only_handoff_ready'])
            self.assertFalse(result['write_handoff_ready'])
            self.assertIn('not paused yet', result['warning'])


    def test_pitr_lsn_target_must_be_reached_before_read_only_handoff(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / 'recovery'
            target.mkdir()
            (target / 'ore-recovery.log').write_text('', encoding='utf-8')
            (target / 'PG_VERSION').write_text('16', encoding='ascii')
            completed = subprocess.CompletedProcess([], 0, 't|0/ABCDEF|paused\n', '')
            with patch('pgrec.instance_recovery.shutil.which', return_value='/usr/bin/psql'), \
                 patch('pgrec.instance_recovery.os.path.isfile', return_value=True), \
                 patch('pgrec.instance_recovery.subprocess.run', return_value=completed):
                reached = inspect_recovery_instance(target, expected_target_lsn='0/ABCDEF')
                not_reached = inspect_recovery_instance(target, expected_target_lsn='0/ABCFF0')
            self.assertTrue(reached['target_lsn_reached'])
            self.assertTrue(reached['read_only_handoff_ready'])
            self.assertFalse(not_reached['target_lsn_reached'])
            self.assertFalse(not_reached['read_only_handoff_ready'])
            self.assertIn('has not reached', not_reached['warning'])

    def test_rejects_invalid_expected_pitr_lsn(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / 'recovery'
            target.mkdir()
            (target / 'ore-recovery.log').write_text('', encoding='utf-8')
            (target / 'PG_VERSION').write_text('16', encoding='ascii')
            with self.assertRaisesRegex(TimelineError, 'invalid PostgreSQL WAL LSN'):
                inspect_recovery_instance(target, expected_target_lsn='not-an-lsn')

    def test_postgres_12_13_pause_boolean_confirms_actual_paused_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / 'recovery'
            target.mkdir()
            (target / 'ore-recovery.log').write_text('', encoding='utf-8')
            (target / 'PG_VERSION').write_text('13', encoding='ascii')
            completed = subprocess.CompletedProcess([], 0, 't|0/ABCDEF|t\n', '')
            with patch('pgrec.instance_recovery.shutil.which', return_value='/usr/bin/psql'), \
                 patch('pgrec.instance_recovery.os.path.isfile', return_value=True), \
                 patch('pgrec.instance_recovery.subprocess.run', return_value=completed) as run:
                result = inspect_recovery_instance(target)
            self.assertTrue(result['read_only_handoff_ready'])
            self.assertEqual(result['pause_confirmation'], 'pg_is_wal_replay_paused')
            self.assertEqual(result['replay_pause_state'], 'paused')
            self.assertEqual(result['warning'], '')
            self.assertIn('pg_is_wal_replay_paused()', run.call_args.args[0][-1])
            self.assertNotIn('pg_get_wal_replay_pause_state()', run.call_args.args[0][-1])

    def test_postgres_12_13_active_replay_is_not_read_only_ready(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / 'recovery'
            target.mkdir()
            (target / 'ore-recovery.log').write_text('', encoding='utf-8')
            (target / 'PG_VERSION').write_text('12', encoding='ascii')
            completed = subprocess.CompletedProcess([], 0, 't|0/ABCDEF|f\n', '')
            with patch('pgrec.instance_recovery.shutil.which', return_value='/usr/bin/psql'), \
                 patch('pgrec.instance_recovery.os.path.isfile', return_value=True), \
                 patch('pgrec.instance_recovery.subprocess.run', return_value=completed):
                result = inspect_recovery_instance(target)
            self.assertFalse(result['read_only_handoff_ready'])
            self.assertEqual(result['replay_pause_state'], 'not paused')
            self.assertIn('return true', result['warning'])

    def test_rejects_pre_postgresql_12_recovery_signal_workflow(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            backup = self.make_backup(root)
            (backup / 'PG_VERSION').write_text('11', encoding='ascii')
            with self.assertRaisesRegex(TimelineError, 'PostgreSQL 12 or later'):
                prepare_recovery_instance(backup, root / 'recovery',
                                          restore_command='cp %f %p', target_lsn='0/1')


if __name__ == "__main__":
    unittest.main()
