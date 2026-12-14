import json
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from web.jobs import Job, JobManager


class JobCancellationTests(unittest.TestCase):
    def test_worker_return_after_cancel_does_not_publish_success(self):
        manager = JobManager()
        entered = threading.Event()
        release = threading.Event()

        def worker(job):
            entered.set()
            release.wait(5)
            return {"rows": 1}

        with tempfile.TemporaryDirectory() as directory:
            cp = str(Path(directory) / "checkpoint.json")
            with patch.object(manager, "_ledger") as ledger:
                job = manager.submit("test", {"CP": cp}, worker)
                try:
                    self.assertTrue(entered.wait(5))
                    manager.cancel(job.id)
                    self.assertEqual(job.status, "running")
                finally:
                    release.set()
                deadline = time.monotonic() + 5
                while job.finished is None and time.monotonic() < deadline:
                    time.sleep(0.01)
                self.assertIsNotNone(job.finished)
                self.assertEqual(job.status, "cancelled")
                self.assertIsNone(job.result)
                ledger.assert_not_called()
                self.assertTrue(Path(cp).exists())

    def test_invalid_checkpoint_is_ignored(self):
        with tempfile.TemporaryDirectory() as directory:
            cp = Path(directory) / "checkpoint.json"
            job = Job("test", {"CP": str(cp)})
            job.save_checkpoint()
            valid = json.loads(cp.read_text())
            for bad in ([], None, dict(valid, cursor="bad"),
                        dict(valid, cursor=-1), dict(valid, cursor=True)):
                cp.write_text(json.dumps(bad))
                self.assertIsNone(job.load_checkpoint())
            cp.write_text(json.dumps(valid))
            self.assertEqual(job.load_checkpoint()["cursor"], 0)
