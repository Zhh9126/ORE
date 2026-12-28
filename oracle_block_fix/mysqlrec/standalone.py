"""Dedicated entry point for MySQL recovery commands.

This front door exposes only the MySQL recovery command family. The existing
handlers and recovery engines remain the single implementation used by ORE.
"""
from __future__ import annotations

import sys
from typing import Iterable, List, Optional

MYSQL_COMMANDS = frozenset((
    "mybinlog", "myflash", "mypitr", "myscan", "mycheck", "mycarve",
    "myfix", "mysql-recover", "mysql-verify",
))

_USAGE = """ORE MySQL Recovery CLI

Usage:
  ore-mysql <command> [arguments]

Commands:
  mysql-recover   Recover rows and external LOBs from InnoDB tablespaces
  mysql-verify    Compare source and recovered JSONL row exports by primary key
  myscan          Scan InnoDB pages and extract recoverable rows
  mycheck         Check MySQL datafile structures
  mycarve         Carve MySQL records from damaged pages
  myfix           Repair supported MySQL page structures
  mybinlog        Inspect MySQL binary log events
  myflash         Generate transaction-gated flashback SQL
  mypitr          Build a point-in-time recovery plan

Only MySQL commands are exposed by this executable. Use the full ORE CLI for
other database engines.
"""


def selected_command(argv: Iterable[str]) -> Optional[str]:
    """Return the first positional command, ignoring global flags."""
    for token in argv:
        if token in ("--debug", "--version", "--verbose", "-v",
                     "--force", "--yes", "-h", "--help"):
            continue
        if token.startswith("-"):
            continue
        return token
    return None


def main(argv: Optional[List[str]] = None, runner_class=None) -> int:
    """Dispatch an allow-listed command through the shared ORE CLI router."""
    args = list(sys.argv[1:] if argv is None else argv)
    if "--version" in args:
        if runner_class is None:
            from cli.commands import CliRunner
            runner_class = CliRunner
        return int(runner_class(args).run())
    command = selected_command(args)

    if command in ("help", "mysql-help") or not args or command is None:
        print(_USAGE)
        return 0
    if command == "--version":
        args = ["--version"]
    elif command not in MYSQL_COMMANDS:
        print("Error: command is not exposed by the MySQL-only CLI: %s" % command,
              file=sys.stderr)
        print("Run 'ore-mysql help' to list supported commands.", file=sys.stderr)
        return 2

    if runner_class is None:
        from cli.commands import CliRunner
        runner_class = CliRunner
    return int(runner_class(args).run())


if __name__ == "__main__":
    raise SystemExit(main())
