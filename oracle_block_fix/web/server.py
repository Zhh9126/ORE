"""web.server: WebServer - ThreadingHTTPServer with /api routing and the
embedded six-panel UI.  Port auto-probes 8080-8090 when 8080 is busy."""
from __future__ import annotations

import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from core import constants as C
from core import audit
from core.constants import LOG
from web import api as api_mod
from web.auth import AUTH
from web.static_index import HTML_INDEX

COOKIE_NAME = "obf_token"
# endpoints reachable without a session (login itself + public status probes)
_PUBLIC_GET = {"/", "/index.html", "/favicon.ico", "/api/version",
               "/api/session", "/api/license"}
# POST endpoints that need a session but NOT a license (activation itself)
_LIC_POST = {"/api/license/activate", "/api/license/deactivate"}


def _api_401():
    return {"ok": False, "code": 401, "message": "unauthorized", "data": None}


def _api_403():
    from licensing.guard import status
    st = status()
    return {"ok": False, "code": 403, "message":
            "产品未授权：请先在「激活授权」页输入授权码（机器码 %s）"
            % st["machine_code"], "data": st}


def _licensed() -> bool:
    from licensing.guard import status
    return status()["licensed"]


# form/result keys that carry *business* identity for the audit detail
_ID_KEYS = ("db", "DB", "table", "TABLE", "pgdata", "dboid", "OUT", "out")
_CNT_KEYS = ("live", "dead", "residual", "rows_salvaged",
             "recovered_blocks", "pages", "bad_pages", "applied",
             "rows_total")

# human-readable operation names for the audit trail
_ACTION_LABELS = {
    "/api/online/mysql/flash": "MySQL · binlog 闪回（生成反向 SQL）",
    "/api/online/mysql/apply": "MySQL · 应用恢复 SQL（写入数据）",
    "/api/online/mysql/recover": "MySQL · 表空间离线恢复",
    "/api/online/mysql/ibds": "MySQL · 列出 .ibd 文件",
    "/api/online/mysql/logs": "MySQL · 列出 binlog 文件",
    "/api/online/oracle/files": "Oracle · 数据文件定位",
    "/api/online/oracle/unload": "Oracle · 数据文件行级恢复",
    "/api/mysql/flash": "MySQL · binlog 闪回",
    "/api/mysql/recover": "MySQL · 表空间恢复（recover）",
    "/api/mysql/scan": "MySQL · 残页行数据抽取",
    "/api/mysql/check": "MySQL · InnoDB 坏页体检",
    "/api/mysql/carve": "MySQL · 介质页雕刻",
    "/api/mysql/fix": "MySQL · 页校验和修复",
    "/api/unload": "Oracle · 行级卸载",
    "/api/dict": "Oracle · 字典扫描",
    "/api/extent": "Oracle · 段 extent 扫描（TRUNCATE）",
    "/api/asm": "Oracle · ASM 磁盘解析",
    "/api/repair": "Oracle · 坏块修复",
    "/api/tailchk": "Oracle · tailchk 修复",
    "/api/checksum": "Oracle · checksum 修复",
    "/api/rebuildhdr": "Oracle · 文件头重建",
    "/api/backup": "Oracle · 块备份",
    "/api/copy": "Oracle · 块复制",
    "/api/modify": "Oracle · 字段修改",
    "/api/scandev": "Oracle · 磁盘块扫描",
    "/api/recoverdev": "Oracle · 数据文件重建",
    "/api/linux/carve": "Linux · 文件内容雕刻",
    "/api/linux/scan": "Linux · inode/journal 扫描",
    "/api/linux/image": "Linux · 证据镜像制作",
    "/api/linux/ro": "Linux · 冻结为只读",
    "/api/linux/lsof": "Linux · 已删被持有文件",
    "/api/pg/tables": "PostgreSQL · 库表浏览",
    "/api/pg/recover": "PostgreSQL · 堆文件恢复",
    "/api/pg/wal": "PostgreSQL · WAL 日志解析",
    "/api/pg/carve": "PostgreSQL · 页雕刻",
    "/api/dm/scan": "达梦 · 数据文件诊断",
    "/api/dm/recover": "达梦 · 行恢复",
    "/api/kb/diagnose": "金仓 · 数据目录诊断",
    "/api/license/activate": "授权激活",
    "/api/license/deactivate": "授权取消",
    # v2.2k Web/CLI 双入口
    "/api/dual": "双入口 · 通用命令台",
    "/api/dual/list": "双入口 · 能力对照表",
    "/api/dual/parity": "双入口 · 一致性自检",
    "/api/info": "Oracle · 目录/文件盘点",
    "/api/ctl": "Oracle · 控制文件解析/目录对照",
    "/api/recover-any": "统一恢复调度",
    "/api/oracle/workflow": "Oracle · 无 SYSTEM 字典直挖工作流",
    "/api/dm/fixredo": "达梦 · redo 头诊断修复",
    "/api/recoveries": "恢复记录 · 台账查询",
}


def _action_label(path: str) -> str:
    return _ACTION_LABELS.get(path, path)


def _detail(path: str, form: dict, result: dict) -> dict:
    """Extract the business facts of an operation for the audit trail:
    which database(s), which table, how many rows recovered."""
    data = result.get("data") if isinstance(result.get("data"), dict) else {}
    d: dict = {}
    for k in _ID_KEYS:
        v = form.get(k)
        if v and v[0]:
            d[k] = v[0]
    for k in _CNT_KEYS:
        if isinstance(data.get(k), (int, float)):
            d[k] = data[k]
    if isinstance(data.get("rows"), list):
        d["rows"] = len(data["rows"])
    if path == "/api/pg/tables":
        d["databases"] = [x.get("name") for x in data.get("databases", [])]
        d["tables"] = len(data.get("tables", []))
    if isinstance(data.get("stats"), dict):
        st = data["stats"]
        keep = ("insert", "delete", "update", "truncate", "records",
                "rows_salvaged", "xact")
        d["stats"] = {k: v for k, v in st.items() if k in keep}
    if path == "/api/mysql/recover":
        if form.get("DB") and form["DB"][0]:
            d["db"] = form["DB"][0]
    if path == "/api/mysql/flash" and isinstance(data, dict):
        for k in ("insert", "delete", "events"):
            if k in data:
                d["flash_" + k] = data[k]
    return d


class _RequestHandler(BaseHTTPRequestHandler):
    server_version = "oracle_block_fix/1.0"
    api = api_mod.ApiHandler()

    # ---------------------------------------------------------------- routes
    def do_GET(self):  # noqa: N802
        parsed = urlparse(self.path)
        if parsed.path in ("/", "/index.html"):
            self._send_bytes(200, "text/html; charset=utf-8", HTML_INDEX.encode("utf-8"))
            return
        if parsed.path == "/api/session":
            token = self._cookie_token()
            self._send_json({"ok": True, "code": C.EXIT_OK, "message": "",
                             "data": {"authed": AUTH.check(token),
                                      "user": AUTH.user() if AUTH.check(token) else ""}})
            return
        if parsed.path == "/api/version":
            self._send_json(self.api.handle("/api/version", {}))
            return
        if parsed.path == "/api/license":
            from licensing.guard import status as lic_status
            # 硬件指纹读取失败时必须仍然返回可展示的结构：否则整页退化成
            # machine_code='?'，现场无法区分「未授权」与「接口异常」。
            try:
                data = lic_status()
            except Exception as exc:            # noqa: BLE001
                data = {"machine_code": "", "licensed": False, "licensee": "",
                        "expiry": "", "features": [], "product": "phoenix",
                        "path": "", "reason": "读取授权状态失败：%s" % exc}
            self._send_json({"ok": True, "code": C.EXIT_OK, "message": "",
                             "data": data})
            return
        if parsed.path.startswith("/api/"):
            if not AUTH.check(self._cookie_token()):
                self._send_json(_api_401())
                return
            if not _licensed():
                self._send_json(_api_403())
                return
            self._send_json(self.api.handle(parsed.path, {}))
            return
        self._send_bytes(404, "text/plain; charset=utf-8", b"not found")

    def do_POST(self):  # noqa: N802
        parsed = urlparse(self.path)
        if parsed.path == "/api/upload":
            self._do_upload()
            return
        length = int(self.headers.get("Content-Length", 0) or 0)
        body = self.rfile.read(length) if length else b""
        try:
            text = body.decode("utf-8", "replace")
            form = {k: v for k, v in parse_qs(text).items()}
        except Exception:
            form = {}
        if parsed.path == "/api/login":
            token = AUTH.login((form.get("user") or [""])[0],
                               (form.get("password") or [""])[0])
            if token is None:
                self._send_json({"ok": False, "code": 401,
                                 "message": "用户名或密码错误", "data": None})
                return
            self._send_json({"ok": True, "code": C.EXIT_OK, "message": "",
                             "data": {"user": AUTH.user()}},
                            extra_headers=[
                                ("Set-Cookie", "%s=%s; HttpOnly; Path=/; "
                                               "SameSite=Lax" % (COOKIE_NAME, token))])
            return
        if parsed.path == "/api/logout":
            AUTH.logout(self._cookie_token())
            self._send_json({"ok": True, "code": C.EXIT_OK, "message": "",
                             "data": None},
                            extra_headers=[
                                ("Set-Cookie", "%s=; Max-Age=0; Path=/"
                                               % COOKIE_NAME)])
            return
        if not AUTH.check(self._cookie_token()):
            self._send_json(_api_401())
            return
        if parsed.path not in _LIC_POST and not _licensed():
            self._send_json(_api_403())
            return
        result = self.api.handle(parsed.path, form)
        # audit every authenticated operation (params masked, result recorded)
        if parsed.path not in ("/api/job/status", "/api/job/list",
                               "/api/instances", "/api/audit",
                               "/api/recoveries"):
            detail = _detail(parsed.path, form, result)
            detail["_ep"] = parsed.path
            tgt = (form.get("file") or [""])[0] \
                or (form.get("paths") or [""])[0]
            if not tgt:
                tgt = detail.get("table") or detail.get("db") \
                    or detail.get("OUT") or detail.get("out") or ""
            audit.record(action=_action_label(parsed.path),
                         params={k: v[0] if v else "" for k, v in form.items()},
                         ok=bool(result.get("ok")),
                         message=result.get("message", ""),
                         user=AUTH.user(),
                         source="web",
                         target=tgt,
                         detail=detail)
        self._send_json(result)

    # --------------------------------------------------------------- helpers
    def _do_upload(self) -> None:
        """Streaming multipart upload: auth + license enforced, body is
        spooled to a temp file (never fully in memory)."""
        import tempfile
        if not AUTH.check(self._cookie_token()):
            self._send_json(_api_401())
            return
        length = int(self.headers.get("Content-Length", 0) or 0)
        max_len = 4 * 1024 * 1024 * 1024              # 4 GiB cap
        if length <= 0 or length > max_len:
            self._send_json({"ok": False, "code": C.EXIT_ARG,
                             "message": "Error: 上传大小需在 1B-4GB 之间",
                             "data": None})
            return
        with tempfile.TemporaryFile() as tmp:
            remaining = length
            while remaining > 0:
                chunk = self.rfile.read(min(1024 * 1024, remaining))
                if not chunk:
                    break
                tmp.write(chunk)
                remaining -= len(chunk)
            tmp.seek(0)
            body = tmp.read()
        try:
            data = self.api.handle_upload(body,
                                          self.headers.get("Content-Type", ""))
            result = {"ok": True, "code": C.EXIT_OK, "data": data,
                      "message": ""}
        except C.ObfError as e:
            result = {"ok": False, "code": e.code, "message": e.message,
                      "data": None}
        if result.get("ok"):
            from core.audit import record
            d = result["data"]
            record(action="文件上传", source="web", user=AUTH.user(),
                   target=d.get("path", ""), ok=True,
                   detail={"name": d.get("name"), "size": d.get("size")})
        self._send_json(result)

    def _cookie_token(self) -> str:
        for part in (self.headers.get("Cookie") or "").split(";"):
            key, _, val = part.strip().partition("=")
            if key == COOKIE_NAME:
                return val
        return ""

    def _send_json(self, obj, extra_headers=None) -> None:
        data = json.dumps(obj).encode("utf-8")
        self._send_bytes(200, "application/json; charset=utf-8", data,
                         extra_headers)

    def _send_bytes(self, code: int, ctype: str, data: bytes,
                    extra_headers=None) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra_headers or []):
            self.send_header(k, v)
        self.end_headers()
        try:
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def log_message(self, fmt, *args):  # quiet by default
        if getattr(self.server, "verbose", False):
            sys.stderr.write("%s - %s\n" % (self.address_string(), fmt % args))


class WebServer:
    """Owns the ThreadingHTTPServer; probes ports 8080..8090 on start."""

    def __init__(self, host: str = "0.0.0.0", port: int = 8080):
        self.host = host
        self.port = int(port)
        self.server = None  # type: ThreadingHTTPServer
        self.thread = None  # type: threading.Thread

    def _find_port(self):
        if self.port != 0:
            return self.port
        for p in range(8080, 8091):
            try:
                probe = ThreadingHTTPServer((self.host, p), _RequestHandler)
                probe.server_close()
                return p
            except OSError:
                continue
        raise C.ObfIOError("Error: no free port in range 8080-8090")

    def start(self) -> None:
        port = self._find_port() if self.port in (0, 8080) else self.port
        if port == 8080:
            port = self._probe_or_default()
        self.port = port
        try:
            self.server = ThreadingHTTPServer((self.host, port), _RequestHandler)
        except OSError as e:
            raise C.ObfIOError("Error: cannot bind %s:%d: %s" % (self.host, port, e))
        self.server.verbose = False
        print("PHOENIX Web UI (oracle_block_fix): http://%s:%d" % (self._display_host(), port))
        LOG.info("web server started on %s:%d", self.host, port)
        self.thread = threading.Thread(target=self.server.serve_forever,
                                       name="obf-web", daemon=True)
        self.thread.start()

    def _probe_or_default(self) -> int:
        for p in range(8080, 8091):
            try:
                probe = ThreadingHTTPServer((self.host, p), _RequestHandler)
                probe.server_close()
                return p
            except OSError:
                continue
        return 8080

    def _display_host(self) -> str:
        return self.host if self.host not in ("0.0.0.0", "") else "127.0.0.1"

    def stop(self) -> None:
        if self.server is not None:
            self.server.shutdown()
            self.server.server_close()
            self.server = None

    def serve_forever(self) -> None:
        """Blocking start (used by the CLI web mode)."""
        if self.server is None:
            self.start()
        try:
            self.thread.join()
        except KeyboardInterrupt:
            self.stop()


def run_server(args=None) -> int:
    """Blocking entry point invoked by ``oracle_block_fix.py`` web mode.

    Optional flags: ``--host <addr>`` and ``--port <n>`` (``-p <n>``).
    Starts the ThreadingHTTPServer and blocks until Ctrl-C, then returns the
    process exit code: EXIT_OK on clean shutdown, EXIT_ARG on a bad option,
    or the code carried by an ObfError (EXIT_IO / EXIT_PROTECT).
    """
    args = list(args or [])
    host, port = "0.0.0.0", 8080
    i = 0
    while i < len(args):
        opt = args[i]
        if opt == "--host" and i + 1 < len(args):
            host = args[i + 1]
            i += 2
            continue
        if opt in ("--port", "-p") and i + 1 < len(args):
            try:
                port = int(args[i + 1])
            except ValueError:
                sys.stderr.write("Error: invalid port: %s\n" % args[i + 1])
                return C.EXIT_ARG
            i += 2
            continue
        sys.stderr.write("Error: unknown web option: %s\n" % opt)
        return C.EXIT_ARG

    server = WebServer(host=host, port=port)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        server.stop()
    except C.ObfError as exc:
        sys.stderr.write("%s\n" % exc.message)
        return exc.code
    return C.EXIT_OK
