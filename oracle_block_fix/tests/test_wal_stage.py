import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import test_wal_segments as fixtures
from pgrec.wal_stage import stage_archive

SIZE = fixtures.SIZE


class StageTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.roots = [self.base / "a", self.base / "b"]
        self.out = self.base / "output"
        for folder in self.roots + [self.out]:
            folder.mkdir()
        self.spec = dict(start=15, stop=2*SIZE-1, timeline=1, segment_size=SIZE,
                         system_id=42, hashes={})
        self.data = {}
        for i, data in enumerate(fixtures.SegmentTests().verified_pair()):
            name = f"0000000100000000{i:08X}"
            self.data[name] = data
            (self.roots[i] / name).write_bytes(data)
            self.spec["hashes"][name] = hashlib.sha256(data).hexdigest().upper()

    def run_stage(self, limit=2*SIZE):
        return stage_archive(self.roots, self.spec, self.out, max_bytes=limit)

    def test_split_sources_and_repeat(self):
        first, second = self.run_stage(), self.run_stage()
        self.assertNotEqual(first["directory"], second["directory"])
        for result in (first, second):
            files = Path(result["directory"]).iterdir()
            self.assertEqual({p.name: p.read_bytes() for p in files}, self.data)

    def test_threshold_blocks_output(self):
        self.spec["min_copies"] = 2
        self.assertEqual(self.run_stage()["error"], "archive_not_verified")
        self.assertFalse(list(self.out.iterdir()))

    def test_limit_includes_partial_segments(self):
        self.assertEqual(self.run_stage(2*SIZE-1)["error"], "byte_limit")
        self.assertFalse(list(self.out.iterdir()))

    @patch("pgrec.wal_stage.shutil.disk_usage")
    def test_space(self, usage):
        usage.return_value.free = SIZE
        self.assertEqual(self.run_stage()["error"], "insufficient_space")
        self.assertFalse(list(self.out.iterdir()))

    def test_source_isolation(self):
        self.out = self.roots[0] / "out"
        self.out.mkdir()
        with self.assertRaisesRegex(ValueError, "separate_output"):
            self.run_stage()

    @patch("pgrec.wal_stage.check_copy", side_effect=["match", "digest_mismatch"])
    def test_bad_second_copy_cleanup(self, check):
        self.assertEqual(self.run_stage()["error"], "staged_digest_mismatch")
        self.assertFalse(list(self.out.iterdir()))

    @patch("pgrec.wal_stage.os.fsync", side_effect=OSError("write failure"))
    def test_write_failure(self, sync):
        self.assertFalse(self.run_stage()["staged"])
        self.assertFalse(list(self.out.iterdir()))

    def test_cli(self):
        manifest = self.base / "spec.json"
        manifest.write_text(json.dumps(self.spec))
        output = subprocess.check_output([sys.executable, "-m", "pgrec.wal_stage",
                                          manifest, *self.roots, "--parent", self.out,
                                          "--max-bytes", str(2*SIZE)], cwd=Path(__file__).resolve().parents[1])
        self.assertEqual(json.loads(output)["files"], 2)

    def test_offline_first_root(self):
        self.roots.insert(0, self.base / "offline")
        self.assertTrue(self.run_stage()["staged"])
