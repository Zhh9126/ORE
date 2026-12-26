"""mcp.cli: ``aidbm mcp`` argument handling.

Kept in its own module (rather than ``__main__.py``) so the offline packer -
which only collects ``pkg/[a-z]*.py`` - ships the launcher inside
``dist/aidbm`` too.  ``mcp/__main__.py`` stays a three-line shim so
``python -m mcp`` keeps working in a source checkout.

Examples
--------
    aidbm mcp                                # stdio (desktop client)
    aidbm mcp --transport http --port 8765   # streamable HTTP + SSE
    aidbm mcp --list-tools                   # catalogue as JSON
    aidbm mcp --selftest                     # initialize/tools/list check
"""
from __future__ import annotations

import argparse
import json
import os
import sys

from core import constants as C
from mcp import spec as S


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        prog="aidbm mcp",
        description="AIDBM MCP server - every capability as one MCP tool "
                    "(stdio by default).",
    )
    ap.add_argument("--transport", choices=("stdio", "http"), default="stdio",
                    help="stdio for desktop clients, http for hosted connectors")
    ap.add_argument("--host",
                    default=os.environ.get("AIDBM_MCP_HOST", "127.0.0.1"))
    ap.add_argument("--port", type=int,
                    default=int(os.environ.get("AIDBM_MCP_PORT", "8765")))
    ap.add_argument("--path", default=os.environ.get("AIDBM_MCP_PATH", "/mcp"),
                    help="HTTP JSON-RPC path (default /mcp)")
    ap.add_argument("--token", default=os.environ.get("AIDBM_MCP_TOKEN", ""),
                    help="require Authorization: Bearer <token> on HTTP")
    ap.add_argument("--list-tools", dest="list_tools", action="store_true",
                    help="print the tool catalogue as JSON and exit")
    ap.add_argument("--selftest", action="store_true",
                    help="run initialize + tools/list in-process and exit")
    ap.add_argument("-v", "--verbose", action="store_true")
    return ap


def _list_tools() -> int:
    from mcp.spec import build_tools
    tools = build_tools()
    json.dump({"count": len(tools), "tools": tools}, sys.stdout,
              ensure_ascii=False, indent=2)
    sys.stdout.write("\n")
    return C.EXIT_OK


def _selftest() -> int:
    from mcp.server import AidbmMcpServer, encode
    srv = AidbmMcpServer()
    init = srv.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize",
                       "params": {"protocolVersion": S.PROTOCOL_VERSION,
                                  "capabilities": {},
                                  "clientInfo": {"name": "selftest",
                                                 "version": "0"}}})
    listed = srv.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/list",
                         "params": {}})
    names = [t["name"] for t in listed["result"]["tools"]]
    sys.stdout.write(encode({
        "serverInfo": init["result"]["serverInfo"],
        "protocolVersion": init["result"]["protocolVersion"],
        "tools": len(names),
    }) + "\n")
    return C.EXIT_OK


def main(argv=None) -> int:
    args = build_parser().parse_args(
        list(sys.argv[1:] if argv is None else argv))
    if args.list_tools:
        return _list_tools()
    if args.selftest:
        return _selftest()
    if args.transport == "http":
        from mcp.transports import serve_http
        return serve_http(args.host, args.port, args.path, args.token,
                          args.verbose)
    from mcp.transports import serve_stdio
    sys.stderr.write("[aidbm] MCP stdio transport ready (%s v%s)\n"
                     % (C.PROG, C.VERSION))
    sys.stderr.flush()
    return serve_stdio()
