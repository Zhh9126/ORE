"""core.recovery_store: standardised output locations AND the recovery ledger.

Every recovery operation writes its artifacts under::

    ~/aidbm/recovery/YYYYMMDD-HHMMSS_<engine>_<db>_<table>[_suffix]/

so an operator (or an auditor) can always answer "where did the recovered
data go" without reading per-tool docs.

Two persistence layers, both fed by :func:`record_recovery`:

* ``<run_dir>/manifest.json`` + ``manifest.txt`` - the detailed record that
  *travels with the recovered data*: source evidence, every output file with
  size/line count/md5, sanitised parameters, row counts, engine statistics,
  timing, job id and the stable record id.
* ``<base>/ledger.jsonl`` - one JSON object per run, the global index consumed
  by ``aidbm recoveries``, ``POST /api/recoveries`` and the Web "恢复记录"
  panel.

The ledger is deliberately **best-effort**: a full or read-only evidence medium
must never make an otherwise successful recovery fail.  Write failures are
reported on the returned record as ``ledger_error`` instead of raising.

Environment overrides (also used by the regression suite):

    AIDBM_RECOVERY_DIR      run-directory root (default ~/aidbm/recovery)
    AIDBM_RECOVERY_LEDGER   ledger JSONL path (default <root>/ledger.jsonl)
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import threading
import time
import uuid
from typing import Any, Dict, Iterable, List, Optional

_BASE_ENV = "AIDBM_RECOVERY_DIR"
_LEDGER_ENV = "AIDBM_RECOVERY_LEDGER"

# A 100 GB evidence image must not be hashed on the hot path: hash small
# recovered outputs in full, and only the first 1 MiB of large inputs/outputs.
_HASH_LIMIT = 64 << 20          # 64 MiB -> full md5
_SCAN_LIMIT = 256 << 20         # 256 MiB -> stat + head only, no line count
_CHUNK = 1 << 20

_SECRET_HINTS = ("password", "passwd", "pwd", "pass", "token", "secret",
                 "api_key", "apikey", "private_key", "credential")

_lock = threading.Lock()
# standardised run directories created by new_run_dir(): <ts>_<engine>_...
_RUN_DIR_RE = re.compile(r"^\d{8}-\d{6}_")

# result/form keys that may carry a produced artifact (never ``file``: on most
# endpoints that is the *source* evidence, not the recovered data).
_RESULT_OUTPUT_KEYS = ("output", "out", "ctl", "stream", "segments",
                       "samples", "outdir", "path", "written", "sql",
                       "sql_file", "report", "image", "recovered")
_FORM_OUTPUT_KEYS = ("OUTPUT", "OUT", "STREAM", "OUTDIR", "DIR", "CP")
_STAT_KEYS = ("rows", "written", "total", "count", "rows_salvaged",
              "records", "blocks_scanned", "blocks_hit", "deleted_skipped",
              "chained", "orphans", "layout_mismatch", "pages", "live",
              "deleted", "dead", "residual", "insert", "update", "truncate",
              "preview_truncated", "preview", "preview_limit", "mode",
              "format", "scenario")


def base_dir() -> str:
    return os.environ.get(_BASE_ENV,
                          os.path.expanduser("~/aidbm/recovery"))


def ledger_path() -> str:
    return os.environ.get(_LEDGER_ENV,
                          os.path.join(base_dir(), "ledger.jsonl"))


def new_run_dir(engine: str, db: str = "", table: str = "",
                suffix: str = "") -> str:
    """Create and return a fresh, unique run directory."""
    ts = time.strftime("%Y%m%d-%H%M%S")
    parts = [ts, engine.strip() or "unknown"]
    for v in (db, table):
        v = (v or "").strip().replace("/", "_").replace("\\", "_")
        if v:
            parts.append(v[:40])
    if suffix:
        parts.append(suffix)
    name = "_".join(parts)
    path = os.path.join(base_dir(), name)
    os.makedirs(path, exist_ok=True)
    return path


def write_text(path: str, text: str) -> str:
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)
    return path


# --------------------------------------------------------------- sanitising
def _is_secret(key: Any) -> bool:
    kl = str(key).lower()
    return any(hint in kl for hint in _SECRET_HINTS)


def _mask(value: Any, depth: int = 0) -> Any:
    """Redact credential-looking values, keep everything else verbatim."""
    if depth > 4:
        return "..."
    if isinstance(value, dict):
        return {str(k): ("***" if _is_secret(k) else _mask(v, depth + 1))
                for k, v in list(value.items())[:60]}
    if isinstance(value, (list, tuple)):
        return [_mask(v, depth + 1) for v in list(value)[:30]]
    if isinstance(value, bytes):
        return value[:200].hex()
    if isinstance(value, str) and len(value) > 300:
        return value[:300] + "..."
    return value


def _as_paths(value: Any) -> List[str]:
    """Flatten the many shapes results use for artifact paths."""
    if value is None or isinstance(value, bool):
        return []
    if isinstance(value, (str, os.PathLike)):
        s = os.fspath(value)
        return [s] if s else []
    if isinstance(value, dict):
        out: List[str] = []
        for k in ("path", "output", "out", "file", "ctl", "sql", "stream"):
            out.extend(_as_paths(value.get(k)))
        return out
    if isinstance(value, (list, tuple, set)):
        out = []
        for v in value:
            out.extend(_as_paths(v))
        return out
    return []


def _unique(paths: Iterable[str]) -> List[str]:
    seen = set()
    out = []
    for p in paths:
        if not isinstance(p, str) or not p or p in seen:
            continue
        seen.add(p)
        out.append(p)
    return out


def as_paths(value: Any) -> List[str]:
    """Public flattening helper shared by the CLI/Web/job ledger hooks."""
    return _as_paths(value)


def unique_paths(paths: Iterable[str]) -> List[str]:
    return _unique(paths)


# ------------------------------------------------------------ file evidence
def file_info(path: str, hash_limit: int = _HASH_LIMIT,
              scan_limit: int = _SCAN_LIMIT) -> Dict[str, Any]:
    """Stat + checksum + line count for one artifact (never raises).

    Large evidence images get ``head_md5`` (first 1 MiB) instead of a full
    hash; ``md5_scope`` says exactly what was hashed so nobody mistakes a
    head hash for a whole-file checksum.
    """
    info: Dict[str, Any] = {"path": os.path.abspath(path) if path else "",
                            "exists": False}
    try:
        st = os.stat(path)
    except OSError:
        return info
    info.update({"exists": True, "size": st.st_size,
                 "mtime": time.strftime("%Y-%m-%d %H:%M:%S",
                                        time.localtime(st.st_mtime)),
                 "is_dir": os.path.isdir(path)})
    if info["is_dir"]:
        try:
            names = sorted(os.listdir(path))
            info["entries"] = len(names)
            info["files"] = names[:30]
        except OSError:
            pass
        return info
    full = st.st_size <= hash_limit
    scan = st.st_size <= scan_limit
    md5 = hashlib.md5() if full else None
    head = hashlib.md5()
    lines = 0
    try:
        with open(path, "rb") as fh:
            first = True
            while True:
                chunk = fh.read(_CHUNK)
                if not chunk:
                    break
                if first:
                    head.update(chunk[:_CHUNK])
                    first = False
                if not scan:
                    break
                if md5 is not None:
                    md5.update(chunk)
                lines += chunk.count(b"\n")
    except OSError:
        return info
    info["head_md5"] = head.hexdigest()
    info["md5"] = md5.hexdigest() if md5 is not None else ""
    info["md5_scope"] = "full" if full else "head-1MiB"
    if scan:
        info["lines"] = lines
        # a text file without a trailing newline still has one line
        if lines == 0 and st.st_size:
            info["lines"] = 1
    return info


def _infer_run_dir(outputs: List[Dict[str, Any]], run_dir: str) -> str:
    if run_dir:
        return run_dir
    root = os.path.abspath(base_dir())
    for o in outputs:
        parent = os.path.abspath(os.path.dirname(o["path"]))
        if parent == root or parent.startswith(root + os.sep):
            return parent
    return ""


def _run_dir_artifacts(run_dir: str, known: List[str]) -> List[str]:
    """Pick up files a handler wrote without returning their paths."""
    if not run_dir or not os.path.isdir(run_dir):
        return []
    known_abs = {os.path.abspath(p) for p in known}
    out = []
    try:
        for name in sorted(os.listdir(run_dir)):
            if name.startswith("manifest.") or name.startswith(".obf_ckpt"):
                continue
            p = os.path.join(run_dir, name)
            if os.path.isfile(p) and os.path.abspath(p) not in known_abs:
                out.append(p)
    except OSError:
        pass
    return out


# ------------------------------------------------------------------- ledger
def _persist(rec: Dict[str, Any]) -> None:
    """Append one record to the JSONL index + write its run-dir twin files."""
    with _lock:
        path = ledger_path()
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
        run = rec.get("run_dir", "")
        if run and os.path.isdir(run):
            write_text(os.path.join(run, "manifest.json"),
                       json.dumps(rec, ensure_ascii=False, indent=2))
            write_text(os.path.join(run, "manifest.txt"),
                       manifest_text(rec))


def record_recovery(engine: str, action: str, *,
                    origin: str = "", user: str = "", db: str = "",
                    table: str = "", source_files: Any = None,
                    outputs: Any = None, run_dir: str = "",
                    rows: Optional[int] = None, params: Any = None,
                    detail: Any = None, status: str = "success",
                    job_id: str = "", started: Optional[float] = None,
                    message: str = "") -> Dict[str, Any]:
    """Persist one detailed recovery record.  Best-effort, always returns."""
    now = time.time()
    rid = "%s-%s" % (time.strftime("%Y%m%d-%H%M%S", time.localtime(now)),
                     uuid.uuid4().hex[:8])
    src_paths = _unique(_as_paths(source_files))
    out_paths = _unique(_as_paths(outputs))
    out_info = [file_info(p) for p in out_paths]
    run = _infer_run_dir(out_info, run_dir)
    if run:
        out_info.extend(file_info(p) for p in
                        _run_dir_artifacts(run, out_paths))
    rec: Dict[str, Any] = {
        "id": rid,
        "ts": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(now)),
        "epoch": now,
        "status": status,
        "engine": engine or "unknown",
        "action": action or "unknown",
        "origin": origin or "unknown",       # cli | web | job
        "user": user or "",
        "db": db or "",
        "table": table or "",
        "source_files": [file_info(p) for p in src_paths],
        "outputs": out_info,
        "run_dir": run,
        "rows": rows,
        "bytes": sum(int(o.get("size", 0)) for o in out_info
                     if o.get("exists") and not o.get("is_dir")),
        "output_lines": sum(int(o.get("lines", 0)) for o in out_info),
        "params": _mask(params or {}),
        "detail": _mask(detail or {}),
        "job_id": job_id or "",
        "elapsed": round(now - started, 3) if started else None,
        "message": str(message)[:300],
        "ledger": os.path.abspath(ledger_path()),
    }
    try:
        _persist(rec)
        rec["manifest"] = (os.path.join(run, "manifest.json") if run else "")
    except Exception as e:                                  # pragma: no cover
        rec["ledger_error"] = "%s: %s" % (type(e).__name__, e)
        rec["manifest"] = ""
    return rec


def backfill_run_dirs(root: str = "", dry_run: bool = False,
                      limit: int = 0) -> Dict[str, Any]:
    """Index run directories created *before* the ledger existed.

    Older builds wrote ``~/aidbm/recovery/<ts>_<engine>_.../`` but kept no
    detailed record.  This records the artifacts that really exist (size,
    line count, md5) and explicitly marks everything that was **not**
    recorded at the time - source evidence, parameters, row count - as
    unknown.  ``status=legacy`` / ``origin=backfill`` keeps these entries
    clearly separated from live runs; a directory with ``manifest.json``
    is skipped, so the operation is idempotent.
    """
    root = root or base_dir()
    result: Dict[str, Any] = {"scanned": 0, "added": [], "skipped": 0,
                              "would_add": 0, "dry_run": bool(dry_run),
                              "errors": []}
    if not os.path.isdir(root):
        return result
    for name in sorted(os.listdir(root)):
        d = os.path.join(root, name)
        if not os.path.isdir(d) or not _RUN_DIR_RE.match(name):
            continue
        result["scanned"] += 1
        if os.path.exists(os.path.join(d, "manifest.json")):
            result["skipped"] += 1
            continue
        files = _run_dir_artifacts(d, [])
        if not files:
            result["skipped"] += 1
            continue
        if dry_run:
            result["would_add"] += 1
            continue
        parts = name.split("_")
        try:
            mt = os.path.getmtime(d)
        except OSError:
            mt = time.time()
        outs = [file_info(p) for p in files]
        rec: Dict[str, Any] = {
            "id": "%s-%s" % (time.strftime("%Y%m%d-%H%M%S",
                                            time.localtime(mt)),
                             uuid.uuid4().hex[:8]),
            "ts": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(mt)),
            "epoch": mt,
            "status": "legacy",
            "origin": "backfill",
            "backfill": True,
            "engine": parts[1] if len(parts) > 1 else "unknown",
            "action": "legacy:" + (parts[-1] if len(parts) > 3
                                   else "recovery"),
            "user": "",
            "db": parts[2] if len(parts) > 2 else "",
            "table": parts[3] if len(parts) > 3 else "",
            "source_files": [],
            "outputs": outs,
            "run_dir": os.path.abspath(d),
            "rows": None,
            "bytes": sum(int(o.get("size", 0)) for o in outs
                         if o.get("exists") and not o.get("is_dir")),
            "output_lines": sum(int(o.get("lines", 0)) for o in outs),
            "params": {},
            "detail": {
                "note": "历史运行目录回溯补录：当时平台未记录源文件与参数；"
                        "恢复行数未推断，仅按现存文件统计大小/行数/校验值",
                "files": len(outs)},
            "job_id": "", "elapsed": None,
            "message": "backfilled from existing run directory",
            "ledger": os.path.abspath(ledger_path()),
            "manifest": os.path.join(d, "manifest.json"),
        }
        try:
            _persist(rec)
            result["added"].append(rec["id"])
        except Exception as e:                              # pragma: no cover
            result["errors"].append("%s: %s" % (name, e))
        if limit and len(result["added"]) >= limit:
            break
    return result


def manifest_text(rec: Dict[str, Any]) -> str:
    """Human-readable twin of manifest.json, readable without any tooling."""
    def kv(k: str, v: Any) -> str:
        return "  %-16s %s\n" % (k + ":", "-" if v in (None, "", []) else v)

    t = "AIDBM 恢复记录 / recovery manifest\n" + "=" * 52 + "\n"
    t += kv("记录 ID", rec.get("id"))
    t += kv("时间", rec.get("ts"))
    t += kv("状态", rec.get("status"))
    t += kv("引擎 / 动作", "%s / %s" % (rec.get("engine"), rec.get("action")))
    t += kv("入口 / 用户", "%s / %s" % (rec.get("origin"),
                                      rec.get("user") or "-"))
    t += kv("库 / 表", "%s / %s" % (rec.get("db") or "-",
                                   rec.get("table") or "-"))
    t += kv("任务 ID", rec.get("job_id") or "-")
    t += kv("耗时(秒)", rec.get("elapsed"))
    t += kv("恢复行数", rec.get("rows"))
    t += kv("输出字节", rec.get("bytes"))
    t += kv("运行目录", rec.get("run_dir") or "-")
    t += "\n-- 源文件 / evidence --\n"
    for f in rec.get("source_files") or []:
        t += "  %s\n    size=%s mtime=%s head_md5=%s exists=%s\n" % (
            f.get("path"), f.get("size", "-"), f.get("mtime", "-"),
            f.get("head_md5", "-"), f.get("exists"))
    if not rec.get("source_files"):
        t += "  (未登记)\n"
    t += "\n-- 输出文件 / recovered data --\n"
    for f in rec.get("outputs") or []:
        t += "  %s\n    size=%s lines=%s md5=%s (%s) exists=%s\n" % (
            f.get("path"), f.get("size", "-"), f.get("lines", "-"),
            f.get("md5") or "-", f.get("md5_scope", "-"), f.get("exists"))
    if not rec.get("outputs"):
        t += "  (预览/无落盘)\n"
    t += "\n-- 参数（敏感项已打码）--\n"
    for k, v in (rec.get("params") or {}).items():
        t += "  %s = %s\n" % (k, v)
    t += "\n-- 统计明细 --\n"
    for k, v in (rec.get("detail") or {}).items():
        t += "  %s = %s\n" % (k, v)
    t += "\n结构化记录: manifest.json\n全局台账: %s\n" % rec.get("ledger", "")
    return t


def _read_all() -> List[Dict[str, Any]]:
    path = ledger_path()
    out: List[Dict[str, Any]] = []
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
                if isinstance(e, dict):
                    out.append(e)
    except OSError:
        return []
    return out


def list_records(limit: int = 100, engine: str = "", action: str = "",
                 status: str = "") -> List[Dict[str, Any]]:
    """Newest first; ``action`` matches a substring (path or command)."""
    with _lock:
        entries = _read_all()
    if engine:
        entries = [e for e in entries if e.get("engine") == engine]
    if action:
        entries = [e for e in entries
                   if action.lower() in str(e.get("action", "")).lower()]
    if status:
        entries = [e for e in entries if e.get("status") == status]
    entries.reverse()
    return entries[:min(max(int(limit), 1), 500)]


def get_record(rid: str) -> Optional[Dict[str, Any]]:
    with _lock:
        for e in reversed(_read_all()):
            if e.get("id") == rid:
                return e
    return None


def summary(records: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
    if records is None:
        with _lock:
            records = _read_all()
    by_engine: Dict[str, int] = {}
    total_rows = 0
    total_bytes = 0
    ok = 0
    for e in records:
        eng = str(e.get("engine") or "unknown")
        by_engine[eng] = by_engine.get(eng, 0) + 1
        if e.get("status") == "success":
            ok += 1
        if isinstance(e.get("rows"), int):
            total_rows += e["rows"]
        if isinstance(e.get("bytes"), int):
            total_bytes += e["bytes"]
    return {"total": len(records), "success": ok, "rows": total_rows,
            "bytes": total_bytes, "by_engine": by_engine,
            "last": records[-1].get("ts", "") if records else "",
            "ledger": os.path.abspath(ledger_path())}


# ------------------------------------------------- shared result extractors
def outputs_from_result(data: Any, form: Any = None) -> List[str]:
    """Collect produced artifact paths from a Web/CLI/job result dict."""
    paths: List[str] = []
    if isinstance(data, dict):
        for k in _RESULT_OUTPUT_KEYS:
            paths.extend(_as_paths(data.get(k)))
        for group in ("tables", "results", "files"):
            v = data.get(group)
            if isinstance(v, list):
                for item in v:
                    paths.extend(_as_paths(item))
    if isinstance(form, dict):
        for k in _FORM_OUTPUT_KEYS:
            v = form.get(k)
            if isinstance(v, (list, tuple)):
                v = v[0] if v else ""
            paths.extend(_as_paths(v))
    return _unique(paths)


def rows_from_result(data: Any) -> Optional[int]:
    if not isinstance(data, dict):
        return None
    for k in ("rows", "written", "total", "count", "rows_salvaged",
              "records"):
        v = data.get(k)
        if isinstance(v, bool):
            continue
        if isinstance(v, int) and v >= 0:
            return v
        if isinstance(v, list):
            return len(v)
    st = data.get("stats")
    if isinstance(st, dict):
        for k in ("total", "records", "rows"):
            v = st.get(k)
            if isinstance(v, int) and not isinstance(v, bool):
                return v
        if all(isinstance(st.get(k), int) for k in
               ("insert", "update", "delete")):
            return st["insert"] + st["update"] + st["delete"]
    return None


def result_stats(data: Any) -> Dict[str, Any]:
    """Compact, JSON-safe business statistics for the ``detail`` field."""
    out: Dict[str, Any] = {}
    if not isinstance(data, dict):
        return out
    for k in _STAT_KEYS:
        v = data.get(k)
        if isinstance(v, bool):
            out[k] = v
        elif isinstance(v, (int, float)):
            out[k] = v
        elif isinstance(v, str) and v and len(v) <= 120:
            out[k] = v
        elif isinstance(v, list):
            out[k] = "%d item(s)" % len(v)
    if isinstance(data.get("stats"), dict):
        for k, v in data["stats"].items():
            if isinstance(v, (int, float, bool)):
                out["stats." + str(k)] = v
    if isinstance(data.get("warnings"), list):
        out["warnings"] = [str(w)[:120]
                           for w in data["warnings"][:10]]
    return _mask(out)
