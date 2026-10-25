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
"""
from __future__ import annotations

import os
from typing import Any, Dict, Iterable, Iterator, List, Optional, Sequence, Tuple

from core.constants import LOG
from mysqlrec.innodb import (FIL_PAGE_INDEX, FIL_PAGE_SDI, InnodbScanner,
                             Column, page_report)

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
               include_damaged: bool = True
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
    """
    step = max(1, int(step))
    try:
        fh = open(path, "rb")
    except OSError as e:
        raise IOError("cannot open %s: %s" % (path, e))
    with fh:
        pos = int(start or 0)
        while True:
            if end is not None and pos >= end:
                return
            fh.seek(pos)
            blob = fh.read(chunk + page_size)
            if len(blob) < page_size:
                return
            limit = min(chunk, len(blob) - page_size + 1)
            for i in range(0, limit, step):
                page = blob[i:i + page_size]
                rep = page_report(page, page_size)
                if rep["empty"]:
                    continue
                if types and rep["type"] not in types:
                    continue
                if not rep["ok"]:
                    if not include_damaged or not _fil_header_plausible(page):
                        continue
                    rep = dict(rep)
                    rep["damaged"] = True
                rep["offset"] = pos + i
                yield pos + i, page, rep
            if len(blob) < chunk + page_size:
                return
            pos += chunk


def carve(path: str, page_size: int = 16384, step: int = DEFAULT_STEP,
          start: int = 0, end: Optional[int] = None, limit: int = 0,
          source_size: int = 0) -> CarveResult:
    """Scan ``path`` and collect every valid InnoDB page."""
    res = CarveResult(path, page_size, step)
    total = source_size
    if not total:
        try:
            total = os.path.getsize(path)
        except OSError:
            total = 0
    for off, page, rep in iter_pages(path, page_size=page_size, step=step,
                                     start=start, end=end):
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
                 include_damaged: bool = True
                 ) -> List[Dict[str, Any]]:
    """Decode rows out of carved pages (works without any data dictionary).

    Pages carved with a failed checksum (``rep["damaged"]``) are decoded too
    by default - a checksum mismatch usually means a stale/old-style checksum,
    not garbage; pass ``include_damaged=False`` to skip them."""
    rows: List[Dict[str, Any]] = []
    for off, page, rep in result.pages:
        if rep.get("damaged") and not include_damaged:
            continue
        if index_id is not None and rep.get("index_id") != index_id:
            continue
        if rep.get("type") != FIL_PAGE_INDEX:
            continue
        sc = InnodbScanner.from_bytes(page, result.page_size)
        if sc.page_info(0)["level"] != 0:
            continue                      # skip non-leaf pages
        for rec in sc.records(0):
            if rec["deleted"] and not include_deleted:
                continue
            parsed = sc.parse_record(0, rec["origin"], cols, pk_count)
            if parsed is None:
                continue
            parsed["_offset"] = off
            parsed["_index_id"] = rep.get("index_id", -1)
            parsed["_damaged"] = bool(rep.get("damaged"))
            if include_deleted:
                parsed["_deleted"] = rec["deleted"]
            rows.append(parsed)
            if limit and len(rows) >= limit:
                return rows
    return rows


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
