import hashlib
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from pgrec import cross_pitr as run


class Capacity(unittest.TestCase):
    def test_capacity_from_control(self):
        with patch.object(run.shutil, "which", return_value="pg_controldata"), \
                patch.object(run.subprocess, "run") as command:
            command.return_value = run.subprocess.CompletedProcess([], 0,
                "max_connections setting: 125\nmax_worker_processes setting: 2\n"
                "archive_command setting: 1\nmax_prepared_xacts setting: 4\nmax_locks_per_xact setting: 128\n", "")
            self.assertEqual(run._standby_settings(Path('backup')),
                             "max_connections = 125\nmax_prepared_transactions = 4\nmax_locks_per_transaction = 128\n")
            command.return_value.stderr = "invalid CRC"
            with self.assertRaises(run.pg.TimelineError):
                run._standby_settings(Path('backup'))


class Replay(unittest.TestCase):
    def setUp(self):
        control = patch.object(run, "_standby_settings", return_value="")
        control.start()
        self.addCleanup(control.stop)
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base, self.work, self.src = (Path(temp.name)/n for n in ("base", "work", "src"))
        for folder in (self.base, self.work, self.src):
            folder.mkdir()
        (self.base/"global").mkdir()
        (self.base/"global/pg_control").write_bytes(b"control")
        (self.base/"PG_VERSION").write_text("16")
        (self.base/"backup_label").write_text("START WAL LOCATION: 0/28 (file 000000010000000000000000)\n")
        (self.base/"postgresql.auto.conf").write_text("archive_command = 'old'\n")
        (self.base/"pg_wal").mkdir()
        (self.base/"pg_wal/stale").write_bytes(b"x")
        self.spec = dict(target=2, start=40, stop=2048, segment_size=1<<20, hashes={})
        for name, data in [("00000002.history", b"1 0/400 fork\n"),
                           ("%08X%016X" % (1,0), bytes(1<<20)),
                           ("%08X%016X" % (2,0), bytes(1024) + b"2"*((1<<20)-1024))]:
            (self.src/name).write_bytes(data)
            self.spec["hashes"][name] = hashlib.sha256(data).hexdigest()
        self.args = self.base, self.work, [self.src], self.spec, "0/800"

    def test_prepare(self):
        target = run._prepare(*self.args, 55432)
        conf = (target/"postgresql.auto.conf").read_text()
        self.assertIn("recovery_target_timeline = '2'", conf)
        self.assertNotIn("archive_command", conf)
        self.assertTrue((target/"recovery.signal").exists())
        self.assertFalse((target/"pg_wal/stale").exists())
        self.assertTrue((self.base/"pg_wal/stale").exists())

    def test_bad_history(self):
        (self.src/"00000002.history").write_bytes(b"1 0/900 fork\n")
        with self.assertRaises(ValueError):
            run._prepare(*self.args, 55432)
        self.assertFalse(list(self.work.iterdir()))

    def test_wrong_backup(self):
        (self.base/"backup_label").write_text("START WAL LOCATION: 0/28 (file 000000030000000000000000)")
        with self.assertRaisesRegex(ValueError, "ancestry"):
            run._prepare(*self.args, 55432)
        self.assertFalse(list(self.work.iterdir()))

    def test_pause_and_cleanup(self):
        for lsn in ("0/800", "0/801"):
            state = dict(in_recovery=True, replay_pause_state="paused", replay_lsn=lsn,
                         read_only_handoff_ready=True)
            with patch.object(run.shutil, "which", return_value="/bin/true"), \
                    patch.object(run.pg, "start_recovery_instance", side_effect=lambda path, **kw: (path/"postmaster.pid").touch()), \
                    patch.object(run.pg, "inspect_recovery_instance", return_value=state), \
                    patch.object(run.pg, "stop_recovery_instance") as stop:
                if lsn == "0/800":
                    with run.paused_recovery(*self.args) as result:
                        self.assertEqual(result["requested_timeline"], 2)
                else:
                    with self.assertRaisesRegex(ValueError, "unexpected LSN"):
                        with run.paused_recovery(*self.args):
                            self.fail("unexpected handoff")
                stop.assert_called_once()

    def test_paused_table_export(self):
        status = dict(in_recovery=True, replay_pause_state="paused", replay_lsn="0/800",
                      target_data_directory=str(self.work), port=55432, requested_timeline=2)
        out = self.work/"rows"

        def copy(command, **kwargs):
            self.assertIn('ONLY "public"."sample"', command[-1])
            self.assertNotIn("PGHOSTADDR", kwargs["env"])
            kwargs["stdout"].write(b"1\tline\\nbreak\n2\t\\N\n")

        with patch("subprocess.run", side_effect=copy), patch.object(
                run.pg, "inspect_recovery_instance", return_value=status) as check:
            with self.assertRaises(ValueError):
                run.export_at_pause(status, "public", "bad;", out)
            with self.assertRaisesRegex(ValueError, "row count"):
                run.export_at_pause(status, "public", "sample", out, expected_rows=3)
            self.assertFalse(out.exists())
            report = run.export_at_pause(status, "public", "sample", out, expected_rows=2)
            self.assertEqual(report["sha256"], hashlib.sha256(out.read_bytes()).hexdigest())
            check.return_value = dict(status, replay_lsn="0/801")
            with self.assertRaisesRegex(ValueError, "moved"):
                run.export_at_pause(status, "public", "sample", self.work/"other")
            self.assertFalse((self.work/"other").exists())

    def test_named_recovery(self):
        target = run._prepare(*self.args, 55432, restore_point="ore_after_two")
        conf = (target/"postgresql.auto.conf").read_text()
        self.assertIn("recovery_target_name = 'ore_after_two'", conf)
        self.assertNotIn("recovery_target_lsn =", conf)
        self.assertIn("recovery_target_timeline = '2'", conf)
        with self.assertRaises(ValueError):
            run._prepare(*self.args, 55432, restore_point="")

    def test_compare_paused_tables(self):
        status = dict(in_recovery=True, replay_pause_state="paused", replay_lsn="0/800",
                      target_data_directory=str(self.work), port=55432, requested_timeline=2)
        a, b = self.work/"a", self.work/"b"
        a.write_bytes(b"1\t\\N\n2\tline\\nbreak\n")
        b.write_bytes(b"x\nx\ny\n")
        outputs = iter([b"2\tline\\nbreak\n1\t\\N\n", b"x\ny\ny\n", b""])
        def copy(command, **kwargs):
            kwargs["stdout"].write(next(outputs))
        with patch("subprocess.run", side_effect=copy), patch.object(
                run.pg, "inspect_recovery_instance", return_value=status):
            result = run.verify_at_pause(status, {("public","a"): a, ("public","b"): b})
            self.assertFalse(result["consistent"])
            first, second = result["tables"]
            self.assertTrue(first["consistent"])
            self.assertEqual((second["matched"], second["missing"], second["extra"]), (2,1,1))
            b.write_bytes(b"unfinished")
            with self.assertRaisesRegex(ValueError, "incomplete"):
                run.verify_at_pause(status, {("public","b"): b})

    def test_no_empty_acceptance(self):
        with self.assertRaisesRegex(ValueError, "reference table"):
            run.verify_at_pause({}, {})

    def test_prepare_compressed_segments(self):
        import gzip
        for path in list(self.src.iterdir()):
            path.with_name(path.name+".gz").write_bytes(gzip.compress(path.read_bytes()))
            path.unlink()
        target = run._prepare(*self.args, 55432)
        for name, digest in self.spec["hashes"].items():
            self.assertEqual(hashlib.sha256((target.parent/"wal"/name).read_bytes()).hexdigest(),
                             digest)

    def test_invalid_restart_budget(self):
        for value in (True, -1, 4):
            with self.assertRaisesRegex(ValueError, "restart budget"):
                with run.paused_recovery(*self.args, max_restarts=value):
                    self.fail()

    def test_inspection_failure_does_not_restart_live_server(self):
        with patch.object(run.shutil, "which", return_value="/bin/true"), \
                patch.object(run.pg, "start_recovery_instance",
                             side_effect=lambda path, **kw: (path/"postmaster.pid").touch()) as start, \
                patch.object(run.pg, "inspect_recovery_instance",
                             side_effect=run.pg.TimelineError("inspection failed")), \
                patch.object(run.pg, "stop_recovery_instance") as stop:
            with self.assertRaisesRegex(ValueError, "inspection failed"):
                with run.paused_recovery(*self.args, max_restarts=2):
                    self.fail()
            start.assert_called_once()
            stop.assert_called_once()

    def test_difference_report_no_overwrite(self):
        import json
        ref, dest = self.work/"ref", self.work/"report.json"
        ref.write_bytes(b"a\na\n")
        def export(status, schema, table, output, **kwargs):
            output.write_bytes(b"a\nb\n")
            return dict(rows=2)
        with patch.object(run, "export_at_pause", side_effect=export):
            status = dict(replay_lsn="0/800", requested_timeline=2, native_restarts=1)
            report = run.verify_at_pause(status, {("public","sample"): ref}, report_path=dest)
            self.assertFalse(report["consistent"])
            self.assertEqual(report["totals"]["missing"], 1)
            self.assertEqual(report["totals"]["extra"], 1)
            with self.assertRaises(FileExistsError):
                run.verify_at_pause(status, {("public","sample"): ref}, report_path=dest)
            self.assertEqual(json.loads(dest.read_text()), report)
