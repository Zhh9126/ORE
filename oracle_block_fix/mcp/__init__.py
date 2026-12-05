"""AIDBM MCP server package (Model Context Protocol, zero third-party deps).

Exposes *every* registered AIDBM capability as one MCP tool so external agents
can call the same engine the CLI and the Web console call:

    aidbm mcp                        # stdio transport (desktop MCP client)
    aidbm mcp --transport http --port 8765
    python -m mcp --list-tools       # dump the tool catalogue (JSON)

Entry points:
  * :mod:`mcp.spec`        tool catalogue / JSON schemas (single source)
  * :mod:`mcp.server`      JSON-RPC 2.0 message handler, ``tools/call`` adapter
  * :mod:`mcp.transports`  stdio + streamable-HTTP/SSE transports
"""
from __future__ import annotations

__all__ = ["spec", "server", "transports", "AidbmMcpServer", "build_tools",
           "serve_stdio", "serve_http", "PROTOCOL_VERSION"]

PROTOCOL_VERSION = "2025-06-18"


def __getattr__(name):  # lazy: keeps `import mcp.spec` import-cycle free
    if name == "AidbmMcpServer":
        from mcp.server import AidbmMcpServer
        return AidbmMcpServer
    if name == "build_tools":
        from mcp.spec import build_tools
        return build_tools
    if name == "serve_stdio":
        from mcp.transports import serve_stdio
        return serve_stdio
    if name == "serve_http":
        from mcp.transports import serve_http
        return serve_http
    raise AttributeError("module 'mcp' has no attribute %r" % name)
