import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

if os.name == "posix":
    from pgrec import pitr_job as job


@unittest.skipUnless(os.name == "posix", "POSIX controller")
class Durable(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.root = Path(d.name).resolve()
        self.target = self.root/"run"/"data"
        self.target.mkdir(parents=True)
        for name in ("postgresql.auto.conf", "postgresql.conf", "PG_VERSION",
                     "pg_hba.conf", "recovery.signal"):
            (self.target/name).touch()
        (self.target.parent/"wal").mkdir()
        self.ref = self.root/"baseline"
        self.ref.write_text("1\n")
        spec = dict(tables=[["public", "a", str(self.ref)]], manifest={}, lsn="0/40")
        job.publish(self.root, dict(job=str(self.root), spec=spec, target=str(self.target),
                    inputs=job.inputs(self.target, {"a": self.ref}), attempts=1))

    def test_changed_reference(self):
        self.ref.write_text("2\n")
        with self.assertRaisesRegex(ValueError, "inputs changed"):
            job.execute(self.root)

    def test_added_wal(self):
        (self.target.parent/"wal"/"unexpected").touch()
        with self.assertRaisesRegex(ValueError, "inputs changed"):
            job.execute(self.root)

    def test_promoted(self):
        (self.target/"recovery.signal").unlink()
        with self.assertRaisesRegex(ValueError, "identity"):
            job.execute(self.root)

    def test_lock(self):
        with (self.root/"lock").open("a") as lock:
            job.fcntl.flock(lock, job.fcntl.LOCK_EX)
            with self.assertRaises(BlockingIOError):
                job.execute(self.root)

    def test_offline_restart(self):
        with patch.object(job.subprocess, "run") as ctl, patch.object(job.pit, "_replay") as replay:
            ctl.return_value.returncode = 3
            replay.side_effect = RuntimeError("interrupt")
            with self.assertRaisesRegex(RuntimeError, "interrupt"):
                job.execute(self.root)
            self.assertTrue(replay.call_args.kwargs["start"])
            self.assertEqual(json.loads((self.root/"state.json").read_text())["attempts"], 2)

    def test_report_preserved(self):
        (self.root/"report.json").touch()
        with self.assertRaises(FileExistsError):
            job.execute(self.root)
