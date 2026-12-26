"""Transaction outcome gating for PostgreSQL-family WAL redo extraction.

The WAL heap parser reconstructs row images, but row records alone do not
prove that their transaction committed. This module admits only XACT commit
records observed in the same verified WAL window. Aborted, prepared, and
unresolved XIDs are explicitly excluded.
"""
from __future__ import annotations

from typing import Any, Dict, Iterable, List, Set, Tuple

XACT_RMGR_ID = 1
XLOG_XACT_COMMIT = 0x00
XLOG_XACT_COMMIT_PREPARED = 0x10
XLOG_XACT_ABORT = 0x20
XLOG_XACT_ABORT_PREPARED = 0x30
XLOG_XACT_ASSIGNMENT = 0x40
XLOG_XACT_PREPARE = 0x50


def transaction_outcomes(records: Iterable[Any]) -> Dict[str, Any]:
    """Return commit/abort outcomes and unresolved XIDs for a WAL window."""
    import struct
    records = list(records)
    committed: Set[int] = set()
    aborted: Set[int] = set()
    prepared: Set[int] = set()
    assignments: List[int] = []
    subxid_to_top: Dict[int, int] = {}
    observed_xids: Set[int] = set()
    for rec in records:
        xid = getattr(rec, "xid", 0)
        if xid:
            observed_xids.add(xid)
        if getattr(rec, "rmid", None) != XACT_RMGR_ID:
            continue
        op = getattr(rec, "op", 0)
        if not xid and op != XLOG_XACT_ASSIGNMENT:
            continue
        if op in (XLOG_XACT_COMMIT, XLOG_XACT_COMMIT_PREPARED):
            committed.add(xid)
        elif op in (XLOG_XACT_ABORT, XLOG_XACT_ABORT_PREPARED):
            aborted.add(xid)
        elif op == XLOG_XACT_PREPARE:
            prepared.add(xid)
        elif op == XLOG_XACT_ASSIGNMENT:
            assignments.append(xid)
            payload = getattr(rec, "main_data", b"") or b""
            if payload[:1] == bytes((255,)) and len(payload) >= 2:
                payload = payload[2:2 + payload[1]]
            elif payload[:1] == bytes((254,)) and len(payload) >= 5:
                n = struct.unpack_from("<I", payload, 1)[0]
                payload = payload[5:5 + n]
            if len(payload) >= 8:
                top_xid, count = struct.unpack_from("<II", payload, 0)
                if top_xid and count <= 65535 and len(payload) == 8 + count * 4:
                    for i in range(count):
                        subxid = struct.unpack_from("<I", payload, 8 + i * 4)[0]
                        if subxid:
                            subxid_to_top[subxid] = top_xid
    conflicts = committed & aborted
    committed -= conflicts
    aborted -= conflicts
    committed |= {sub for sub, top in subxid_to_top.items() if top in committed}
    aborted |= {sub for sub, top in subxid_to_top.items() if top in aborted}
    prepared -= committed | aborted
    unresolved = observed_xids - committed - aborted - prepared
    unresolved |= {sub for sub, top in subxid_to_top.items() if top in unresolved}
    return {
        "committed_xids": sorted(committed),
        "aborted_xids": sorted(aborted),
        "prepared_xids": sorted(prepared),
        "conflicting_xids": sorted(conflicts),
        "assignment_records": len(assignments),
        "assigned_subxids": sorted(subxid_to_top),
        "unresolved_xids": sorted(unresolved),
    }

def collect_committed_ops(records: Iterable[Any], tables: Dict[tuple, Any],
                          *, kes: bool = False, start_lsn: int = 0,
                          end_lsn: int = 0, xid: int = 0
                          ) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """Extract redo operations only for XIDs with a commit record in range."""
    from pgrec.redo import collect_ops

    records = list(records)
    outcomes = transaction_outcomes(records)
    committed = set(outcomes["committed_xids"])
    if xid:
        committed.intersection_update({xid})
    eligible = [r for r in records if getattr(r, "xid", 0) in committed]
    ops = collect_ops(eligible, tables, kes=kes, start_lsn=start_lsn,
                      end_lsn=end_lsn, xid=0)
    outcome = {
        **outcomes,
        "eligible_record_count": len(eligible),
        "redo_operation_count": len(ops),
        "excluded_record_count": len(records) - len(eligible),
        "recovery_scope": "committed_xids_only",
        "source_mutation": False,
        "isolated_target_required": True,
        "requires_post_restore_row_validation": True,
    }
    return ops, outcome
