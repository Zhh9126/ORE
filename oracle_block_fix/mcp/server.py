"""mcp.server: MCP protocol core (JSON-RPC 2.0) for AIDBM.

The server is a *transport-agnostic* message handler: :class:`AidbmMcpServer`
turns one JSON-RPC message into one response, and :mod:`mcp.transports` wires
that handler to stdio or HTTP.  No third-party dependency is used - the project
ships offline-only, so the protocol is implemented on the standard library.

Supported methods
-----------------
``initialize`` / ``ping`` / ``tools/list`` / ``tools/call``
    The MCP "tools" primitive; notifications (no ``id``) are accepted and
    ignored, as required by the spec.
``logging/setLevel`` / ``resources/list`` / ``prompts/list``
    Answered with empty results so clients that probe optional primitives do
    not error out.
"""
from __future__ import annotations

import json
import traceback
from typing import Any, Dict, List, Optional, Sequence

from core import constants as C
from mcp import spec as S


class JsonRpcError(Exception):
    """Transport-level JSON-RPC failure (``error`` member of the response)."""

    def __init__(self, code: int, message: str, data: Any = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.data = data

    def to_dict(self) -> Dict[str, Any]:
        err: Dict[str, Any] = {"code": self.code, "message": self.message}
        if self.data is not None:
            err["data"] = self.data
        return err


# JSON-RPC 2.0 error codes
PARSE_ERROR = -32700
INVALID_REQUEST = -32600
METHOD_NOT_FOUND = -32601
INVALID_PARAMS = -32602
INTERNAL_ERROR = -32603


def _jsonable(value: Any) -> Any:
    """Coerce CLI output into JSON-safe values without losing information."""
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    if isinstance(value, dict):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_jsonable(v) for v in value]
    return str(value)


class AidbmMcpServer:
    """Stateless request handler: one instance serves every transport."""

    def __init__(self, streaming: bool = False):
        self.tools: List[Dict[str, Any]] = S.build_tools()
        self._by_tool: Dict[str, str] = {}
        for cap_id in self._capability_ids():
            self._by_tool[S.tool_name(cap_id)] = cap_id
        self._by_name: Dict[str, Dict[str, Any]] = {t["name"]: t for t in self.tools}
        self.streaming = streaming

    # ------------------------------------------------------------- catalogue
    @staticmethod
    def _capability_ids() -> List[str]:
        from core.dual import DUAL
        return sorted(DUAL)

    def tool_names(self) -> List[str]:
        return sorted(self._by_name)

    # ------------------------------------------------------------ dispatcher
    def handle(self, msg: Any) -> Optional[Any]:
        """Handle one message (or a JSON-RPC batch); return the response."""
        if isinstance(msg, list):
            if not msg:
                raise JsonRpcError(INVALID_REQUEST, "empty batch")
            responses = []
            for item in msg:
                resp = self._handle_one(item)
                if resp is not None:
                    responses.append(resp)
            return responses or None
        return self._handle_one(msg)

    def _handle_one(self, msg: Any) -> Optional[Dict[str, Any]]:
        if not isinstance(msg, dict):
            raise JsonRpcError(INVALID_REQUEST, "message must be an object")
        msg_id = msg.get("id", None)
        method = msg.get("method", "")
        is_notification = "id" not in msg
        if not isinstance(method, str) or not method:
            raise JsonRpcError(INVALID_REQUEST, "missing method")
        params = msg.get("params") or {}
        if not isinstance(params, dict):
            raise JsonRpcError(INVALID_PARAMS, "params must be an object")
        try:
            result = self._dispatch(method, params)
        except JsonRpcError as exc:
            if is_notification:
                return None
            return {"jsonrpc": "2.0", "id": msg_id, "error": exc.to_dict()}
        except Exception as exc:  # pragma: no cover - defensive
            if is_notification:
                return None
            return {"jsonrpc": "2.0", "id": msg_id,
                    "error": {"code": INTERNAL_ERROR, "message": str(exc),
                              "data": traceback.format_exc(limit=3)}}
        if is_notification:
            return None
        return {"jsonrpc": "2.0", "id": msg_id, "result": result}

    def _dispatch(self, method: str, params: Dict[str, Any]) -> Dict[str, Any]:
        if method == "initialize":
            return self.initialize(params)
        if method == "ping":
            return {}
        if method == "tools/list":
            return {"tools": self.tools}
        if method == "tools/call":
            return self.tools_call(params)
        # Optional primitives: answer empty instead of -32601 so clients that
        # probe the full surface keep working.
        if method in ("resources/list", "prompts/list", "resources/templates/list"):
            return {"resources": []} if method.startswith("resources") else {"prompts": []}
        if method == "logging/setLevel":
            return {}
        if method in ("notifications/initialized", "notifications/cancelled",
                      "notifications/roots/list_changed"):
            return {}
        raise JsonRpcError(METHOD_NOT_FOUND, "unknown method: %s" % method)

    def initialize(self, params: Dict[str, Any]) -> Dict[str, Any]:
        requested = str(params.get("protocolVersion") or S.PROTOCOL_VERSION)
        version = (requested if requested in S.SUPPORTED_PROTOCOLS
                   else S.PROTOCOL_VERSION)
        return {
            "protocolVersion": version,
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {"name": S.SERVER_NAME, "title": S.SERVER_TITLE,
                           "version": S.SERVER_VERSION},
            "instructions": S.SERVER_INSTRUCTIONS,
        }

    # ------------------------------------------------------------ tools/call
    def tools_call(self, params: Dict[str, Any]) -> Dict[str, Any]:
        name = params.get("name")
        if not isinstance(name, str) or not name:
            raise JsonRpcError(INVALID_PARAMS, "tools/call requires 'name'")
        arguments = params.get("arguments") or {}
        if not isinstance(arguments, dict):
            raise JsonRpcError(INVALID_PARAMS, "arguments must be an object")
        return call_tool(name, arguments)


# ---------------------------------------------------------------------------
# Capability adapters
# ---------------------------------------------------------------------------
def _squash(value: Any) -> str:
    """MCP JSON value -> the ``KEY=VALUE`` text the handlers expect."""
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, (list, tuple)):
        return ",".join(_squash(v) for v in value)
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def build_params(arguments: Dict[str, Any],
                 capability_id: str = "") -> Dict[str, str]:
    """Flatten MCP arguments into the dual-bridge parameter map.

    ``file`` is forwarded under its own name (the bridge maps FILE/PATH/TARGET
    onto ``args.file``), every other scalar becomes an upper-case KEY=VALUE
    token, and an ``args`` object is merged last so it can override anything.

    For the few capabilities whose positional argument *is* the data directory
    (:data:`mcp.spec.FILE_ALIAS`) ``file`` is additionally forwarded under the
    argparse dest name, so ``{"file": "/opt/Kingbase/ES/V9/data"}`` works
    without the caller having to know it is spelled ``--pgdata``.
    """
    alias = S.FILE_ALIAS.get(capability_id, "")
    out: Dict[str, str] = {}
    nested = arguments.get("args")
    for key, value in arguments.items():
        if key == "args":
            continue
        if value is None or value == "":
            continue
        if key.lower() in ("file", "path", "target"):
            out["file"] = _squash(value)
            continue
        out[key.upper()] = _squash(value)
    if isinstance(nested, dict):
        for key, value in nested.items():
            if value is None or value == "":
                continue
            low = str(key).lower()
            if low in ("file", "path", "target"):
                out["file"] = _squash(value)
            else:
                out[key.upper()] = _squash(value)
    if alias and out.get("file") and alias.upper() not in out:
        out[alias.upper()] = out["file"]
    return out


def _text_result(text: str, payload: Dict[str, Any],
                 is_error: bool = False) -> Dict[str, Any]:
    result: Dict[str, Any] = {
        "content": [{"type": "text", "text": text}],
        "structuredContent": payload,
    }
    if is_error:
        result["isError"] = True
    return result


def call_tool(name: str, arguments: Dict[str, Any]) -> Dict[str, Any]:
    """Run one MCP tool; never raises for capability failures (isError)."""
    if name == "aidbm_capabilities":
        return _call_capabilities()
    if name == "aidbm_tool_schema":
        return _call_tool_schema(arguments)
    if name == "aidbm_parity":
        return _call_parity()

    cap_id = _resolve_capability(name)
    if cap_id is None:
        raise JsonRpcError(INVALID_PARAMS,
                           "unknown tool: %s (see tools/list)" % name)
    return _call_capability(cap_id, arguments)


def _resolve_capability(name: str) -> Optional[str]:
    from core.dual import DUAL
    if name in DUAL:
        return name
    for cap_id in DUAL:
        if S.tool_name(cap_id) == name:
            return cap_id
    return None


def _call_capability(cap_id: str, arguments: Dict[str, Any]) -> Dict[str, Any]:
    from core.dual import DUAL, invoke
    from core import constants as C

    spec = DUAL[cap_id]
    params = build_params(arguments, cap_id)
    if not params.get("file") and S._file_required(cap_id):
        return _text_result(
            "Error: 缺少 file 参数（目标文件/目录/连接串）。"
            "先用 aidbm_capabilities 确认目标，或传 args={\"FILE\": ...}。",
            {"capability": cap_id, "code": C.EXIT_ARG}, is_error=True)
    try:
        result = invoke(cap_id, params)
    except C.ObfError as exc:
        return _text_result(
            exc.message,
            {"capability": cap_id, "code": exc.code, "cli": spec["cli"]},
            is_error=True)
    except Exception as exc:  # pragma: no cover - defensive
        return _text_result(
            "Error: %s" % exc,
            {"capability": cap_id, "code": C.EXIT_IO, "cli": spec["cli"],
             "trace": traceback.format_exc(limit=3)}, is_error=True)

    output = result.get("output") or ""
    code = int(result.get("code") or 0)
    payload = {"capability": cap_id, "cli": spec["cli"], "web": spec["web"],
               "engine": spec["engine"], "code": code,
               "output": output, "danger": bool(spec["danger"])}
    if code != 0:
        return _text_result(output or "Error: capability exited %d" % code,
                            payload, is_error=True)
    return _text_result(output, payload)


def _call_capabilities() -> Dict[str, Any]:
    from core.capabilities import CAPABILITIES, capability_matrix
    m = capability_matrix()
    lines = ["AIDBM 标准化能力：%d 项（引擎：%s）"
             % (m["count"], ", ".join(m["engines"]))]
    for eng, caps in m["engines"].items():
        lines.append("\n[%s]" % eng)
        for cap in caps:
            lines.append("  %-18s %s" % (cap["id"], cap["desc"].split("；")[0]))
    dual = m.get("dual") or {}
    lines.append("\n双入口：%d 项（%d 个专用 Web 端点 / %d 项通用桥）"
                 % (dual.get("total", 0), dual.get("web_dedicated", 0),
                    dual.get("web_bridge", 0)))
    lines.append("MCP：每个能力一个 aidbm_* 工具（tools/list 可枚举）")
    payload = {"count": m["count"], "engines": list(m["engines"]),
               "std_header": m["std_header"],
               "capabilities": [{"id": c["id"], "engine": c["engine"],
                                 "offline": c["offline"],
                                 "needs_log": c["needs_log"],
                                 "cmd": c["cmd"], "std_out": c["std_out"]}
                                for c in CAPABILITIES],
               "dual": dual}
    return _text_result("\n".join(lines), payload)


def _call_tool_schema(arguments: Dict[str, Any]) -> Dict[str, Any]:
    wanted = str(arguments.get("capability") or "").strip()
    if not wanted:
        raise JsonRpcError(INVALID_PARAMS, "capability is required")
    cap_id = _resolve_capability(wanted)
    if cap_id is None:
        return _text_result("Error: unknown capability: %s" % wanted,
                            {"capability": wanted}, is_error=True)
    from core.dual import DUAL
    tool = None
    for item in S.build_tools():
        if item["name"] == S.tool_name(cap_id):
            tool = item
            break
    spec = DUAL[cap_id]
    payload = {"capability": cap_id, "tool": tool,
               "cli": spec["cli"], "web": spec["web"],
               "engine": spec["engine"], "danger": bool(spec["danger"]),
               "standard": _standard_id(cap_id)}
    lines = ["能力 %s" % cap_id,
             "MCP 工具：%s" % S.tool_name(cap_id),
             "CLI：aidbm %s" % spec["cli"],
             "Web：%s" % spec["web"],
             "写类：%s" % ("是（需 confirm=1）" if spec["danger"] else "否")]
    if tool:
        params = list((tool["inputSchema"].get("properties") or {}))
        lines.append("参数：%s" % ", ".join(params))
    return _text_result("\n".join(lines), payload)


def _standard_id(cap_id: str) -> str:
    for std, dual in S.STANDARD_TO_DUAL.items():
        if dual == cap_id:
            return std
    return ""


def _call_parity() -> Dict[str, Any]:
    from core.dual import parity_report
    rep = parity_report()
    lines = ["CLI/Web 一致性：%s" % ("OK" if rep["ok"] else "DRIFT"),
             "能力总数：%d（专用 Web %d / 通用桥 %d / 写类 %d）"
             % (rep["total"], rep["web_dedicated"], rep["web_bridge"],
                rep["dangerous"]),
             "参数漂移：%s" % ("无" if rep["parameters_ok"]
                               else "; ".join(rep["parameter_drift"]))]
    if rep["missing"]:
        lines.append("缺失：" + "; ".join(rep["missing"]))
    payload = {"parity": _jsonable(rep),
               "mcp_tools": len(S.build_tools())}
    return _text_result("\n".join(lines), payload)


# ---------------------------------------------------------------------------
# Message helpers shared by the transports
# ---------------------------------------------------------------------------
def encode(response: Any) -> str:
    return json.dumps(response, ensure_ascii=False, separators=(",", ":"))


def handle_line(server: AidbmMcpServer, line: str) -> Optional[str]:
    """Parse one JSON-RPC line and return the encoded response (or None)."""
    line = line.strip()
    if not line:
        return None
    try:
        msg = json.loads(line)
    except ValueError as exc:
        return encode({"jsonrpc": "2.0", "id": None,
                       "error": {"code": PARSE_ERROR,
                                 "message": "parse error: %s" % exc}})
    try:
        resp = server.handle(msg)
    except JsonRpcError as exc:
        return encode({"jsonrpc": "2.0", "id": None, "error": exc.to_dict()})
    return None if resp is None else encode(resp)


def handle_bytes(server: AidbmMcpServer, body: bytes) -> Optional[str]:
    try:
        text = body.decode("utf-8")
    except UnicodeDecodeError:
        return encode({"jsonrpc": "2.0", "id": None,
                       "error": {"code": PARSE_ERROR,
                                 "message": "body is not UTF-8"}})
    try:
        msg = json.loads(text)
    except ValueError as exc:
        return encode({"jsonrpc": "2.0", "id": None,
                       "error": {"code": PARSE_ERROR,
                                 "message": "parse error: %s" % exc}})
    try:
        resp = server.handle(msg)
    except JsonRpcError as exc:
        return encode({"jsonrpc": "2.0", "id": None, "error": exc.to_dict()})
    return None if resp is None else encode(resp)


__all__ = ["AidbmMcpServer", "JsonRpcError", "call_tool", "build_params",
           "handle_line", "handle_bytes", "encode", "PARSE_ERROR",
           "INVALID_REQUEST", "METHOD_NOT_FOUND", "INVALID_PARAMS",
           "INTERNAL_ERROR"]
