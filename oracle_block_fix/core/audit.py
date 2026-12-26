"""core.audit: append-only operation audit trail (JSONL, thread-safe).

Every recovery / repair / destructive operation performed through the web
console or the CLI is recorded here - who, when, what, on which target, and
with what result.  This is the operational evidence chain an incident responder
needs (and auditors ask for).

Storage: ``~/.tianshu/audit.jsonl`` (env ``OBF_AUDIT`` overrides), one JSON
object per line, newest last.  Read with :func:`tail`.
"""
from __future__ import annotations

import json
import os
import threading
import time
from typing import Any, Dict, List, Optional

_lock = threading.Lock()

_SENSITIVE = {"password", "key", "PASS", "PWD", "token"}


def audit_path() -> str:
    return os.environ.get("OBF_AUDIT",
                          os.path.expanduser("~/.tianshu/audit.jsonl"))


def _mask(params: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Redact credential-looking values, keep everything else verbatim."""
    out: Dict[str, Any] = {}
    for k, v in (params or {}).items():
        out[k] = "***" if str(k).lower() in _SENSITIVE else v
    return out


def record(action: str, params: Optional[Dict[str, Any]] = None,
           ok: bool = True, message: str = "", user: str = "",
           source: str = "web", target: str = "",
           detail: Optional[Dict[str, Any]] = None) -> None:
    """Append one audit entry.  Never raises - auditing must not break ops.

    ``detail`` carries the *business* facts of the operation (which database,
    which table, how many rows recovered) - the part auditors actually read.
    """
    try:
        entry = {
            "ts": time.strftime("%Y-%m-%d %H:%M:%S"),
            "user": user or "unknown",
            "source": source,
            "action": action,
            "target": target,
            "params": _mask(params),
            "detail": _mask(detail),
            "ok": bool(ok),
            "message": str(message)[:300],
        }
        path = audit_path()
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        with _lock:
            with open(path, "a", encoding="utf-8") as fh:
                fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except Exception:                                      # pragma: no cover
        pass


def tail(n: int = 100, action: str = "", ok: Optional[bool] = None
         ) -> List[Dict[str, Any]]:
    """Read the last ``n`` entries (optionally filtered), newest first."""
    path = audit_path()
    entries: List[Dict[str, Any]] = []
    try:
        with open(path, "r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    e = json.loads(line)
                except ValueError:
                    continue
                if action and e.get("action") != action:
                    continue
                if ok is not None and bool(e.get("ok")) != ok:
                    continue
                entries.append(e)
    except OSError:
        return []
    return list(reversed(entries[-n:]))
