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
                         LP_NORMAL, PAGE_HEADER_SZ,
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
                    if strict_inline and col.typid in (T.T_TEXT, T.T_VARCHAR):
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


class ToastStore:
    """Read a known TOAST relation from the same snapshot as the heap."""
    MAX_VALUE = 16 << 20

    def __init__(self, path: Optional[str], relation_id: Optional[int] = None):
        self.relation_id = relation_id
        self.chunks = {}
        self.duplicates = set()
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
        for name in (segments[i] for i in sorted(segments)):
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
                    for item in page.tuples(include_deleted=False):
                        tup = item["tuple"]
                        if tup.natts != 3 or any(tup.is_null(i) for i in range(3)):
                            continue
                        body = tup.body()
                        if len(body) <= 8 or not body[8] or body[8] == 1 or body[8] & 3 == 2:
                            continue
                        try:
                            value_id, sequence = struct.unpack_from("<II", body)
                            payload, consumed = T.varlena_read(body, 8)
                        except (T.DecodeError, struct.error):
                            continue
                        if not value_id or not payload or 8+consumed != len(body):
                            continue
                        value = self.chunks.setdefault(value_id, {})
                        digest = hashlib.sha256(payload).digest()
                        if sequence in value:
                            if value[sequence][2:] != (len(payload), digest):
                                self.duplicates.add(value_id)
                            continue
                        offset = page_offset+item["offset"]+tup.hoff+8+consumed-len(payload)
                        value[sequence] = (name, offset, len(payload), digest)

    def fetch(self, raw_size, stored_word, value_id, relation_id) -> bytes:
        if not self.relation_id or self.relation_id != relation_id:
            raise T.DecodeError("unresolved external datum: TOAST relation mismatch or unavailable")
        size = raw_size-4  # external raw size includes the original varlena header
        stored = stored_word & ((1 << 30)-1)
        method = stored_word >> 30
        if not 0 < stored <= size <= self.MAX_VALUE:
            raise T.DecodeError("invalid external datum lengths")
        if method not in (0, 1) or (stored == size and method != 0):
            raise T.DecodeError("unsupported TOAST compression method")
        if value_id in self.duplicates:
            raise T.DecodeError("duplicate TOAST chunk sequence")
        parts = self.chunks.get(value_id, {})
        if (not parts or max(parts) != len(parts)-1
                or sum(part[2] for part in parts.values()) != stored):
            raise T.DecodeError("missing TOAST chunk sequence or length mismatch")
        data = bytearray()
        for i in range(len(parts)):
            path, offset, length, digest = parts[i]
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


def _tuple_disk_size(blk: bytes, pos: int, cols: List) -> Optional[int]:
    """Type-aware on-disk size of the tuple at ``pos`` (alignment included).
    Needed for carving because HeapTuple.total_len() only mirrors the slice
    length and the line pointers (which carry lp_len) are destroyed."""
    if pos + 23 > len(blk):
        return None
    infomask2 = struct.unpack_from("<H", blk, pos + 18)[0]
    infomask = struct.unpack_from("<H", blk, pos + 20)[0]
    natts = infomask2 & 0x07FF
    if not (1 <= natts <= (len(cols) if cols else 200)):
        return None
    size = blk[pos + 22]
    has_nulls = bool(infomask & 0x0001)
    for i, col in enumerate(cols[:natts] if cols else []):
        if has_nulls and (blk[pos + 23 + (i >> 3)] >> (i & 7)) & 1:
            continue
        if col is None:
            return None
        if col.typlen > 0:
            al = {"i": 4, "d": 8, "s": 2, "c": 1}.get(col.align, 4)
            size = (size + al - 1) // al * al + col.typlen
        elif col.typlen == -1:
            al = 4
            if not (i == 0 and size == blk[pos + 22] and False):
                pass
            size = (size + al - 1) // al * al
            if size >= len(blk):
                return None
            b = blk[size]
            if b & 0x01:                      # TOAST pointer
                size += 18
            elif b & 0x02:                    # 4B compressed header
                if size + 4 > len(blk):
                    return None
                word = struct.unpack_from("<i", blk, size)[0]
                if word < 8:
                    return None
                size += word
            else:                             # 1B short header
                size += b >> 2
        else:
            return None
    return size

def _carve_page(blk: bytes, cols: Optional[List] = None
                 ) -> List[Dict[str, Any]]:
    """Byte-scan a page whose header/line-pointer area is destroyed but whose
    tuple data survives.  PG lays tuples out from the END of the page
    downward, so scan BACKWARD from the page tail with a watermark: a real
    tuple at pos occupies [pos, pos+len) and must fit in the region not yet
    consumed by tuples found below it."""
    out: List[Dict[str, Any]] = []
    seen: set = set()
    n = len(blk)
    watermark = n
    pos = n - 8
    while pos >= PAGE_HEADER_SZ:
        if pos + 23 > n:              # header would overrun: skip candidate
            pos -= 8
            continue
        infomask2 = struct.unpack_from("<H", blk, pos + 18)[0]
        natts = infomask2 & 0x07FF
        t_hoff = blk[pos + 22]
        if 23 <= t_hoff <= 130 and 1 <= natts <= 200 and \
                blk[pos:pos + 4] != b"\x00\x00\x00\x00":
            t = HeapTuple(blk[pos:], pos)
            # accept every structurally valid candidate; the typed
            # RowDecoder at the caller is the real filter, and ``seen``
            # suppresses duplicates from overlapping guesses
            if pos + 23 <= watermark:
                total = (_tuple_disk_size(blk, pos, cols) or 48)
                key = blk[pos:pos + min(total, 64)]
                if key not in seen:
                    seen.add(key)
                    out.append({"offset": pos, "tuple": t})
        pos -= 8
    return out

def decode_file(path: str, columns: List, include_deleted: bool = True,
                include_residual: bool = True, toast_path: Optional[str] = None,
                toast_relation: Optional[int] = None
                ) -> Dict[str, Any]:
    """Unload one heap file: live + dead + residual rows."""
    path = os.fspath(path)
    directory, name = os.path.split(path)
    segs = {0: path}
    issues = []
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
    toast = ToastStore(toast_path, toast_relation)
    dec = RowDecoder(columns, toast_loader=toast)
    rows: List[Dict[str, Any]] = []
    stats = {"pages": 0, "bad_pages": 0, "live": 0, "dead": 0, "residual": 0}
    stats["issues"] = issues
    previous = -1

    def version_key(tup, values):
        return (tup.xmin, tup.xmax, tup.cid, tup.ctid_block, tup.ctid_off,
                tuple(map(str, values)))

    for segment, seg in sorted(segs.items()):
        if segment > previous+1:
            if not name.isdecimal():
                break  # avoid unrelated numbered copies of named files
            issues.append(dict(missing_segments=[previous+1, segment]))
        previous = segment
        try:
            with open(seg, "rb") as fh:
                data = fh.read()
        except OSError as e:
            issues.append(dict(segment=segment, error=str(e)))
            continue
        if len(data) % BLOCKSZ:
            issues.append(dict(segment=segment, tail_bytes=len(data) % BLOCKSZ))
        for i in range(len(data) // BLOCKSZ):
            blk = data[i * BLOCKSZ:(i + 1) * BLOCKSZ]
            pno = i
            try:
                pg = Page(blk)
            except PageError:
                stats["pages"] += 1
                if not any(blk):
                    continue          # all-zero: nothing to recover
                # header destroyed but data present -> carve
                carved_any = False
                for item in _carve_page(blk, columns):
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
                continue
            stats["pages"] += 1
            n_before = len(rows)
            pointed = set()
            versions = set()
            for slot, (offset, length, flags) in enumerate(pg.items, 1):
                if flags == LP_NORMAL and length and not pg.upper <= offset <= pg.special-length:
                    issues.append(dict(segment=segment, page=i, slot=slot, offset=offset,
                                       error="slot outside tuple area"))
            allocated = pg.tuples(include_deleted=True)
            for item in allocated:
                pointed.add(item["offset"])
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
                             "state": "deleted" if dead else "live",
                             "xmin": tup.xmin, "xmax": tup.xmax,
                             "values": vals})
            if include_residual:
                # Pruned HOT roots (UPDATE old versions) and deleted rows whose
                # line pointer was zeroed live BELOW pd_upper.  brute_scan only
                # covers [pd_upper, special), so add the unpointed residue.
                residues = pg.residual_tuples(expected_natts=len(columns))
                residues += pg.brute_scan()
                page_offsets = {r["offset"] for r in rows[n_before:]}
                # Page pruning can leave a copy of the same tuple version.
                # Equal SQL values alone do not establish row identity.
                for item in _unpointed(pg, allocated, residues):
                    tup = item["tuple"]
                    if tup.deleted and not include_deleted:
                        continue
                    # only residue not already found via line pointers
                    if item["offset"] in pointed or \
                            item["offset"] in page_offsets:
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
            if len(rows) == n_before and not pointed and any(blk):
                for item in _carve_page(blk[:pg.special], columns):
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


def write_sql(path: str, table: Table, columns: List,
              rows: List[Dict[str, Any]], *, exclusive=False, review=None) -> None:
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
    target = ".".join(identifier(part) for part in (table.schema, table.name)) if hasattr(table, "schema") else identifier(table.qname)
    with open(path, "x" if exclusive else "w", encoding="utf-8") as fh:
        for r in rows:
            try:
                if r["state"] != "live":
                    raise ValueError("historical row")
                if len(r["values"]) != len(active):
                    raise ValueError("row width mismatch")
                vals = ", ".join(literal(v, c) for v, c in zip(r["values"], active))
            except ValueError as exc:
                if review is not None:
                    review[str(exc)] = review.get(str(exc), 0) + 1
                fh.write("-- %s: %s\n" % (exc, json.dumps(r, ensure_ascii=True, default=str)))
                continue
            fh.write("INSERT INTO %s (%s) VALUES (%s);\n" % (target, names, vals))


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
                  exclusive: bool = False) -> Dict[str, Any]:
    """pgder-style real-time export: rows are appended to ``out_path`` while
    the heap file is scanned, so a multi-GB table never materialises in
    memory.  Returns the same stats dict as decode_file (minus "rows"),
    plus the output path.

    ``progress(pages, rows)`` is called every ~512 pages for progress display.
    ``stop()`` is polled before every page; when it returns True the scan
    stops early, everything already written is kept (file is closed cleanly)
    and the stats dict carries ``interrupted: True``.
    fmt: csv | sql | jsonl.
    """
    segs = [path]
    i = 1
    while os.path.exists("%s.%d" % (path, i)):
        segs.append("%s.%d" % (path, i))
        i += 1
    toast = ToastStore(toast_path, toast_relation)
    dec = RowDecoder(columns, toast_loader=toast)
    stats = {"pages": 0, "bad_pages": 0, "live": 0, "dead": 0, "residual": 0,
             "written": 0, "file": out_path, "interrupted": False, "rejected": 0}
    names = [c.name for c in columns]
    stopped = False
    with open(out_path, "x" if exclusive else "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh) if fmt == "csv" else None
        if fmt == "csv":
            w.writerow(names + ["_page", "_state"])
        for seg in segs:
            if stopped:
                break
            try:
                with open(seg, "rb") as fhseg:
                    data = fhseg.read()
            except OSError as e:
                return {"error": str(e), **stats}
            for i in range(len(data) // BLOCKSZ):
                if stop is not None and stop():
                    stats["interrupted"] = True
                    stopped = True
                    break
                blk = data[i * BLOCKSZ:(i + 1) * BLOCKSZ]
                pno = i
                try:
                    pg = Page(blk)
                except PageError:
                    stats["pages"] += 1
                    if not any(blk):
                        continue
                    for item in _carve_page(blk, columns):
                        tup = item["tuple"]
                        try:
                            vals = dec.decode(tup)
                        except Exception:
                            continue
                        if not any(v is not None and v != '' for v in vals):
                            continue
                        stats["residual"] += 1
                        _stream_write(fh, w, fmt, table_qname, names,
                                      pno, "carved", vals)
                        stats["written"] += 1
                    continue
                stats["pages"] += 1
                n_before = stats["written"]
                allocated = pg.tuples(include_deleted=True)
                for item in allocated:
                    tup = item["tuple"]
                    dead = tup.deleted
                    if dead and not include_deleted:
                        continue
                    try:
                        vals = dec.decode(tup)
                    except (T.DecodeError, ValueError, OverflowError, struct.error):
                        stats["rejected"] += 1
                        continue
                    stats["dead" if dead else "live"] += 1
                    _stream_write(fh, w, fmt, table_qname, names, pno,
                                  "deleted" if dead else "live", vals)
                    stats["written"] += 1
                if include_residual:
                    for item in _unpointed(pg, allocated, pg.brute_scan()):
                        tup = item["tuple"]
                        if not include_deleted or not tup.deleted:
                            continue
                        try:
                            vals = dec.decode(tup)
                        except Exception:
                            continue
                        stats["residual"] += 1
                        _stream_write(fh, w, fmt, table_qname, names, pno,
                                      "residual", vals)
                        stats["written"] += 1
                if stats["written"] == n_before and any(blk):
                    for item in _unpointed(pg, allocated, _carve_page(blk, columns)):
                        tup = item["tuple"]
                        if tup.deleted and not include_deleted:
                            continue
                        try:
                            vals = dec.decode(tup)
                        except Exception:
                            continue
                        if not any(v is not None and v != '' for v in vals):
                            continue
                        stats["residual"] += 1
                        _stream_write(fh, w, fmt, table_qname, names,
                                      pno, "carved", vals)
                        stats["written"] += 1
                if progress and stats["pages"] % 512 == 0:
                    progress(stats["pages"], stats["written"])
    return stats


def _stream_write(fh, w, fmt: str, table_qname: str, names: List, page: int,
                  state: str, vals: List) -> None:
    if fmt == "csv":
        w.writerow(["" if v is None else
                    (v if not isinstance(v, (dict, list)) else
                     json.dumps(v, ensure_ascii=False))
                    for v in vals] + [page, state])
        return
    if fmt == "sql":
        literals = ", ".join(_sql_literal(v) for v in vals)
        fh.write("INSERT INTO %s VALUES (%s);\n" % (table_qname, literals))
        return
    rec = dict(zip(names, vals))
    rec["_page"] = page
    rec["_state"] = state
    fh.write(json.dumps(rec, ensure_ascii=False, default=str) + "\n")
