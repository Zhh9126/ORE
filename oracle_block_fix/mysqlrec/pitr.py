"""Point-in-time recovery for TRUNCATE / DROP (and any other DDL).

Why this module exists
----------------------
In ROW format a DELETE writes the full before-image of every row, so it can
be inverted statement by statement (see mysqlrec.flashback).  TRUNCATE and
DROP write **one Query event and nothing else** - there is no row image to
invert, and no amount of parsing will bring the rows back from the binlog.

The only binlog-based way back is PITR:

    1. restore the last full backup taken *before* the accident
    2. replay the binlog from the backup position up to (excluding) the DDL

This module locates the DDL event(s), works out the exact stop position and
emits both a human readable plan and a runnable shell script.  When no backup
is available it says so and points at mysqlrec.innodb (page salvage) instead.
"""
from __future__ import annotations

import os
import re
import shlex
from typing import Any, Dict, List, Optional, Sequence

from core.constants import LOG

_TRUNCATE_RE = re.compile(
    r"^\s*truncate\s+(table\s+)?(?P<a>`[^`]+`|[\w$]+)"
    r"(\s*\.\s*(?P<b>`[^`]+`|[\w$]+))?", re.I | re.S)
_DROP_RE = re.compile(
    r"^\s*drop\s+(?P<obj>table|database|schema)\s+(if\s+exists\s+)?"
    r"(?P<a>`[^`]+`|[\w$]+)(\s*\.\s*(?P<b>`[^`]+`|[\w$]+))?", re.I | re.S)


def _clean(name: Optional[str]) -> str:
    return (name or "").strip().strip("`")


class DdlHit:
    """One destructive DDL statement found in the binlog."""

    def __init__(self, path: str, start_pos: int, end_pos: int,
                 timestamp: int, action: str, schema: str, table: str,
                 statement: str):
        self.path = path
        self.start_pos = start_pos
        self.end_pos = end_pos
        self.timestamp = timestamp
        self.action = action            # TRUNCATE / DROP
        self.object = "database" if table == "" else "table"
        self.schema = schema
        self.table = table
        self.statement = statement

    @property
    def target(self) -> str:
        if self.table:
            return "`%s`.`%s`" % (self.schema, self.table)
        return "`%s`" % self.schema

    def __repr__(self) -> str:                                # pragma: no cover
        return "<DdlHit %s %s %s:%d>" % (self.action, self.target,
                                         os.path.basename(self.path),
                                         self.start_pos)


def classify(stmt: str, default_schema: str = "") -> Optional[Dict[str, str]]:
    """Return {action, object, schema, table} for a destructive statement."""
    m = _TRUNCATE_RE.match(stmt)
    if m:
        a, b = _clean(m.group("a")), _clean(m.group("b"))
        if b:
            return {"action": "TRUNCATE", "object": "table", "schema": a,
                    "table": b}
        return {"action": "TRUNCATE", "object": "table",
                "schema": default_schema, "table": a}
    m = _DROP_RE.match(stmt)
    if m:
        a, b = _clean(m.group("a")), _clean(m.group("b"))
        obj = (m.group("obj") or "table").lower()
        if b:
            return {"action": "DROP", "object": obj, "schema": a, "table": b}
        if obj == "table":
            return {"action": "DROP", "object": "table",
                    "schema": default_schema, "table": a}
        return {"action": "DROP", "object": obj, "schema": a, "table": ""}
    return None


def binlog_chain(path: str) -> List[str]:
    """All binlog files of the series that ``path`` belongs to.

    Uses the ``.index`` file next to the binlog when present, otherwise falls
    back to a filename-prefix glob of the directory.
    """
    d = os.path.dirname(os.path.abspath(path))
    base = os.path.basename(path)
    idx = None
    m = re.match(r"^(.*?)\.(\d{6,})$", base)
    if m:
        cand = os.path.join(d, m.group(1) + ".index")
        if os.path.isfile(cand):
            idx = cand
    if idx is None:
        for f in sorted(os.listdir(d)):
            if f.endswith(".index"):
                idx = os.path.join(d, f)
                break
    files: List[str] = []
    if idx:
        try:
            with open(idx, "r", errors="replace") as fh:
                for line in fh:
                    line = line.strip()
                    if not line:
                        continue
                    p = line if os.path.isabs(line) else os.path.join(d,
                                                                      line)
                    p = os.path.normpath(p)
                    if os.path.isfile(p):
                        files.append(p)
        except OSError as e:                                  # pragma: no cover
            LOG.warning("pitr: cannot read %s: %s", idx, e)
    if not files:
        prefix = re.sub(r"\.\d{6,}$", "", base)
        for f in sorted(os.listdir(d)):
            if f.startswith(prefix) and re.search(r"\.\d{6,}$", f):
                files.append(os.path.join(d, f))
    return sorted(set(files))


def scan_ddl(paths: Sequence[str], schema: str = "", table: str = "",
             action: str = "") -> List[DdlHit]:
    """Find TRUNCATE / DROP events in the given binlog file(s)."""
    from mysqlrec.binlog import BinlogReader

    hits: List[DdlHit] = []
    for path in paths:
        try:
            reader = BinlogReader(path).open()
        except Exception as e:
            LOG.warning("pitr: cannot open %s: %s", path, e)
            continue
        try:
            for ev in reader.events():
                if not ev.statement:
                    continue
                info = classify(ev.statement, ev.schema)
                if not info:
                    continue
                if action and info["action"].upper() != action.upper():
                    continue
                if schema and info["schema"] and \
                        info["schema"].lower() != schema.lower():
                    continue
                if table and info["table"] and \
                        info["table"].lower() != table.lower():
                    continue
                hits.append(DdlHit(path, ev.start_pos, ev.end_pos,
                                   ev.timestamp, info["action"],
                                   info["schema"], info["table"],
                                   ev.statement))
        finally:
            reader.close()
    return hits


# ---------------------------------------------------------------------------
# planning
# ---------------------------------------------------------------------------
def build_plan(hit: DdlHit, files: Sequence[str], backup_sql: str = "",
               start_pos: int = 4, start_file: str = "",
               mysql: str = "mysql -uroot -p",
               mysqlbinlog: str = "mysqlbinlog") -> Dict[str, Any]:
    """Work out the recovery commands for one DDL hit.

    ``start_file`` / ``start_pos`` are the coordinates recorded by the full
    backup (mysqldump --source-data); replay starts right there.
    """
    files = list(files)
    normalized = [os.path.normcase(os.path.abspath(f)) for f in files]
    target = os.path.normcase(os.path.abspath(hit.path))
    if normalized.count(target) != 1:
        raise ValueError("DDL binlog must occur exactly once in the replay chain")
    idx = normalized.index(target)
    begin = 0
    if start_file:
        matches = [i for i, f in enumerate(files[:idx + 1])
                   if os.path.basename(f) == os.path.basename(start_file)]
        if len(matches) != 1:
            raise ValueError("Backup start binlog is missing or ambiguous")
        begin = matches[0]
    chain = files[begin:idx + 1]
    if start_pos < 4 or hit.start_pos < 4:
        raise ValueError("Invalid binlog position")
    if len(chain) == 1 and start_pos > hit.start_pos:
        raise ValueError("Backup position is after the destructive DDL")
    names = [re.fullmatch(r"(.*)\.(\d{6,})", os.path.basename(f))
             for f in chain]
    if len(chain) > 1:
        if any(m is None for m in names):
            raise ValueError("Cannot verify binlog sequence")
        for left, right in zip(names, names[1:]):
            if (left.group(1) != right.group(1) or
                    int(right.group(2)) != int(left.group(2)) + 1):
                raise ValueError("Binlog sequence has a gap or mixed series")
    quoted = [shlex.quote(os.path.abspath(f)) for f in chain]
    cmds: List[str] = []
    if backup_sql:
        cmds.append("%s < %s" % (mysql, shlex.quote(os.path.abspath(backup_sql))))
    if len(chain) == 1:
        cmds.append("%s --start-position=%d --stop-position=%d %s | %s"
                    % (mysqlbinlog, start_pos, hit.start_pos, quoted[0], mysql))
    else:
        parts = ["%s --start-position=%d %s" % (mysqlbinlog, start_pos,
                                                quoted[0])]
        parts.extend(quoted[1:-1])
        parts.append(quoted[-1])
        parts.insert(1, "--stop-position=%d" % hit.start_pos)
        cmds.append(" ".join(parts) + " | " + mysql)
    return {
        "ddl": hit,
        "files": chain,
        "start_file": os.path.basename(chain[0]),
        "stop_file": os.path.basename(chain[-1]),
        "stop_position": hit.start_pos,
        "start_position": start_pos,
        "backup": backup_sql,
        "commands": cmds,
    }


def render_plan(plan: Dict[str, Any]) -> str:
    """Human readable recovery plan."""
    hit: DdlHit = plan["ddl"]
    lines = [
        "Recovery target : %s %s" % (hit.action, hit.target),
        "DDL found in    : %s (position %d, end %d)"
        % (os.path.basename(hit.path), hit.start_pos, hit.end_pos),
        "Statement       : %s" % hit.statement.strip(),
        "Replay window   : %s:%d  ->  %s:%d (DDL excluded)"
        % (plan.get("start_file", os.path.basename(plan["files"][0])),
           plan["start_position"], plan["stop_file"], plan["stop_position"]),
        "Binlog files    : %s"
        % ", ".join(os.path.basename(f) for f in plan["files"]),
        "Full backup     : %s" % (plan["backup"] or "<none - see note>"),
        "",
        "Steps:",
    ]
    if plan["backup"]:
        lines.append("  1) restore the full backup taken before the DDL")
        lines.append("  2) replay the binlog up to (not including) the DDL")
    else:
        lines.append("  1) NO BACKUP GIVEN - PITR needs a full backup that "
                     "predates the DDL.")
        lines.append("     Without one, use page-level salvage instead:")
        lines.append("       oracle_block_fix.py myscan <old.ibd> "
                     "COLS=id:int4!,name:varchar(20)")
        lines.append("  2) if a backup exists, re-run with BACKUP=<dump.sql>")
    lines.append("")
    lines.append("Commands:")
    for c in plan["commands"]:
        lines.append("  " + c)
    return "\n".join(lines)


def render_script(plan: Dict[str, Any]) -> str:
    """A runnable shell script implementing the plan."""
    hit: DdlHit = plan["ddl"]
    out = [
        "#!/usr/bin/env bash",
        "# oracle_block_fix PITR script: undo %s %s" % (hit.action,
                                                        hit.target),
        "# generated from %s:%d - review before running!" % (
            os.path.basename(hit.path), hit.start_pos),
        "set -euo pipefail",
        "",
    ]
    for c in plan["commands"]:
        out.append(c)
    out.append("")
    return "\n".join(out) + "\n"
