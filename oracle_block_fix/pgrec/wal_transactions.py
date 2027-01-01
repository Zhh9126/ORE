"""Transaction outcome gating for PostgreSQL-family WAL redo extraction."""
from __future__ import annotations

import struct
from typing import Any, Dict, Iterable, List, Tuple

XACT_RMGR_ID = 1
XLOG_XACT_COMMIT = 0x00
XLOG_XACT_PREPARE = 0x10
XLOG_XACT_ABORT = 0x20
XLOG_XACT_COMMIT_PREPARED = 0x30
XLOG_XACT_ABORT_PREPARED = 0x40
XLOG_XACT_ASSIGNMENT = 0x50
_XACT_HAS_INFO = 0x80
_XACT_OPMASK = 0x70
_HAS_DBINFO, _HAS_SUBXACTS, _HAS_RELATIONS, _HAS_INVALS = (1, 2, 4, 8)
_HAS_TWOPHASE, _HAS_ORIGIN, _HAS_GID = (16, 32, 128)
_KNOWN_XINFO = 0xE00000FF


def _main_payload(raw: bytes) -> bytes:
    """Unwrap the raw non-heap record as stored by WalReader."""
    pos = 0
    seen = set()
    while pos < len(raw) and raw[pos] in (252, 253):
        kind = raw[pos]
        if kind in seen:
            raise ValueError("duplicate XACT record header")
        seen.add(kind)
        pos += 5 if kind == 252 else 3  # Top XID (uint32) / origin ID (uint16)
    if pos < len(raw) and raw[pos] == 255:
        size = raw[pos+1]
        pos += 2
    elif pos < len(raw) and raw[pos] == 254:
        size, = struct.unpack_from("<I", raw, pos+1)
        pos += 5
    else:
        raise ValueError("missing XACT main data header")
    if not size or pos+size != len(raw):
        raise ValueError("incorrect XACT main data size")
    return raw[pos:]


def _array_end(payload: bytes, offset: int, item_size: int) -> int:
    count, = struct.unpack_from("<i", payload, offset)
    end = offset + 4 + count*item_size
    if count < 0 or end > len(payload):
        raise ValueError("invalid XACT array length")
    return end


def _xids(payload: bytes, start: int, end: int) -> set[int]:
    values = {xid for xid, in struct.iter_unpack("<I", payload[start:end])}
    if any(xid < 3 for xid in values) or len(values)*4 != end-start:
        raise ValueError("invalid subtransaction XIDs")
    return values


def _finish_record(payload: bytes, info: int, xid: int) -> tuple[int, set[int]]:
    code = info & _XACT_OPMASK
    flags = struct.unpack_from("<I", payload, 8)[0] if info & _XACT_HAS_INFO else 0
    if flags & ~_KNOWN_XINFO:
        raise ValueError("unsupported XACT optional layout")
    offset = 12 if info & _XACT_HAS_INFO else 8
    if flags & _HAS_DBINFO:
        offset += 8
    children = set()
    if flags & _HAS_SUBXACTS:
        end = _array_end(payload, offset, 4)
        children = _xids(payload, offset+4, end)
        offset = end
    for flag, width in ((_HAS_RELATIONS, 12), (_HAS_INVALS, 16)):
        if flags & flag:
            if flag == _HAS_INVALS and code in (XLOG_XACT_ABORT, XLOG_XACT_ABORT_PREPARED):
                raise ValueError("invalidations in abort record")
            offset = _array_end(payload, offset, width)
    two_phase = code in (XLOG_XACT_COMMIT_PREPARED, XLOG_XACT_ABORT_PREPARED)
    if two_phase != bool(flags & _HAS_TWOPHASE) or (flags & _HAS_GID and not two_phase):
        raise ValueError("XACT opcode and two-phase payload disagree")
    if two_phase:
        xid, = struct.unpack_from("<I", payload, offset)
        offset += 4
        if flags & _HAS_GID:
            offset = payload.index(0, offset) + 1
    if flags & _HAS_ORIGIN:
        offset += 16
    if offset != len(payload) or xid < 3 or xid in children:
        raise ValueError("invalid XACT end record")
    return xid, children


def transaction_outcomes(records: Iterable[Any], *, end_lsn: int = 0) -> Dict[str, Any]:
    """Track final outcomes, separating assignment from commit evidence."""
    confirmations: Dict[int, Tuple[int, set[int]]] = {}
    aborted: set[int] = set()
    prepared: set[int] = set()
    ordinary_finishes: set[int] = set()
    prepared_finishes: set[int] = set()
    conflicts: set[int] = set()
    assignments: Dict[int, int] = {}
    assignment_records = 0
    observed: set[int] = set()
    malformed = []
    for rec in records:
        if end_lsn and getattr(rec, "end_lsn", rec.lsn) > end_lsn:
            continue
        if rec.xid:
            observed.add(rec.xid)
        if rec.rmid != XACT_RMGR_ID:
            continue
        code = rec.info & _XACT_OPMASK
        if code not in (XLOG_XACT_COMMIT, XLOG_XACT_ABORT, XLOG_XACT_PREPARE,
                        XLOG_XACT_COMMIT_PREPARED, XLOG_XACT_ABORT_PREPARED,
                        XLOG_XACT_ASSIGNMENT):
            continue
        try:
            payload = _main_payload(rec.main_data)
            if code == XLOG_XACT_ASSIGNMENT:
                parent, = struct.unpack_from("<I", payload)
                end = _array_end(payload, 4, 4)
                children = _xids(payload, 8, end)
                if parent < 3 or parent in children or end != len(payload):
                    raise ValueError("invalid XACT assignment")
                for child in children:
                    if assignments.setdefault(child, parent) != parent:
                        conflicts.add(child)
                assignment_records += 1
            elif code == XLOG_XACT_PREPARE:
                magic, size, xid = struct.unpack_from("<III", payload)
                if (magic != 0x57F94534 or size != len(payload)+4
                        or xid < 3 or (rec.xid and rec.xid != xid)):
                    raise ValueError("invalid XACT prepare record")
                if xid in prepared or xid in prepared_finishes:
                    conflicts.add(xid)
                prepared.add(xid)
            else:
                xid, children = _finish_record(payload, rec.info, rec.xid)
                if code in (XLOG_XACT_COMMIT, XLOG_XACT_ABORT):
                    ordinary_finishes.add(xid)
                else:
                    prepared_finishes.add(xid)
                if code in (XLOG_XACT_COMMIT, XLOG_XACT_COMMIT_PREPARED):
                    if xid in confirmations:
                        conflicts.add(xid)
                    confirmations[xid] = (rec.lsn, children)
                else:
                    aborted.update(children)
                    aborted.add(xid)
        except (ValueError, IndexError, struct.error):
            malformed.append(rec.lsn)
            if rec.xid:
                conflicts.add(rec.xid)

    conflicts.update(ordinary_finishes & (prepared | prepared_finishes))
    owners: Dict[int, int] = {}
    for root, (_, children) in confirmations.items():
        for xid in {root, *children}:
            other = owners.setdefault(xid, root)
            if (xid in aborted or other != root or
                    (xid in assignments and assignments[xid] != root)):
                conflicts.update((xid, root, other))
    conflicts.update(owners[xid] for xid in tuple(conflicts) if xid in owners)
    owners = {xid: root for xid, root in owners.items()
              if xid not in conflicts and root not in conflicts}
    committed = set(owners)
    aborted -= conflicts
    prepared -= committed | aborted | conflicts
    unresolved = (observed | assignments.keys()) - committed - aborted - prepared
    return {
        "committed_xids": sorted(committed),
        "aborted_xids": sorted(aborted),
        "prepared_xids": sorted(prepared),
        "conflicting_xids": sorted(conflicts),
        "assignment_records": assignment_records,
        "assigned_subxids": sorted(assignments),
        "unresolved_xids": sorted(unresolved),
        "malformed_xact_lsns": malformed,
        "commit_owners": owners,
        "commit_lsns": {root: confirmations[root][0] for root in confirmations if root in owners},
    }


def collect_committed_ops(records: Iterable[Any], tables: Dict[tuple, Any],
                          *, kes: bool = False, start_lsn: int = 0,
                          end_lsn: int = 0, xid: int = 0, kes_version_sink=None
                          ) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """Decode rows in WAL order, then export each transaction in commit order."""
    from pgrec.redo import RM_HEAP_ID, RM_HEAP2_ID, collect_ops

    records = list(records)
    outcomes = transaction_outcomes(records, end_lsn=end_lsn)
    owners = outcomes["commit_owners"]
    commits = outcomes["commit_lsns"]
    eligible = [r for r in records if r.xid in owners and r.lsn < commits[owners[r.xid]]]
    if kes:
        eligible.sort(key=lambda r: r.lsn)
    heap_managers = (13, 12) if kes else (RM_HEAP_ID, RM_HEAP2_ID)
    after_commit = {owners[r.xid] for r in records
                    if r.rmid in heap_managers and r.xid in owners
                    and r.lsn > commits[owners[r.xid]] and (not end_lsn or getattr(r, "end_lsn", r.lsn) <= end_lsn)}
    # Keep suspect owners for reporting, but never borrow their TOAST
    # versions for a later, otherwise valid transaction.
    history_commits = {root: lsn for root, lsn in commits.items() if root not in after_commit}
    ops = collect_ops(eligible, tables, kes=kes, end_lsn=end_lsn, committed_owners=owners,
                      commit_lsns=history_commits, kes_version_sink=kes_version_sink)
    selected_root = owners.get(xid) if xid else None
    before_range = {owners[op["xid"]] for op in ops if op["lsn"] < start_lsn}
    selected = []
    for op in ops:
        row_xid = op["xid"]
        root = owners[row_xid]
        if op["lsn"] < start_lsn or (xid and root != selected_root):
            continue
        op["source_xid"] = row_xid
        op["xid"] = root
        if root in before_range:
            op["quarantine_reason"] = "transaction crosses the start LSN"
        elif root in after_commit:
            op["quarantine_reason"] = "heap record follows its transaction commit"
        selected.append(op)
    selected.sort(key=lambda op: commits[op["xid"]])
    eligible_count = sum(start_lsn <= r.lsn and (not xid or owners[r.xid] == selected_root)
                         for r in eligible)
    outcome = {
        **outcomes,
        "eligible_record_count": eligible_count,
        "redo_operation_count": len(selected),
        "excluded_record_count": len(records) - eligible_count,
        "recovery_scope": "committed_xids_only",
        "source_mutation": False,
        "isolated_target_required": True,
        "requires_post_restore_row_validation": True,
    }
    return selected, outcome
