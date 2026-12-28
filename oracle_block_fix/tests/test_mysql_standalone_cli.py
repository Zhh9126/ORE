"""Contract tests for the MySQL-only standalone command front door."""
import unittest

from mysqlrec.standalone import MYSQL_COMMANDS, main, selected_command


class FakeRunner:
    calls = []

    def __init__(self, argv):
        self.argv = list(argv)

    def run(self):
        self.calls.append(self.argv)
        return 17


class MySQLStandaloneCliTests(unittest.TestCase):
    def setUp(self):
        FakeRunner.calls = []

    def test_all_supported_mysql_commands_are_allowlisted(self):
        self.assertEqual(len(MYSQL_COMMANDS), 8)
        for command in MYSQL_COMMANDS:
            self.assertEqual(selected_command([command, "sample.ibd"]), command)

    def test_global_flags_do_not_hide_command(self):
        self.assertEqual(selected_command(["--verbose", "--yes", "myflash", "bin.000001"]),
                         "myflash")

    def test_help_is_standalone_and_does_not_dispatch(self):
        self.assertEqual(main(["help"], FakeRunner), 0)
        self.assertEqual(FakeRunner.calls, [])

    def test_non_mysql_commands_are_rejected(self):
        self.assertEqual(main(["pgrecover", "--pgdata", "/tmp/pg"], FakeRunner), 2)
        self.assertEqual(FakeRunner.calls, [])

    def test_mysql_command_reuses_existing_cli_router(self):
        self.assertEqual(main(["myflash", "bin.000001", "TABLE=t"], FakeRunner), 17)
        self.assertEqual(FakeRunner.calls,
                         [["myflash", "bin.000001", "TABLE=t"]])

    def test_version_flag_is_forwarded(self):
        self.assertEqual(main(["--version"], FakeRunner), 17)
        self.assertEqual(FakeRunner.calls, [["--version"]])

    def test_empty_args_print_help_without_dispatch(self):
        self.assertEqual(main([], FakeRunner), 0)
        self.assertEqual(FakeRunner.calls, [])


if __name__ == "__main__":
    unittest.main()
