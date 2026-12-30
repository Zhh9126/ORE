"""Committed-transaction gating for MySQL row-binlog flashback.

Only complete, committed row transactions are eligible for inverse SQL.
Trailing, rolled-back, undecodable and XA-prepared transactions are reported
but never emitted as executable recovery statements.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from collections import Counter
import re
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from mysqlrec.binlog import (
    ANONYMOUS_GTID_LOG_EVENT, FORMAT_DESCRIPTION_EVENT, GTID_LOG_EVENT, QUERY_EVENT,
    ROTATE_EVENT, STOP_EVENT, XID_EVENT, transaction_completion,
)
from mysqlrec.flashback import matches_table, resolve_names, undo_sql


_SAVEPOINT = re.compile(
    r"(SAVEPOINT|ROLLBACK(?:\s+WORK)?\s+TO(?:\s+SAVEPOINT)?|RELEASE\s+SAVEPOINT)"
    r"\s+(?:`((?:[^`\x00]|``)+)`|([A-Z_][A-Z0-9_$]*))",
    re.ASCII | re.IGNORECASE,
)


@dataclass
class BinlogTransaction:
    token: str
    events: List[Any] = field(default_factory=list)
    xid: Optional[int] = None
    gtid: Optional[str] = None
    commit_pos: Optional[int] = None
    commit_timestamp: Optional[int] = None
    state: str = "open"
    reason: str = ""


def _gtid_token(event) -> str:
    raw = getattr(event, "gtid", None)
    if raw:
        return str(raw)
    return "binlog:%s:%s" % (getattr(event, "server_id", 0),
                             getattr(event, "start_pos", 0))


def group_transactions(events: Iterable[Any]) -> Dict[str, Any]:
    """Partition a stream into committed and non-executable transaction groups."""
    committed: List[BinlogTransaction] = []
    rejected: List[BinlogTransaction] = []
    current: Optional[BinlogTransaction] = None
    sequence = 0
    blocked_until_boundary = False
    opened_with_begin = False
    savepoints: Dict[str, int] = {}
    stream_warnings: List[str] = []

    def reject(reason: str) -> None:
        nonlocal current
        if current is not None:
            current.state = "rejected"
            current.reason = reason
            rejected.append(current)
            current = None

    def begin(token: str, gtid: Optional[str] = None) -> None:
        nonlocal current, sequence, opened_with_begin
        if current is not None:
            reject("new transaction marker before previous transaction committed")
        sequence += 1
        current = BinlogTransaction(token or "tx:%d" % sequence, gtid=gtid)
        opened_with_begin = False
        savepoints.clear()

    def commit(ev, xid=None) -> None:
        nonlocal current
        if current is None:
            return
        current.xid = xid
        current.state = "committed"
        current.commit_pos = getattr(ev, "end_pos", None)
        current.commit_timestamp = getattr(ev, "timestamp", None)
        committed.append(current)
        current = None

    for ev in events:
        code = getattr(ev, "type_code", None)
        decode_error = getattr(ev, "decode_error", None)
        integrity_error = getattr(ev, "integrity_error", None)
        if decode_error or integrity_error:
            detail = decode_error or integrity_error
            if current is not None:
                reject("event integrity failure at position %s: %s" %
                       (getattr(ev, "start_pos", "?"), detail))
            blocked_until_boundary = True
            stream_warnings.append("integrity failure at position %s; rows ignored until next transaction boundary: %s"
                                   % (getattr(ev, "start_pos", "?"), detail))
            continue
        if code in (GTID_LOG_EVENT, ANONYMOUS_GTID_LOG_EVENT):
            gtid = getattr(ev, "gtid", None)
            begin(_gtid_token(ev), gtid)
            blocked_until_boundary = False
            continue
        if code in (STOP_EVENT, ROTATE_EVENT, FORMAT_DESCRIPTION_EVENT):
            if current is not None:
                reject("binlog file boundary before a commit marker")
                blocked_until_boundary = True
            continue
        if code == QUERY_EVENT:
            raw_statement = getattr(ev, "statement", "") or ""
            stmt = (" ".join(raw_statement.rstrip().rstrip(";").upper().split())
                    if raw_statement.isascii() else "")
            if stmt in ("BEGIN", "BEGIN WORK", "START TRANSACTION"):
                if current is None or opened_with_begin or current.events:
                    begin("begin:%s" % getattr(ev, "start_pos", "unknown"))
                opened_with_begin = True
                blocked_until_boundary = False
                continue
            completion = transaction_completion(raw_statement)
            if completion:
                verb, chained = completion
                if verb == "ROLLBACK":
                    reject("transaction explicitly rolled back")
                elif not blocked_until_boundary:
                    commit(ev)
                blocked_until_boundary = False
                if chained:
                    begin("chain:%s" % getattr(ev, "start_pos", "unknown"))
                    opened_with_begin = True
                continue
            if stmt.startswith("XA "):
                reason = "XA transaction boundary is unsupported"
                if current is None and not blocked_until_boundary:
                    stream_warnings.append("%s at position %s" %
                                           (reason, getattr(ev, "start_pos", "?")))
                reject(reason)
                blocked_until_boundary = True
                continue
            if current is not None:
                marker = _SAVEPOINT.fullmatch(raw_statement.strip().rstrip(";").rstrip())
                if marker:
                    operation, quoted, bare = marker.groups()
                    operation = operation.split()[0].upper()
                    name = (quoted.replace("``", "`") if quoted is not None else bare).casefold()
                    if operation == "SAVEPOINT":
                        savepoints.pop(name, None)
                        savepoints[name] = len(current.events)
                        continue
                    if name in savepoints:
                        if operation == "RELEASE":
                            del savepoints[name]
                        else:
                            del current.events[savepoints[name]:]
                            # Creation order breaks ties when two savepoints
                            # were taken without a row event in between.
                            while next(reversed(savepoints)) != name:
                                savepoints.popitem()
                        continue
                reject("statement or savepoint cannot be inverted at position %s" %
                       getattr(ev, "start_pos", "?"))
                blocked_until_boundary = True
            continue
        if code == XID_EVENT:
            if not blocked_until_boundary:
                commit(ev, getattr(ev, "xid", None))
            continue
        if getattr(ev, "is_row_event", lambda: False)():
            if blocked_until_boundary:
                continue
            if current is None:
                begin("orphan:%s" % getattr(ev, "start_pos", "unknown"))
                current.events.append(ev)
                reject("row event lacks an explicit transaction start")
                blocked_until_boundary = True
                continue
            current.events.append(ev)
        elif current is not None and getattr(ev, "type_name", "") in (
                "Xa_prepare", "Transaction_payload"):
            reject("XA prepare or compressed transaction payload is unsupported")
            blocked_until_boundary = True
    if current is not None:
        reject("end of input before a commit marker")
    gtid_counts = Counter(tx.gtid for tx in committed if tx.gtid)
    unique = []
    for tx in committed:
        if gtid_counts[tx.gtid] > 1:
            tx.state = "rejected"
            tx.reason = "duplicate committed GTID"
            rejected.append(tx)
        else:
            unique.append(tx)
    committed = unique
    return {
        "committed": committed,
        "rejected": rejected,
        "stream_warnings": stream_warnings,
        "summary": {
            "committed_transactions": len(committed),
            "rejected_transactions": len(rejected),
            "committed_row_events": sum(
                sum(1 for e in t.events if getattr(e, "is_row_event", lambda: False)())
                for t in committed),
            "rejected_row_events": sum(
                sum(1 for e in t.events if getattr(e, "is_row_event", lambda: False)())
                for t in rejected),
        },
    }


def build_committed_undo(events: Iterable[Any], *, table: str = "",
                         schema: str = "", cols: Optional[Sequence[str]] = None,
                         since_timestamp: Optional[int] = None
                         ) -> Dict[str, Any]:
    """Build transaction-scoped inverse SQL; never emits partial transactions.

    Transactions are undone in reverse commit order; row events inside each
    transaction are reversed by the existing flashback engine. A transaction
    containing unknown-column SKIP output is quarantined as a whole.
    """
    grouped = group_transactions(events)
    statements: List[str] = []
    executable: List[Dict[str, Any]] = []
    rejected = list(grouped["rejected"])
    for tx in reversed(grouped["committed"]):
        if since_timestamp is not None:
            if tx.commit_timestamp is None:
                tx.state = "rejected"
                tx.reason = "commit timestamp unavailable; cannot enforce recovery window"
                rejected.append(tx)
                continue
            if int(tx.commit_timestamp) < int(since_timestamp):
                continue
        # Refuse MINIMAL/partial images: absent columns are None in decoded
        # arrays and must never be mistaken for genuine SQL NULL values.
        image_error = ""
        for ev in tx.events:
            if not getattr(ev, "is_row_event", lambda: False)():
                continue
            rows = getattr(ev, "rows", []) or []
            ncol = len(getattr(ev, "column_types", []) or [])
            if not ncol:
                ncol = max((len(before or after or []) for before, after in rows), default=0)
            if cols is not None and matches_table(ev, table, schema) and len(cols) != ncol:
                image_error = "COLS column count does not match row image"
                break
            names = resolve_names(ev, ncol, cols)
            if not ncol or len(names) != ncol:
                image_error = "column identity is incomplete; provide FULL row metadata or exact COLS"
                break
            if len({name.casefold() for name in names}) != ncol:
                image_error = "duplicate column identity"
                break
            presence = getattr(ev, "row_presence", []) or []
            if presence and len(presence) != len(rows):
                image_error = "row-image presence metadata does not match decoded rows"
                break
            for idx, (before, after) in enumerate(rows):
                if presence:
                    before_bits, after_bits = presence[idx]
                    if ev.kind in ("delete", "update") and (len(before_bits) != ncol or not all(before_bits)):
                        image_error = "partial before image at position %s" % getattr(ev, "start_pos", "?")
                        break
                    if ev.kind in ("insert", "update") and (len(after_bits) != ncol or not all(after_bits)):
                        image_error = "partial after image at position %s" % getattr(ev, "start_pos", "?")
                        break
                else:
                    if ev.kind in ("delete", "update") and len(before or []) != ncol:
                        image_error = "before image width mismatch at position %s" % getattr(ev, "start_pos", "?")
                        break
                    if ev.kind in ("insert", "update") and len(after or []) != ncol:
                        image_error = "after image width mismatch at position %s" % getattr(ev, "start_pos", "?")
                        break
            if image_error:
                break
        if image_error:
            tx.state = "rejected"
            tx.reason = image_error
            rejected.append(tx)
            continue
        body = undo_sql(tx.events, cols=cols, table=table, schema=schema,
                        header=False, single_row=True)
        body = [line for line in body if line.strip()]
        if not body:
            continue
        if any(line.lstrip().startswith("-- SKIP") for line in body):
            tx.state = "rejected"
            tx.reason = "one or more row images lack safe column identity"
            rejected.append(tx)
            continue
        statements.append("-- transaction %s; commit position %s" %
                          (tx.token, tx.commit_pos))
        statements.append("START TRANSACTION;")
        # Strict insert: do not silently suppress duplicate-key conflicts.
        statements.extend(line.replace("INSERT IGNORE INTO", "INSERT INTO", 1)
                          if line.startswith("INSERT IGNORE INTO") else line
                          for line in body)
        statements.append("COMMIT;")
        executable.append({
            "token": tx.token, "xid": tx.xid, "commit_pos": tx.commit_pos,
            "commit_timestamp": tx.commit_timestamp,
            "row_event_count": sum(1 for e in tx.events
                                   if getattr(e, "is_row_event", lambda: False)()),
        })
    return {
        "sql": statements,
        "executable_transactions": executable,
        "stream_warnings": grouped["stream_warnings"],
        "rejected_transactions": [
            {"token": tx.token, "xid": tx.xid, "reason": tx.reason,
             "row_event_count": sum(1 for e in tx.events
                                    if getattr(e, "is_row_event", lambda: False)())}
            for tx in rejected
        ],
        "summary": {
            "committed_transactions_seen": len(grouped["committed"]),
            "executable_transactions": len(executable),
            "rejected_transactions": len(rejected),
        },
        "source_mutation": False,
        "isolated_target_required": True,
        "requires_post_restore_row_validation": True,
    }
