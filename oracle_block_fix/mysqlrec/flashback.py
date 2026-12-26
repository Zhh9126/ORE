"""Turn decoded row events into inverse (undo) SQL - the DELETE flashback.

A DELETE leaves a complete *before image* of every row in the binlog, so the
inverse statement is a plain INSERT.  INSERT and UPDATE can be inverted too
(DELETE / UPDATE back to the old values), provided the column names are
known: they are taken from the TABLE_MAP event (server variable
``binlog_row_metadata=FULL``) or supplied explicitly with ``cols=``.

TRUNCATE and DROP produce no row image at all, so this module deliberately
refuses to invent SQL for them - use mysqlrec.pitr instead.
"""
from __future__ import annotations

import datetime
from typing import Any, Dict, Iterable, List, Optional, Sequence

from core.constants import LOG


# ---------------------------------------------------------------------------
# literals
# ---------------------------------------------------------------------------
def escape(s: str) -> str:
    return (s.replace("\\", "\\\\").replace("'", "''")
             .replace("\n", "\\n").replace("\r", "\\r")
             .replace("\x00", "\\0"))


def sql_literal(v: Any) -> str:
    if v is None:
        return "NULL"
    if isinstance(v, bool):
        return "1" if v else "0"
    if isinstance(v, (bytes, bytearray, memoryview)):
        # binary columns (BLOB / VARBINARY / GEOMETRY): a hex literal replays
        # byte-exactly and is immune to charset conversions.  The old path
        # emitted the raw bytes inside a quoted string, so x'00' became '\0'
        # and any 0x5C byte was interpreted as a backslash escape.
        return "x'%s'" % bytes(v).hex()
    if isinstance(v, (dict, list)):
        # MySQL JSON columns decode to Python objects; re-serialise compactly.
        import json as _json
        return "'%s'" % escape(_json.dumps(v, ensure_ascii=False,
                                           separators=(",", ":")))
    if isinstance(v, (int, float)):
        if isinstance(v, float) and (v != v or v in (float("inf"),
                                                     float("-inf"))):
            return "NULL"
        return repr(v) if isinstance(v, float) else str(v)
    if isinstance(v, str) and any(ord(c) < 0x20 and c not in "\t\n\r"
                                  for c in v):
        # binary data that happened to be valid UTF-8 (BLOB / VARBINARY) and
        # any other control characters: escape() only knows \\0 \\n \\r, so a
        # raw \\x01 would corrupt or truncate the statement -> use hex.
        return "x'%s'" % v.encode("utf-8").hex()
    if isinstance(v, (datetime.datetime, datetime.date, datetime.time)):
        return "'%s'" % v.isoformat(sep=" ") if isinstance(
            v, datetime.datetime) else "'%s'" % v.isoformat()
    return "'%s'" % escape(str(v))


def _quoted(names: Sequence[str]) -> str:
    return ",".join("`%s`" % n for n in names)


def _where(names: Sequence[str], vals: Sequence[Any]) -> str:
    """NULL-safe equality so rows containing NULLs can still be matched."""
    return " AND ".join("`%s` <=> %s" % (n, sql_literal(v))
                        for n, v in zip(names, vals))


def _skip(target: str, what: str) -> str:
    return ("-- SKIP %s on %s: column names unknown (enable "
            "binlog_row_metadata=FULL or pass COLS=)" % (what, target))


# ---------------------------------------------------------------------------
# statement builders
# ---------------------------------------------------------------------------
# ---------------------------------------------------------------------------
# column naming
# ---------------------------------------------------------------------------
def resolve_names(ev, ncol: int, override: Optional[Sequence[str]] = None
                  ) -> List[str]:
    """Column names for a row event, or [] when unavailable."""
    if override:
        names = [str(c).strip() for c in override if str(c).strip()]
        if len(names) == ncol:
            return names
        LOG.warning("flashback: %d column names given for %d columns",
                    len(names), ncol)
    cols = getattr(ev, "columns", None) or []
    if ncol > 0 and len(cols) >= ncol:
        return list(cols[:ncol])
    return []


def _quoted(names: Sequence[str]) -> str:
    return ",".join("`%s`" % n for n in names)


def _where(names: Sequence[str], vals: Sequence[Any]) -> str:
    """NULL-safe equality so rows containing NULLs can still be matched."""
    return " AND ".join("`%s` <=> %s" % (n, sql_literal(v))
                        for n, v in zip(names, vals))


def _skip(target: str, what: str) -> str:
    return ("-- SKIP %s on %s: column names unknown (enable "
            "binlog_row_metadata=FULL or pass COLS=)" % (what, target))


# ---------------------------------------------------------------------------
# statement builders
# ---------------------------------------------------------------------------
def build_insert(target: str, vals: Sequence[Any],
                 names: Sequence[str]) -> str:
    lits = ", ".join(sql_literal(v) for v in vals)
    if names and len(names) == len(vals):
        return "INSERT IGNORE INTO %s (%s) VALUES (%s);" % (target, _quoted(names),
                                                     lits)
    return "INSERT IGNORE INTO %s VALUES (%s);" % (target, lits)


def build_delete(target: str, vals: Sequence[Any],
                 names: Sequence[str]) -> str:
    if not (names and len(names) == len(vals)):
        return _skip(target, "DELETE")
    return "DELETE FROM %s WHERE %s;" % (target, _where(names, vals))


def build_update(target: str, before: Sequence[Any], after: Sequence[Any],
                 names: Sequence[str]) -> str:
    if not (names and len(names) == len(after) and len(names) == len(before)):
        return _skip(target, "UPDATE")
    sets = ", ".join("`%s` = %s" % (n, sql_literal(v))
                     for n, v in zip(names, after))
    return "UPDATE %s SET %s WHERE %s;" % (target, sets,
                                           _where(names, before))


# ---------------------------------------------------------------------------
# main entry point
# ---------------------------------------------------------------------------
def undo_sql(events: Iterable[Any], cols: Optional[Sequence[str]] = None,
             table: str = "", schema: str = "", header: bool = True
             ) -> List[str]:
    """Generate the SQL that rolls the given row events back.

    Events are processed in reverse order, which is what a flashback needs.
    """
    evs = [e for e in events if getattr(e, "kind", "") in
           ("insert", "update", "delete")]
    evs.reverse()
    out: List[str] = []
    if header:
        out.append("-- flashback SQL generated by oracle_block_fix "
                   "(mysqlrec.flashback)")
        out.append("-- events: %d, order: reversed (newest first)" % len(evs))
    for ev in evs:
        if table and table not in ev.table:
            continue
        if schema and schema not in (ev.schema or ""):
            continue
        rows = ev.rows or []
        if not rows:
            continue
        ncol = max(len(r[0] or r[1] or []) for r in rows)
        names = resolve_names(ev, ncol, cols)
        out.append("-- %s %s at %s (pos %d)" % (ev.kind.upper(), ev.table,
                                                ev.when, ev.start_pos))
        for before, after in rows:
            if ev.kind == "delete":
                out.append(build_insert(ev.table, before or [], names))
            elif ev.kind == "insert":
                out.append(build_delete(ev.table, after or [], names))
            else:
                # undo an UPDATE: restore BEFORE image matched by AFTER
                # (AIDBM-BUG8: was SET(after) WHERE(before) - inverted)
                out.append(build_update(ev.table, after or [],
                                        before or [], names))
    return out


def forward_sql(events: Iterable[Any], cols: Optional[Sequence[str]] = None,
                table: str = "", schema: str = "", header: bool = True
                ) -> List[str]:
    """Generate the forward (redo) SQL - the original DML replay, in
    forward order (the my2sql "original SQL" capability)."""
    evs = [e for e in events if getattr(e, "kind", "") in
           ("insert", "update", "delete")]
    out: List[str] = []
    if header:
        out.append("-- forward SQL generated by oracle_block_fix "
                   "(mysqlrec.flashback)")
        out.append("-- events: %d, order: forward" % len(evs))
    for ev in evs:
        if table and table not in ev.table:
            continue
        if schema and schema not in (ev.schema or ""):
            continue
        rows = ev.rows or []
        if not rows:
            continue
        ncol = max(len(r[0] or r[1] or []) for r in rows)
        names = resolve_names(ev, ncol, cols)
        out.append("-- %s %s at %s (pos %d)" % (ev.kind.upper(), ev.table,
                                                ev.when, ev.start_pos))
        for before, after in rows:
            if ev.kind == "insert":
                ins = build_insert(ev.table, after or [], names)
                out.append(ins.replace("INSERT IGNORE INTO", "INSERT INTO"))
            elif ev.kind == "delete":
                out.append(build_delete(ev.table, before or [], names))
            else:
                out.append(build_update(ev.table, before or [],
                                        after or [], names))
    return out


def stats(events: Iterable[Any], table: str = "") -> Dict[str, int]:
    """Count row changes per kind - used by the CLI summary."""
    out = {"insert": 0, "update": 0, "delete": 0}
    for ev in events:
        if getattr(ev, "kind", "") not in out:
            continue
        if table and table not in ev.table:
            continue
        out[ev.kind] += len(ev.rows or [])
    return out
