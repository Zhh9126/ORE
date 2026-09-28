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
import json
import os
import struct
from typing import Any, Dict, List, Optional

from pgrec import types as T
from pgrec.catalog import Catalog, Table
from pgrec.pages import (BLOCKSZ, HEAP_HASEXTERNAL, Page, PageError,
                         iter_pages)

TOAST_MAX_CHUNK_DATA = 1996          # (8192 - 176) / 4 rounded per src


def _align_up(off: int, align: str) -> int:
    if align == "i":
        return (off + 3) & ~3
    if align == "d":
        return (off + 7) & ~7
    if align == "s":
        return (off + 1) & ~1
    return off


class RowDecoder:
    """Decode one tuple body against a column list."""

    def __init__(self, columns: List, toast_loader=None):
        self.cols = [c for c in columns if not c.dropped]
        self.toast_loader = toast_loader

    def decode(self, tup) -> List[Any]:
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
            if col.typlen == -1:                  # varlena
                payload, consumed = T.varlena_read(buf, off)
                val = self._varlena_value(col, payload)
                off += consumed
            elif col.typlen == -2:
                end = buf.find(b"\x00", off)
                if end < 0:
                    end = n
                val = buf[off:end].decode("utf-8", "replace")
                off = end + 1
            else:
                ln = abs(col.typlen)
                if off + ln > n:
                    raise T.DecodeError("tuple body short")
                val = T.decode_by_oid(col.typid, buf[off:off + ln])
                off += ln
            out.append(val)
        return out

    def _varlena_value(self, col, payload: bytes):
        if col.typid == T.T_NUMERIC:
            return T.decode_numeric(payload)
        if col.typid in (T.T_TEXT, T.T_VARCHAR, T.T_JSON, T.T_NAME, T.T_CHAR):
            return T._text(payload)
        if col.typid == T.T_BYTEA:
            return "\\x" + payload.hex()
        if col.typid == T.T_UUID:
            return str(T._uuid.UUID(bytes=payload[:16]))
        if col.typid == T.T_JSONB:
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
    """chunk_id -> concatenated payload, from pg_toast_<toast_oid>."""

    def __init__(self, path: Optional[str]):
        self.chunks: Dict[int, bytes] = {}
        self.ready = False
        if path and os.path.exists(path):
            self._load(path)

    def _load(self, path: str) -> None:
        segs = [path]
        i = 1
        while os.path.exists("%s.%d" % (path, i)):
            segs.append("%s.%d" % (path, i))
            i += 1
        per_chunk: Dict[int, List] = []
        for seg in segs:
            try:
                with open(seg, "rb") as fh:
                    data = fh.read()
            except OSError:
                continue
            for _pn, pg in iter_pages(data):
                for item in pg.tuples(include_deleted=False):
                    tup = item["tuple"]
                    try:
                        chunk_id = struct.unpack_from("<i", tup.body(), 0)[0]
                        seq = struct.unpack_from("<i", tup.body(), 4)[0]
                    except struct.error:
                        continue
                    chunk_data = tup.body()[8:]
                    per_chunk.append((chunk_id, seq, chunk_data))
        built: Dict[int, Dict[int, bytes]] = {}
        for cid, seq, data in per_chunk:
            built.setdefault(cid, {})[seq] = data
        for cid, seqs in built.items():
            self.chunks[cid] = b"".join(seqs[k] for k in sorted(seqs))
        self.ready = True

    def fetch(self, pointer: bytes) -> Optional[bytes]:
        """Resolve a TOAST external pointer (14B payload after the varlena
        1-byte header): va_tag u32, toast_typid u32, rawsize u32, extsize u32,
        value/rel u32, key u32.  The reassembled datum may still be pglz
        compressed (4B varlena header with bit30 + 4B rawsize + pglz data)."""
        if len(pointer) < 20:
            return None
        va_tag, _typid, rawsize = struct.unpack_from("<I I I", pointer, 0)[0:3]
        if va_tag != 18:                                  # VARATT_IS_EXTERNAL
            return None
        chunk_id = struct.unpack_from("<I", pointer, 12)[0]
        data = self.chunks.get(chunk_id)
        if data is None:
            return None
        data = data[:rawsize]
        # reassembled datum may be pglz-compressed (4B-C: total<<2|0x02,
        # then 4B rawsize + pglz stream)
        if len(data) >= 8:
            first = data[0]
            if first & 0x03 == 0x02:
                total = struct.unpack_from("<I", data, 0)[0] >> 2
                if 8 <= total <= len(data):
                    raw_len = struct.unpack_from("<I", data, 4)[0]
                    try:
                        out = T.pglz_decompress(data[8:total], raw_len)
                        if len(out) == raw_len:
                            return out
                    except Exception:
                        pass
        return data


def decode_file(path: str, columns: List, include_deleted: bool = True,
                include_residual: bool = True, toast_path: Optional[str] = None
                ) -> Dict[str, Any]:
    """Unload one heap file: live + dead + residual rows."""
    segs = [path]
    i = 1
    while os.path.exists("%s.%d" % (path, i)):
        segs.append("%s.%d" % (path, i))
        i += 1
    toast = ToastStore(toast_path)
    dec = RowDecoder(columns, toast_loader=toast)
    rows: List[Dict[str, Any]] = []
    stats = {"pages": 0, "bad_pages": 0, "live": 0, "dead": 0, "residual": 0}
    for seg in segs:
        try:
            with open(seg, "rb") as fh:
                data = fh.read()
        except OSError as e:
            return {"error": str(e), "rows": [], **stats}
        for pno, pg in iter_pages(data):
            stats["pages"] += 1
            for item in pg.tuples(include_deleted=True):
                tup = item["tuple"]
                try:
                    vals = dec.decode(tup)
                except Exception:
                    continue
                dead = tup.deleted
                if dead and not include_deleted:
                    continue
                stats["dead" if dead else "live"] += 1
                rows.append({"page": pno, "offset": item["offset"],
                             "state": "deleted" if dead else "live",
                             "xmin": tup.xmin, "xmax": tup.xmax,
                             "values": vals})
            if include_residual:
                for item in pg.brute_scan():
                    tup = item["tuple"]
                    if not tup.deleted:
                        continue
                    # only residue not already found via line pointers
                    if any(r["page"] == pno and r["offset"] == item["offset"]
                           for r in rows):
                        continue
                    try:
                        vals = dec.decode(tup)
                    except Exception:
                        continue
                    stats["residual"] += 1
                    rows.append({"page": pno, "offset": item["offset"],
                                 "state": "residual", "xmin": tup.xmin,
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


def write_csv(path: str, columns: List, rows: List[Dict[str, Any]],
              null: str = "") -> None:
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow([c.name for c in columns] + ["_page", "_state"])
        for r in rows:
            w.writerow(["" if v is None else
                        (v if not isinstance(v, (dict, list)) else
                         json.dumps(v, ensure_ascii=False))
                        for v in r["values"]] + [r["page"], r["state"]])


def write_sql(path: str, table: Table, columns: List,
              rows: List[Dict[str, Any]]) -> None:
    with open(path, "w", encoding="utf-8") as fh:
        for r in rows:
            vals = ", ".join(_sql_literal(v) for v in r["values"])
            fh.write("INSERT INTO %s VALUES (%s);\n" % (table.qname, vals))


def write_json(path: str, columns: List, rows: List[Dict[str, Any]]) -> None:
    names = [c.name for c in columns]
    with open(path, "w", encoding="utf-8") as fh:
        json.dump([dict(zip(names, r["values"]),
                        **{"_page": r["page"], "_state": r["state"]})
                   for r in rows], fh, ensure_ascii=False, indent=1,
                  default=str)
