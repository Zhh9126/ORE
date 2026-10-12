"""recovery.ora_online - Oracle ONLINE recovery via Flashback Query.

The logical path for a live Oracle instance.  When a table loses rows to a
stray DELETE, the pre-delete image is usually still in the UNDO tablespace -
reachable with a plain Flashback Query (``AS OF TIMESTAMP``), no RMAN, no
restore, zero downtime.

This module shells out to ``sqlplus`` (present on every Oracle client / DB
host) and never needs third-party python packages:

1. spool ``current`` rows and ``AS OF TIMESTAMP - N minutes`` rows of the
   target table (CSV),
2. diff them in python -> the rows that vanished (the deleted ones),
3. write ``undo_rows.csv`` + ready-to-run ``undo_insert.sql``.

Works from 9i (flashback query appeared in 9.0.1) through 23ai.
"""
from __future__ import annotations

import os
import subprocess
from typing import Any, Dict, List, Optional

LOG = None  # set by caller if needed


def _quote_ident(name: str) -> str:
    """Oracle stores unquoted identifiers UPPERCASE - quoting the lowercase
    spelling made every lookup fail with ORA-00942.  Preserve explicitly
    quoted names verbatim, uppercase the rest."""
    name = (name or "").strip()
    if name.startswith('"') and name.endswith('"') and len(name) >= 2:
        return name
    name = name.strip('"')
    return '"%s"' % name.upper() if name else name


def _sqlplus_cmd(user: str, password: str, dsn: str, as_sysdba: bool) -> List[str]:
    from recovery.orchestrator import _sqlplus
    cli = _sqlplus()          # ORACLE_HOME or PATH - keep in sync with probe
    if not cli:
        cli = "sqlplus"
    cmd = [cli, "-S", "-L", "%s/%s@//%s" % (user, password, dsn)]
    if as_sysdba:
        cmd[-1] += " as sysdba"
    return cmd


def _run_sqlplus(cmd: List[str], script: str, timeout: int = 120) -> str:
    p = subprocess.run(cmd, input=script, capture_output=True,
                       text=True, timeout=timeout)
    out = p.stdout or ""
    if p.returncode != 0 or "ORA-" in out or "SP2-" in out:
        raise RuntimeError("sqlplus failed: %s"
                           % (out.strip()[-400:] or p.stderr.strip()[-200:]))
    return out


def _parse_csv(text: str) -> List[List[str]]:
    """Parse sqlplus MARKUP CSV output (skips blank lines, ORA- noise)."""
    import csv
    import io
    out: List[List[str]] = []
    for row in csv.reader(io.StringIO(text)):
        if not row or not "".join(row).strip():
            continue
        if row[0].lstrip().upper().startswith(("ORA-", "SP2-")):
            continue
        out.append(row)
    return out


def flashback_undelete(conn, outdir: str, minutes: int = 5,
                       table: str = "", user: str = "",
                       password: str = "", dsn: str = "",
                       as_sysdba: bool = False,
                       timeout: int = 180) -> Dict[str, Any]:
    """Recover rows deleted from ``table`` within the last ``minutes``.

    Returns ``{"undo_rows": path, "undo_sql": path, "rows": n,
               "columns": [...], "as_of": ts}``.
    Raises RuntimeError with the ORA- tail when flashback is unavailable
    (e.g. UNDO_RETENTION expired) - the caller falls back to the physical
    path, which sees whatever is still in the blocks.
    """
    os.makedirs(outdir, exist_ok=True)
    table = table or getattr(conn, "table", "")
    if not table:
        raise RuntimeError("online Oracle recovery needs TABLE=schema.table")
    schema = getattr(conn, "schema", "") or ""
    if "." in table:
        schema, table = table.split(".", 1)
    qtab = (_quote_ident(schema) + "." if schema else "") + _quote_ident(table)

    cmd = _sqlplus_cmd(user or conn.user, password or conn.password,
                       dsn or conn.oracle_dsn, as_sysdba)

    def diff_once(asof_expr: str) -> List[List[str]]:
        script = """
SET PAGESIZE 0 FEEDBACK OFF HEADING OFF TRIMSPOOL ON LINESIZE 32767
SET MARKUP CSV ON
ALTER SESSION SET NLS_DATE_FORMAT='YYYY-MM-DD HH24:MI:SS';
ALTER SESSION SET NLS_TIMESTAMP_FORMAT='YYYY-MM-DD HH24:MI:SS.FF6';
SPOOL %(dir)s/columns.csv
SELECT column_name, data_type FROM all_tab_columns
 WHERE owner = UPPER('%(schema)s') AND table_name = UPPER('%(table)s')
 ORDER BY column_id;
SPOOL OFF
SPOOL %(dir)s/deleted_rows.csv
SELECT * FROM %(qtab)s VERSIONS BETWEEN TIMESTAMP %(asof)s AND SYSTIMESTAMP
 WHERE versions_operation = 'D';
SPOOL OFF
EXIT
""" % {"dir": outdir, "qtab": qtab, "asof": asof_expr,
       "schema": schema, "table": table}
        _run_sqlplus(cmd, script, timeout=timeout)
        return [r for r in _parse_csv(
            open(os.path.join(outdir, "deleted_rows.csv")).read())
            if r and r[0].strip()]

    def diff_once_fallback(asof_expr: str) -> List[List[str]]:
        # pre-10g fallback: snapshot-diff (also used when VERSIONS is denied)
        script = """
SET PAGESIZE 0 FEEDBACK OFF HEADING OFF TRIMSPOOL ON LINESIZE 32767
SET MARKUP CSV ON
ALTER SESSION SET NLS_DATE_FORMAT='YYYY-MM-DD HH24:MI:SS';
ALTER SESSION SET NLS_TIMESTAMP_FORMAT='YYYY-MM-DD HH24:MI:SS.FF6';
SPOOL %(dir)s/deleted_rows.csv
SELECT * FROM %(qtab)s AS OF TIMESTAMP %(asof)s
MINUS
SELECT * FROM %(qtab)s;
SPOOL OFF
EXIT
""" % {"dir": outdir, "qtab": qtab, "asof": asof_expr}
        _run_sqlplus(cmd, script, timeout=timeout)
        return [r for r in _parse_csv(
            open(os.path.join(outdir, "deleted_rows.csv")).read())
            if r and r[0].strip()]

    # auto-probe the flashback window OLDEST-first.  The VERSIONS query pins
    # rows whose *last version in the window* is a DELETE, so unrelated rows
    # inserted after the snapshot are NOT misreported (regression: the old
    # snapshot-diff counted new INSERTs as "deleted").
    candidates = sorted(set([int(minutes)] +
                            [120, 60, 30, 15, 10, 5, 2]), reverse=True)
    rows: List[List[str]] = []
    asof = "SYSTIMESTAMP - INTERVAL '%d' MINUTE" % int(minutes)
    last_err: Optional[Exception] = None
    for m in candidates:
        asof = "SYSTIMESTAMP - INTERVAL '%d' MINUTE" % m
        try:
            rows = diff_once(asof)
        except RuntimeError as e:
            last_err = e
            try:
                rows = diff_once_fallback(asof)
            except RuntimeError:
                continue               # pre-creation / undo expired
        if rows:
            break                      # oldest snapshot with the rows

    cols = [ln.split(",", 1)[0].strip('"').lower()
            for ln in open(os.path.join(outdir, "columns.csv"))
            if ln.strip() and "," in ln]

    csv_path = os.path.join(outdir, "undo_rows.csv")
    with open(csv_path, "w", encoding="utf-8") as fh:
        fh.write(",".join(cols) + "\n")
        for r in rows:
            fh.write(",".join(r) + "\n")

    def sql_lit(v: str) -> str:
        if v is None or v == "":
            return "NULL"
        if _looks_numeric(v):
            return v
        return "'%s'" % v.replace("'", "''")

    sql_path = os.path.join(outdir, "undo_insert.sql")
    with open(sql_path, "w", encoding="utf-8") as fh:
        fh.write("-- flashback query undo for %s (as of %s)\n"
                 % (qtab, asof))
        for r in rows:
            fh.write("INSERT INTO %s (%s) VALUES (%s);\n"
                     % (qtab, ", ".join(_quote_ident(c) for c in cols),
                        ", ".join(sql_lit(v) for v in r)))
    return {"undo_rows": csv_path, "undo_sql": sql_path,
            "rows": len(rows), "columns": cols, "as_of": asof}


def _looks_numeric(v: str) -> bool:
    try:
        float(v)
        return True
    except (TypeError, ValueError):
        return False
