"""pgrec.carve: carve heap pages out of raw devices / orphaned files.

Used when the filesystem is gone (rm, reformatted volume, ransomware-mangled
directory): scans a byte stream for plausible PostgreSQL heap pages -
pd_pagesize_version == 4, sane pd_lower/pd_upper - then extracts tuples with
the brute scanner (no dictionary needed; provide COLS= like the MySQL path).
"""
from __future__ import annotations

import os
from typing import Any, Dict, List, Optional

from pgrec.pages import BLOCKSZ, PAGE_HEADER_SZ, HeapTuple, PAGE_LAYOUT_VSN
from pgrec.recover import RowDecoder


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


def carve(source: str, columns: List, out_path: str,
          step: int = BLOCKSZ, max_pages: int = 0) -> Dict[str, Any]:
    """Scan ``source`` (file or device) block-aligned, decode candidate pages,
    write CSV.  Returns stats; zero dictionary needed (user-supplied COLS)."""
    if step < 512:
        step = 512
    dec = RowDecoder(columns)
    rows: List[Dict[str, Any]] = []
    pages_hit = 0
    pages_seen = 0
    size = os.path.getsize(source)
    with open(source, "rb") as fh:
        off = 0
        while off + BLOCKSZ <= size:
            fh.seek(off)
            blk = fh.read(BLOCKSZ)
            off += step
            pages_seen += 1
            if max_pages and pages_seen > max_pages:
                break
            if not _plausible_page(blk):
                continue
            pages_hit += 1
            try:
                from pgrec.pages import Page
                pg = Page(blk)
            except Exception:
                pass
            items = list(pg.tuples(include_deleted=True))
            if not items:
                items = pg.brute_scan()
            for item in items:
                tup: HeapTuple = item["tuple"]
                try:
                    vals = dec.decode(tup)
                except Exception:
                    continue
                rows.append({"page": off // step - 1, "offset": item["offset"],
                             "state": "deleted" if tup.deleted else "live",
                             "values": vals})
    if out_path:
        import csv
        with open(out_path, "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow([c.name for c in columns] + ["_page", "_state"])
            for r in rows:
                w.writerow([("" if v is None else v) for v in r["values"]] +
                           [r["page"], r["state"]])
    return {"pages_seen": pages_seen, "pages_hit": pages_hit,
            "rows": len(rows), "out": out_path}
