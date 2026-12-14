import tempfile
import unittest
from pathlib import Path
from web.jobs import Job


class CheckpointIsolationTests(unittest.TestCase):
    def test_distinct_sources_in_same_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            a = Job("carve", {"OUT": directory, "file": "a.img"})
            b = Job("carve", {"OUT": directory, "file": "b.img"})
            self.assertNotEqual(a.checkpoint_path, b.checkpoint_path)
            a.cursor, b.cursor = 100, 200
            self.assertTrue(a.save_checkpoint())
            self.assertTrue(b.save_checkpoint())
            self.assertEqual(a.load_checkpoint()["cursor"], 100)
            self.assertEqual(b.load_checkpoint()["cursor"], 200)
            a.clear_checkpoint()
            self.assertEqual(b.load_checkpoint()["cursor"], 200)

    def test_resume_flag_does_not_change_identity(self):
        with tempfile.TemporaryDirectory() as directory:
            params = {"OUT": directory, "file": "a.img"}
            a = Job("carve", params)
            b = Job("carve", dict(params, RESUME=1))
            self.assertEqual(a.checkpoint_path, b.checkpoint_path)
            a.cursor = 123
            self.assertTrue(a.save_checkpoint())
            self.assertEqual(b.load_checkpoint()["cursor"], 123)
            self.assertEqual(len(list(Path(directory).iterdir())), 1)
