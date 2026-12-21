"""mysqlrec.rowfmt - record-collection strategies + REDUNDANT row format.

Distilled from ibd2sql v2.x ``innodb_page/index.py``.

The old ``InnodbScanner.records()`` walked the record chain from the hard-coded
infimum offset (99) and could only recover rows whose next-pointers were intact.
That breaks on exactly the pages a salvage tool sees most: torn writes, clobbered
headers, partially overwritten pages.  ibd2sql ships three strategies; this
module ports them:

* **fast** - walk the page directory (``PAGE_N_DIR_SLOTS`` at the page tail).
  The directory survives even when the record chain is broken, because InnoDB
  updates it lazily.  This recovers rows from pages whose body is intact but
  whose infimum/next pointers are damaged.
* **try**  - brute-force scan every byte offset 99..pagesize-8 trying to parse
  a 5-byte record header.  Last resort for severely damaged pages.
* **free** - the deleted-record free list (``PAGE_FREE`` at offset 44).
  ``records()`` only sees live + delete-marked rows still on the normal chain;
  the free list holds rows InnoDB has already physically unlinked, which is the
  difference between "I got the deletes" and "I got the *purged* deletes".

It also adds **REDUNDANT** row-format support (5.7 system tables / legacy
tables) - detected from ``PAGE_N_HEAP`` bit 15 - which the old code did not
handle at all (P1 gap G1).
"""
from __future__ import annotations

import struct
from typing import Any, Dict, List, Optional, Sequence

# page header offsets (page header starts at FIL header end = 38)
PH_N_DIR_SLOTS = 38          # 2B
PH_HEAP_TOP = 40             # 2B
PH_N_HEAP = 42               # 2B - bit15 = format (0=compact, 1=redundant)
PH_FREE = 44                 # 2B - free (deleted) record list head
PH_N_RECS = 54               # 2B - live record count (matches ibd2sql)
PH_LEVEL = 64
PH_INDEX_ID = 66

F_INFIMUM = 99               # compact infimum record offset
F_INFIMUM_REDUNDANT = 101    # redundant infimum record offset
REC_HEADER_COMPACT = 5
REC_HEADER_REDUNDANT = 6
UINT32_MAX = 0xFFFFFFFF

STATUS_ORDINARY = 0
STATUS_INFIMUM = 2
STATUS_SUPREMUM = 3
INFO_DELETED = 0x2           # compact: bit 20 of the 3-byte info field


# ---------------------------------------------------------------------------
# format detection
# ---------------------------------------------------------------------------
ROW_FORMATS = {0: "REDUNDANT", 1: "COMPACT", 2: "COMPRESSED", 3: "DYNAMIC"}


def describe_row_format(pg: bytes, sdi_row_format=None) -> Dict[str, Any]:
    """Describe logical table row format and physical page record layout.

    DYNAMIC and COMPACT share compact record headers; DYNAMIC moves long
    variable-length values off-page. COMPRESSED uses a page-zip layout and
    must not be decoded as an ordinary uncompressed index page.
    """
    if isinstance(sdi_row_format, int) and not isinstance(sdi_row_format, bool):
        logical = ROW_FORMATS.get(sdi_row_format, "UNKNOWN")
    elif isinstance(sdi_row_format, str):
        logical = sdi_row_format.strip().upper()
        if logical.startswith("ROW_FORMAT="):
            logical = logical.split("=", 1)[1].strip()
    else:
        logical = "UNKNOWN"
    if logical not in ("REDUNDANT", "COMPACT", "DYNAMIC", "COMPRESSED"):
        logical = "UNKNOWN"
    physical = detect_format(pg) if len(pg) >= PH_N_HEAP + 2 else "unknown"
    return {
        "row_format": logical,
        "record_header_format": "redundant" if logical == "REDUNDANT" else "compact" if logical in ("COMPACT", "DYNAMIC", "COMPRESSED") else physical,
        "dynamic_off_page_lob": logical == "DYNAMIC",
        "compressed_page_layout": logical == "COMPRESSED",
        "page_zip_required": logical == "COMPRESSED",
        "page_zip_decoder_supported": False,
        "ordinary_page_decode_supported": logical != "COMPRESSED",
        "reason": ("COMPRESSED page-zip decoding is not implemented; refusing ordinary-page decode"
                   if logical == "COMPRESSED" else ""),
    }

def detect_format(pg: bytes) -> str:
    """``'compact'`` or ``'redundant'`` from PAGE_N_HEAP bit 15.

    InnoDB sets bit 15 of PAGE_N_HEAP to mark the NEW (compact/dynamic)
    format; 0 means OLD (redundant).  Falls back to an infimum-position
    heuristic when the page header is damaged."""
    if len(pg) > PH_N_HEAP + 2:
        n_heap = struct.unpack_from(">H", pg, PH_N_HEAP)[0]
        if n_heap:
            return "compact" if (n_heap & 0x8000) else "redundant"
    # heuristic: compact infimum data sits at 99, redundant at 101
    if len(pg) >= 107 and pg[99:107] == b"infimum\x00":
        return "compact"
    if len(pg) >= 109 and pg[101:109] == b"infimum\x00":
        return "redundant"
    return "compact"


def n_heap_records(pg: bytes) -> int:
    """Total heap records (live + deleted + 2 system), low 15 bits."""
    if len(pg) < PH_N_HEAP + 2:
        return 0
    return struct.unpack_from(">H", pg, PH_N_HEAP)[0] & 0x7FFF


def deleted_count(pg: bytes) -> int:
    """Purged/unlinked records = n_heap - n_recs - 2 (infimum+supremum)."""
    if len(pg) < PH_N_RECS + 2:
        return 0
    n_recs = struct.unpack_from(">H", pg, PH_N_RECS)[0]
    return max(0, n_heap_records(pg) - n_recs - 2)


# ---------------------------------------------------------------------------
# record header decoders
# ---------------------------------------------------------------------------
def _header_compact(pg: bytes, off: int) -> Optional[Dict[str, Any]]:
    """5-byte compact/dynamic header at record origin ``off``."""
    if off < REC_HEADER_COMPACT or off + 0 > len(pg) or off - REC_HEADER_COMPACT < 0:
        return None
    field = int.from_bytes(pg[off - 5:off - 2], "big")
    nxt = int.from_bytes(pg[off - 2:off], "big", signed=True)
    return {
        "origin": off,
        "status": field & 0x7,
        "heap_no": (field >> 3) & 0x1FFF,
        "n_owned": (field >> 16) & 0xF,
        "deleted": bool((field >> 20) & INFO_DELETED),
        "next": nxt,
    }


def _header_redundant(pg: bytes, off: int) -> Optional[Dict[str, Any]]:
    """6-byte redundant header: 4B info + 2B next."""
    if off < REC_HEADER_REDUNDANT:
        return None
    field = int.from_bytes(pg[off - 6:off - 2], "big")
    nxt = int.from_bytes(pg[off - 2:off], "big", signed=True)
    return {
        "origin": off,
        "status": STATUS_ORDINARY,          # redundant has no status bits
        "heap_no": (field >> 11) & 0x1FFF,
        "n_owned": (field >> 24) & 0xF,
        "deleted": bool((field >> 29) & 1),
        "next": nxt,
        "n_fields": (field >> 1) & 0x3FF,
        "short_flag": field & 1,
    }


# ---------------------------------------------------------------------------
# chain walk (the normal path - used for compact AND redundant)
# ---------------------------------------------------------------------------
def read_records_chain(pg: bytes, page_size: int = 0,
                       include_deleted: bool = True) -> List[Dict[str, Any]]:
    """Walk the infimum -> supremum record chain.  Format auto-detected."""
    ps = page_size or len(pg)
    fmt = detect_format(pg)
    start = F_INFIMUM_REDUNDANT if fmt == "redundant" else F_INFIMUM
    hdr = _header_compact if fmt == "compact" else _header_redundant
    out: List[Dict[str, Any]] = []
    off = start
    seen = set()
    first_user = start + 21
    while start <= off < ps - 4:
        if off in seen:
            break
        seen.add(off)
        h = hdr(pg, off)
        if h is None:
            break
        if h["status"] == STATUS_ORDINARY and off >= first_user:
            h["format"] = fmt
            out.append(h)
        if h["next"] == 0:
            break
        off += h["next"]
    return out


# ---------------------------------------------------------------------------
# fast: page-directory walk  (survives broken record chains)
# ---------------------------------------------------------------------------
def read_records_fast(pg: bytes, page_size: int = 0
                      ) -> List[Dict[str, Any]]:
    """Walk via the page directory at the page tail.

    Each directory slot is a 2-byte offset to a record that "owns" a run of
    records.  InnoDB writes the directory lazily, so it is often intact when
    the infimum/next chain is broken - this recovers rows those broken pages
    still hold."""
    ps = page_size or len(pg)
    if len(pg) < ps or len(pg) < PH_N_DIR_SLOTS + 2:
        return []
    n_slots = struct.unpack_from(">H", pg, PH_N_DIR_SLOTS)[0]
    if n_slots < 2 or n_slots > 1024:
        return []
    fmt = detect_format(pg)
    hdr = _header_compact if fmt == "compact" else _header_redundant
    # slots live in the page trailer, just before the 8-byte FIL trailer
    slots_start = ps - 8 - 2 * n_slots
    if slots_start < PH_LEVEL:
        return []
    out: List[Dict[str, Any]] = []
    seen = set()
    first_user = (F_INFIMUM_REDUNDANT if fmt == "redundant" else F_INFIMUM) + 21
    for i in range(n_slots):
        slot_off = slots_start + i * 2
        rec_off = struct.unpack_from(">H", pg, slot_off)[0]
        if rec_off < first_user or rec_off >= ps - 4:
            continue
        # walk the owned run: this record owns n_owned records starting here,
        # linked by next.  We just collect every record we can reach.
        cur = rec_off
        guard = 0
        while first_user <= cur < ps - 4 and guard < 4096:
            guard += 1
            if cur in seen:
                break
            seen.add(cur)
            h = hdr(pg, cur)
            if h is None:
                break
            h["format"] = fmt
            out.append(h)
            if h["next"] == 0 or h["n_owned"]:
                # an owner is the last in its run; stop this slot's run
                if h["n_owned"]:
                    break
            cur += h["next"]
    return out


# ---------------------------------------------------------------------------
# try: brute-force byte scan  (last resort)
# ---------------------------------------------------------------------------
def read_records_try(pg: bytes, page_size: int = 0
                     ) -> List[Dict[str, Any]]:
    """Try every byte offset for a plausible record header.

    A valid user record has status==0 (ordinary), a sane heap_no (2..n_heap)
    and a next pointer that lands inside the page.  We accept any such header
    and let the column decoder reject garbage later."""
    ps = page_size or len(pg)
    fmt = detect_format(pg)
    hdr = _header_compact if fmt == "compact" else _header_redundant
    n_heap = n_heap_records(pg) or 1024
    first_user = (F_INFIMUM_REDUNDANT if fmt == "redundant" else F_INFIMUM) + 21
    out: List[Dict[str, Any]] = []
    seen = set()
    for off in range(first_user, ps - 4):
        if off in seen:
            continue
        h = hdr(pg, off)
        if h is None:
            continue
        if h["status"] != STATUS_ORDINARY:
            continue
        if not (2 <= h["heap_no"] <= n_heap + 4):
            continue
        nxt = h["next"]
        if nxt == 0 or not (0 < off + nxt < ps):
            continue
        h["format"] = fmt
        out.append(h)
        seen.add(off)
    return out


# ---------------------------------------------------------------------------
# free: deleted-record free list  (purged rows still on disk)
# ---------------------------------------------------------------------------
def deleted_from_free(pg: bytes, page_size: int = 0
                      ) -> List[Dict[str, Any]]:
    """Recover records InnoDB has unlinked to the free list (``PAGE_FREE``).

    These rows are gone from the normal chain - ``records()`` never sees them -
    but their bytes are still on the page until the space is reused.  This is
    the deeper "recover the deletes" path: deleted-marked rows are one thing,
    purged rows are another."""
    ps = page_size or len(pg)
    if len(pg) < PH_FREE + 2:
        return []
    free_head = struct.unpack_from(">H", pg, PH_FREE)[0]
    if free_head == 0 or free_head < 100 or free_head >= ps - 4:
        return []
    fmt = detect_format(pg)
    hdr = _header_compact if fmt == "compact" else _header_redundant
    out: List[Dict[str, Any]] = []
    off = free_head
    seen = set()
    guard = 0
    while 100 <= off < ps - 4 and guard < 8192:
        guard += 1
        if off in seen:
            break
        seen.add(off)
        h = hdr(pg, off)
        if h is None:
            break
        h["format"] = fmt
        h["deleted"] = True          # free-list records are always deleted
        out.append(h)
        nxt = h["next"]
        if nxt == 0 or not (0 < off + nxt < ps):
            break
        off += nxt
    return out


# ---------------------------------------------------------------------------
# unified entry + Instant-DDL column filtering
# ---------------------------------------------------------------------------
def read_records(pg: bytes, page_size: int = 0, *,
                 strategy: str = "chain",
                 include_deleted: bool = True) -> List[Dict[str, Any]]:
    """Collect records with a chosen strategy: chain / fast / try / free."""
    if strategy == "fast":
        return read_records_fast(pg, page_size)
    if strategy == "try":
        return read_records_try(pg, page_size)
    if strategy == "free":
        return deleted_from_free(pg, page_size)
    return read_records_chain(pg, page_size, include_deleted)


def active_columns_for_version(cols: Sequence["Column"],
                               row_version: int) -> List["Column"]:
    """Instant-DDL (8.0.12+) column layout for a given row version.

    Each column carries ``version_added`` / ``version_dropped`` (filled from
    SDI ``se_private_data``).  A column is present for ``row_version`` when
    ``version_added <= row_version`` and (``version_dropped == 0`` or
    ``version_dropped > row_version``).  Rows whose record header has the
    INSTANT bit set carry a version number; this maps it to the column set
    that was in effect when the row was written."""
    if not row_version:
        return list(cols)
    return [c for c in cols
            if c.version_added <= row_version
            and (not c.version_dropped or c.version_dropped > row_version)]


__all__ = [
    "detect_format", "n_heap_records", "deleted_count",
    "read_records_chain", "read_records_fast", "read_records_try",
    "deleted_from_free", "read_records", "active_columns_for_version",
    "REC_HEADER_COMPACT", "REC_HEADER_REDUNDANT", "F_INFIMUM",
    "F_INFIMUM_REDUNDANT", "STATUS_ORDINARY", "INFO_DELETED",
]
