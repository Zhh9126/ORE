#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ORACLE BLOCK FIX - cross-platform Oracle datafile block-level tool.

Entry point: parses argv and dispatches to the CLI runner or the Web server.
  * no arguments            -> start Web UI (default port 8080, auto 8080-8090)
  * oracle_block_fix.py web -> start Web UI
  * oracle_block_fix.py <cmd> ... -> CLI mode

Exit codes: 0 OK / 1 IO / 2 args / 3 protection-denied.
"""
import sys


def main(argv=None):  # type: (list) -> int
    """Dispatch to web mode or CLI mode and return the process exit code."""
    args = list(sys.argv[1:] if argv is None else argv)
    if not args or args[0] == 'web':
        rest = args[1:] if args and args[0] == 'web' else []
        from web.server import run_server
        return run_server(rest)
    from cli.commands import CliRunner
    return CliRunner(args).run()


if __name__ == '__main__':
    sys.exit(main())
