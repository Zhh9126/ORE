"""pgrec.carve: carve heap pages out of raw devices / orphaned files.

Used when the filesystem is gone (rm, reformatted volume, ransomware-mangled
directory): scans a byte stream for plausible PostgreSQL heap pages -
pd_pagesize_version == 4, sane pd_lower/pd_upper - then extracts tuples with
the brute scanner (no dictionary needed; provide COLS= like the MySQL path).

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
from typing import Any, Dict, List

from pgrec.pages import BLOCKSZ, PAGE_HEADER_SZ, HeapTuple, PAGE_LAYOUT_VSN, Page
from pgrec.recover import RowDecoder

# pd_pagesize_version lives at header offset 18 (uint16 LE): low byte is the
# layout version, constant for every page -> perfect byte-scan prefilter.
_PV_OFF = 18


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
    if (pv & 0xFF) != PAGE_LAYOUT_VSN:
        return False
    if not (PAGE_HEADER_SZ <= lower <= BLOCKSZ):
        return False
    if not (lower <= upper <= special):          # line pointers grow down,
        return False                             # tuples pushed from the top
    if special > BLOCKSZ:
        return False
    return (lower - PAGE_HEADER_SZ) >= 4         # >=1 (ItemPointer=4B)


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


def carve(source: str, columns: List, out_path: str,
          step: int = BLOCKSZ, max_pages: int = 0,
          align: int = 512) -> Dict[str, Any]:
    """Scan ``source`` (file or device), decode candidate pages, write CSV.

    ``align=512`` (default): 512-byte grid - fast, correct for every intact
    tablespace layout.  ``align=1``: byte-level scan that also recovers pages
    sitting at non-sector-aligned offsets (carved/reassembled blobs).
    Returns stats; zero dictionary needed (user-supplied COLS)."""
    if step < 512:
        step = 512
    align = 1 if int(align) == 1 else 512
    dec = RowDecoder(columns)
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
                try:
                    vals = dec.decode(tup)
                except Exception:
                    continue
                rows.append({"page": off // BLOCKSZ,
                             "page_offset": off,
                             "offset": item["offset"],
                             "state": "deleted" if tup.deleted else "live",
                             "values": vals})
    if out_path:
        import csv
        with open(out_path, "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow([c.name for c in columns]
                       + ["_page", "_page_offset", "_state"])
            for r in rows:
                w.writerow([("" if v is None else v) for v in r["values"]] +
                           [r["page"], r["page_offset"], r["state"]])
    return {"pages_seen": pages_seen, "pages_hit": pages_hit,
            "rows": len(rows), "out": out_path}
