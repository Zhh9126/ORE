"""pgrec.recover: table unload + dead-tuple recovery + output formats.

* live rows   : line-pointer tuples that pass the visibility shortcut
* dead rows   : t_xmax set (not invalidated) - deleted rows still on page
* residual    : brute scan below pd_upper (post-prune residue)
* TOAST       : HEAP_HASEXTERNAL pointer -> pg_toast_<toast_oid> chunk
                reassembly (chunk_id/chunk_seq), inline pglz decompression
* output      : CSV / SQL INSERT / JSON
"""
from __future__ import annotations

import csv
import hashlib
import json
import os
import struct
from typing import Any, Dict, List, Optional

from pgrec import types as T
from pgrec.catalog import Catalog, Table
from pgrec.pages import (BLOCKSZ, HEAP_HASEXTERNAL, HEAP_HASNULL, HEAP_HASOID_OLD,
                         LP_DEAD, LP_NORMAL, PAGE_HEADER_SZ,
                         HeapTuple, Page, PageError, iter_pages)

TOAST_MAX_CHUNK_DATA = 1996          # (8192 - 176) / 4 rounded per src


def _unpointed(page, pointed, candidates):
    """Never decode payload inside a slotted tuple as another row."""
    from bisect import bisect_right
    starts, ends = [], []
    for start, stop in sorted((r["offset"], r["offset"]+r["len"]) for r in pointed):
        starts.append(start)
        ends.append(max(stop, ends[-1] if ends else 0))
    for item in candidates:
        pos = item["offset"]
        i = bisect_right(starts, pos)
        if i and pos < ends[i-1]:
            continue
        if i < len(starts) and pos+len(item["tuple"].raw) > starts[i]:
            stop = starts[i]
            if stop-pos < 24:
                continue
            item = dict(item, len=stop-pos, tuple=HeapTuple(page.data[pos:stop], pos))
        yield item


class RowDecoder:
    """Decode one tuple body against a column list."""

    def __init__(self, columns: List, toast_loader=None):
        self.cols = [c for c in columns if not c.dropped]
        self.toast_loader = toast_loader

    def decode(self, tup, *, strict_inline=False, encoding="utf-8", column_errors=None) -> List[Any]:
        header_end = 23
        if tup.infomask & HEAP_HASNULL:
            header_end += (tup.natts+7)//8
        if tup.infomask & HEAP_HASOID_OLD:
            header_end += 4
        if not header_end <= tup.hoff <= len(tup.raw):
            raise T.DecodeError("invalid tuple data offset")
        buf = tup.body()
        out: List[Any] = []
        off = 0
        n = len(buf)
        saw_external = False
        for idx, col in enumerate(self.cols):
            if idx >= tup.natts:                  # added-later column (pre-
                out.append(None)                  # existing tuple): NULL
                continue
            if tup.is_null(idx):
                out.append(None)
                continue
            off = T.att_align_pointer(off, col.typlen, col.align, buf, off)
            start = off
            bounded = False
            external = None
            try:
                if col.typlen == -1:
                    marker = buf[off] if off < n else 0
                    if marker == 1:
                        saw_external = True
                        # Only the on-disk tag has a known physical extent.
                        if (not tup.infomask & HEAP_HASEXTERNAL or off+18 > n
                                or buf[off+1] != 18):
                            raise T.DecodeError("invalid external datum pointer")
                        rawsize, stored, value_id, relation = struct.unpack_from("<IIII", buf, off+2)
                        external = dict(raw_size=rawsize, stored_word=stored,
                                        value_id=value_id, relation_id=relation)
                        off += 18
                        bounded = True
                        if self.toast_loader is None:
                            raise T.DecodeError("unresolved external datum")
                        payload = self.toast_loader.fetch(rawsize, stored, value_id, relation)
                    elif marker & 3 == 2:
                        total = struct.unpack_from("<I", buf, off)[0] >> 2
                        if total < 8 or total > n-off:
                            raise T.DecodeError("bad compressed extent")
                        off += total
                        bounded = True
                        limit = 1024*1024 if strict_inline else ToastStore.MAX_VALUE
                        payload = T.decompress_varlena(buf[start+4:off], limit=limit)
                    else:
                        payload, consumed = T.varlena_read(buf, off)
                        off += consumed
                        bounded = True
                    if strict_inline and T.semantic_oid(col.typid) in (T.T_TEXT, T.T_VARCHAR):
                        val = payload.decode(encoding, "strict")
                    elif strict_inline and col.typid in T.ARRAY_ELEMENTS:
                        val = T._array_text(col.typid, payload, encoding)
                    else:
                        val = self._varlena_value(col, payload)
                elif col.typlen == -2:
                    end = buf.find(b"\x00", off)
                    if end < 0:
                        end = n
                    val = buf[off:end].decode("utf-8", "replace")
                    off = end + 1
                else:
                    off += abs(col.typlen)
                    if off > n:
                        raise T.DecodeError("tuple body short")
                    bounded = True
                    val = T.decode_by_oid(T.semantic_oid(col.typid), buf[start:off])
            except (T.DecodeError, ValueError, OverflowError, struct.error) as exc:
                if not strict_inline or column_errors is None:
                    raise
                column_errors.append(dict(column=col.name, index=idx, error=str(exc),
                                          body_offset=start, bounded=bounded,
                                          raw_hex=buf[start:off if bounded else n].hex()))
                if external is not None:
                    column_errors[-1]["external"] = external
                if not bounded:
                    return out  # no reliable starting point for subsequent fields
                val = None  # omitted by the caller, never emitted as SQL NULL
            out.append(val)
        if strict_inline and tup.infomask & HEAP_HASEXTERNAL and not saw_external:
            raise T.DecodeError("external tuple flag without pointer")
        if strict_inline and off != n:
            raise T.DecodeError("unconsumed tuple bytes")
        return out

    def _varlena_value(self, col, payload: bytes):
        # KingBase 专属类型（blob/clob/varcharbyte/...）与 PG text/bytea
        # 物理格式一致：解码前做语义归一化
        typid = T.semantic_oid(col.typid)
        if typid in T.ARRAY_ELEMENTS or typid in (T.T_INET, T.T_CIDR, T.T_BIT, T.T_VARBIT, T.T_PATH, T.T_POLYGON):
            return T.decode_by_oid(typid, payload, col.typmod)
        if typid == T.T_NUMERIC:
            return T.decode_numeric(payload)
        if typid in (T.T_TEXT, T.T_VARCHAR, T.T_JSON, T.T_NAME, T.T_CHAR,
                     T.T_BPCHAR):
            return T._text(payload)
        if typid == T.T_BYTEA:
            return "\\x" + payload.hex()
        if typid == T.T_UUID:
            return str(T._uuid.UUID(bytes=payload[:16]))
        if typid == T.T_JSONB:
            return T.decode_jsonb(payload)
        # inline compressed datum (PG14+): first byte 0 markers
        if len(payload) >= 5 and payload[0] == 0x00 and payload[1] in (0x02, 0x03):
            try:
                payload = T.decompress_datum(payload)
            except Exception:
                pass
        try:
            return T.decode_by_oid(col.typid, payload)
        except Exception:
            return "\\x" + payload.hex()


def _missing_indices(indices):
    """Report the first 64 holes even for sparse/corrupted 32-bit IDs."""
    result = []
    start = 0
    for current in sorted(indices):
        result.extend(range(start, min(current, start + 64 - len(result))))
        if len(result) == 64:
            break
        start = current + 1
    return result


class ToastStore:
    """Read a known TOAST relation from the same snapshot as the heap."""
    MAX_VALUE = 16 << 20

    def __init__(self, path: Optional[str], relation_id: Optional[int] = None, *, history=False):
        self.history = history
        self.relation_id = relation_id
        self.chunks = {}
        self.duplicates = set()
        self.segment_gaps = []
        if path and relation_id:
            self._load(os.fspath(path))

    def _load(self, path: str) -> None:
        directory, basename = os.path.split(path)
        segments = {0: path}
        try:
            with os.scandir(directory or ".") as entries:
                for entry in entries:
                    stem, _, suffix = entry.name.rpartition(".")
                    if (stem == basename and suffix.isascii() and suffix.isdecimal()
                            and not suffix.startswith("0") and len(suffix) <= 10
                            and entry.is_file(follow_symlinks=False)):
                        segments[int(suffix)] = entry.path
        except OSError:
            pass  # the explicit base file may still be readable
        ordered_segments = sorted(segments)
        self.segment_gaps = _missing_indices(segments)
        for name in (segments[i] for i in ordered_segments):
            try:
                stream = open(name, "rb")
            except OSError:
                continue
            with stream:
                while True:
                    page_offset = stream.tell()
                    data = stream.read(BLOCKSZ)
                    if len(data) != BLOCKSZ:
                        break
                    try:
                        page = Page(data)
                    except PageError:
                        continue
                    if self.history and (not page.shift or page.slot_issues):
                        continue
                    for item in page.tuples(include_deleted=self.history):
                        tup = item["tuple"]
                        if self.history:
                            from pgrec.pages import HEAP_XMIN_INVALID
                            if (tup.xmin < 3 or tup.infomask & HEAP_XMIN_INVALID
                                    or tup.hoff < 23 or tup.hoff > item["len"]
                                    or (tup.deleted and tup.xmax < 3)):
                                continue
                        if tup.natts != 3 or any(tup.is_null(i) for i in range(3)):
                            continue
                        body = tup.body()
                        if len(body) <= 8 or body[8] == 1 or body[8] & 3 == 2:
                            continue
                        try:
                            value_id, sequence = struct.unpack_from("<II", body)
                            payload, consumed = T.varlena_read(body, 8)
                        except (T.DecodeError, struct.error):
                            continue
                        if not value_id or not payload or 8+consumed != len(body):
                            continue
                        key = ((value_id, tup.xmin, tup.xmax if tup.deleted else 0)
                               if self.history else value_id)
                        value = self.chunks.setdefault(key, {})
                        digest = hashlib.sha256(payload).digest()
                        if sequence in value:
                            if value[sequence][2:] != (len(payload), digest):
                                self.duplicates.add(key)
                            continue
                        offset = page_offset+item["offset"]+tup.hoff+8+consumed-len(payload)
                        value[sequence] = (name, offset, len(payload), digest)

    def fetch(self, raw_size, stored_word, value_id, relation_id, *, wal_chunks=None, version=None) -> bytes:
        if not self.relation_id or self.relation_id != relation_id:
            raise T.DecodeError("unresolved external datum: TOAST relation mismatch or unavailable")
        size = raw_size-4  # external raw size includes the original varlena header
        stored = stored_word & ((1 << 30)-1)
        method = stored_word >> 30
        if not 0 < stored <= size <= self.MAX_VALUE:
            raise T.DecodeError("invalid external datum lengths")
        if method not in (0, 1) or (stored == size and method != 0):
            raise T.DecodeError("unsupported TOAST compression method")
        if self.history != (version is not None):
            raise T.DecodeError("expected matching TOAST version scope")
        if version is not None:
            # Prefer one complete physical version. Never join parts from
            # a different creator, or from a different deleting transaction.
            xmin, xmax = version
            dead, live = (value_id,xmin,xmax), (value_id,xmin,0)
            if dead != live and dead in self.chunks and live in self.chunks:
                # Agreeing snapshots of the same creator corroborate a version.
                # Never splice different lifetimes or prefer an arbitrary copy.
                def signatures(key):
                    return {seq: part[2:] for seq, part in self.chunks[key].items()}
                before, after = signatures(live), signatures(dead)
                if live in self.duplicates or dead in self.duplicates:
                    raise T.DecodeError("ambiguous historical TOAST versions")
                # Only creator WAL may supply an absent sequence. A surviving
                # fragment in the other lifetime must independently agree.
                for seq in before.keys() | after.keys():
                    if before.get(seq) == after.get(seq):
                        continue
                    payload = (wal_chunks or {}).get(seq)
                    if (seq in before and seq in after) or not payload or (
                            len(payload), hashlib.sha256(payload).digest()
                            ) != (before.get(seq) or after.get(seq)):
                        raise T.DecodeError("ambiguous historical TOAST versions")
            value_id = dead if dead in self.chunks else live
        if value_id in self.duplicates:
            raise T.DecodeError("duplicate TOAST chunk sequence")
        parts = self.chunks.get(value_id, {})
        present_sequences = set(parts)
        if wal_chunks:
            present_sequences.update(wal_chunks)
        missing_sequences = _missing_indices(present_sequences)
        if wal_chunks:
            parts = dict(parts)
            for seq, payload in wal_chunks.items():
                signature = len(payload), hashlib.sha256(payload).digest()
                if seq in parts and parts[seq][2:] != signature:
                    raise T.DecodeError("TOAST snapshot conflicts with WAL")
                parts[seq] = (None, 0, *signature)
        if (not parts or max(parts) != len(parts)-1
                or sum(part[2] for part in parts.values()) != stored):
            details = []
            if missing_sequences:
                details.append("missing chunk sequence(s): " +
                               ",".join(map(str, missing_sequences[:64])))
            if self.segment_gaps:
                details.append("missing relation segment(s): " +
                               ",".join(map(str, self.segment_gaps[:64])))
            suffix = "; " + "; ".join(details) if details else ""
            raise T.DecodeError("missing TOAST chunk sequence or length mismatch" + suffix)
        data = bytearray()
        for i in range(len(parts)):
            path, offset, length, digest = parts[i]
            if path is None:
                data.extend(wal_chunks[i])
                continue
            try:
                with open(path, "rb") as stream:
                    stream.seek(offset)
                    chunk = stream.read(length)
            except OSError as exc:
                raise T.DecodeError("TOAST chunk unavailable during recovery") from exc
            if len(chunk) != length or hashlib.sha256(chunk).digest() != digest:
                raise T.DecodeError("TOAST chunk changed during recovery")
            data.extend(chunk)
        if stored == size:
            return bytes(data)
        return T.decompress_varlena(bytes(data), limit=self.MAX_VALUE, expected=size, method=method)


def _carve_page(blk: bytes) -> List[Dict[str, Any]]:
    """Find aligned physical candidates after a page loses its directory."""
    out = []
    for pos in range((len(blk)-23) & ~7, PAGE_HEADER_SZ-1, -8):
        natts = struct.unpack_from("<H", blk, pos+18)[0] & 0x07ff
        hoff = blk[pos+22]
        if 23 <= hoff <= 130 and 1 <= natts <= 200 and any(blk[pos:pos+4]):
            out.append({"offset": pos, "tuple": HeapTuple(blk[pos:], pos)})
    return out


def _heap_segments(path, issues):
    path = os.fspath(path)
    directory, name = os.path.split(path)
    relation, dot, suffix = name.partition(".")
    if (dot and relation.isascii() and relation.isdecimal()
            and suffix.isascii() and suffix.isdecimal() and not suffix.startswith("0")
            and len(suffix) <= 10):
        yield int(suffix), path
        return
    segs = {0: path}
    try:
        with os.scandir(directory or ".") as entries:
            for entry in entries:
                suffix = entry.name[len(name)+1:]
                if (entry.name.startswith(name+".") and suffix.isascii()
                        and suffix.isdecimal() and not suffix.startswith("0")
                        and len(suffix) <= 10 and entry.is_file(follow_symlinks=False)):
                    segs[int(suffix)] = entry.path
    except OSError as exc:
        issues.append(dict(directory=directory, error=str(exc)))
    previous = -1
    for segment, seg in sorted(segs.items()):
        if segment > previous+1:
            if not name.isdecimal():
                break  # avoid unrelated numbered copies of named files
            issues.append(dict(missing_segments=[previous+1, segment]))
        previous = segment
        yield segment, seg


def _decode_heap_page(blk, segment, i, columns, dec, include_deleted,
                      include_residual, stats, issues):
    rows = []

    def version_key(tup, values):
        return (tup.xmin, tup.xmax, tup.cid, tup.ctid_block, tup.ctid_off,
                tuple(map(str, values)))

    pno = i
    available = len(blk)
    partial = available < BLOCKSZ
    if partial:
        issues.append(dict(segment=segment, page=i, tail_bytes=available))
        if available < PAGE_HEADER_SZ:
            return rows
    try:
        pg = Page(blk.ljust(BLOCKSZ, b"\0") if partial else blk)
        if pg.lower > available:
            raise PageError("truncated line pointer directory")
    except PageError:
        stats["pages"] += 1
        if partial or not any(blk):
            return rows       # all-zero: nothing to recover
        # header destroyed but data present -> carve
        carved_any = False
        for item in _carve_page(blk):
            tup = item["tuple"]
            if not include_deleted and tup.deleted:
                continue
            try:
                vals = dec.decode(tup)
            except Exception:
                continue
            if not any(v is not None and v != '' for v in vals):
                continue
            stats["residual"] += 1
            carved_any = True
            rows.append({"segment": segment, "page": pno, "offset": item["offset"],
                         "state": "carved", "xmin": tup.xmin,
                         "xmax": tup.xmax, "values": vals})
        if not carved_any:
            stats["bad_pages"] += 1
        return rows
    stats["pages"] += 1
    pointed = {}
    blocked = set()
    versions = set()
    for slot, (offset, length, flags) in enumerate(pg.items, 1):
        if flags not in (LP_NORMAL, LP_DEAD) or (flags == LP_DEAD and not length):
            continue
        span = (offset, offset + length)
        issue = None
        if length < 23:
            issue = "short tuple slot"
        elif not pg.upper <= offset <= min(pg.special, available)-length:
            issue = "slot outside tuple area"
        if issue:
            issues.append(dict(segment=segment, page=i, slot=slot, offset=offset, error=issue))
            blocked.add(span)
        if length and pg.upper <= offset < span[1] <= pg.special:
            pointed.setdefault(span, []).append((slot, flags))

    for slot, offset, length in pg.slot_issues:
        span = (offset, offset + length)
        issues.append(dict(segment=segment, page=i, slot=slot, offset=offset,
                           error="conflicting KingBase slot encoding"))
        pointed.setdefault(span, []).append((slot, LP_NORMAL))
        blocked.add(span)

    ordered = sorted(pointed)
    end = 0
    for j, span in enumerate(ordered):
        offset, stop = span
        refs = pointed[span]
        if offset < end or (j+1 < len(ordered) and ordered[j+1][0] < stop):
            issues.append(dict(segment=segment, page=i, offset=offset,
                               slots=[slot for slot, _ in refs], error="overlapping tuple slots"))
            blocked.add(span)
        elif len(refs) > 1:
            issues.append(dict(segment=segment, page=i, offset=offset,
                               slots=[slot for slot, _ in refs], error="aliased tuple slots"))
            if len({flags for _, flags in refs}) != 1:
                blocked.add(span)
        end = max(end, stop)

    allocated = pg.tuples(include_deleted=True)
    emitted = set()
    for item in allocated:
        span = (item["offset"], item["offset"] + item["len"])
        if span in blocked or span in emitted:
            continue
        emitted.add(span)
        tup = item["tuple"]
        dead = tup.deleted
        if dead and not include_deleted:
            continue
        try:
            vals = dec.decode(tup)
        except Exception as exc:
            issues.append(dict(segment=segment, page=i, offset=item["offset"],
                               error=str(exc), raw_hex=tup.raw.hex()))
            continue
        stats["dead" if dead else "live"] += 1
        versions.add(version_key(tup, vals))
        rows.append({"segment": segment, "page": pno, "offset": item["offset"],
                     "state": "deleted" if dead else "partial_page" if partial else "live",
                     "xmin": tup.xmin, "xmax": tup.xmax,
                     "values": vals})
    if include_residual and not partial:
        # Pruned HOT roots (UPDATE old versions) and deleted rows whose
        # line pointer was zeroed live BELOW pd_upper.  brute_scan only
        # covers [pd_upper, special), so add the unpointed residue.
        residues = pg.residual_tuples(expected_natts=len(columns))
        residues += pg.brute_scan()
        page_offsets = {r["offset"] for r in rows}
        # Page pruning can leave a copy of the same tuple version.
        # Equal SQL values alone do not establish row identity.
        occupied = [dict(offset=start, len=stop-start) for start, stop in pointed]
        for item in _unpointed(pg, occupied, residues):
            tup = item["tuple"]
            if tup.deleted and not include_deleted:
                continue
            # only residue not already found via line pointers
            if item["offset"] in page_offsets:
                continue
            try:
                vals = dec.decode(tup)
            except Exception:
                continue
            if not any(v is not None and v != '' for v in vals):
                continue
            key = version_key(tup, vals)
            if key in versions:
                continue
            versions.add(key)
            stats["residual"] += 1
            page_offsets.add(item["offset"])
            rows.append({"segment": segment, "page": pno, "offset": item["offset"],
                         "state": "residual", "xmin": tup.xmin,
                         "xmax": tup.xmax, "values": vals})
    # header intact/zeroed but zero tuples recovered while the page
    # holds data: the line-pointer area was destroyed -> carve
    if not partial and not rows and not pointed and not blocked and any(blk):
        for item in _carve_page(blk[:pg.special]):
            tup = item["tuple"]
            if not include_deleted and tup.deleted:
                continue
            try:
                vals = dec.decode(tup)
            except Exception:
                continue
            if not any(v is not None and v != '' for v in vals):
                continue
            stats["residual"] += 1
            rows.append({"segment": segment, "page": pno, "offset": item["offset"],
                         "state": "carved", "xmin": tup.xmin,
                         "xmax": tup.xmax, "values": vals})
    return rows


def decode_file(path: str, columns: List, include_deleted: bool = True,
                include_residual: bool = True, toast_path: Optional[str] = None,
                toast_relation: Optional[int] = None
                ) -> Dict[str, Any]:
    """Unload one heap file: live + dead + residual rows."""
    issues = []
    dec = RowDecoder(columns, toast_loader=ToastStore(toast_path, toast_relation))
    rows = []
    stats = dict(pages=0, bad_pages=0, live=0, dead=0, residual=0, issues=issues)
    for segment, seg in _heap_segments(path, issues):
        try:
            with open(seg, "rb") as fh:
                for i, blk in enumerate(iter(lambda: fh.read(BLOCKSZ), b"")):
                    rows.extend(_decode_heap_page(blk, segment, i, columns, dec,
                                                 include_deleted, include_residual, stats, issues))
                    if len(blk) != BLOCKSZ:
                        break
        except OSError as exc:
            issues.append(dict(segment=segment, error=str(exc)))
    return {"rows": rows, **stats}


def load_columns_for(pgdata: str, dboid: int, table: Table) -> List:
    return table.columns


# ---------------------------------------------------------------------------
# output formats
# ---------------------------------------------------------------------------
def _sql_literal(v: Any) -> str:
    if v is None:
        return "NULL"
    if isinstance(v, str):
        if v.startswith("\\x") and all(c in "0123456789abcdefx\\" for c in v):
            return "'%s'::bytea" % v
        return "'%s'" % v.replace("'", "''")
    return str(v)


def _metadata_names(names, fields):
    used = set(names)
    result = []
    for field in fields:
        while field in used:
            field = "_" + field
        used.add(field)
        result.append(field)
    return result


def write_csv(path: str, columns: List, rows: List[Dict[str, Any]],
              null: str = "", *, exclusive=False) -> None:
    names = [c.name for c in columns]
    meta = _metadata_names(names, ("_page", "_state", "_segment", "_offset", "_null_columns"))
    with open(path, "x" if exclusive else "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(names + meta)
        for r in rows:
            w.writerow([null if v is None else
                        (v if not isinstance(v, (dict, list)) else
                         json.dumps(v, ensure_ascii=False))
                        for v in r["values"]] + [r["page"], r["state"], r.get("segment", 0), r.get("offset"),
                            json.dumps([i for i, v in enumerate(r["values"], 1) if v is None])])


def _sql_writer(fh, table, columns, review):
    import math
    import re

    def identifier(name):
        if not name or "\x00" in name:
            raise ValueError("invalid SQL identifier")
        return '"' + name.replace('"', '""') + '"'

    def literal(value, col):
        if value is None:
            return "NULL"
        if T.semantic_oid(col.typid) == T.T_BYTEA:
            if not isinstance(value, str) or not re.fullmatch(r"\\x(?:[0-9a-fA-F]{2})*", value):
                raise ValueError("invalid binary value")
            return "decode('%s', 'hex')" % value[2:]
        if isinstance(value, str) and "\x00" not in value:
            return "E'" + value.replace("\\", "\\\\").replace("'", "''") + "'"
        if isinstance(value, (bool, int)) or (isinstance(value, float) and math.isfinite(value)):
            return str(value)
        raise ValueError("unrepresentable SQL value")

    active = [c for c in columns if not c.dropped]
    names = ", ".join(identifier(c.name) for c in active)
    parts = (table.schema, table.name) if hasattr(table, "schema") else (table.qname,)
    target = ".".join(identifier(part) for part in parts)

    def write_row(row):
        try:
            if row["state"] != "live":
                raise ValueError("historical row")
            if len(row["values"]) != len(active):
                raise ValueError("row width mismatch")
            vals = ", ".join(literal(v, c) for v, c in zip(row["values"], active))
        except ValueError as exc:
            if review is not None:
                review[str(exc)] = review.get(str(exc), 0) + 1
            fh.write("-- %s: %s\n" % (exc, json.dumps(row, ensure_ascii=True, default=str)))
            return
        fh.write("INSERT INTO %s (%s) VALUES (%s);\n" % (target, names, vals))

    return write_row


def write_sql(path: str, table: Table, columns: List,
              rows: List[Dict[str, Any]], *, exclusive=False, review=None) -> None:
    with open(path, "x" if exclusive else "w", encoding="utf-8") as fh:
        write_row = _sql_writer(fh, table, columns, review)
        for row in rows:
            write_row(row)


def write_json(path: str, columns: List, rows: List[Dict[str, Any]], *, exclusive=False) -> None:
    names = [c.name for c in columns]
    meta = _metadata_names(names, ("_page", "_state", "_segment", "_offset"))
    with open(path, "x" if exclusive else "w", encoding="utf-8") as fh:
        json.dump([dict(zip(names, r["values"]),
                        **dict(zip(meta, (r["page"], r["state"], r.get("segment", 0), r.get("offset")))))
                   for r in rows], fh, ensure_ascii=False, indent=1,
                  default=str)


def stream_export(path: str, columns: List, out_path: str, fmt: str = "csv",
                  include_deleted: bool = True, include_residual: bool = True,
                  toast_path: Optional[str] = None, table_qname: str = "table",
                  progress=None, stop=None, *, toast_relation: Optional[int] = None,
                  exclusive: bool = False, table=None) -> Dict[str, Any]:
    """Export one heap page at a time and keep completed rows on partial scans."""
    from types import SimpleNamespace

    dec = RowDecoder(columns, toast_loader=ToastStore(toast_path, toast_relation))
    stats = dict(pages=0, bad_pages=0, live=0, dead=0, residual=0, written=0,
                 file=out_path, interrupted=False, rejected=0, issue_count=0,
                 issues=[], review={})
    names = [c.name for c in columns]
    fields = ("_page", "_state", "_segment", "_offset")
    meta = _metadata_names(names, fields + (("_null_columns",) if fmt == "csv" else ()))

    def report(issues):
        stats["issue_count"] += len(issues)
        stats["issues"].extend(issues[:max(0, 128-len(stats["issues"]))])

    with open(out_path, "x" if exclusive else "w", newline="", encoding="utf-8") as fh:
        if fmt == "sql":
            if table is None:
                schema, dot, name = table_qname.partition(".")
                table = SimpleNamespace(schema=schema, name=name) if dot else SimpleNamespace(qname=schema)
            write_row = _sql_writer(fh, table, columns, stats["review"])
        elif fmt == "csv":
            writer = csv.writer(fh)
            writer.writerow(names + meta)

            def write_row(row):
                values = row["values"]
                writer.writerow(["" if v is None else
                                 json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else v
                                 for v in values] + [row[key] for key in ("page", "state", "segment", "offset")]
                                + [json.dumps([i for i, v in enumerate(values, 1) if v is None])])
        else:
            def write_row(row):
                output = dict(zip(names, row["values"]))
                output.update(zip(meta, (row[key] for key in ("page", "state", "segment", "offset"))))
                fh.write(json.dumps(output, ensure_ascii=False, default=str) + "\n")

        segment_issues = []
        for segment, seg in _heap_segments(path, segment_issues):
            report(segment_issues)
            segment_issues.clear()
            try:
                source = open(seg, "rb")
            except OSError as exc:
                stats.setdefault("error", str(exc))
                report([dict(segment=segment, error=str(exc))])
                continue
            with source:
                i = 0
                while True:
                    try:
                        blk = source.read(BLOCKSZ)
                    except OSError as exc:
                        stats.setdefault("error", str(exc))
                        report([dict(segment=segment, page=i, error=str(exc))])
                        break
                    if not blk:
                        break
                    if stop is not None and stop():
                        stats["interrupted"] = True
                        return stats
                    page_issues = []
                    rows = _decode_heap_page(blk, segment, i, columns, dec,
                                             include_deleted, include_residual, stats, page_issues)
                    report(page_issues)
                    stats["rejected"] += len(page_issues)
                    for row in rows:
                        write_row(row)
                    stats["written"] += len(rows)
                    if len(blk) != BLOCKSZ:
                        break
                    if progress and stats["pages"] % 512 == 0:
                        progress(stats["pages"], stats["written"])
                    i += 1
        report(segment_issues)
    return stats
