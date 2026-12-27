"""Recover InnoDB pages that lost their file ("rm -rf" / dead file system).

Scenario
--------
Someone did ``rm -f db/table.ibd`` (or wiped the whole datadir), yet the
pages are usually still on the medium - they only lost their directory entry.
The same happens after a file system level accident, when all that is left is
a ``dd`` image or the block device.

This module walks a raw source with a configurable step, recognises InnoDB
pages by their FIL header **and** CRC32C checksum, groups them by index id and
hands them to ``mysqlrec.innodb`` for row decoding.

Typical sources::

    /proc/<pid>/fd/<n>   file deleted but still held open by mysqld
    /dev/sdb1, disk.img  whole partition / image
    mysql/ibdata1        shared tablespace (dropped tables inside ibdata1)

Nothing is written: the source is opened read-only.

Record-level carving (DEEP)
---------------------------
A page whose first half is overwritten (e.g. the front 8 KB zeroed) lost its
FIL header, page directory anchors and infimum/supremum - page-level walking
is impossible, but records stored in the surviving upper half are intact.
``record_carve`` re-finds them column-aware: the 5 extra bytes before every
compact record carry a strictly constrained shape (heap_no 1.., status,
a plausible relative next-ptr), and ``parse_record_bytes`` validates the
varlen chain against the column spec, so garbage almost never parses.
Layout byte-verified against real MySQL 8.0.46 pages (extra[0]=info bits,
extra[1..2]=heap_no<<3|status, extra[3:5]=BE signed next delta - 188/188
records traversed on a live leaf, matching PAGE_N_RECS).
"""
from __future__ import annotations

import os
from typing import Any, Dict, Iterable, Iterator, List, Optional, Sequence, Tuple

from core.constants import LOG
from mysqlrec.innodb import (FIL_PAGE_INDEX, FIL_PAGE_SDI, InnodbScanner,
                             Column, page_report, parse_record_bytes)
from mysqlrec.pagereader import FIL_PAGE_COMPRESSED, PageError, decompress_page, logical_page_type

DEFAULT_STEP = 512


class CarveResult:
    """Pages recovered from a raw source, grouped by index id."""

    def __init__(self, path: str, page_size: int, step: int):
        self.path = path
        self.page_size = page_size
        self.step = step
        self.pages: List[Tuple[int, bytes, Dict[str, Any]]] = []
        self.scanned = 0

    @property
    def count(self) -> int:
        return len(self.pages)

    def by_index(self) -> Dict[int, List[Tuple[int, bytes, Dict[str, Any]]]]:
        out: Dict[int, List[Tuple[int, bytes, Dict[str, Any]]]] = {}
        for item in self.pages:
            idx = item[2].get("index_id", -1)
            out.setdefault(idx, []).append(item)
        return out

    def index_ids(self) -> List[int]:
        return sorted(k for k in self.by_index().keys() if k >= 0)


# ---------------------------------------------------------------------------
# page discovery
# ---------------------------------------------------------------------------
def _fil_header_plausible(page: bytes) -> bool:
    """Cheap structural sanity check for a page whose checksum failed.

    Real pages frequently survive with a broken checksum (an old
    ``innodb_checksum_algorithm``, a torn write, a partial overwrite) and
    still hold perfectly decodable rows; pure garbage almost never carries a
    sane FIL header.  ``FIL_PAGE_OFFSET`` (BE u32 @4) must be a real page
    number (never 0 for an index leaf, never FIL_NULL) and the page type
    filter has already been applied by the caller."""
    page_no = int.from_bytes(page[4:8], "big")
    if page_no == 0 or page_no >= 0xFFFFFFFF - 1:   # 0 / FIL_NULL
        return False
    prev = int.from_bytes(page[0 + 8:12], "big")
    nxt = int.from_bytes(page[12:16], "big")
    for ptr in (prev, nxt):
        if ptr != 0xFFFFFFFF and ptr >= 0xFFFFFFFF - 1:
            return False
    return True


def iter_pages(path: str, page_size: int = 16384, step: int = DEFAULT_STEP,
               start: int = 0, end: Optional[int] = None,
               types: Sequence[int] = (FIL_PAGE_INDEX, FIL_PAGE_SDI),
               chunk: int = 4 << 20,
               include_damaged: bool = True,
               deep: bool = False
               ) -> Iterator[Tuple[int, bytes, Dict[str, Any]]]:
    """Yield (offset, page_bytes, report) for every InnoDB page found.

    The scan is unaligned by default: a page is accepted whenever its own
    checksum validates, so pages that do not start on a page_size boundary are
    still recovered.  ``step`` controls the granularity (512 = sector aligned,
    ``step=page_size`` = fast aligned-only scan).

    Pages whose checksum does not validate are still yielded (marked
    ``rep["damaged"] = True``) when their FIL header is structurally plausible
    - a checksum mismatch alone must not lose the page; the row decoder
    decides what it can salvage.  Pass ``include_damaged=False`` for the old
    strict behaviour.

    ``deep=True`` additionally yields NON-empty pages whose FIL header is
    gone entirely (type not recognisable, e.g. the front half overwritten) -
    marked ``rep["deep"] = True``; only ``record_carve`` can decode those,
    and its own validation gates the output.
    """
    step = max(1, int(step))
    if page_size not in (1024, 2048, 4096, 8192, 16384, 32768, 65536) or chunk <= 0:
        raise ValueError("invalid carving page size or chunk size")
    try:
        fh = open(path, "rb")
    except OSError as e:
        raise IOError("cannot open %s: %s" % (path, e))
    with fh:
        pos = int(start or 0)
        while True:
            if end is not None and end - pos < page_size:
                return
            fh.seek(pos)
            window = chunk + page_size
            blob = fh.read(min(window, end - pos) if end is not None else window)
            if len(blob) < page_size:
                return
            limit = min(chunk, len(blob) - page_size + 1)
            for i in range(0, limit, step):
                page = blob[i:i + page_size]
                compressed = int.from_bytes(page[24:26], "big") == FIL_PAGE_COMPRESSED
                if compressed:
                    if types and logical_page_type(page) not in types:
                        continue
                    try:
                        page = decompress_page(page, page_size)
                    except PageError:
                        continue
                rep = page_report(page, page_size)
                if rep["empty"]:
                    continue
                if types and rep["type"] not in types:
                    if not deep or (pos + i) % page_size:
                        continue
                    rep = dict(rep)
                    rep["deep"] = True      # header-lost candidate
                    rep["offset"] = pos + i
                    yield pos + i, page, rep
                    continue
                if not rep["ok"]:
                    if compressed or not include_damaged or not _fil_header_plausible(page):
                        continue
                    rep = dict(rep)
                    rep["damaged"] = True
                rep["offset"] = pos + i
                if compressed:
                    rep["transparent_compression"] = True
                yield pos + i, page, rep
            if len(blob) < window:
                return
            pos += ((limit + step - 1) // step) * step


def carve(path: str, page_size: int = 16384, step: int = DEFAULT_STEP,
          start: int = 0, end: Optional[int] = None, limit: int = 0,
          source_size: int = 0, deep: bool = False) -> CarveResult:
    """Scan ``path`` and collect every valid InnoDB page."""
    res = CarveResult(path, page_size, step)
    total = source_size
    if not total:
        try:
            total = os.path.getsize(path)
        except OSError:
            total = 0
    for off, page, rep in iter_pages(path, page_size=page_size, step=step,
                                     start=start, end=end, deep=deep):
        res.pages.append((off, page, rep))
        if limit and len(res.pages) >= limit:
            break
    res.scanned = total
    LOG.debug("carve: %d page(s) found in %s", res.count, path)
    return res


# ---------------------------------------------------------------------------
# row recovery from carved pages
# ---------------------------------------------------------------------------
def recover_rows(result: CarveResult, cols: Sequence[Column],
                 pk_count: int = 1, index_id: Optional[int] = None,
                 include_deleted: bool = False, limit: int = 0,
                 include_damaged: bool = True, deep: bool = False, on_rejected=None
                 ) -> List[Dict[str, Any]]:
    """Decode rows out of carved pages (works without any data dictionary).

    Pages carved with a failed checksum (``rep["damaged"]``) are decoded too
    by default - a checksum mismatch usually means a stale/old-style checksum,
    not garbage; pass ``include_damaged=False`` to skip them.

    ``deep=True``: header-lost pages (``rep["deep"]``, from ``iter_pages``)
    are decoded with ``record_carve`` - column-aware record carving that
    re-finds rows in the surviving part of a page whose FIL header, page
    directory and infimum/supremum anchors are gone."""
    rows: List[Dict[str, Any]] = []
    for off, page, rep in result.pages:
        if rep.get("damaged") and not include_damaged:
            continue
        if index_id is not None and rep.get("index_id") != index_id:
            continue
        if rep.get("deep"):
            if not deep:
                continue
            for origin, parsed in record_carve(page, cols, pk_count,
                                               page_size=result.page_size):
                if parsed is None:
                    continue
                parsed["_offset"] = off
                parsed["_origin"] = origin
                parsed["_deep"] = True
                rows.append(parsed)
                if limit and len(rows) >= limit:
                    return rows
            continue
        if rep.get("type") != FIL_PAGE_INDEX:
            continue
        sc = InnodbScanner.from_bytes(page, result.page_size)

        def reject(_page, origin, reason):
            if on_rejected is not None:
                on_rejected(off, origin, reason)

        for parsed in sc.iter_rows(cols, pk_count=pk_count, include_deleted=include_deleted,
                                   pages=[0], skip_corrupt=False, on_rejected=reject):
            parsed.pop("_page")
            parsed["_offset"] = off
            parsed["_index_id"] = rep.get("index_id", -1)
            parsed["_damaged"] = bool(rep.get("damaged"))
            if not include_deleted:
                parsed.pop("_deleted")
            rows.append(parsed)
            if limit and len(rows) >= limit:
                return rows
    return rows


# ---------------------------------------------------------------------------
# record-level carving (header-lost pages)
# ---------------------------------------------------------------------------
def _extra_bytes_plausible(pg: bytes, o: int, page_size: int) -> bool:
    """Cheap prefilter on the 5 extra bytes before a compact record origin.

    Layout (byte-verified against real MySQL 8.0.46 leaf pages): info bits,
    heap_no high byte, heap_no low bits | status (3), then a BE signed
    16-bit next-record delta.  Anything but an ordinary/node record with a
    sane heap number and a next pointer staying inside the page is rejected.
    """
    if o < 5:
        return False
    field = int.from_bytes(pg[o - 5:o - 2], "big")
    status = field & 7
    if status not in (0, 1):
        return False
    if field & 0x800000:                  # top info byte must be small
        return False
    heap_no = (field >> 3) & 0x1FFF
    # a 16K page physically holds < ~3200 minimal records; the bound is
    # generous on purpose (heap numbering is a page variable)
    if not (1 <= heap_no <= 8000):
        return False
    nxt = int.from_bytes(pg[o - 2:o], "big", signed=True)
    if nxt == 0 or abs(nxt) >= page_size - 10:
        return False
    if o + nxt < 5 or o + nxt >= page_size - 10:
        return False
    return True


def record_carve(page: bytes, cols: Sequence[Column], pk_count: int = 1,
                 page_size: int = 0, start: int = 0, limit: int = 0
                 ) -> List[Tuple[int, Dict[str, Any]]]:
    """Column-aware record carving of one header-lost page image.

    Brute-scans candidate origins; every hit is validated by the extra-byte
    shape and a full ``parse_record_bytes`` decode, then the record chain
    (next deltas) is followed to pick up the remaining rows without further
    scanning.

    Noise gate is RELATIVE, not an absolute constant (each environment is a
    variable): within one page the genuine record population forms the
    dominant decodable chain, so chains shorter than half of the longest
    chain are byte coincidences inside garbage and are dropped; a page
    whose longest chain is short falls back to keeping chains >= 2 (a lone
    "record" nothing links from is almost always noise).  Real-data check
    (MySQL 8.0.46, 199-row leaf, front half zeroed): threshold = 92//2
    keeps all 92 true rows and drops 584 garbage chains.  Returns
    [(origin, values)] sorted by origin (file order = logical order for
    leaf pages)."""
    ps = page_size or len(page)
    hi = ps - 10                          # keep clear of the page directory
    chains: List[List[int]] = []
    claimed: set = set()
    o = 127 if not start else max(start, 5)
    while o <= hi:
        if o not in claimed and _extra_bytes_plausible(page, o, ps):
            if parse_record_bytes(page, o, cols, pk_count, ps) is not None:
                # follow the record chain from this origin
                chain: List[int] = []
                cur = o
                while True:
                    if cur in claimed or cur in chain:
                        break
                    if cur != o and not _extra_bytes_plausible(page, cur,
                                                               ps):
                        break             # e.g. the supremum terminator
                    rec = parse_record_bytes(page, cur, cols, pk_count, ps)
                    if rec is None:
                        break
                    chain.append(cur)
                    if limit and len(chain) >= limit:
                        break
                    nxt = int.from_bytes(page[cur - 2:cur], "big",
                                         signed=True)
                    if nxt == 0 or not (5 <= cur + nxt <= hi):
                        break
                    cur += nxt
                if chain:
                    chains.append(chain)
                    claimed.update(chain)
        o += 1
    longest = max((len(c) for c in chains), default=0)
    keep = max(2, longest // 2)
    found: Dict[int, Dict[str, Any]] = {}
    for chain in chains:
        if len(chain) < keep:
            continue
        for c in chain:
            if c not in found:
                found[c] = parse_record_bytes(page, c, cols, pk_count, ps)
    return sorted((k, v) for k, v in found.items() if v is not None)


def describe(result: CarveResult) -> str:
    """Human readable summary of a carve run."""
    damaged = sum(1 for _o, _p, r in result.pages if r.get("damaged"))
    lines = ["Source        : %s" % result.path,
             "Scanned bytes : %d" % result.scanned,
             "Page size     : %d, step %d"
             % (result.page_size, result.step),
             "Pages found   : %d" % result.count]
    if damaged:
        lines.append("  (checksum-damaged but structurally plausible: %d "
                      "- rows salvageable, verify against truth)" % damaged)
    if result.count:
        by = result.by_index()
        lines.append("Index pages by index_id:")
        for idx in sorted(by):
            label = "unknown" if idx < 0 else str(idx)
            lines.append("  index_id %-10s %d page(s)" % (label, len(by[idx])))
            if idx >= 0:
                offs = [o for o, _p, _r in by[idx][:5]]
                lines.append("      first offsets: %s"
                             % ", ".join(str(o) for o in offs))
    return "\n".join(lines)
