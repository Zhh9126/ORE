"""web.jobs: background job manager with **checkpoint / resume** support.

Scanning a multi-hundred-GB image can take hours.  Those calls must not block
the HTTP request *and* must survive an interruption (user cancel, network drop,
process restart).  So:

* every job runs in a daemon thread and is polled via ``/api/job/status``;
* an offset-driven job (carving, imaging) periodically writes a **checkpoint**
  file holding the byte offset it has reached;
* re-submitting the same job with ``RESUME=1`` (or ``/api/job/resume``) picks
  the scan up at that offset instead of starting over.

The checkpoint is keyed by task name + parameters, so changing the source or
the output invalidates it instead of silently resuming the wrong scan.
"""
from __future__ import annotations

import hashlib
import json
import os
import threading
import tempfile
import time
import traceback
import uuid
from typing import Any, Callable, Dict, List, Optional


class StopRequested(Exception):
    """Raised by a worker when the user cancelled the job."""


# Rewind a little when resuming: a file signature may straddle the checkpoint
# offset, and re-scanning a small window is far cheaper than losing a file.
RESUME_REWIND = 1 << 20          # 1 MiB


def _key(name: str, params: Dict[str, Any]) -> str:
    """Stable identity of a job, so a checkpoint cannot be reused wrongly."""
    items = sorted((k, str(v)) for k, v in (params or {}).items()
                   if k not in ("CP", "RESUME", "resume"))
    raw = name + "|" + "|".join("%s=%s" % kv for kv in items)
    return hashlib.md5(raw.encode("utf-8", "replace")).hexdigest()[:16]


def _default_ckpt(name: str, params: Dict[str, Any]) -> str:
    """Checkpoint location when the caller did not pass CP=.

    Carving writes into a directory (OUT is a dir); imaging writes a file
    (OUT is a file) - put the checkpoint beside it either way.
    """
    out = str(params.get("OUT") or params.get("OUTPUT") or "")
    if not out:
        return ""
    base = out if (out.endswith("/") or os.path.isdir(out)) else os.path.dirname(out)
    if not base:
        return ""
    return os.path.join(base, ".obf_ckpt_%s.json" % _key(name, params))


class Job:
    """State of one background recovery task."""

    def __init__(self, name: str, params: Dict[str, Any]) -> None:
        self.id: str = uuid.uuid4().hex[:12]
        self.name: str = name
        self.params: Dict[str, Any] = params
        self.status: str = "queued"          # queued|running|done|error|cancelled
        self.progress: float = 0.0           # 0..1, -1 = indeterminate
        self.message: str = ""
        self.result: Any = None
        self.error: str = ""
        self.log: List[str] = []
        self.created: float = time.time()
        self.started: Optional[float] = None
        self.finished: Optional[float] = None

        # --- checkpoint / resume state ---
        self.cursor: int = 0                 # last offset reached (worker sets)
        self.resume_cursor: int = 0          # offset to restart from
        self.checkpoint_path: str = (
            str(params.get("CP") or "") or _default_ckpt(name, params))
        self.resumable: bool = bool(self.checkpoint_path)
        self.resumed_from: int = 0

        self._stop = threading.Event()
        self._lock = threading.Lock()

    # ------------------------------------------------------------- worker api
    def note(self, line: str) -> None:
        with self._lock:
            self.log.append("[%5.1fs] %s" % (time.time() - self.created, line))
            if len(self.log) > 500:
                del self.log[:-500]

    def set_progress(self, value: float, message: str = "") -> None:
        with self._lock:
            self.progress = value
            if message:
                self.message = message

    def should_stop(self) -> bool:
        return self._stop.is_set()

    def tick(self, pos: int, total: int = 0) -> None:
        """Worker hook: record progress and honour cancellation."""
        self.cursor = int(pos)
        self.set_progress((pos / total) if total else -1.0,
                          "%d / %d" % (pos, total) if total else str(pos))
        if self.should_stop():
            raise StopRequested()

    # -------------------------------------------------------------- checkpoint
    def save_checkpoint(self, extra: Optional[Dict[str, Any]] = None) -> Optional[str]:
        if not self.checkpoint_path:
            return None
        data = {
            "task": self.name,
            "key": _key(self.name, self.params),
            "cursor": int(self.cursor),
            "extra": extra or {},
            "updated": time.time(),
        }
        try:
            tmp = None
            try:
                with tempfile.NamedTemporaryFile(mode="w", dir=os.path.dirname(self.checkpoint_path) or ".", prefix=".obf_ckpt_", delete=False) as fh:
                    tmp = fh.name
                    json.dump(data, fh)
                os.replace(tmp, self.checkpoint_path)
                return self.checkpoint_path
            finally:
                if tmp is not None:
                    try:
                        os.unlink(tmp)
                    except FileNotFoundError:
                        pass
        except OSError:
            return None

    def load_checkpoint(self) -> Optional[Dict[str, Any]]:
        """Return the checkpoint only if it belongs to this exact job."""
        if not self.checkpoint_path or not os.path.exists(self.checkpoint_path):
            return None
        try:
            with open(self.checkpoint_path) as fh:
                d = json.load(fh)
        except (OSError, ValueError):
            return None
        if not isinstance(d, dict):
            return None
        if type(d.get("cursor")) is not int or d["cursor"] < 0:
            return None
        if d.get("key") != _key(self.name, self.params):
            return None
        return d

    def clear_checkpoint(self) -> None:
        if not self.checkpoint_path:
            return
        try:
            os.remove(self.checkpoint_path)
        except OSError:
            pass

    # ------------------------------------------------------------ control api
    def cancel(self) -> None:
        with self._lock:
            if self.status in ("queued", "running"):
                self._stop.set()
                self.message = "cancellation requested"

    def elapsed(self) -> float:
        end = self.finished or time.time()
        return end - (self.started or self.created)

    # ----------------------------------------------------------- serialisation
    def to_dict(self, with_log: bool = True) -> Dict[str, Any]:
        with self._lock:
            d = {
                "id": self.id,
                "name": self.name,
                "params": _safe_params(self.params),
                "status": self.status,
                "progress": self.progress,
                "message": self.message,
                "error": self.error,
                "result": self.result,
                "elapsed": round(self.elapsed(), 1),
                "log_lines": len(self.log),
                # resume metadata for the UI
                "resumable": self.resumable,
                "cursor": int(self.cursor),
                "resume_from": int(self.resumed_from),
                "checkpoint": self.checkpoint_path or None,
            }
            if with_log:
                d["log"] = list(self.log[-200:])
            return d


def _safe_params(params: Dict[str, Any]) -> Dict[str, Any]:
    out = {}
    for k, v in (params or {}).items():
        s = str(v)
        out[k] = s if len(s) <= 200 else s[:200] + "..."
    return out


class JobManager:
    """Submit / query / cancel / resume background jobs."""

    def __init__(self) -> None:
        self._jobs: Dict[str, Job] = {}
        self._lock = threading.Lock()

    def submit(self, name: str, params: Dict[str, Any],
               func: Callable[[Job], Any],
               resume: bool = False) -> Job:
        job = Job(name, params)
        if resume and job.checkpoint_path:
            ck = job.load_checkpoint()
            if ck:
                job.resume_cursor = max(0, int(ck.get("cursor", 0)) - RESUME_REWIND)
                job.resumed_from = int(ck.get("cursor", 0))
                job.note("resuming from offset %d (checkpoint %d)"
                         % (job.resume_cursor, job.resumed_from))
            else:
                job.note("no usable checkpoint - starting from the beginning")
        with self._lock:
            self._jobs[job.id] = job

        def runner() -> None:
            with job._lock:
                job.started = time.time()
                job.status = "running"
            job.note("started: %s" % name)
            try:
                if job.should_stop():
                    raise StopRequested()
                res = func(job)
                # Persist the detailed record *before* publishing "done":
                # a poller seeing status=done must always find its ledger
                # entry (no race between the two).
                with job._lock:
                    if job.should_stop():
                        raise StopRequested()
                    self._ledger(job, res)
                    job.clear_checkpoint()      # completed: nothing to resume
                    job.progress = 1.0
                    job.result = res
                    job.message = "finished"
                    job.status = "done"
            except StopRequested:
                saved = job.save_checkpoint({"reason": "cancelled"})
                with job._lock:
                    job.message = ("cancelled - checkpoint saved, can resume"
                                   if saved else "cancelled - no checkpoint saved")
                    job.status = "cancelled"
            except Exception as e:                       # noqa: BLE001
                job.status = "error"
                job.error = "%s: %s" % (type(e).__name__, e)
                job.note(traceback.format_exc(limit=3))
                job.save_checkpoint({"reason": "error"})
            finally:
                job.finished = time.time()
                job.note("status=%s (%.1fs)" % (job.status, job.elapsed()))

        t = threading.Thread(target=runner, name="job-" + job.id, daemon=True)
        t.start()
        return job

    @staticmethod
    def _ledger(job: Job, res: Any) -> None:
        """Mirror a finished background recovery into the persistent ledger.

        In-memory jobs are pruned after 50 entries and lost on restart; the
        recovered data must still have a durable, detailed record.  Jobs that
        produced neither an artifact nor a row count (pure diagnostics) are
        deliberately skipped.
        """
        try:
            from core import recovery_store as RS
            outputs = RS.outputs_from_result(res, job.params)
            rows = RS.rows_from_result(res)
            if not outputs and rows is None:
                return
            src: List[str] = []
            for k in ("file", "path", "paths", "TARGET", "image"):
                src.extend(RS.as_paths(job.params.get(k)))
            n = job.name.lower()
            if n.startswith(("linux.", "disk.", "scandev", "recoverdev")):
                engine = "fs"
            elif n.startswith("pg."):
                engine = "pg"
            elif n.startswith(("unload", "oracle.")):
                engine = "oracle"
            else:
                engine = "mixed"
            RS.record_recovery(
                engine, "job:" + job.name, origin="job", job_id=job.id,
                outputs=outputs, source_files=RS.unique_paths(src), rows=rows,
                params=job.params, detail=RS.result_stats(res),
                status="success", started=job.started)
        except Exception:                       # ledger never breaks a job
            pass

    def get(self, job_id: str) -> Optional[Job]:
        with self._lock:
            return self._jobs.get(job_id)

    def list(self, limit: int = 50) -> List[Job]:
        with self._lock:
            jobs = sorted(self._jobs.values(),
                          key=lambda j: j.created, reverse=True)
            return jobs[:limit]

    def cancel(self, job_id: str) -> bool:
        job = self.get(job_id)
        if not job:
            return False
        job.cancel()
        return True

    def prune(self, keep: int = 50) -> None:
        with self._lock:
            if len(self._jobs) <= keep:
                return
            finished = [j for j in self._jobs.values()
                        if j.status in ("done", "error", "cancelled")]
            finished.sort(key=lambda j: j.created)
            for j in finished[:max(0, len(self._jobs) - keep)]:
                self._jobs.pop(j.id, None)


MANAGER = JobManager()
