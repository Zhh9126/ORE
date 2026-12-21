import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from pgrec.instance_recovery import TimelineError, promote_recovery_instance


class RecoveryPromotionTests(unittest.TestCase):
    def test_refuses_promotion_until_target_lsn_reached(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp)
            (target / "recovery.signal").write_text("", encoding="ascii")
            before = {"in_recovery": True, "target_lsn_reached": False,
                      "replay_pause_state": "paused"}
            with patch("pgrec.instance_recovery.inspect_recovery_instance", return_value=before):
                with self.assertRaisesRegex(TimelineError, "not been reached"):
                    promote_recovery_instance(target, expected_target_lsn="0/100")

    def test_refuses_promotion_when_replay_not_paused(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp)
            (target / "recovery.signal").write_text("", encoding="ascii")
            before = {"in_recovery": True, "target_lsn_reached": True,
                      "replay_pause_state": "pause requested"}
            with patch("pgrec.instance_recovery.inspect_recovery_instance", return_value=before):
                with self.assertRaisesRegex(TimelineError, "not paused"):
                    promote_recovery_instance(target, expected_target_lsn="0/100")

    def test_promotes_only_after_target_and_pause_confirmation(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp)
            (target / "recovery.signal").write_text("", encoding="ascii")
            before = {"in_recovery": True, "target_lsn_reached": True,
                      "replay_pause_state": "paused"}
            completed = subprocess.CompletedProcess([], 0, "server promoted", "")
            verified = subprocess.CompletedProcess([], 0, "f\n", "")
            with patch("pgrec.instance_recovery.inspect_recovery_instance", return_value=before), \
                 patch("pgrec.instance_recovery.shutil.which", return_value="/usr/bin/pg_ctl"), \
                 patch("pgrec.instance_recovery.os.path.isfile", return_value=True), \
                 patch("pgrec.instance_recovery._ensure_pg_ctl_matches"), \
                 patch("pgrec.instance_recovery.subprocess.run", side_effect=[completed, verified]) as run:
                result = promote_recovery_instance(
                    target, expected_target_lsn="0/100", pg_ctl="pg_ctl")
            self.assertTrue(result["promoted"])
            self.assertFalse(result["in_recovery"])
            self.assertEqual(run.call_count, 2)

    def test_requires_explicit_target_lsn(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(TimelineError, "expected_target_lsn is required"):
                promote_recovery_instance(tmp)


if __name__ == "__main__":
    unittest.main()
