"""core.recovery_store: standardised output locations for recovery runs.

Every recovery operation writes its artifacts under::

    ~/aidbm/recovery/YYYYMMDD-HHMMSS_<engine>_<db>_<table>[_suffix]/

so an operator (or an auditor) can always answer "where did the recovered
data go" without reading per-tool docs.  The absolute path is recorded in
the audit trail together with the row counts.
"""
from __future__ import annotations

import os
import time
from typing import Optional

_BASE_ENV = "AIDBM_RECOVERY_DIR"


def base_dir() -> str:
    return os.environ.get(_BASE_ENV,
                          os.path.expanduser("~/aidbm/recovery"))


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
