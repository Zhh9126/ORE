"""web.auth: web-console sessions and the online instance registry.

Sessions
--------
In-memory bearer tokens delivered via an HttpOnly cookie.  The credential pair
defaults to ``admin / obf-recovery`` and is overridden through the
``OBF_WEB_USER`` / ``OBF_WEB_PASS`` environment variables - on an incident
host the operator usually has no time to provision accounts, so the default is
printed on the login page and can be changed per deployment.

Online instance registry ("在线纳管")
-------------------------------------
Keeps track of *running* database servers the operator manages from the
console, next to the offline file-recovery capabilities.  Liveness probes are
dependency-free (no driver needed on an air-gapped host):

* MySQL - the server greets the client with an initial handshake packet right
  after TCP connect; parsing it confirms "this really is MySQL" and yields the
  server version.
* Oracle - a TNS listener does not send unsolicited data, so a successful TCP
  connect to the listener port is reported as "port reachable".
"""
from __future__ import annotations

import json
import os
import secrets
import socket
import threading
import time
from typing import Any, Dict, List, Optional

_SESSION_TTL = 12 * 3600
_PROBE_TIMEOUT = 3.0


def _credentials() -> "tuple[str, str]":
    return (os.environ.get("OBF_WEB_USER", "admin"),
            os.environ.get("OBF_WEB_PASS", "obf-recovery"))


class Auth:
    """Tiny in-memory session store (single-console tool, no persistence)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._tokens: Dict[str, float] = {}          # token -> expiry ts

    def login(self, user: str, password: str) -> Optional[str]:
        expect_user, expect_pass = _credentials()
        if user != expect_user or password != expect_pass:
            return None
        token = secrets.token_hex(24)
        with self._lock:
            self._tokens[token] = time.time() + _SESSION_TTL
        return token

    def check(self, token: str) -> bool:
        with self._lock:
            exp = self._tokens.get(token or "")
            if exp is None:
                return False
            if exp < time.time():
                del self._tokens[token]
                return False
            return True

    def logout(self, token: str) -> None:
        with self._lock:
            self._tokens.pop(token or "", None)

    @staticmethod
    def user() -> str:
        return _credentials()[0]


class InstanceRegistry:
    """Registered online instances, persisted to ``~/.obf_web_instances.json``.

    NOTE: credentials are stored in plain text next to the tool - this is a
    single-operator incident console, not a multi-tenant SaaS.
    """

    def __init__(self, path: Optional[str] = None) -> None:
        self._path = path or os.path.expanduser("~/.obf_web_instances.json")
        self._lock = threading.Lock()

    # ------------------------------------------------------------- storage
    def _load(self) -> List[Dict[str, Any]]:
        try:
            with open(self._path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            return data if isinstance(data, list) else []
        except (OSError, ValueError):
            return []

    def _save(self, items: List[Dict[str, Any]]) -> None:
        tmp = self._path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(items, fh, ensure_ascii=False, indent=1)
        os.replace(tmp, self._path)

    # -------------------------------------------------------------- crud
    def list(self) -> List[Dict[str, Any]]:
        with self._lock:
            return [self._public(i) for i in self._load()]

    def add(self, name: str, engine: str, host: str, port: int,
            service: str = "", user: str = "", password: str = "",
            datadir: str = "", binlogdir: str = "", oradata: str = ""
            ) -> Dict[str, Any]:
        name = (name or "").strip() or ("%s@%s:%s" % (engine, host, port))
        inst = {
            "id": secrets.token_hex(6),
            "name": name,
            "engine": engine if engine in ("oracle", "mysql") else "mysql",
            "host": host.strip(),
            "port": int(port),
            "service": service.strip(),
            "user": user.strip(),
            "password": password,
            "datadir": datadir.strip(),
            "binlogdir": binlogdir.strip(),
            "oradata": oradata.strip(),
            "added_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "last_test": None,
        }
        with self._lock:
            items = self._load()
            items.append(inst)
            self._save(items)
        return self._public(inst)

    def remove(self, inst_id: str) -> bool:
        with self._lock:
            items = self._load()
            kept = [i for i in items if i.get("id") != inst_id]
            if len(kept) == len(items):
                return False
            self._save(kept)
            return True

    def _get(self, inst_id: str) -> Optional[Dict[str, Any]]:
        for i in self._load():
            if i.get("id") == inst_id:
                return i
        return None

    @staticmethod
    def _public(inst: Dict[str, Any]) -> Dict[str, Any]:
        out = dict(inst)
        out.pop("password", None)               # never echo credentials back
        return out

    # -------------------------------------------------------------- probe
    def test(self, inst_id: str) -> Dict[str, Any]:
        inst = self._get(inst_id)
        if inst is None:
            raise ValueError("instance not found: %s" % inst_id)
        t0 = time.time()
        if inst["engine"] == "mysql":
            ok, detail = self._probe_mysql(inst["host"], int(inst["port"]))
        else:
            ok, detail = self._probe_port(inst["host"], int(inst["port"]),
                                          "TNS listener port reachable")
        ms = int((time.time() - t0) * 1000)
        result = {"ok": ok, "detail": detail, "ts": time.strftime("%H:%M:%S"),
                  "ms": ms}
        with self._lock:
            items = self._load()
            for i in items:
                if i.get("id") == inst_id:
                    i["last_test"] = result
            self._save(items)
        merged = self._public(inst)
        merged["last_test"] = result
        return merged

    @staticmethod
    def _probe_port(host: str, port: int, ok_detail: str
                    ) -> "tuple[bool, str]":
        try:
            with socket.create_connection((host, port), timeout=_PROBE_TIMEOUT):
                return True, ok_detail
        except OSError as e:
            return False, "connect failed: %s" % e

    @staticmethod
    def _probe_mysql(host: str, port: int) -> "tuple[bool, str]":
        """Connect and parse the server greeting (protocol 10 handshake)."""
        try:
            with socket.create_connection((host, port),
                                          timeout=_PROBE_TIMEOUT) as s:
                data = s.recv(4096)
            if len(data) < 6 or data[4] != 10:
                return False, "port open but not a MySQL handshake"
            end = data.find(0, 5)
            ver = data[5:end].decode("ascii", "replace") if end > 5 else "?"
            return True, "MySQL server %s" % ver
        except OSError as e:
            return False, "connect failed: %s" % e


AUTH = Auth()
REGISTRY = InstanceRegistry()
