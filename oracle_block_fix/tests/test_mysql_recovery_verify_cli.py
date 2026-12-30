"""CLI integration tests for MySQL source/target row verification."""
import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from cli.commands import CliRunner


class MySQLRecoveryVerifierCliTests(unittest.TestCase):
    def run_verify(self, source_rows, target_rows, *kwargs):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        source, target = Path(folder.name)/"source.jsonl", Path(folder.name)/"target.jsonl"
        source.write_text("".join(json.dumps(row)+"\n" for row in source_rows), encoding="utf-8")
        target.write_text("".join(json.dumps(row)+"\n" for row in target_rows), encoding="utf-8")
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            rc = CliRunner(["mysql-verify", str(source), str(target), "PK=id", *kwargs]).run()
        return rc, output.getvalue()

    def test_cli_returns_success_for_identical_recovered_rows(self):
        rc, output = self.run_verify([{"id": 1, "v": "a"}],
                                     [{"id": 1, "v": "a"}])
        self.assertEqual(rc, 0, output)
        self.assertTrue(json.loads(output)["equal"])

    def test_cli_returns_error_for_row_mismatch(self):
        rc, output = self.run_verify([{"id": 1, "v": "a"}],
                                     [{"id": 1, "v": "b"}])
        self.assertEqual(rc, 1)
        self.assertFalse(json.loads(output)["equal"])

    def test_cli_requires_primary_key(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        source, target = Path(folder.name)/"a.jsonl", Path(folder.name)/"b.jsonl"
        source.write_text('{"id":1}\n', encoding="utf-8")
        target.write_text('{"id":1}\n', encoding="utf-8")
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            rc = CliRunner(["mysql-verify", str(source), str(target)]).run()
        self.assertEqual(rc, 2)
        self.assertIn("PK=", output.getvalue())


if __name__ == "__main__":
    unittest.main()
