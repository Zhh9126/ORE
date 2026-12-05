"""mcp.transports: stdio and HTTP transports for the AIDBM MCP server.

Two transports are provided, both on the standard library:

``stdio``
    Newline-delimited JSON-RPC on stdin/stdout - what a desktop MCP client
    (WorkBuddy / CodeBuddy / Claude Desktop ...) uses via a ``mcpServers``
    entry with ``"command": "aidbm", "args": ["mcp"]``.

``http``
    * ``POST <path>``  - streamable-HTTP style JSON-RPC (one request, one JSON
      response, ``application/json``).
    * ``GET /sse`` + ``POST /messages?sessionId=...`` - the legacy HTTP+SSE
      transport, kept because many hosted connectors still speak it.
    * ``GET /healthz`` - liveness probe used before an online deployment.

Never write protocol frames to stdout outside the stdio transport: ``aidbm``
reserves stdout for the capability output contract.
"""
from __future__ import annotations

import json
import queue
import sys
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict, Optional

from core import constants as C
from mcp import server as S
from mcp import spec as SPEC

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8765
DEFAULT_PATH = "/mcp"


# ---------------------------------------------------------------------------
# stdio
# ---------------------------------------------------------------------------
def serve_stdio(srv: Optional[S.AidbmMcpServer] = None,
                stdin=None, stdout=None) -> int:
    """Serve JSON-RPC until stdin closes.  stdout is protocol-only."""
    srv = srv or S.AidbmMcpServer()
    stdin = stdin if stdin is not None else sys.stdin
    stdout = stdout if stdout is not None else sys.stdout
    while True:
        try:
            line = stdin.readline()
        except KeyboardInterrupt:  # pragma: no cover - interactive only
            break
        if not line:
            break
        out = S.handle_line(srv, line)
        if out is None:
            continue
        stdout.write(out + "\n")
        stdout.flush()
    return C.EXIT_OK


# ---------------------------------------------------------------------------
# HTTP (streamable + legacy SSE)
# ---------------------------------------------------------------------------
class _Sessions:
    """Pending server->client messages for legacy SSE streams."""

    def __init__(self) -> None:
        self._queues: Dict[str, "queue.Queue[str]"] = {}
        self._lock = threading.Lock()

    def create(self) -> str:
        sid = uuid.uuid4().hex
        with self._lock:
            self._queues[sid] = queue.Queue()
        return sid

    def get(self, sid: str) -> Optional["queue.Queue[str]"]:
        with self._lock:
            return self._queues.get(sid)

    def drop(self, sid: str) -> None:
        with self._lock:
            self._queues.pop(sid, None)


class McpHttpHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "aidbm-mcp/" + C.VERSION

    # -- plumbing ----------------------------------------------------------
    @property
    def cfg(self) -> Dict[str, Any]:
        return self.server.cfg  # type: ignore[attr-defined]

    def log_message(self, fmt: str, *args) -> None:  # noqa: D401
        if self.cfg.get("verbose"):
            sys.stderr.write("[mcp-http] %s\n" % (fmt % args))

    def _cors(self) -> None:
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers",
                         "Content-Type, Authorization, Mcp-Session-Id")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")

    def _send(self, code: int, body: bytes = b"",
              ctype: str = "application/json", extra: Optional[Dict[str, str]] = None) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self._cors()
        for key, value in (extra or {}).items():
            self.send_header(key, value)
        self.end_headers()
        if body:
            self.wfile.write(body)

    def _json(self, code: int, payload: Any) -> None:
        self._send(code, json.dumps(payload, ensure_ascii=False).encode("utf-8"))

    def _authorized(self) -> bool:
        token = self.cfg.get("token") or ""
        if not token:
            return True
        header = self.headers.get("Authorization", "")
        if header == "Bearer " + token:
            return True
        self._json(401, {"error": "unauthorized",
                         "hint": "send Authorization: Bearer <token>"})
        return False

    # -- verbs -------------------------------------------------------------
    def do_OPTIONS(self) -> None:  # noqa: N802
        self._send(204)

    def do_GET(self) -> None:  # noqa: N802
        path = self.path.split("?", 1)[0]
        if path == "/healthz":
            self._json(200, self._health())
            return
        if path == "/sse":
            self._sse_stream()
            return
        if path == self.cfg["path"]:
            self._send(405, b'{"error":"use POST for JSON-RPC"}',
                       extra={"Allow": "POST"})
            return
        self._json(404, {"error": "not found", "path": path})

    def do_POST(self) -> None:  # noqa: N802
        raw_path, _, query = self.path.partition("?")
        if not self._authorized():
            return
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length) if length else b""
        if raw_path == "/messages":
            sid = _query_param(query, "sessionId") or ""
            out = S.handle_bytes(self.cfg["server"], body)
            box = self.cfg["sessions"].get(sid)
            if out is not None:
                if box is None:
                    self._json(404, {"error": "unknown session", "sessionId": sid})
                    return
                box.put(out)
            self._send(202, b"Accepted", ctype="text/plain")
            return
        if raw_path == self.cfg["path"]:
            out = S.handle_bytes(self.cfg["server"], body)
            if out is None:                     # notification(s): no response
                self._send(202, b"Accepted", ctype="text/plain")
            else:
                self._send(200, out.encode("utf-8"))
            return
        self._json(404, {"error": "not found", "path": raw_path})

    # -- helpers -----------------------------------------------------------
    def _health(self) -> Dict[str, Any]:
        srv = self.cfg["server"]
        return {"ok": True, "server": "aidbm-mcp", "version": C.VERSION,
                "protocol": SPEC.PROTOCOL_VERSION, "tools": len(srv.tools),
                "transport": "http", "path": self.cfg["path"]}

    def _sse_stream(self) -> None:
        sessions = self.cfg["sessions"]
        sid = sessions.create()
        box = sessions.get(sid)
        try:
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection", "keep-alive")
            self._cors()
            self.end_headers()
            endpoint = "/messages?sessionId=%s" % sid
            self.wfile.write(("event: endpoint\ndata: %s\n\n" % endpoint)
                             .encode("utf-8"))
            self.wfile.flush()
            while True:
                try:
                    payload = box.get(timeout=30)
                except queue.Empty:
                    self.wfile.write(b": keep-alive\n\n")
                    self.wfile.flush()
                    continue
                self.wfile.write(("event: message\ndata: %s\n\n" % payload)
                                 .encode("utf-8"))
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass
        finally:
            sessions.drop(sid)


def _query_param(query: str, name: str) -> Optional[str]:
    for pair in query.split("&"):
        if not pair:
            continue
        key, _, value = pair.partition("=")
        if key == name:
            return value
    return None


def make_http_server(host: str = DEFAULT_HOST, port: int = DEFAULT_PORT,
                     path: str = DEFAULT_PATH, token: str = "",
                     verbose: bool = False,
                     srv: Optional[S.AidbmMcpServer] = None) -> ThreadingHTTPServer:
    """Build (but do not start) the threaded HTTP transport."""
    server = ThreadingHTTPServer((host, port), McpHttpHandler)
    server.daemon_threads = True
    server.cfg = {  # type: ignore[attr-defined]
        "server": srv or S.AidbmMcpServer(),
        "sessions": _Sessions(),
        "path": path if path.startswith("/") else "/" + path,
        "token": token or "",
        "verbose": verbose,
    }
    return server


def serve_http(host: str = DEFAULT_HOST, port: int = DEFAULT_PORT,
               path: str = DEFAULT_PATH, token: str = "",
               verbose: bool = False) -> int:
    server = make_http_server(host, port, path, token, verbose)
    cfg = server.cfg  # type: ignore[attr-defined]
    sys.stderr.write(
        "[aidbm] MCP over HTTP on http://%s:%d%s (SSE: /sse, "
        "health: /healthz, tools=%d, auth=%s)\n"
        % (host, port, cfg["path"], len(cfg["server"].tools),
           "bearer" if token else "off"))
    sys.stderr.flush()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return C.EXIT_OK
