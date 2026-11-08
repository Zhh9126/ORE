"""pgrec.carve: carve heap pages out of raw devices / orphaned files.

Used when the filesystem is gone (rm, reformatted volume, ransomware-mangled
directory): scans a byte stream for plausible PostgreSQL heap pages -
pd_pagesize_version == 4, sane pd_lower/pd_upper - then extracts tuples with
the brute scanner (no dictionary needed; provide COLS= to decode types, or
leave COLS out for raw tuple evidence when even the catalogue is gone).

Two scan modes:

* ``step``-grid (default, sector aligned) - fast, covers every normally
  laid-out tablespace file / device;
* byte-level (``align=1``) - a prefiltered scan for pages that lost their
  alignment (reassembly artefacts, shifted extents, carved blobs).  A page
  header can only sit at an offset where ``pd_pagesize_version``'s layout
  version byte appears, so the byte scan touches at most a few percent of
  the stream.
"""
from __future__ import annotations

import os
import re
from typing import Any, Dict, List, Optional

from pgrec.pages import (BLOCKSZ, PAGE_HEADER_SZ, HeapTuple,
                         PAGE_LAYOUT_VSN, KES_VERSION_NIBBLES, Page,
                         detect_kes_shift)
from pgrec.recover import RowDecoder

# pd_pagesize_version lives at header offset 18 (uint16 LE): low byte is the
# layout version, constant for every page -> perfect byte-scan prefilter.
_PV_OFF = 18


def _geometry_ok(lower: int, upper: int, special: int, hdr: int) -> bool:
    if not (hdr <= lower <= BLOCKSZ):
        return False
    if not (lower <= upper <= special):          # line pointers grow down,
        return False                             # tuples pushed from the top
    if special > BLOCKSZ:
        return False
    return (lower - hdr) >= 4                    # >=1 (ItemPointer=4B)


def _plausible_page(blk: bytes) -> bool:
    if len(blk) < BLOCKSZ:
        return False
    # PageHeaderData: pd_lsn is TWO uint32 (lo, hi), then cks/flags/lower/
    # upper/special/pagesize_version as 2-byte fields and prune_xid (4).
    # The previous binding was shifted one slot (flags read as lower etc)
    # so every real heap page was rejected as implausible.
    (_lsn_lo, _lsn_hi, _cks, _flags, lower, upper, special,
     pv, _prune) = __import__("struct").unpack_from(
        "<I I H H H H H H I", blk, 0)
    if (pv & 0xFF) == PAGE_LAYOUT_VSN:
        return _geometry_ok(lower, upper, special, PAGE_HEADER_SZ)
    # KingBase V9 security builds prefix the standard header with an
    # even-sized KES block (30/32 bytes seen on real V9R1/V9R3 files).
    # Page() already decodes that layout; the candidate filter must not
    # reject it up front (171 KES heap: pages_hit=0 before this fix).
    shift = detect_kes_shift(blk)
    if not shift:
        return False
    _kflags, klower, kupper, kspecial, kpv = \
        __import__("struct").unpack_from("<H H H H H", blk, 10 + shift)
    if (kpv & 0xFF) not in KES_VERSION_NIBBLES:
        return False
    hdr = (PAGE_HEADER_SZ + shift + 3) & ~3
    return _geometry_ok(klower, kupper, kspecial, hdr)


def _iter_candidates(fh, size: int, step: int, align: int):
    """Yield (offset, 8K block) candidates.

    align > 1: plain grid scan at ``step`` granularity.
    align == 1: byte-level scan, prefiltered on the constant layout-version
    byte at page offset 18 (blocks that fail the prefilter are never
    materialised, so the cost is a memchr-style walk, not a full re-read).
    """
    chunk = 4 << 20
    if align > 1:
        off = 0
        while off + BLOCKSZ <= size:
            fh.seek(off)
            blk = fh.read(BLOCKSZ)
            if len(blk) < BLOCKSZ:
                return
            yield off, blk
            off += step
        return
    # byte-level prefilter scan
    pos = 0
    while pos < size:
        fh.seek(pos)
        buf = fh.read(chunk + BLOCKSZ)
        if len(buf) < BLOCKSZ:
            return
        max_start = len(buf) - BLOCKSZ        # inclusive: block must fit
        needle = bytes([PAGE_LAYOUT_VSN])
        idx = buf.find(needle, _PV_OFF)
        while 0 <= idx:
            start = idx - _PV_OFF
            if 0 <= start <= max_start:
                yield pos + start, buf[start:start + BLOCKSZ]
            idx = buf.find(needle, idx + 1)
        pos += chunk


#: Columns emitted when no layout at all is available (no catalog, no COLS).
RAW_COLUMNS = ("_page", "_page_offset", "_offset", "_state", "_natts",
               "_length", "_text", "_hex")


def _raw_evidence(tup: HeapTuple, page: int, page_offset: int,
                  offset: int, state: str,
                  hex_limit: int = 512) -> List[Any]:
    """Preserve one tuple without inventing column boundaries or types.

    ``_text`` is a finding aid (printable runs, UTF-8 tolerant), ``_hex`` is
    the evidence that can be decoded later once the layout is known.  Nothing
    here claims a recovered value is a specific SQL type.
    """
    body = tup.body()
    runs = [m.group().decode("utf-8", "replace") for m in
            re.finditer(rb"[\x20-\x7e\x80-\xff]{3,}", body)]
    text = "|".join(runs)[:512]
    shown = body[:max(0, hex_limit)]
    hx = shown.hex()
    if len(body) > len(shown):
        hx += "...(%d bytes total)" % len(body)
    return [page, page_offset, offset, state, tup.natts, len(body), text, hx]


def carve(source: str, columns: Optional[List], out_path: str,
          step: int = BLOCKSZ, max_pages: int = 0,
          align: int = 512, hex_limit: int = 512) -> Dict[str, Any]:
    """Scan ``source`` (file or device), decode candidate pages, write CSV.

    ``align=512`` (default): 512-byte grid - fast, correct for every intact
    tablespace layout.  ``align=1``: byte-level scan that also recovers pages
    sitting at non-sector-aligned offsets (carved/reassembled blobs).

    With ``columns`` the tuples are decoded against a user-supplied layout
    (no catalog needed).  With ``columns`` empty the tool falls back to
    *raw evidence* mode: every surviving tuple is emitted with its page
    offset, attribute count and bytes, without guessing types.  This is the
    last-resort path when the data file is all that remains.
    """
    if step < 512:
        step = 512
    align = 1 if int(align) == 1 else 512
    raw_mode = not columns
    dec = None if raw_mode else RowDecoder(columns)
    rows: List[Dict[str, Any]] = []
    pages_hit = 0
    pages_seen = 0
    size = os.path.getsize(source)
    with open(source, "rb") as fh:
        seen_pages = set()
        for off, blk in _iter_candidates(fh, size, step, align):
            pages_seen += 1
            if max_pages and pages_seen > max_pages:
                break
            if off in seen_pages or not _plausible_page(blk):
                continue
            seen_pages.add(off)
            try:
                pg = Page(blk)
            except Exception:
                continue          # header plausible, body unparseable
            pages_hit += 1
            items = list(pg.tuples(include_deleted=True))
            if not items:
                items = pg.brute_scan()
            for item in items:
                tup: HeapTuple = item["tuple"]
                state = "deleted" if tup.deleted else "live"
                if raw_mode:
                    rows.append({"values": _raw_evidence(
                        tup, off // BLOCKSZ, off, item["offset"], state,
                        hex_limit)})
                    continue
                try:
                    vals = dec.decode(tup)
                except Exception:
                    continue
                rows.append({"page": off // BLOCKSZ,
                             "page_offset": off,
                             "offset": item["offset"],
                             "state": state,
                             "values": vals})
    if out_path:
        import csv
        with open(out_path, "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            if raw_mode:
                w.writerow(list(RAW_COLUMNS))
                for r in rows:
                    w.writerow(r["values"])
            else:
                w.writerow([c.name for c in columns]
                           + ["_page", "_page_offset", "_state"])
                for r in rows:
                    w.writerow([("" if v is None else v) for v in r["values"]]
                               + [r["page"], r["page_offset"], r["state"]])
    return {"pages_seen": pages_seen, "pages_hit": pages_hit,
            "rows": len(rows), "out": out_path, "raw": raw_mode}
