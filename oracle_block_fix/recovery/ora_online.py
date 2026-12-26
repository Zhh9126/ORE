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


def _sqlplus_cmd(user: str, password: str, dsn: str, as_sysdba: bool,
                 script: str = "") -> Tuple[List[str], str]:
    """Build the sqlplus invocation.  Passwords containing ``@`` / ``/``
    break the argv logon parse (SP2-0306 / ORA-12154), so the connection is
    made via ``sqlplus -S /nolog`` + a CONNECT line prepended to the
    script - the only form that reliably handles special-char passwords on
    11g."""
    from recovery.orchestrator import _sqlplus
    cli = _sqlplus()          # ORACLE_HOME or PATH - keep in sync with probe
    if not cli:
        cli = "sqlplus"
    pw = password
    if pw and any(c in pw for c in '@/()"') and '"' not in pw:
        pw = '"%s"' % pw
    # callers may pass the Easy-Connect prefix already ("//host:port/svc" -
    # the documented oracle:// target form) or a bare "host:port/svc"; never
    # emit a doubled "@////" (ORA-12154)
    host = dsn[2:] if dsn.startswith("//") else dsn
    conn = "%s/%s@//%s" % (user, pw, host)
    if as_sysdba:
        conn += " as sysdba"
    cmd = [cli, "-S", "/nolog"]
    return cmd, "connect %s\n%s" % (conn, script)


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


def _age_seconds(created: str) -> Optional[float]:
    """Seconds between now and an all_objects.CREATED value (local time)."""
    import time as _t
    try:
        return _t.time() - _t.mktime(_t.strptime((created or "").strip(),
                                                 "%Y-%m-%d %H:%M:%S"))
    except (ValueError, OverflowError, AttributeError):
        return None



def probe_oracle_recovery_evidence(user: str, password: str, dsn: str,
                                  as_sysdba: bool = False,
                                  timeout: int = 45) -> Dict[str, Any]:
    """Inspect Oracle historical-recovery evidence using read-only SQL.

    Each dynamic view is queried independently; missing privileges do not
    suppress evidence available from other views. Flags are observations,
    not a guarantee that a requested target SCN can be reconstructed.
    """
    if as_sysdba and not password:
        from recovery.orchestrator import _sqlplus
        cmd = [_sqlplus() or "sqlplus", "-S", "/ as sysdba"]
        conn_line = ""
    else:
        cmd, conn_line = _sqlplus_cmd(user, password, dsn, as_sysdba)
    sep = "~|~"
    warnings: List[str] = []
    errors: Dict[str, str] = {}

    def query(key: str, sql: str) -> List[List[str]]:
        script = ("SET PAGESIZE 0 FEEDBACK OFF HEADING OFF VERIFY OFF ECHO OFF "
                  "TRIMSPOOL ON LINESIZE 32767 TAB OFF\n" + sql + "\nEXIT\n")
        try:
            output = _run_sqlplus(cmd, conn_line + "\n" + script,
                                  timeout=timeout)
        except Exception as exc:
            errors[key] = str(exc)[-500:]
            warnings.append("%s unavailable: %s" % (key, str(exc)[-180:]))
            return []
        rows: List[List[str]] = []
        for line in output.splitlines():
            line = line.strip()
            if not line or line.upper().startswith(("ORA-", "SP2-", "SQL>")):
                continue
            if sep in line:
                values = [part.strip() for part in line.split(sep)]
                if values and values[0] == key:
                    rows.append(values[1:])
        return rows

    def number(value: Any, default: int = 0) -> int:
        try:
            return int(str(value).strip().replace(",", ""))
        except (TypeError, ValueError):
            return default

    database_rows = query("DATABASE", """
SELECT 'DATABASE' || '~|~' || name || '~|~' || TO_CHAR(dbid) ||
       '~|~' || TO_CHAR(current_scn) || '~|~' || flashback_on
  FROM v$database
""")
    undo_rows = query("UNDO", """
SELECT 'UNDO' || '~|~' || value
  FROM v$parameter WHERE name = 'undo_retention'
""")
    undostat_rows = query("UNDOSTAT", """
SELECT 'UNDOSTAT' || '~|~' ||
       NVL(TO_CHAR(MAX(tuned_undoretention)), '0') || '~|~' ||
       NVL(TO_CHAR(MAX(maxquerylen)), '0') || '~|~' ||
       NVL(TO_CHAR(MIN(begin_time), 'YYYY-MM-DD HH24:MI:SS'), '')
  FROM v$undostat
""")
    flash_rows = query("FLASHLOG", """
SELECT 'FLASHLOG' || '~|~' ||
       NVL(TO_CHAR(oldest_flashback_scn), '0') || '~|~' ||
       NVL(TO_CHAR(oldest_flashback_time, 'YYYY-MM-DD HH24:MI:SS'), '') ||
       '~|~' || NVL(TO_CHAR(retention_target), '0') || '~|~' ||
       NVL(TO_CHAR(flashback_size), '0')
  FROM v$flashback_database_log
""")
    archive_rows = query("ARCHIVE", """
SELECT 'ARCHIVE' || '~|~' || TO_CHAR(thread#) || '~|~' ||
       TO_CHAR(resetlogs_change#) || '~|~' ||
       TO_CHAR(MIN(sequence#)) || '~|~' || TO_CHAR(MAX(sequence#)) ||
       '~|~' || TO_CHAR(COUNT(DISTINCT sequence#))
  FROM v$archived_log
 WHERE archived = 'YES' AND deleted = 'NO' AND status = 'A'
 GROUP BY thread#, resetlogs_change#
 ORDER BY thread#, resetlogs_change#
""")
    redo_rows = query("REDO", """
SELECT 'REDO' || '~|~' || TO_CHAR(COUNT(*)) || '~|~' ||
       TO_CHAR(SUM(CASE WHEN status = 'CURRENT' THEN 1 ELSE 0 END)) ||
       '~|~' || TO_CHAR(SUM(CASE WHEN status = 'ACTIVE' THEN 1 ELSE 0 END))
  FROM v$log
""")
    recycle_rows = query("RECYCLEBIN", """
SELECT 'RECYCLEBIN' || '~|~' || TO_CHAR(COUNT(*)) FROM dba_recyclebin
""")
    if not recycle_rows:
        recycle_rows = query("RECYCLEBIN_USER", """
SELECT 'RECYCLEBIN_USER' || '~|~' || TO_CHAR(COUNT(*)) FROM user_recyclebin
""")
    dictionary_rows = query("DICTIONARY", """
SELECT 'DICTIONARY' || '~|~' || TO_CHAR(COUNT(*))
  FROM all_tab_columns WHERE ROWNUM = 1
""")
    flash_archive_rows = query("FLASHARCHIVE", """
SELECT 'FLASHARCHIVE' || '~|~' || TO_CHAR(COUNT(*))
  FROM dba_flashback_archive
""")

    db = database_rows[0] if database_rows else []
    undo = undo_rows[0] if undo_rows else []
    us = undostat_rows[0] if undostat_rows else []
    fl = flash_rows[0] if flash_rows else []
    rd = redo_rows[0] if redo_rows else []
    rb = recycle_rows[0] if recycle_rows else []
    da = dictionary_rows[0] if dictionary_rows else []
    fa = flash_archive_rows[0] if flash_archive_rows else []
    database = {
        "name": db[0] if len(db) > 0 else "",
        "dbid": number(db[1]) if len(db) > 1 else 0,
        "current_scn": number(db[2]) if len(db) > 2 else 0,
        "flashback_database_state": db[3].upper() if len(db) > 3 else "UNKNOWN",
        "flashback_database_on": db[3].upper() in ("YES", "RESTORE POINT ONLY") if len(db) > 3 else False,
    }
    undo_info = {
        "configured_retention_seconds": number(undo[0]) if undo else 0,
        "tuned_retention_seconds": number(us[0]) if len(us) > 0 else 0,
        "max_query_length_seconds": number(us[1]) if len(us) > 1 else 0,
        "oldest_undostat_begin_time": us[2] if len(us) > 2 else "",
    }
    flash_info = {
        "oldest_flashback_scn": number(fl[0]) if len(fl) > 0 else 0,
        "oldest_flashback_time": fl[1] if len(fl) > 1 else "",
        "retention_target_minutes": number(fl[2]) if len(fl) > 2 else 0,
        "flashback_size_bytes": number(fl[3]) if len(fl) > 3 else 0,
    }
    archive_ranges = []
    for row in archive_rows:
        if len(row) >= 5:
            first, last, count = number(row[2]), number(row[3]), number(row[4])
            archive_ranges.append({
                "thread": number(row[0]),
                "resetlogs_change": number(row[1]),
                "first_sequence": first,
                "last_sequence": last,
                "distinct_sequences": count,
                "gap_suspected": bool(first and last and count < last - first + 1),
            })
    redo = {
        "groups": number(rd[0]) if len(rd) > 0 else 0,
        "current_groups": number(rd[1]) if len(rd) > 1 else 0,
        "active_groups": number(rd[2]) if len(rd) > 2 else 0,
    }
    recycle_count = number(rb[0]) if rb else 0
    return {
        "database": database,
        "undo": undo_info,
        "flashback_log": flash_info,
        "archive_ranges": archive_ranges,
        "redo": redo,
        "recyclebin": {"items": recycle_count, "accessible": bool(recycle_rows)},
        "dictionary": {"accessible": bool(da), "sample_count": number(da[0]) if da else 0},
        "flashback_archive": {"count": number(fa[0]) if fa else 0, "accessible": bool(fa)},
        "evidence": {
            "online": bool(database_rows),
            "undo_configured": undo_info["configured_retention_seconds"] > 0,
            "undo_activity_observed": undo_info["tuned_retention_seconds"] > 0,
            "flashback_database": database["flashback_database_on"],
            "flashback_log": flash_info["oldest_flashback_scn"] > 0,
            "redo": redo["groups"] > 0,
            "archived_redo": bool(archive_ranges),
            "recyclebin": recycle_count > 0,
            "dictionary": bool(da),
        },
        "warnings": warnings,
        "errors": errors,
        "source_mutation": False,
        "sql_executed": False,
        "recovery_started": False,
        "limitations": [
            "UNDO_RETENTION is configuration, not a guarantee that every old version remains available.",
            "V$UNDOSTAT is a rolling estimate; it does not certify a requested target SCN.",
            "Archived-log min/max/count is a coarse inventory; continuity must be verified per thread and incarnation before REDO replay.",
            "Flashback Database logs and Flashback Query UNDO are different mechanisms.",
            "A positive evidence flag does not prove that a requested row image can be reconstructed.",
        ],
    }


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

    cmd, conn_line = _sqlplus_cmd(user or conn.user,
                                  password or conn.password,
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
    _run_sqlplus(cmd, conn_line + "\n" + cscript, timeout=timeout)
    cols: List[str] = []
    coltypes: List[str] = []
    if os.path.exists(cpath):
        for ln in open(cpath, encoding="utf-8", errors="replace"):
            ln = ln.rstrip("\r\n")
            if sep not in ln:
                continue
            parts = ln.split(sep)
            name = parts[0].strip().strip('"')
            dtype = parts[1].strip() if len(parts) > 1 else ""
            if name and name.upper() != "COLUMN_NAME":
                cols.append(name.lower())
                coltypes.append(dtype)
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
        _run_sqlplus(cmd, conn_line + "\n" + tscript, timeout=timeout)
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

    def _disp_expr(name: str, dtype: str) -> str:
        """Display expression for one column.

        RAW cannot be concatenated with CHAR (ORA-00932 - observed on 11.2),
        which killed the whole logical path for any table with a RAW/BLOB
        column.  Hex RAW instead; LOB/LONG values are only informational (the
        undo SQL re-selects the real column), so a placeholder is enough.
        """
        d = (dtype or "").upper()
        q = _quote_ident(name)
        if d in ("RAW", "LONG RAW"):
            return "NVL(RAWTOHEX(%s),'~N~')" % q
        if d in ("BLOB", "CLOB", "NCLOB", "BFILE", "LONG"):
            return "'<LOB>'"
        return "NVL(TO_CHAR(%s),'~N~')" % q

    _expr = ("||'%s'||" % sep).join(
        _disp_expr(c, t) for c, t in zip(cols, coltypes))

    def _build_query(mode: str, asof_expr: str,
                     kind: str = "TIMESTAMP") -> str:
        sel = "SELECT *" if _markup else "SELECT %s" % _expr
        if mode == "versions":
            q = ("%s FROM %s VERSIONS BETWEEN %s %s AND LOCALTIMESTAMP "
                 "WHERE versions_operation = 'D'"
                 % (sel, qtab, kind, asof_expr))
        else:
            # pre-10g / VERSIONS-denied fallback.  Snapshot diff can also
            # surface rows INSERTed after the snapshot (documented caveat).
            q = ("%s FROM %s AS OF %s %s MINUS %s FROM %s"
                 % (sel, qtab, kind, asof_expr, sel, qtab))
        return q

    def _run_diff(mode: str, asof_expr: str,
                  kind: str = "TIMESTAMP") -> List[List[str]]:
        path = os.path.join(outdir, "deleted_rows.csv")
        if os.path.exists(path):
            os.unlink(path)
        script = """
SET PAGESIZE 0 FEEDBACK OFF HEADING OFF TRIMSPOOL ON LINESIZE 32767
%(markup)sALTER SESSION SET NLS_DATE_FORMAT='YYYY-MM-DD HH24:MI:SS';
ALTER SESSION SET NLS_TIMESTAMP_FORMAT='YYYY-MM-DD HH24:MI:SS.FF6';
ALTER SESSION SET NLS_TIMESTAMP_TZ_FORMAT='YYYY-MM-DD HH24:MI:SS.FF6 TZH:TZM';
SPOOL %(dir)s/deleted_rows.csv
%(query)s;
SPOOL OFF
EXIT
""" % {"markup": "SET MARKUP CSV ON\n" if _markup else "",
       "dir": outdir, "query": _build_query(mode, asof_expr, kind)}
        _run_sqlplus(cmd, conn_line + "\n" + script, timeout=timeout)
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

    def _probe_exprs() -> List[str]:
        """Oldest-first snapshot ladder, never earlier than now - minutes.

        The previous code wrapped every probe in
        ``GREATEST(now-N, created+1s)``.  For a table created minutes ago all
        coarse probes collapsed onto ``created+1s``, which Oracle rejects with
        ORA-01466, while the remaining second-level probes were already AFTER
        the delete -> the tool reported a silent "rows: 0".  Walk forward from
        creation instead and keep the requested window as a hard lower bound.
        """
        minutes_eff = max(1, int(minutes))
        budget = minutes_eff * 60
        items = [(budget, "LOCALTIMESTAMP - INTERVAL '%d' MINUTE"
                  % minutes_eff)]
        for s in (3600, 2700, 1800, 900, 600, 300, 180, 120, 60, 30, 15, 10,
                  5, 2, 1):
            if s < budget:
                items.append((s, "LOCALTIMESTAMP - INTERVAL '%d' SECOND" % s))
        if created:
            age_now = _age_seconds(created)
            if age_now is not None:
                for s in (1, 2, 3, 5, 8, 12, 20, 30, 45, 60, 90, 120, 180,
                          240, 300, 450, 600, 900, 1200, 1800):
                    age = age_now - s
                    if 0 < age <= budget:
                        items.append(
                            (age, "TIMESTAMP '%s' + INTERVAL '%d' SECOND"
                             % (created, s)))
        items.sort(key=lambda t: -t[0])
        out: List[str] = []
        for _age, expr in items:
            if expr not in out:
                out.append(expr)
        return out

    rows: List[List[str]] = []
    asof = "LOCALTIMESTAMP - INTERVAL '%d' MINUTE" % max(1, int(minutes))
    last_err: Optional[Exception] = None
    ok_any = False
    only_01466 = True
    probed: List[str] = []
    for expr in _probe_exprs():
        asof = expr
        probed.append(expr)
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
            break                      # oldest snapshot holding the rows

    # SCN fallback.  ORA-01466 on *every* timestamp probe means the
    # SCN<->TIME mapping (SMON_SCN_TIME) cannot resolve any timestamp inside
    # the life of the table - the normal case for "create table, insert,
    # delete, recover" seconds later, where AS OF TIMESTAMP is useless until
    # the mapping advances (~5 min).  Rows are still in UNDO though: walk the
    # SCN back from now until the snapshot shows the deleted rows.
    scn_used = 0

    def _scn_of(expr: str) -> int:
        script = ("SET PAGESIZE 0 FEEDBACK OFF HEADING OFF TRIMSPOOL ON "
                  "LINESIZE 60\nSELECT TIMESTAMP_TO_SCN(%s) FROM dual;\n"
                  "EXIT\n" % expr)
        try:
            out = _run_sqlplus(cmd, conn_line + "\n" + script, timeout=timeout)
        except RuntimeError:
            return 0
        for ln in out.splitlines():
            ln = ln.strip()
            if ln.isdigit():
                return int(ln)
        return 0

    def _current_scn() -> int:
        """Exact *now* SCN from v$database.

        TIMESTAMP_TO_SCN(SYSTIMESTAMP) goes through the SMON_SCN_TIME
        mapping whose granularity can be several seconds - on an instance
        that advances ~1 SCN/second the anchor lands *behind* the CREATE
        and every walk target then fails with ORA-01466.  current_scn is
        exact (11.1+; falls back to the mapping on ancient releases)."""
        script = ("SET PAGESIZE 0 FEEDBACK OFF HEADING OFF TRIMSPOOL ON "
                  "LINESIZE 60\nSELECT current_scn FROM v$database;\n"
                  "EXIT\n")
        try:
            out = _run_sqlplus(cmd, conn_line + "\n" + script,
                               timeout=timeout)
        except RuntimeError:
            return _scn_of("SYSTIMESTAMP")
        for ln in out.splitlines():
            ln = ln.strip()
            if ln.isdigit():
                return int(ln)
        return _scn_of("SYSTIMESTAMP")

    if not rows:
        cur_scn = _current_scn()
        if cur_scn:
            # Fine-grained SCN walk.  The window between CREATE TABLE and the
            # DELETE can be only a few SCNs wide (an idle instance advances
            # ~1 SCN/second, and "create + insert + accidentally delete"
            # happens within seconds) - a coarse ladder (1, 2, 3, 5, 8, 12,
            # ...) steps right over that window and silently reports
            # "rows: 0".  Walk *every* SCN for the first minute-scale range,
            # then widen (covers old deletes on busy instances where the SCN
            # rate is high).  ORA-01466 means the target SCN is older than
            # the CREATE - that boundary is monotonic (targets only get
            # older), so a few consecutive hits mean everything further back
            # is unreachable too and the walk can stop.
            deltas = (list(range(1, 61))
                      + [70, 80, 90, 100, 120, 150, 180, 220, 260, 300,
                         400, 600, 900, 1300, 2000, 3000, 5000, 8000,
                         12000, 20000, 50000, 100000])
            o1466_run = 0
            for delta in deltas:
                target = cur_scn - delta
                if target <= 0:
                    continue
                try:
                    r2 = _run_diff("minus", str(target), kind="SCN")
                    ok_any = True
                    o1466_run = 0
                except RuntimeError as e:
                    last_err = e
                    if "ORA-01466" in str(e):
                        o1466_run += 1
                        if o1466_run >= 3:
                            break       # older than CREATE for sure
                    else:
                        o1466_run = 0
                    continue
                if r2:
                    rows = r2
                    scn_used = target
                    asof = "SCN %d (current_scn %d - %d)" % (target, cur_scn,
                                                             delta)
                    probed.append(asof)
                    break
    if not ok_any:
        if only_01466:
            raise RuntimeError(
                "flashback: ORA-01466 - every probed snapshot (TIMESTAMP and "
                "SCN) precedes the creation of %s.%s, so the table was "
                "created/re-created inside Oracle's SCN<->TIME mapping "
                "horizon (~5 min) and no timestamp inside the table's own "
                "lifetime can be mapped: the DELETE itself is fine, the "
                "snapshot is not addressable yet.  The pre-delete image is "
                "still in UNDO -> retry in ~5 minutes, or recover from the "
                "blocks by passing the datafile (.dbf) as the target (the "
                "physical path does not need any mapping)"
                % (schema, table))
        raise RuntimeError("flashback query unavailable: %s" % last_err)

    csv_path = os.path.join(outdir, "undo_rows.csv")

    def _padded(r: List[str]) -> List[str]:
        return [r[i] if i < len(r) else "" for i in range(len(cols))]

    # real CSV writer: a value containing "," or a newline corrupted the
    # header/column alignment of undo_rows.csv (the old code used join(",")).
    import csv as _csvmod
    with open(csv_path, "w", encoding="utf-8", newline="") as fh:
        w = _csvmod.writer(fh)
        w.writerow(cols)
        for r in rows:
            w.writerow(_padded(r))

    def _rowids_asof(asof_expr: str, kind: str = "TIMESTAMP") -> List[str]:
        """Rowids present at the snapshot but gone now (the deleted rows)."""
        path = os.path.join(outdir, "deleted_rowids.txt")
        if os.path.exists(path):
            os.unlink(path)
        script = """
SET PAGESIZE 0 FEEDBACK OFF HEADING OFF TRIMSPOOL ON LINESIZE 200
SPOOL %(dir)s/deleted_rowids.txt
SELECT ROWID FROM %(tab)s AS OF %(kind)s %(asof)s
 MINUS SELECT ROWID FROM %(tab)s;
SPOOL OFF
EXIT
""" % {"dir": outdir, "tab": qtab, "asof": asof_expr, "kind": kind}
        try:
            _run_sqlplus(cmd, conn_line + "\n" + script, timeout=timeout)
        except RuntimeError:
            return []
        if not os.path.exists(path):
            return []
        out: List[str] = []
        for ln in open(path, encoding="utf-8", errors="replace"):
            ln = ln.strip()
            if ln and len(ln) <= 20 and " " not in ln:
                out.append(ln)
        return out

    def sql_lit(v: str) -> str:
        if v is None or v == "":
            return "NULL"
        if _looks_numeric(v):
            return v
        return "'%s'" % v.replace("'", "''")

    def _abs_asof(expr: str) -> str:
        """Freeze the relative snapshot expression into a literal timestamp.

        "AS OF TIMESTAMP LOCALTIMESTAMP - INTERVAL '10' MINUTE" re-evaluates
        when the undo file is replayed later, so a replay after the undo
        retention moved on silently returned nothing.  Freeze it once.
        """
        script = ("SET PAGESIZE 0 FEEDBACK OFF HEADING OFF TRIMSPOOL ON "
                  "LINESIZE 120\nSELECT TO_CHAR(%s,'YYYY-MM-DD "
                  "HH24:MI:SS.FF6') FROM dual;\nEXIT\n" % expr)
        try:
            out = _run_sqlplus(cmd, conn_line + "\n" + script, timeout=timeout)
        except RuntimeError:
            return ""
        for ln in out.splitlines():
            ln = ln.strip()
            if len(ln) >= 19 and ln[:4].isdigit():
                return ln
        return ""

    abs_asof = _abs_asof(asof) if (rows and not scn_used) else ""
    if scn_used:
        asof_sql = str(scn_used)
    else:
        asof_sql = ("TO_TIMESTAMP('%s','YYYY-MM-DD HH24:MI:SS.FF6')"
                    % abs_asof) if abs_asof else asof
    asof_kind = "SCN" if scn_used else "TIMESTAMP"
    collist = ", ".join(_quote_ident(c) for c in cols)
    rowids = _rowids_asof(asof_sql, asof_kind) if rows else []
    rowids = list(dict.fromkeys(rowids))     # dedupe, keep order
    sql_path = os.path.join(outdir, "undo_insert.sql")
    with open(sql_path, "w", encoding="utf-8") as fh:
        fh.write("-- flashback query undo for %s\n-- as of %s %s%s\n"
                 % (qtab, asof_kind, asof_sql,
                    ("  (= %s)" % asof) if abs_asof else ""))
        if rowids:
            # exact replay: re-select the pre-delete image by ROWID, so DATE /
            # TIMESTAMP / RAW / LOB values survive and the replay session's
            # NLS_DATE_FORMAT does not matter.  ``ROWID NOT IN`` keeps the
            # script idempotent: a longer UNDO window may contain earlier
            # delete/restore cycles whose rowids already exist again - a
            # plain INSERT would abort the whole INSERT..SELECT statement on
            # the first duplicate and silently skip the rows we came for.
            fh.write("-- rowid + AS OF: exact for DATE/TIMESTAMP/RAW/LOB, "
                     "NLS-independent, idempotent (existing rowids skipped).\n")
            step = 400
            for i in range(0, len(rowids), step):
                chunk = rowids[i:i + step]
                fh.write("INSERT INTO %s (%s)\n  SELECT %s FROM %s "
                         "AS OF %s %s\n  WHERE ROWID IN (%s)\n"
                         "    AND ROWID NOT IN (SELECT ROWID FROM %s);\n"
                         % (qtab, collist, collist, qtab, asof_kind,
                            asof_sql, ", ".join("'%s'" % r for r in chunk),
                            qtab))
        else:
            fh.write("-- value-based fallback (rowids unavailable): implicit\n"
                     "-- conversions apply, set NLS_DATE_FORMAT to match.\n")
            for r in rows:
                fh.write("INSERT INTO %s (%s) VALUES (%s);\n"
                         % (qtab, collist,
                            ", ".join(sql_lit(v) for v in _padded(r))))
    res: Dict[str, Any] = {"undo_rows": csv_path, "undo_sql": sql_path,
                           "rows": len(rows), "columns": cols, "as_of": asof,
                           "as_of_frozen": (scn_used and str(scn_used))
                           or abs_asof or asof,
                           "undo_rowids": len(rowids), "probes": len(probed)}
    if not rows:
        res["note"] = ("no deleted row found within the last %d minute(s); "
                       "%d snapshot(s) probed (earliest: %s) - the delete may "
                       "be older than the requested window or UNDO may have "
                       "wrapped.  If the table was created only seconds "
                       "before the delete, Oracle's SCN<->TIME mapping cannot "
                       "address the pre-delete snapshot yet: retry in ~5 "
                       "minutes, or pass the datafile (.dbf) to use the "
                       "physical path"
                       % (max(1, int(minutes)), len(probed),
                          probed[0] if probed else "-"))
    return res


def _looks_numeric(v: str) -> bool:
    try:
        float(v)
        return True
    except (TypeError, ValueError):
        return False
