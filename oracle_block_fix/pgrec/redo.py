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
HEAP_TRUNCATE = 0x30
HEAP_CONFIRM = 0x50
INSERT_SPECULATIVE = 1 << 2
DELETE_OLD_TUPLE = 1 << 1
DELETE_SPECULATIVE_ABORT = 1 << 3
UPDATE_OLD_TUPLE = 1 << 2
UPDATE_OLD_KEY = 1 << 3


class TableSpec:
    """Column layout of one user table, keyed by its rnode."""

    __slots__ = ("rnode", "qname", "columns", "dbname", "history_path", "toast_path", "toast_oid", "_toast", "toast_node", "_wal", "_scope", "_version")

    def __init__(self, rnode: tuple, qname: str, columns: List,
                 dbname: str = "", *, toast_path=None, toast_oid=0, toast_node=None):
        self.rnode = rnode
        self.qname = qname
        self.columns = columns              # pgrec.catalog.Column list
        self.dbname = dbname
        self.history_path = None
        self.toast_path = toast_path
        self.toast_oid = toast_oid
        self._toast = None
        self.toast_node = toast_node
        self._wal = self._scope = self._version = None

    def fetch(self, raw_size, stored, value_id, relation):
        """Load only the catalog-bound snapshot, on first external WAL datum."""
        from pgrec.recover import ToastStore
        from pgrec.types import DecodeError
        if not relation or relation != self.toast_oid:
            raise DecodeError("unresolved WAL TOAST relation")
        if self._version is not None:
            key = (self.history_path or self.toast_path, self.toast_oid)
            if key not in self._wal.history:
                self._wal.history[key] = ToastStore(*key, history=True)
            self._toast = self._wal.history[key]
        if self._toast is None:
            self._toast = ToastStore(self.toast_path, self.toast_oid)
        chunks = None
        if self._wal and self._scope:
            if self._scope in self._wal.invalid:
                raise DecodeError("ambiguous WAL TOAST chunks")
            chunks = self._wal.parts.get((self._scope, value_id))
        return self._toast.fetch(raw_size, stored, value_id, relation, wal_chunks=chunks, version=self._version)

    @property
    def col_names(self) -> List[str]:
        return [c.name for c in self.columns]


def table_map_from_catalog(pgdata: str, dboid: int, dbname: str = "",
                           table: str = "") -> Dict[tuple, TableSpec]:
    """Resolve every user table of a database to its rnode + columns."""
    from pgrec.catalog import Catalog, toast_file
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
        toast = c.tables.get(t.toast_oid)
        path = (toast_file(c, pgdata, dboid, t) if toast and toast.relkind == "t"
                and toast.relfilenode > 0 else None)
        out[rnode] = TableSpec(rnode, t.qname, t.columns, dbname,
                               toast_path=path, toast_oid=t.toast_oid,
                               toast_node=(0, dboid, toast.relfilenode)
                               if toast and toast.relkind == "t" and toast.relfilenode else None)
    return out


def parse_lsn(s: str) -> Optional[int]:
    """Accept ``0/28009BE8`` or a decimal LSN."""
    s = (s or "").strip()
    if not s:
        return None
    if "/" in s:
        if s.count("/") != 1:
            return None
        hi, lo = s.split("/", 1)
        hexdigits = "0123456789abcdefABCDEF"
        if (not hi or not lo or any(ch not in hexdigits for ch in hi + lo)
                or len(hi) > 8 or len(lo) > 8):
            return None
        high, low = int(hi, 16), int(lo, 16)
        return (high << 32) | low
    if not s or any(ch < "0" or ch > "9" for ch in s):
        return None
    try:
        value = int(s, 10)
    except ValueError:
        return None
    return value if value <= 0xFFFFFFFFFFFFFFFF else None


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


def _update_header_offset(main: bytes) -> int:
    # Keep the observed 16-byte variant. Native WAL carrying a replica
    # image appends bytes after its 14-byte header.
    if len(main) == 16 and not main[7] & (UPDATE_OLD_TUPLE | UPDATE_OLD_KEY):
        return 2
    return 0


def offnum_hint(main: bytes) -> Optional[int]:
    pos = _update_header_offset(main) + 12
    return struct.unpack_from("<H", main, pos)[0] if len(main) >= pos+2 else None


def _logged_old_tuple(raw, columns, loader=None):
    """Read a WAL replica-identity FULL tuple, requiring its exact layout."""
    from pgrec.pages import HeapTuple
    from pgrec.recover import RowDecoder
    from pgrec.types import DecodeError

    image = _decode_img(raw, 18)
    if image is None:
        return None
    try:
        tup = HeapTuple(image)
        if tup.natts != len(columns):
            return None
        return RowDecoder(columns, toast_loader=loader).decode(tup, strict_inline=True), raw, True
    except (DecodeError, ValueError, OverflowError, struct.error):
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


def _kes_old_image(block, slot, xid, successor, spec, creator=None):
    """Extract a superseded tuple from a post-change KES security page."""
    from pgrec.pages import (BLOCKSZ, HEAP_HASEXTERNAL, HeapTuple, LP_NORMAL,
                             Page, PageError)
    raw = block.get("fpi")
    if not raw or len(raw) != BLOCKSZ or not slot or xid < 3:
        return None
    try:
        page = Page(raw)
    except PageError:
        return None
    if not page.shift or page.slot_issues or not 1 <= slot <= len(page.items):
        return None
    start, length, flag = page.items[slot-1]
    if flag != LP_NORMAL or length < 23 or not page.upper <= start <= page.special-length:
        return None
    for i, (pos, size, state) in enumerate(page.items, 1):
        if i != slot and state and pos < start+length and start < pos+size:
            return None
    tup = HeapTuple(raw[start:start+length])
    if (creator is not None and tup.xmin != creator):
        return None
    if (not tup.deleted or tup.xmax != xid
            or (tup.ctid_block, tup.ctid_off) != successor):
        return None
    loader = spec
    if spec._wal and spec._scope and tup.xmin != xid and tup.infomask & HEAP_HASEXTERNAL:
        # A DELETE/UPDATE image belongs to the creator, not the modifier.
        # Never use the modifier's chunks just because the value ID matches.
        import copy
        loader = copy.copy(spec)
        loader._scope = None
        loader._version = (tup.xmin, xid)
        owner = spec._wal.owners.get(tup.xmin)
        if owner is None or (owner != spec._scope[0] and
                             spec._wal.commits.get(owner, 2**64) >= spec._wal.lsn):
            return None
        loader._scope = (owner, spec._scope[1])
    decoded = _logged_old_tuple(tup.raw[18:], spec.columns, loader)
    return (*decoded, tup.xmin) if decoded is not None else None


def _valid_tuple_ranges(page):
    from pgrec.pages import LP_NORMAL
    end = page.upper
    for start, length, flag in sorted(page.items):
        if flag != LP_NORMAL:
            continue
        if start < end or length < 23 or start + length > page.special:
            return False
        end = start + length
    return True


def _insert_payloads(block, slots, xid, kes):
    """Decode a post-insert security page once, in WAL offset order."""
    from pgrec.pages import (BLOCKSZ, HEAP_XMIN_INVALID,
                             HeapTuple, LP_NORMAL, Page, PageError)
    raw = block.get("fpi")
    if not raw or len(raw) != BLOCKSZ or xid < 3 or "blkno" not in block:
        return None
    try:
        page = Page(raw)
    except PageError:
        return None
    if bool(page.shift) != kes or page.slot_issues:
        return None
    if not _valid_tuple_ranges(page):
        return None
    rows = []
    for slot in slots:
        if not 1 <= slot <= len(page.items):
            return None
        start, length, flag = page.items[slot-1]
        if flag != LP_NORMAL:
            return None
        tup = HeapTuple(raw[start:start+length])
        if (tup.xmin != xid or tup.xmax or tup.infomask & HEAP_XMIN_INVALID
                or (tup.ctid_block, tup.ctid_off) != (block["blkno"], slot)):
            return None
        rows.append(tup.raw[18:])
    return rows


def _kes_insert_images(block, slots, xid, spec):
    payloads = _insert_payloads(block, slots, xid, True)
    if not payloads:
        return None
    rows = []
    for payload in payloads:
        decoded = _logged_old_tuple(payload, spec.columns, spec)
        if decoded is None:
            return None
        rows.append(decoded)
    return rows


def _kes_history(block, slot, xid, successor, spec, cached):
    """An available page must corroborate, never silently override, prior WAL."""
    if not block.get("fpi"):
        return cached
    creator = cached[4] if cached and len(cached) > 4 else None
    image = _kes_old_image(block, slot, xid, successor, spec, creator)
    if image is None:
        return None
    if cached:
        # xmax and hint bits change when the predecessor is superseded.
        # Compare the NULL bitmap, alignment and field bytes, not those bits.
        if image[1][4:] != cached[1][4:]:
            return None
    return image


def _kes_successor(block, slot, xid, spec, flags, old):
    if not slot:
        return None
    logged = None
    if block.get("data") or block.get("has_data"):
        raw = _decode_update_new(block.get("data") or b"", flags, old[1] if old else b"")
        logged = _logged_old_tuple(raw, spec.columns, spec) if raw else None
        if not logged:
            return None
    if not block.get("fpi"):
        return logged
    rows = _kes_insert_images(block, [slot], xid, spec)
    if not rows or (logged and rows[0][1] != logged[1]):
        return None
    return rows[0]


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


def multi_insert_images(rec, *, kes=False):
    """Return a complete physical batch in WAL order, without inferring commit."""
    from pgrec.wal import RM_HEAP2_ID, RM_HEAP2_ID_KES
    if rec.rmid != (RM_HEAP2_ID_KES if kes else RM_HEAP2_ID) or rec.op & 0x70 != 0x50:
        return []
    blocks = [b for b in rec.blocks if b.get("id") == 0]
    if len(blocks) != 1 or blocks[0].get("fork") != 0:
        return []
    block = blocks[0]
    slots = _multi_insert_slots(rec.main_data or b"", rec.op & 0x80)
    if not slots or max(slots) > (8192-24)//4:
        return []
    packed = block.get("has_data") or block.get("data")
    payloads = None
    if packed:
        payloads = _multi_insert_payloads(block.get("data") or b"", len(slots))
        if not payloads:
            return []
    if block.get("fpi"):
        page = _insert_payloads(block, slots, rec.xid, kes)
        if not page or (payloads and payloads != page):
            return []
        payloads = page
    if not payloads:
        return []
    images = [_decode_img(payload, 18) for payload in payloads]
    return list(zip(slots, images)) if all(images) else []


def _decode_update_new(blk_data: bytes, flags: int, old_payload: bytes) -> Optional[bytes]:
    """Rebuild the new tuple payload of a PG14+ UPDATE (prefix/suffix
    compression), pg_walex pwe_reconstruct_update semantics.

    ``old_payload`` = the old tuple in payload convention (tuple[18:]:
    [im2 u16][infm u16][hoff u8][t_bits..][body]) as tracked by the slot
    map.  Block data = [prefix_len u16 (flags 0x20)][suffix_len u16
    (flags 0x40)][im2 u16][infm u16][hoff u8][head extras][middle].

    Returns the merged payload (tuple[18:] of the new row) or None.
    """
    if not flags & 0x60:
        return blk_data if len(blk_data) >= 5 else None
    if not old_payload or len(old_payload) < 5:
        return None
    u16 = lambda b, o: struct.unpack_from("<H", b, o)[0]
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


class _CommittedToast:
    """Keep TOAST versions separate by committed owner and physical relation."""

    def __init__(self, tables, owners, commits):
        from pgrec.catalog import Column
        self.history = {}
        self.owners = owners
        self.commits = commits or {}
        self.lsn = 0
        self.layouts = {}
        self.parts = {}
        self.invalid = set()
        self.used = 0
        for spec in tables.values():
            if not spec.toast_node or not spec.toast_oid:
                continue
            node = self.key(spec.toast_node)
            self.layouts[node] = TableSpec(node, "toast", [
                Column("value_id", 26, 4, 1), Column("seq", 23, 4, 2),
                Column("data", 17, -1, 3)])

    @staticmethod
    def key(node):
        return (0 if node[0] == 1663 else node[0], *node[1:])

    def feed(self, rec, block):
        self.lsn = rec.lsn
        node = self.key(block["rnode"])
        if node not in self.layouts:
            return False
        owner = self.owners[rec.xid]
        scope = (owner, node)
        if (rec.rmid, rec.op & 0x70) not in ((13, 0), (12, 0x50)):
            return True
        rows = collect_ops([rec], self.layouts, kes=True)
        for row in rows:
            value = row["values"]
            if not value or not value["value_id"] or value["seq"] is None or not (
                    0 <= value["seq"] < 65536 and isinstance(value["data"], str)
                    and value["data"].startswith("\\x")):
                self.invalid.add(scope)
                continue
            payload = bytes.fromhex(value["data"][2:])
            if not payload:
                self.invalid.add(scope)
                continue
            chunks = self.parts.setdefault((scope, value["value_id"]), {})
            prior = chunks.get(value["seq"])
            if prior is not None:
                # Identical duplicate WAL records are idempotent and do not
                # consume the unique-history memory budget.
                if prior != payload:
                    self.invalid.add(scope)
                continue
            if self.used + len(payload) > 64 << 20:
                self.invalid.add(scope)
                continue
            chunks[value["seq"]] = payload
            self.used += len(payload)
        return True


def collect_ops(records: List, tables: Dict[tuple, TableSpec],
                kes: bool = False, start_lsn: int = 0, end_lsn: int = 0,
                xid: int = 0, *, committed_owners=None, commit_lsns=None,
                kes_version_sink=None) -> List[Dict[str, Any]]:
    """Turn parsed WAL records into redo ops for the given tables.

    Ops: {"lsn","xid","rnode","qname","op","values"}.  Records of tables
    without a spec are ignored; ``--cols`` callers should build a one-entry
    ``tables`` map instead.
    """
    from pgrec.wal import RM_HEAP_ID_KES, RM_HEAP2_ID_KES

    heap_id = RM_HEAP_ID_KES if kes else RM_HEAP_ID
    heap2_id = RM_HEAP2_ID_KES if kes else RM_HEAP2_ID
    page_rows: Dict[tuple, dict] = {}  # (rnode, blkno) -> slot -> (values, payload, match_single)
    ops: List[Dict[str, Any]] = []
    speculative = {}
    cancelled = set()
    wal = None
    if kes and committed_owners:
        import copy
        tables = {key: copy.copy(spec) for key, spec in tables.items()}
        wal = _CommittedToast(tables, committed_owners, commit_lsns)
        for spec in tables.values():
            spec._wal = wal
            spec._toast = None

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
        item = {"lsn": rec.lsn, "xid": rec.xid, "rnode": rnode,
                "qname": spec.qname, "op": op, "values": values}
        ops.append(item)
        return item

    for rec in records:
        if rec.lsn < start_lsn or (end_lsn and rec.lsn > end_lsn):
            continue
        if xid and rec.xid != xid:
            continue
        base_op = rec.op & 0x70
        init_page = bool(rec.op & 0x80)
        if rec.rmid != heap_id and (rec.rmid != heap2_id or base_op != 0x50):
            continue
        main = rec.main_data or b""
        if not kes and rec.rmid == heap_id and base_op == HEAP_TRUNCATE:
            # TRUNCATE identifies table OIDs, whereas this path is keyed
            # by relfilenodes. Quarantine on database scope and drop its
            # cached physical identities to avoid reuse across truncation.
            dbid = struct.unpack_from("<I", main)[0] if len(main) >= 9 else None
            anchor = next((node for node in tables if dbid is None or node[1] == dbid), None)
            if anchor is not None:
                emit(rec, anchor, "TRUNCATE", None)["quarantine_reason"] = (
                    "TRUNCATE cannot be mapped to verified relation files")
                for cache in (page_rows, speculative):
                    for key in tuple(cache):
                        if dbid is None or key[0][1] == dbid:
                            del cache[key]
            continue
        blk = next((b for b in rec.blocks if b.get("id") == 0 and b.get("fork") == 0), None)
        if blk is None or not blk.get("rnode"):
            continue
        if wal and wal.feed(rec, blk):
            continue
        rnode = resolve(blk["rnode"])
        if rnode is None:
            continue
        blkno = blk.get("blkno", 0)
        if wal and tables[rnode].toast_node:
            tables[rnode]._scope = (committed_owners[rec.xid], wal.key(tables[rnode].toast_node))
        page_key = (rnode, blkno)
        if init_page:
            page_rows.pop(page_key, None)
            speculative.pop(page_key, None)
        slot_rows = page_rows.setdefault(page_key, {})
        if kes and blk.get("fpi") and (rec.rmid == heap2_id or base_op == 0):
            # A KES full-page image can coexist with a logical tuple stream.
            # Do not seed the physical-slot cache from a partially valid batch.
            if rec.rmid == heap2_id:
                slots = _multi_insert_slots(main, init_page)
            else:
                slots = struct.unpack_from("<H", main) if len(main) >= 2 else ()
            rows = _kes_insert_images(blk, slots, rec.xid, tables[rnode]) if slots else None
            if rows and (blk.get("has_data") or blk.get("data")):
                data = blk.get("data") or b""
                logged = (_multi_insert_payloads(data, len(slots))
                          if rec.rmid == heap2_id else [data])
                if not logged or any(row[1] != payload for row, payload in zip(rows, logged)):
                    rows = None
            if not rows:
                slot_rows.clear()
                emit(rec, rnode, "INSERT", None)["quarantine_reason"] = (
                    "unverified KES INSERT page or conflicting WAL tuple")
                continue
            for slot, row in zip(slots, rows):
                slot_rows[slot] = (*row, rec.lsn, rec.xid)
                item = emit(rec, rnode, "INSERT", row[0])
                item.update(source_block=blkno, source_slot=slot, source_image="kes_fpi")
            continue
        if rec.rmid == heap_id:
            if not kes and base_op == HEAP_CONFIRM:
                if len(main) == 2:
                    slot, = struct.unpack("<H", main)
                    pending = speculative.get(page_key, {})
                    entry = pending.get(slot)
                    if entry and entry[0]["xid"] == rec.xid:
                        op, saved = pending.pop(slot)
                        del op["quarantine_reason"]
                        if saved[0] is not None:
                            slot_rows[slot] = saved
                continue
            if base_op in ((0x00, 0x20, 0x30, 0x40) if kes else (0x00, 0x20, 0x40)):   # insert / update / HOT update
                payload = blk.get("data") or b""
                offnum = struct.unpack_from("<H", main, 0)[0] \
                    if (base_op == 0x00 and len(main) >= 2) else 0
                spec = tables[rnode]
                if base_op == 0x00:
                    if not payload and blk.get("fpi"):
                        payload = _payload_from_fpi(blk["fpi"], offnum)
                    img = _decode_img(payload, 18) if payload and offnum else None
                    if kes:
                        decoded = _logged_old_tuple(payload, spec.columns, spec) if img else None
                        values = decoded[0] if decoded else None
                    else:
                        values = _decode_vals(img, spec.columns) if img is not None else None
                    slot_rows.pop(offnum, None)
                    speculative.get(page_key, {}).pop(offnum, None)
                    op = emit(rec, rnode, "INSERT", values)
                    if not kes and len(main) >= 3 and main[2] & INSERT_SPECULATIVE:
                        op["quarantine_reason"] = "speculative INSERT lacks heap confirmation"
                        speculative.setdefault(page_key, {})[offnum] = (op, (values, payload, False))
                    elif values is not None:
                        slot_rows[offnum] = (values, payload, True, rec.lsn, rec.xid) if kes else (values, payload, False)
                else:
                    # PG16 UPDATE: main = 14..16B xl_heap_(hot_)update
                    # {old_xmax u32, old_offnum u16@4(6), old_infobits,
                    #  old_flags, [pad], new_offnum u16@12(14)}
                    mo = _update_header_offset(main)
                    flags = main[mo+7] if len(main) >= mo+8 else 0
                    old_off = struct.unpack_from("<H", main, mo + 4)[0] \
                        if len(main) >= mo + 6 else 0
                    old_ref = next((b for b in rec.blocks if b.get("id") == 1), blk)
                    old = None
                    cached = None
                    if (old_ref.get("fork") == 0 and old_ref.get("rnode")
                            and resolve(old_ref["rnode"]) == rnode):
                        old_slots = page_rows.get((rnode, old_ref.get("blkno", 0)), {})
                        old = old_slots.pop(old_off, None)
                        if kes:
                            cached = old
                            new_slot = offnum_hint(main)
                            old_block = old_ref.get("blkno")
                            valid = (old_block is not None and "blkno" in blk and old_off and new_slot
                                     and (old_block, old_off) != (blkno, new_slot)
                                     and (base_op != 0x40 or old_block == blkno)
                                     and sum(b.get("id") == 1 for b in rec.blocks) <= 1)
                            old = (_kes_history(old_ref, old_off, rec.xid, (blkno, new_slot),
                                                spec, cached) if valid else None)
                        if not kes and flags & UPDATE_OLD_TUPLE:
                            old = _logged_old_tuple(main[mo+14:], spec.columns)
                    values = None
                    merged = None
                    if kes:
                        successor = _kes_successor(blk, offnum_hint(main), rec.xid,
                                                   spec, flags, old)
                        if successor:
                            values, merged = successor[:2]
                    elif payload:
                        merged = _decode_update_new(payload, flags, old[1] if old else b"")
                        if merged is not None:
                            img = _decode_img(merged, 18)
                            if img is not None:
                                values = _decode_vals(img, spec.columns)
                    new_off = offnum_hint(main)
                    if not kes and values is None and blk.get("fpi"):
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
                    if kes:
                        op.update(old_block=old_ref.get("blkno"), old_slot=old_off,
                                  new_block=blkno, new_slot=new_off)
                        if not old or not successor:
                            op["quarantine_reason"] = "unverified KES UPDATE history"
                        elif cached and len(cached) > 3:
                            op["predecessor_lsn"] = cached[3]
                        if kes_version_sink and old and successor:
                            kes_version_sink(rec,op,cached,merged,old)
                    match_single = bool(old and old[2])
                    if match_single:
                        op["match_single"] = True
                    ops.append(op)
                    if new_off:
                        slot_rows.pop(new_off, None)
                        speculative.get(page_key, {}).pop(new_off, None)
                        if where is not None and values is not None:
                            slot_rows[new_off] = ((values, merged, True, rec.lsn, rec.xid) if kes
                                                  else (values, merged, match_single))
            elif base_op == 0x10:                  # delete: no tuple bytes
                mo = 4 if len(main) >= 8 else 0    # PG16: 8B, offnum@4
                offnum = struct.unpack_from("<H", main, mo)[0] \
                    if len(main) >= mo + 2 else None
                old = slot_rows.pop(offnum, None)
                flags = main[7] if len(main) >= 8 else 0
                pending = speculative.get(page_key, {})
                entry = pending.pop(offnum, None)
                if not kes and flags & DELETE_SPECULATIVE_ABORT and entry and entry[0]["xid"] == rec.xid:
                    cancelled.add(id(entry[0]))
                    continue
                if kes:
                    cached = old
                    old = (_kes_history(blk, offnum, rec.xid, (blkno, offnum),
                                        tables[rnode], cached)
                           if offnum and "blkno" in blk else None)
                if not kes and flags & DELETE_OLD_TUPLE:
                    old = _logged_old_tuple(main[8:], tables[rnode].columns) if offnum else None
                op = emit(rec, rnode, "DELETE", old[0] if old else None)
                if kes:
                    op.update(old_block=blkno, old_slot=offnum)
                    if not old:
                        op["quarantine_reason"] = "unverified KES DELETE history"
                    elif cached and len(cached) > 3:
                        op["predecessor_lsn"] = cached[3]
                    if kes_version_sink and old:
                        kes_version_sink(rec,op,cached,None,old)
                if old and old[2]:
                    op["match_single"] = True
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
                if kes:
                    decoded = _logged_old_tuple(payload, tables[rnode].columns, tables[rnode]) if image else None
                    values = decoded[0] if decoded else None
                else:
                    values = _decode_vals(image, tables[rnode].columns) if image is not None else None
                if values is not None:
                    slot_rows[slot] = ((values, payload, True, rec.lsn, rec.xid) if kes
                                       else (values, payload, False))
                emit(rec, rnode, "INSERT", values)
    return [op for op in ops if id(op) not in cancelled]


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


def _redo_predicate(op, identity):
    conditions = " AND ".join(
        "%s IS NOT DISTINCT FROM %s" % (col, sql_literal(value))
        for col, value in identity.items())
    if op.get("match_single"):
        # A full old image may come from a table without a unique key.
        # Apply one WAL row change to at most one matching physical tuple.
        return ("(tableoid, ctid) IN (SELECT tableoid, ctid FROM %s WHERE %s "
                "LIMIT 1 FOR UPDATE)" % (op["qname"], conditions))
    return conditions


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
                    conds = _redo_predicate(op, op["values"])
                    fh.write("DELETE FROM %s WHERE %s;\n" % (qname, conds))
                elif op["op"] == "UPDATE":
                    sets = ", ".join("%s = %s" % (c, sql_literal(v))
                                     for c, v in op["values"].items())
                    conds = _redo_predicate(op, op["where"])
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
                "lsn": "%X/%X" % (rec.lsn >> 32, rec.lsn & 0xffffffff), "xid": rec.xid,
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
