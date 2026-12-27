"""pgrec.redo: transaction-level WAL redo generation.

Distilled from the capability set of the pg_walex research tool (gitee
developerhonor/pg_walex) and re-implemented on our engine: instead of
only extracting rows, the WAL stream is turned into a transaction-bound
redo script (BEGIN/COMMIT per xid, INSERT/UPDATE/DELETE statements) or a
COPY bulk-load bundle (manifest + table meta + data), with LSN / xid /
table filtering and catalog-driven table resolution.

DELETE reconstruction: a heap DELETE log record carries no tuple bytes -
only the slot number.  The walker keeps a (rnode, blkno, offnum) -> last
seen row map (fed by INSERT / multi_insert / UPDATE records) so DELETE
statements get their WHERE clause from the previously seen row, exactly
the slot-tracking technique pg_walex uses.  When the slot is unknown
(e.g. the insert predates the WAL window) the DELETE is emitted with a
comment instead of a wrong WHERE.
"""
from __future__ import annotations

import json
import os
import struct
from itertools import groupby
from typing import Any, Dict, Iterable, List, Optional

RM_HEAP_ID = 10
RM_HEAP2_ID = 9


class TableSpec:
    """Column layout of one user table, keyed by its rnode."""

    __slots__ = ("rnode", "qname", "columns", "dbname")

    def __init__(self, rnode: tuple, qname: str, columns: List,
                 dbname: str = ""):
        self.rnode = rnode
        self.qname = qname
        self.columns = columns              # pgrec.catalog.Column list
        self.dbname = dbname

    @property
    def col_names(self) -> List[str]:
        return [c.name for c in self.columns]


def table_map_from_catalog(pgdata: str, dboid: int, dbname: str = "",
                           table: str = "") -> Dict[tuple, TableSpec]:
    """Resolve every user table of a database to its rnode + columns."""
    from pgrec.catalog import Catalog
    c = Catalog(pgdata, dboid)
    c.bootstrap()
    out: Dict[tuple, TableSpec] = {}
    for t in c.tables.values():
        if getattr(t, "relkind", "r") not in ("r", "p"):
            continue
        if t.schema in ("pg_catalog", "information_schema", "sys_catalog"):
            continue
        if table:
            spec = table.strip()
            if spec.isdigit():
                if t.oid != int(spec):
                    continue
            elif "%s.%s" % (t.schema, t.name) != spec and t.name != spec:
                continue
        rnode = (0, dboid, t.relfilenode)
        out[rnode] = TableSpec(rnode, t.qname, t.columns, dbname)
    return out


def parse_lsn(s: str) -> Optional[int]:
    """Accept ``0/28009BE8`` or a decimal LSN."""
    s = (s or "").strip()
    if not s:
        return None
    if "/" in s:
        hi, _, lo = s.partition("/")
        try:
            return (int(hi, 16) << 32) | int(lo, 16)
        except ValueError:
            return None
    try:
        return int(s)
    except ValueError:
        return None


def _decode_img(chunk: bytes, leading: int, overflow: bytes = b""):
    """Rebuild a full tuple image from WAL-logged bytes (None on failure)."""
    from pgrec.wal import _rebuild_tuple
    return _rebuild_tuple(leading, chunk, overflow)


def _decode_vals(img: bytes, columns) -> Optional[List]:
    from pgrec.pages import HeapTuple
    from pgrec.recover import RowDecoder
    try:
        return RowDecoder(columns).decode(HeapTuple(img))
    except Exception:
        return None


def _compose_img(body: bytes, natts: int) -> bytes:
    """Synthesize a decodable tuple image around a body: standard 23-byte
    header (zeroed xmin/xmax/cid, ctid, natts infomask2@18, infomask@20,
    hoff=23@22) + body."""
    head = b"\x00" * 18 + struct.pack("<H H B", natts & 0x07FF, 0x0002, 23)
    return head + body


def offnum_hint(main: bytes) -> Optional[int]:
    """New-slot offnum of an UPDATE main (14/16-byte xl_heap_(hot_)update):
    u16 at offset 12 (14B) / 14 (16B)."""
    if len(main) >= 16:
        return struct.unpack_from("<H", main, 14)[0]
    if len(main) >= 14:
        return struct.unpack_from("<H", main, 12)[0]
    return None


def _tuple_body(img: bytes) -> bytes:
    """Body (t_hoff..) of a rebuilt tuple image."""
    if len(img) < 23:
        return b""
    return img[img[22]:]


def _payload_from_fpi(fpi: bytes, offnum: int) -> Optional[bytes]:
    """Return tuple bytes only for the named, geometrically valid heap slot."""
    from pgrec.pages import Page, PageError, LP_NORMAL

    try:
        page = Page(fpi)
    except PageError:
        return None
    if offnum is None or not 1 <= offnum <= len(page.items):
        return None
    offset, length, flags = page.items[offnum - 1]
    if flags != LP_NORMAL or length < 23 or not page.upper <= offset <= page.special - length:
        return None
    return fpi[offset + 18:offset + length]


def _values_from_fpi(fpi: bytes, columns, offnum: int) -> Optional[List]:
    payload = _payload_from_fpi(fpi, offnum)
    image = _decode_img(payload, 18) if payload else None
    return _decode_vals(image, columns) if image is not None else None


def _multi_insert_slots(main, init_page):
    from pgrec.pages import BLOCKSZ, PAGE_HEADER_SZ

    if len(main) < 4:
        return ()
    count, = struct.unpack_from("<H", main, 2)
    if not 0 < count <= (BLOCKSZ - PAGE_HEADER_SZ) // 4:
        return ()
    if init_page:
        return range(1, count + 1) if len(main) == 4 else ()
    if len(main) != 4 + 2 * count:
        return ()
    slots = struct.unpack_from("<%dH" % count, main, 4)
    return slots if all(slots) and len(set(slots)) == count else ()


def _multi_insert_payloads(data, count):
    """Decode only an exact packed batch; support the observed count prefix."""
    starts = (0, 2) if count <= 255 and data.startswith(bytes([255, count])) else (0,)
    matches = []
    for pos in starts:
        batch = []
        for _ in range(count):
            pos = (pos + 1) & ~1
            if pos + 7 > len(data):
                break
            length, = struct.unpack_from("<H", data, pos)
            end = pos + 7 + length
            if end > len(data):
                break
            batch.append(data[pos + 2:end])
            pos = end
        if len(batch) == count and pos == len(data):
            matches.append(batch)
    return matches[0] if len(matches) == 1 else None


def _decode_update_new(blk_data: bytes, main: bytes, old_payload: bytes,
                       natts: int) -> Optional[bytes]:
    """Rebuild the new tuple payload of a PG14+ UPDATE (prefix/suffix
    compression), pg_walex pwe_reconstruct_update semantics.

    ``old_payload`` = the old tuple in payload convention (tuple[18:]:
    [im2 u16][infm u16][hoff u8][t_bits..][body]) as tracked by the slot
    map.  Block data = [prefix_len u16 (flags 0x20)][suffix_len u16
    (flags 0x40)][im2 u16][infm u16][hoff u8][head extras][middle].

    Returns the merged payload (tuple[18:] of the new row) or None.
    """
    if len(main) < 8 or not old_payload or len(old_payload) < 5:
        return None
    mo = 2 if len(main) >= 16 else 0      # 16B mains carry 2 lead bytes
    u16 = lambda b, o: struct.unpack_from("<H", b, o)[0]
    flags = main[mo + 7] if len(main) >= mo + 8 else 0
    p = 0
    prefix = suffix = 0
    if flags & 0x20:
        if len(blk_data) < 2:
            return None
        prefix = u16(blk_data, p)
        p += 2
    if flags & 0x40:
        if p + 2 > len(blk_data):
            return None
        suffix = u16(blk_data, p)
        p += 2
    rem = len(blk_data) - p
    if rem < 5:
        return None
    hoff = blk_data[p + 4]
    if hoff < 23:
        return None
    headlen = hoff - 23                   # t_bits etc between header and body
    frag = p + 5
    if frag + headlen > len(blk_data):
        return None
    fragen = rem - 5
    old_hoff = old_payload[4]
    if old_hoff < 23:
        return None
    old_data_off = 5 + (old_hoff - 23)
    old_data_len = len(old_payload) - old_data_off \
        if len(old_payload) > old_data_off else 0
    if old_data_off > len(old_payload) or prefix + suffix > old_data_len:
        return None
    return blk_data[p:p + 5] + blk_data[frag:frag + headlen] + \
        old_payload[old_data_off:old_data_off + prefix] + \
        blk_data[frag + headlen:frag + headlen + (fragen - headlen)] + \
        (old_payload[len(old_payload) - suffix:] if suffix else b"")


def collect_ops(records: List, tables: Dict[tuple, TableSpec],
                kes: bool = False, start_lsn: int = 0, end_lsn: int = 0,
                xid: int = 0) -> List[Dict[str, Any]]:
    """Turn parsed WAL records into redo ops for the given tables.

    Ops: {"lsn","xid","rnode","qname","op","values"}.  Records of tables
    without a spec are ignored; ``--cols`` callers should build a one-entry
    ``tables`` map instead.
    """
    from pgrec.wal import RM_HEAP_ID_KES, RM_HEAP2_ID_KES

    heap_id = RM_HEAP_ID_KES if kes else RM_HEAP_ID
    heap2_id = RM_HEAP2_ID_KES if kes else RM_HEAP2_ID
    page_rows: Dict[tuple, dict] = {}  # (rnode, blkno) -> slot -> (values, payload)
    ops: List[Dict[str, Any]] = []

    def resolve(rnode):
        # WAL block refs carry the default-tablespace oid (1663) while the
        # catalog keys on 0 - accept either spelling
        if rnode in tables:
            return rnode
        if rnode[0] not in (0, 1663):
            return None
        alt = (0, rnode[1], rnode[2]) if rnode[0] == 1663 else \
            (1663, rnode[1], rnode[2])
        return alt if alt in tables else None

    def emit(rec, rnode, op, values):
        spec = tables[rnode]
        if values is not None and not isinstance(values, dict):
            values = dict(zip(spec.col_names, values))
        ops.append({"lsn": rec.lsn, "xid": rec.xid, "rnode": rnode,
                    "qname": spec.qname, "op": op, "values": values})

    for rec in records:
        if rec.lsn < start_lsn or (end_lsn and rec.lsn > end_lsn):
            continue
        if xid and rec.xid != xid:
            continue
        base_op = rec.op & 0x70
        init_page = bool(rec.op & 0x80)
        if rec.rmid != heap_id and (rec.rmid != heap2_id or base_op != 0x50):
            continue
        blk = next((b for b in rec.blocks if b.get("id") == 0 and b.get("fork") == 0), None)
        if blk is None or not blk.get("rnode"):
            continue
        rnode = resolve(blk["rnode"])
        if rnode is None:
            continue
        blkno = blk.get("blkno", 0)
        main = rec.main_data or b""
        page_key = (rnode, blkno)
        if init_page:
            page_rows.pop(page_key, None)
        slot_rows = page_rows.setdefault(page_key, {})
        if rec.rmid == heap_id:
            if base_op in (0x00, 0x20, 0x30, 0x40):   # insert / update / HOT update
                payload = blk.get("data") or b""
                offnum = struct.unpack_from("<H", main, 0)[0] \
                    if (base_op == 0x00 and len(main) >= 2) else 0
                spec = tables[rnode]
                if base_op == 0x00:
                    if not payload and blk.get("fpi"):
                        payload = _payload_from_fpi(blk["fpi"], offnum)
                    img = _decode_img(payload, 18) if payload and offnum else None
                    values = _decode_vals(img, spec.columns) if img is not None else None
                    slot_rows.pop(offnum, None)
                    if values is not None:
                        slot_rows[offnum] = (values, payload)
                    emit(rec, rnode, "INSERT", values)
                else:
                    # PG16 UPDATE: main = 14..16B xl_heap_(hot_)update
                    # {old_xmax u32, old_offnum u16@4(6), old_infobits,
                    #  old_flags, [pad], new_offnum u16@12(14)}
                    mo = 2 if len(main) >= 16 else 0
                    old_off = struct.unpack_from("<H", main, mo + 4)[0] \
                        if len(main) >= mo + 6 else 0
                    old_ref = next((b for b in rec.blocks if b.get("id") == 1), blk)
                    old = None
                    if (old_ref.get("fork") == 0 and old_ref.get("rnode")
                            and resolve(old_ref["rnode"]) == rnode):
                        old_slots = page_rows.get((rnode, old_ref.get("blkno", 0)), {})
                        old = old_slots.get(old_off)
                    values = None
                    merged = None
                    if old is not None and payload:
                        merged = _decode_update_new(payload, main, old[1],
                                                    len(spec.columns))
                        if merged is not None:
                            img = _decode_img(merged, 18)
                            if img is not None:
                                values = _decode_vals(img, spec.columns)
                    new_off = offnum_hint(main)
                    if values is None and blk.get("fpi"):
                        # PG15+: with a full-page image the new tuple bytes
                        # are omitted as redundant - the FPI (taken after
                        # the modification) still carries the new row
                        merged = _payload_from_fpi(blk["fpi"], new_off)
                        img = _decode_img(merged, 18) if merged else None
                        values = _decode_vals(img, spec.columns) if img is not None else None
                    if values is not None and not isinstance(values, dict):
                        values = dict(zip(spec.col_names, values))
                    # the WHERE clause must locate the OLD row - the new
                    # values identify nothing (score already changed)
                    where = old[0] if old is not None else None
                    if where is not None and not isinstance(where, dict):
                        where = dict(zip(spec.col_names, where))
                    op = {"lsn": rec.lsn, "xid": rec.xid, "rnode": rnode,
                          "qname": spec.qname, "op": "UPDATE",
                          "values": values, "where": where}
                    ops.append(op)
                    if new_off:
                        slot_rows.pop(new_off, None)
                        if values is not None:
                            slot_rows[new_off] = (values, merged)
            elif base_op == 0x10:                  # delete: no tuple bytes
                mo = 4 if len(main) >= 8 else 0    # PG16: 8B, offnum@4
                offnum = struct.unpack_from("<H", main, mo)[0] \
                    if len(main) >= mo + 2 else None
                old = slot_rows.pop(offnum, None)
                emit(rec, rnode, "DELETE", old[0] if old else None)
        else:
            slots = _multi_insert_slots(main, init_page)
            if not slots:
                slot_rows.clear()
                emit(rec, rnode, "INSERT", None)
                continue
            for slot in slots:
                slot_rows.pop(slot, None)
            if blk.get("has_data"):
                payloads = _multi_insert_payloads(blk["data"], len(slots))
            elif blk.get("fpi"):
                payloads = [_payload_from_fpi(blk["fpi"], slot) for slot in slots]
            else:
                payloads = None
            if payloads is None:
                emit(rec, rnode, "INSERT", None)
                continue
            for slot, payload in zip(slots, payloads):
                image = _decode_img(payload, 18) if payload else None
                values = _decode_vals(image, tables[rnode].columns) if image is not None else None
                if values is not None:
                    slot_rows[slot] = (values, payload)
                emit(rec, rnode, "INSERT", values)
    return ops


def sql_literal(v: Any) -> str:
    if v is None:
        return "NULL"
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, str):
        return "'%s'" % v.replace("'", "''")
    if isinstance(v, (bytes, bytearray)):
        return "'\\x%s'::bytea" % v.hex()
    if isinstance(v, float):
        return repr(v)
    return str(v)


def _transaction_groups(ops):
    grouped = {}
    for op in ops:
        grouped.setdefault(op.get("xid"), []).append(op)
    return grouped


def incomplete_redo_xids(ops):
    return {op.get("xid") for op in ops
            if (op.get("quarantine_reason") or not op.get("values")
                or (op["op"] == "UPDATE" and not op.get("where")))}


def _quarantine_note(xid, ops):
    reason = next((op["quarantine_reason"] for op in ops if op.get("quarantine_reason")),
                  "incomplete row images")
    return "-- QUARANTINED xid=%s: %s" % (xid, reason)


def write_sql_redo(path: str, ops: List[Dict[str, Any]],
                   dbname: str = "", tables: Optional[Dict] = None, *,
                   exclusive: bool = False) -> int:
    """Write one atomic SQL transaction per XID, even when WAL records interleave."""
    grouped = _transaction_groups(ops)
    incomplete = incomplete_redo_xids(ops)
    with open(path, "x" if exclusive else "w", encoding="utf-8") as fh:
        if dbname:
            fh.write("\\connect %s\n" % dbname)
        n = 0
        for xid, tx_ops in grouped.items():
            if xid in incomplete:
                fh.write(_quarantine_note(xid, tx_ops) + "\n")
                continue
            fh.write("-- xid=%s lsn=0x%x..0x%x\n" %
                     (xid, min(o["lsn"] for o in tx_ops),
                      max(o["lsn"] for o in tx_ops)))
            fh.write("BEGIN;\n")
            for op in tx_ops:
                qname = op["qname"]
                if op["op"] == "DELETE":
                    conds = " AND ".join(
                        "%s IS NOT DISTINCT FROM %s" % (c, sql_literal(v))
                        for c, v in op["values"].items())
                    fh.write("DELETE FROM %s WHERE %s;\n" % (qname, conds))
                elif op["op"] == "UPDATE":
                    sets = ", ".join("%s = %s" % (c, sql_literal(v))
                                     for c, v in op["values"].items())
                    conds = " AND ".join(
                        "%s IS NOT DISTINCT FROM %s" % (c, sql_literal(v))
                        for c, v in op["where"].items())
                    fh.write("UPDATE %s SET %s WHERE %s;\n" % (qname, sets, conds))
                else:
                    cols = ", ".join(op["values"].keys())
                    vals = ", ".join(sql_literal(v) for v in op["values"].values())
                    fh.write("INSERT INTO %s (%s) VALUES (%s);\n" % (qname, cols, vals))
                n += 1
            fh.write("COMMIT;\n\n")
    return n

def _copy_cell(v: Any) -> str:
    if v is None:
        return "\\N"
    if isinstance(v, (bytes, bytearray)):
        v = "\\x" + v.hex()
    return str(v).replace("\\", "\\\\").replace("\t", "\\t").replace("\n", "\\n").replace("\r", "\\r")


def write_copy_bundle(outdir: str, ops: List[Dict[str, Any]],
                      tables: Dict[tuple, TableSpec], dbname: str = "", *, exclusive=False) -> str:
    """COPY bulk-load bundle: manifest.txt + <table>.meta.sql +
    <table>.data.sql (pg_walex --tocopy equivalent)."""
    os.makedirs(outdir, exist_ok=not exclusive)
    mode = "x" if exclusive else "w"
    incomplete = incomplete_redo_xids(ops)
    specs = {spec.qname: spec for spec in tables.values()}
    manifest = ["-- pgrec COPY bundle. Run psql -f manifest.txt from this directory.",
                "\\set ON_ERROR_STOP on"]
    if dbname:
        manifest.append("\\connect %s" % dbname)
    created = set()
    for number, (xid, tx) in enumerate(_transaction_groups(ops).items(), 1):
        if xid in incomplete:
            manifest.append(_quarantine_note(xid, tx))
            continue
        for qname in dict.fromkeys(op["qname"] for op in tx):
            if qname in specs and qname not in created:
                cols_def = ",\n  ".join("%s %s" % (c.name, c.sql_type()) for c in specs[qname].columns)
                manifest.append("CREATE TABLE IF NOT EXISTS %s (\n  %s\n);" % (qname, cols_def))
                created.add(qname)
        if any(op["op"] != "INSERT" for op in tx):
            name = "tx-%d.sql" % number
            write_sql_redo(os.path.join(outdir, name), tx, exclusive=exclusive)
            manifest.append("\\i '%s'" % name)
            continue
        manifest.append("BEGIN;")
        for run, (qname, group) in enumerate(groupby(tx, key=lambda op: op["qname"]), 1):
            name = "tx-%d-%d.data" % (number, run)
            rows = iter(group)
            first = next(rows)["values"]
            cols = list(first)
            manifest.append("\\copy %s (%s) FROM '%s';" % (qname, ", ".join(cols), name))
            with open(os.path.join(outdir, name), mode, encoding="utf-8", newline="") as fh:
                fh.write("\t".join(_copy_cell(first[c]) for c in cols) + "\n")
                for item in rows:
                    fh.write("\t".join(_copy_cell(item["values"][c]) for c in cols) + "\n")
        manifest.append("COMMIT;")
    manifest.append("-- pgrec: end of COPY output")
    with open(os.path.join(outdir, "manifest.txt"), mode,
              encoding="utf-8") as fh:
        fh.write("\n".join(manifest) + "\n")
    return outdir


def dump_records_json(path: str, records: Iterable, *, exclusive=False) -> None:
    """Per-record JSON dump (rmgr/info ids + block refs), audit-grade."""
    with open(path, "x" if exclusive else "w", encoding="utf-8") as fh:
        for rec in records:
            fh.write(json.dumps({
                "lsn": "0/%x" % rec.lsn, "xid": rec.xid,
                "rmgr_id": rec.rmid, "info": "0x%02x" % rec.info,
                "blocks": [{"id": b.get("id"),
                            "rnode": list(b["rnode"])
                            if b.get("rnode") else None,
                            "blkno": b.get("blkno"),
                            "fork": b.get("fork"),
                            "data_len": len(b.get("data") or b""),
                            "has_image": bool(b.get("fpi"))}
                           for b in rec.blocks],
            }, ensure_ascii=False) + "\n")
