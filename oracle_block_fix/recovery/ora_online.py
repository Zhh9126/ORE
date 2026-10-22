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


def _sqlplus_env(cmd: List[str]) -> Dict[str, str]:
    """Zero-config runs discover sqlplus via /etc/oratab; the binary still
    needs ORACLE_HOME (and its lib dir) in the child env, otherwise 11g
    aborts with SP2-0667 / "Error 6 initializing SQL*Plus"."""
    env = dict(os.environ)
    cli = cmd[0] if cmd else ""
    if os.path.sep in cli:
        oh = os.path.dirname(os.path.dirname(cli))
        if oh:
            env.setdefault("ORACLE_HOME", oh)
            lib = os.path.join(oh, "lib")
            cur = env.get("LD_LIBRARY_PATH", "")
            if lib not in cur.split(":"):
                env["LD_LIBRARY_PATH"] = lib + (":" + cur if cur else "")
    return env


def _run_sqlplus(cmd: List[str], script: str, timeout: int = 120) -> str:
    p = subprocess.run(cmd, input=script, capture_output=True,
                       text=True, timeout=timeout, env=_sqlplus_env(cmd))
    out = p.stdout or ""
    if p.returncode != 0 or "ORA-" in out or "SP2-" in out:
        raise RuntimeError("sqlplus failed: %s"
                           % (out.strip()[-400:] or p.stderr.strip()[-200:]))
    return out


_CSV_MARKUP = None  # tri-state per process


def _supports_csv_markup(cmd: List[str], timeout: int = 30) -> bool:
    """Oracle >= 12.2 understands "SET MARKUP CSV ON"; 11g and older raise
    SP2-0158 and abort the script (observed on 11.2.0.4), so probe once."""
    global _CSV_MARKUP
    if _CSV_MARKUP is None:
        try:
            p = subprocess.run(cmd, input="SET MARKUP CSV ON\nEXIT\n",
                               capture_output=True, text=True,
                               timeout=timeout, env=_sqlplus_env(cmd))
            out = (p.stdout or "") + (p.stderr or "")
            _CSV_MARKUP = not ("SP2-" in out or "ORA-" in out)
        except Exception:
            _CSV_MARKUP = False
    return _CSV_MARKUP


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

    sep = "~|~"

    # --- column metadata: COLSEP works on every sqlplus (9i..23ai) --------
    cscript = """
SET PAGESIZE 0 FEEDBACK OFF HEADING OFF TRIMSPOOL ON LINESIZE 32767
SET COLSEP '%(sep)s'
ALTER SESSION SET NLS_DATE_FORMAT='YYYY-MM-DD HH24:MI:SS';
ALTER SESSION SET NLS_TIMESTAMP_FORMAT='YYYY-MM-DD HH24:MI:SS.FF6';
SPOOL %(dir)s/columns.csv
SELECT column_name, data_type FROM all_tab_columns
 WHERE owner = UPPER('%(schema)s') AND table_name = UPPER('%(table)s')
 ORDER BY column_id;
SPOOL OFF
EXIT
""" % {"sep": sep, "dir": outdir, "schema": schema, "table": table}
    cpath = os.path.join(outdir, "columns.csv")
    if os.path.exists(cpath):
        os.unlink(cpath)
    _run_sqlplus(cmd, cscript, timeout=timeout)
    cols: List[str] = []
    if os.path.exists(cpath):
        for ln in open(cpath, encoding="utf-8", errors="replace"):
            ln = ln.rstrip("\r\n")
            if sep not in ln:
                continue
            name = ln.split(sep, 1)[0].strip().strip('"')
            if name and name.upper() != "COLUMN_NAME":
                cols.append(name.lower())
    if not cols:
        raise RuntimeError("flashback: column metadata unavailable for %s.%s"
                           % (schema, table))

    # ORA-01466 "table definition has changed" fires whenever the flashback
    # window starts before the table was created (typical for freshly
    # recreated test tables).  Clamp the window start to the creation time.
    created = ""
    tscript = """
SET PAGESIZE 0 FEEDBACK OFF HEADING OFF TRIMSPOOL ON LINESIZE 200
SPOOL %(dir)s/created.txt
SELECT NVL(TO_CHAR(MAX(created), 'YYYY-MM-DD HH24:MI:SS'), '~') FROM all_objects
 WHERE owner = UPPER('%(schema)s') AND object_name = UPPER('%(table)s')
   AND object_type = 'TABLE';
SPOOL OFF
EXIT
""" % {"dir": outdir, "schema": schema, "table": table}
    try:
        _run_sqlplus(cmd, tscript, timeout=timeout)
        tpath = os.path.join(outdir, "created.txt")
        if os.path.exists(tpath):
            txt = [ln.strip() for ln in
                   open(tpath, encoding="utf-8", errors="replace")
                   if ln.strip() and not ln.strip().upper().startswith(
                       ("SELECT", "SP2-", "ORA-"))]
            if txt and txt[0] != "~":
                created = txt[0]
    except RuntimeError:
        created = ""

    # Oracle 11g / older has no "SET MARKUP CSV" (12.2+).  Probe once and
    # fall back to a COLSEP-free explicit concatenation with a NULL sentinel.
    _markup = _supports_csv_markup(cmd)

    _expr = ("||'%s'||" % sep).join(
        "NVL(TO_CHAR(%s),'~N~')" % _quote_ident(c) for c in cols)

    def _build_query(mode: str, asof_expr: str) -> str:
        sel = "SELECT *" if _markup else "SELECT %s" % _expr
        if mode == "versions":
            q = ("%s FROM %s VERSIONS BETWEEN TIMESTAMP %s AND LOCALTIMESTAMP "
                 "WHERE versions_operation = 'D'"
                 % (sel, qtab, asof_expr))
        else:
            # pre-10g / VERSIONS-denied fallback.  Snapshot diff can also
            # surface rows INSERTed after the snapshot (documented caveat).
            q = ("%s FROM %s AS OF TIMESTAMP %s MINUS %s FROM %s"
                 % (sel, qtab, asof_expr, sel, qtab))
        return q

    def _run_diff(mode: str, asof_expr: str) -> List[List[str]]:
        path = os.path.join(outdir, "deleted_rows.csv")
        if os.path.exists(path):
            os.unlink(path)
        script = """
SET PAGESIZE 0 FEEDBACK OFF HEADING OFF TRIMSPOOL ON LINESIZE 32767
%(markup)sALTER SESSION SET NLS_DATE_FORMAT='YYYY-MM-DD HH24:MI:SS';
ALTER SESSION SET NLS_TIMESTAMP_FORMAT='YYYY-MM-DD HH24:MI:SS.FF6';
SPOOL %(dir)s/deleted_rows.csv
%(query)s;
SPOOL OFF
EXIT
""" % {"markup": "SET MARKUP CSV ON\n" if _markup else "",
       "dir": outdir, "query": _build_query(mode, asof_expr)}
        _run_sqlplus(cmd, script, timeout=timeout)
        if not os.path.exists(path):
            return []
        if _markup:
            return [r for r in _parse_csv(
                open(path, encoding="utf-8", errors="replace").read())
                if r and r[0].strip()]
        rows: List[List[str]] = []
        for ln in open(path, encoding="utf-8", errors="replace"):
            ln = ln.rstrip("\r\n")
            if not ln.strip() or sep not in ln:
                continue
            vals = [v.strip() for v in ln.split(sep)]
            rows.append(["" if v == "~N~" else v for v in vals])
        return rows

    # auto-probe the flashback window OLDEST-first.  The VERSIONS query pins
    # rows whose *last version in the window* is a DELETE, so unrelated rows
    # inserted after the snapshot are NOT misreported (regression: the old
    # snapshot-diff counted new INSERTs as "deleted").
    candidates = sorted(set([int(minutes)] +
                            [120, 60, 30, 15, 10, 5, 2]), reverse=True)
    bases = ["LOCALTIMESTAMP - INTERVAL '%d' MINUTE" % m for m in candidates]
    # very fresh tables (created seconds ago) can only be queried inside a
    # window that starts after the real creation SCN - add second-level ones
    bases += ["LOCALTIMESTAMP - INTERVAL '%d' SECOND" % s
              for s in (30, 10, 5, 2, 1)]
    rows: List[List[str]] = []
    asof = "LOCALTIMESTAMP - INTERVAL '%d' MINUTE" % int(minutes)
    last_err: Optional[Exception] = None
    ok_any = False
    only_01466 = True
    for base in bases:
        asof = base
        if created:
            # all_objects.created is a DATE (whole seconds) and can be a
            # fraction BEFORE the real creation SCN -> +1s keeps the window
            # legal without losing realistic deletes.
            asof = ("GREATEST(%s, TIMESTAMP '%s' + INTERVAL '1' SECOND)"
                    % (base, created))
        for mode in ("versions", "minus"):
            try:
                rows = _run_diff(mode, asof)
                ok_any = True
            except RuntimeError as e:
                last_err = e
                if "ORA-01466" not in str(e):
                    only_01466 = False
                continue
            break                      # query ran (rows may legitimately be 0)
        if rows:
            break                      # oldest snapshot with the rows
    if not ok_any:
        if only_01466:
            raise RuntimeError(
                "flashback: ORA-01466 - table %s.%s was (re)created inside "
                "the whole probed window; Oracle has no version data before "
                "creation, retry after the delete or use the physical path"
                % (schema, table))
        raise RuntimeError("flashback query unavailable: %s" % last_err)

    csv_path = os.path.join(outdir, "undo_rows.csv")
    def _padded(r: List[str]) -> List[str]:
        return [r[i] if i < len(r) else "" for i in range(len(cols))]

    with open(csv_path, "w", encoding="utf-8") as fh:
        fh.write(",".join(cols) + "\n")
        for r in rows:
            fh.write(",".join(_padded(r)) + "\n")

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
                        ", ".join(sql_lit(v) for v in _padded(r))))
    return {"undo_rows": csv_path, "undo_sql": sql_path,
            "rows": len(rows), "columns": cols, "as_of": asof}


def _looks_numeric(v: str) -> bool:
    try:
        float(v)
        return True
    except (TypeError, ValueError):
        return False
