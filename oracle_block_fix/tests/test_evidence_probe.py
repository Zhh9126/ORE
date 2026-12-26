import os
import tempfile
import unittest
from unittest import mock

from recovery.evidence_probe import probe_evidence


class EvidenceProbeTests(unittest.TestCase):
    def test_probe_requires_existing_non_symlink_directory(self):
        with self.assertRaisesRegex(ValueError, "existing non-symlink"):
            probe_evidence("mysql", "/path/that/does/not/exist")

    def test_probe_rejects_invalid_scan_limits(self):
        with tempfile.TemporaryDirectory() as root:
            with self.assertRaisesRegex(ValueError, "max_files"):
                probe_evidence("mysql", root, max_files=0)

    def test_probe_does_not_follow_symlinked_directories(self):
        with tempfile.TemporaryDirectory() as root, tempfile.TemporaryDirectory() as outside:
            with open(os.path.join(outside, "mysql-bin.000001"), "wb") as fh:
                fh.write(bytes((0xFE, 0x62, 0x69, 0x6E)) + b"0" * 128)
            os.symlink(outside, os.path.join(root, "external"))
            result = probe_evidence("mysql", root)
            self.assertEqual(result["files_scanned"], 0)
            self.assertFalse(result["evidence"]["binlog"])

    def test_mysql_binlog_is_parsed_not_just_filename_matched(self):
        with tempfile.TemporaryDirectory() as root:
            path = os.path.join(root, "mysql-bin.000001")
            with open(path, "wb") as fh:
                fh.write(bytes((0xFE, 0x62, 0x69, 0x6E)) + b"0" * 128)
            with mock.patch("mysqlrec.binlog.BinlogReader") as reader:
                instance = reader.return_value
                instance.open.return_value = instance
                instance.file_size = 132
                instance.server_version = "8.0.test"
                instance.header_len = 19
                instance.events.return_value = iter([])
                result = probe_evidence("mysql", root)
            self.assertFalse(result["evidence"]["binlog"])
            self.assertFalse(result["recovery_started"])
            self.assertFalse(result["source_mutation"])

    def test_dameng_rlog_report_sets_redo_only_with_valid_packages(self):
        with tempfile.TemporaryDirectory() as root:
            path = os.path.join(root, "dmarch.rlog")
            with open(path, "wb") as fh:
                fh.write(b"DMRLOG" + b"0" * 4090)
            report = {"header": {"db_magic": 123}, "packages": 2,
                      "first_seq": 1, "last_seq": 2, "last_lsn": 20,
                      "diag": [], "repair": None}
            with mock.patch("dmrec.rlog.analyze", return_value=report):
                result = probe_evidence("dameng", root)
            self.assertTrue(result["evidence"]["redo"])
            self.assertEqual(result["findings"][0]["packages"], 2)

    def test_oracle_artifacts_are_candidates_not_live_undo_proof(self):
        with tempfile.TemporaryDirectory() as root:
            for name in ("system01.dbf", "arch_001.arc", "undo01.dbf"):
                with open(os.path.join(root, name), "wb") as fh:
                    fh.write(b"x" * 128)
            result = probe_evidence("oracle", root)
            self.assertTrue(result["evidence"]["datafile"])
            self.assertTrue(result["evidence"]["redo"])
            self.assertTrue(result["evidence"]["undo"])
            self.assertFalse(result["evidence"]["online"])
            self.assertFalse(result["evidence"]["recyclebin"])
            self.assertTrue(any("candidate" in x for x in result["limitations"]))

    def test_postgres_wal_magic_and_timeline_are_checked(self):
        import struct
        with tempfile.TemporaryDirectory() as root:
            path = os.path.join(root, "000000010000000000000001")
            header = bytearray(8192)
            struct.pack_into("<HHI", header, 0, 0xD116, 0, 1)
            struct.pack_into("<Q", header, 8, 0)
            with open(path, "wb") as fh:
                fh.write(header)
            result = probe_evidence("postgresql", root)
            self.assertTrue(result["evidence"]["wal"])
            self.assertEqual(result["findings"][0]["timeline"], 1)

    def test_unknown_engine_fails_closed(self):
        with tempfile.TemporaryDirectory() as root:
            with self.assertRaisesRegex(ValueError, "unsupported database engine"):
                probe_evidence("sqlite", root)


class EvidenceProbeEntryPointTests(unittest.TestCase):
    def test_web_probe_endpoint_uses_local_root_and_is_read_only(self):
        from web.api import ApiHandler
        with tempfile.TemporaryDirectory() as root:
            response = ApiHandler().handle("/api/recovery/probe", {
                "engine": ["mysql"], "root": [root],
            })
        self.assertTrue(response["ok"], response)
        self.assertEqual(response["data"]["format"], "ore-evidence-inventory-v1")
        self.assertFalse(response["data"]["database_connection_attempted"])
        self.assertFalse(response["data"]["recovery_started"])

    def test_cli_probe_command_is_registered(self):
        import contextlib
        import io
        import json
        from cli.commands import CliRunner
        from core import constants as C
        with tempfile.TemporaryDirectory() as root:
            output = io.StringIO()
            runner = CliRunner(argv=["recovery-probe", "mysql", root])
            with contextlib.redirect_stdout(output):
                code = runner.run()
        self.assertEqual(code, C.EXIT_OK)
        self.assertEqual(json.loads(output.getvalue())["engine"], "mysql")


if __name__ == "__main__":
    unittest.main()
