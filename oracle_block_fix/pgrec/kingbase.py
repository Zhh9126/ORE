"""pgrec.kingbase: KingBase (人大金仓) compatibility for the pgrec engine.

KingBase V6-V9 is PostgreSQL-kernel derived (V8 = PG12, V9 = PG14/15), so
the page format, system catalogs and TOAST/WAL mechanisms of our pgrec
engine apply directly.  What differs is the *packaging*:

* ``PG_VERSION`` exists but the data dir also carries ``kingbase.conf``
  (V8) / ``sys_*`` tool names and, on V9, system catalogs may appear under
  the ``sys_`` alias (sys_class / sys_attribute alongside pg_class).
* Block size detection is the same (pg_control / global).
* Reserved words and function names differ, which does not affect
  physical recovery.

This module only adds detection + a report; all heavy lifting is pgrec.
"""
from __future__ import annotations

import os
from typing import Any, Dict, Optional

_KB_MARKERS = ("kingbase.conf", "kingbase.auto.conf", "sys_hba.conf",
               "sys_backup", "kb.conf")


def detect_kingbase(pgdata: str) -> bool:
    """Is this data directory a KingBase installation (vs vanilla PG)?"""
    if not os.path.isdir(pgdata):
        return False
    for m in _KB_MARKERS:
        if os.path.exists(os.path.join(pgdata, m)):
            return True
    # V9-style renamed tools / catalogs
    sysbin = os.path.join(pgdata, "..", "..")
    return False


def kb_encryption(pgdata: str) -> str:
    """TDE algorithm of a KES data dir ("" = not encrypted).

    KES V9 whole-cluster transparent encryption (``initdb
    --encrypt-algorithm=sm4``) encrypts EVERY data page - physical row
    recovery is impossible on such instances, the engine only sees
    ciphertext.  The flag lives in ``initdb.conf`` (NOT in kingbase.conf),
    observed on a real V9R3 instance: data pages decode as garbage while
    initdb.conf carries ``--encrypt-algorithm=sm4``.
    """
    import re
    for name in ("initdb.conf", "kingbase.conf", "kingbase.opts",
                 "kingbase.auto.conf"):
        path = os.path.join(pgdata, name)
        try:
            with open(path, encoding="utf-8", errors="replace") as fh:
                for ln in fh:
                    m = re.search(r"encrypt[-_]algorithm\s*[=\s]\s*(\S+)", ln)
                    if m:
                        return m.group(1).strip("'\"")
        except OSError:
            continue
    return ""


def kb_version(pgdata: str) -> Optional[str]:
    """Read PG_VERSION and map it to a KingBase release family.

    Version↔kernel mapping verified in the field: V9R3C011 reports
    ``server_version 12.1`` (PG12 kernel) - so "12" covers both V8 R6 and
    V9 R1-R3; they cannot be told apart from PG_VERSION alone.
    """
    try:
        with open(os.path.join(pgdata, "PG_VERSION"), encoding="ascii") as fh:
            ver = fh.read().strip()
    except OSError:
        return None
    mapping = {"8": "V6 (PG8.x)", "9": "V7 (PG9.x)",
               "12": "V8 R6 / V9 R1-R3 (PG12)",
               "13": "V9 R1-R3 (PG13)",
               "14": "V9 (PG14)", "15": "V9 (PG15)",
               "16": "V9R2+ (PG16)"}
    return mapping.get(ver.split(".")[0], "PG " + ver)


def diagnose(pgdata: str) -> Dict[str, Any]:
    """FGKDU-style diagnose: directory health + engine identification."""
    out: Dict[str, Any] = {"pgdata": pgdata, "exists": os.path.isdir(pgdata),
                           "engine": "unknown"}
    if not out["exists"]:
        return out
    if detect_kingbase(pgdata):
        out["engine"] = "KingBase"
        out["kb_version"] = kb_version(pgdata)
    else:
        out["engine"] = "PostgreSQL"
        out["pg_version"] = kb_version(pgdata)
    # KingBase V9 renames pg_wal/pg_tblspc/pg_control to sys_*
    for sub in ("base", "global", "pg_wal", "pg_tblspc",
                "sys_wal", "sys_tblspc"):
        out[sub] = os.path.isdir(os.path.join(pgdata, sub))
    pc = os.path.join(pgdata, "global", "pg_control")
    if not os.path.exists(pc):
        pc = os.path.join(pgdata, "global", "sys_control")
    out["pg_control"] = os.path.exists(pc)
    if out["pg_control"]:
        out["pg_control_size"] = os.path.getsize(pc)
    out["encryption"] = kb_encryption(pgdata)
    return out
