"""dmrec.pages: DM8/DM9 heap page parsing.

Page header (all little-endian), distilled from the dmdul research docs and
re-calibrated against a live DM8 server (32K pages)::

======  ====  =============  ====================================
offset  size  field          notes
======  ====  =============  ====================================
0x00    2     group_id       tablespace group
0x02    2     file_id        file within group
0x04    4     page_no        page number inside the file
0x08    6     prev_ref       u16 file + u32 page; FF*6 = none
0x0E    6     next_ref       same format
0x14    4     page_kind      0x14 data / 0x15 root / 0x16 overflow /
                             0x20 LOB / 0x22 long-row
0x18    4     checksum       CRC32/CRC32C depending on PAGE_CHECK
0x1C    4     (scn?)         candidate interpretation
0x24    2     n_slot         slot count (may exceed live rows)
0x26    2     free_end       end of the row area
0x2C    2     n_rec          directory record counter
0x2E    2     free_row_head  0xFFFF = no free chain
0x38    2     tree_level     0 = leaf
0x3A    4     storage_id     owning storage object (low 16 bits = segment)
======  ====  =============  ====================================

Row layout (calibrated on a live DM8 instance, both the heap and the
clustered-table case)::

    [2-byte length word, BIG-endian, bit15 = deleted flag]
    [column metadata bitmap, ceil(ncols/4) bytes, 2 bits per column]
    [fixed-width columns]
    [variable-width columns]
    [transaction tail - variable length, 18..19 bytes on the samples]

The length word counts the word itself, so a row that starts at offset
``s`` occupies ``[s, s + length)`` and the *next* row starts at ``s +
length``.  The row area of a page is the contiguous range ``[0x40,
free_end)`` and the rows tile it exactly - which is what
:func:`_chain_rows` reconstructs.
"""
from __future__ import annotations

import struct
from dataclasses import dataclass, field
from typing import List, Optional, Tuple

PAGE_KIND_DATA = 0x14
PAGE_KIND_BTREE_INTERNAL = 0x15
PAGE_KIND_OVERFLOW = 0x16
PAGE_KIND_LOB = 0x20
PAGE_KIND_LONGROW = 0x22

PAGE_KIND_NAMES = {
    PAGE_KIND_DATA: "data",
    PAGE_KIND_BTREE_INTERNAL: "btree-internal",
    PAGE_KIND_OVERFLOW: "overflow",
    PAGE_KIND_LOB: "lob",
    PAGE_KIND_LONGROW: "long-row",
}

VALID_PAGE_SIZES = (4096, 8192, 16384, 32768)

TRX_TAIL_SIZE = 19
ROW_HEADER_SIZE = 2
ROW_AREA_START = 0x40
MIN_ROW_SIZE = ROW_HEADER_SIZE + TRX_TAIL_SIZE      # 21 bytes

# the slot directory always ends 10 bytes before the page end and the two
# outermost slots are sentinels (0x005a / 0x0052) on the live instance
SLOT_TAIL_GAP = 10
SLOT_SENTINELS = (0x005A, 0x0052)


def protection_tail_size(page_size: int) -> int:
    """Tail size beyond the slot directory.  8K pages have a fixed 8-byte
    tail; 16/32K pages carry the protection tail (per dmdul research:
    (page_size/4096 - 1) * 4 + 12)."""
    if page_size <= 8192:
        return 8
    return (page_size // 4096 - 1) * 4 + 12


@dataclass
class DMPage:
    """Parsed DM heap page."""

    page_no: int
    group_id: int
    file_id: int
    page_kind: int
    n_slot: int
    n_rec: int
    free_end: int
    free_row_head: int
    tree_level: int
    storage_id: int
    page_size: int
    slot_start: int
    rows: List[dict] = field(default_factory=list)
    bad_slots: int = 0
    damage: List[str] = field(default_factory=list)

    @property
    def is_data_page(self) -> bool:
        return self.page_kind == PAGE_KIND_DATA


def _row_state_word(raw: bytes, off: int, page_size: int = 32768):
    """Row length/status word.  Byte order is not fixed across page
    rewrites (the same logical page was observed both ``25 00`` and ``00
    25``); accept whichever order yields a plausible length."""
    wle = struct.unpack_from("<H", raw, off)[0]
    wbe = struct.unpack_from(">H", raw, off)[0]
    for w in (wbe, wle):
        if 8 <= (w & 0x7FFF) <= page_size:
            return w & 0x7FFF, bool(w & 0x8000)
    return wle & 0x7FFF, bool(wle & 0x8000)


def _chain_rows(pg: bytes, free_end: int):
    """Reconstruct the row chain that tiles ``[X, free_end)``.

    Every row of the area starts with a big-endian length word that counts
    the word itself, so a row ``[q, p)`` satisfies ``word(q) == p - q``.
    The rows therefore form a path in a graph whose edges are known from
    the bytes; a dynamic program over the area finds the longest such path
    that ends exactly at ``free_end``.  The longest path wins because a
    stale byte inside a row can imitate a length word, but it can never
    imitate a whole run of them.
    """
    nbytes = min(free_end, len(pg)) - ROW_AREA_START
    if nbytes < MIN_ROW_SIZE:
        return []
    n = nbytes // 2
    # rows may start on any byte offset, so the area is scanned twice:
    # once on the even offsets and once on the odd ones
    try:
        scans = (struct.unpack_from(">%dH" % n, pg, ROW_AREA_START),
                 struct.unpack_from(">%dH" % n, pg, ROW_AREA_START + 1))
    except struct.error:
        return []
    ends: dict = {}
    for parity, words in enumerate(scans):
        for i, w in enumerate(words):
            ln = w & 0x7FFF
            q = ROW_AREA_START + 2 * i + parity
            if ln < MIN_ROW_SIZE or q + ln > free_end:
                continue
            ends.setdefault(q + ln, []).append(q)
    best: dict = {}
    choice: dict = {}
    for p in range(ROW_AREA_START, free_end + 1):
        opts = ends.get(p)
        if not opts:
            continue
        bq, bc = 0, None
        for q in opts:
            c = best.get(q, 0)
            if bc is None or c > bq or (c == bq and q < bc):
                bq, bc = c, q
        if bc is not None:
            best[p] = bq + 1
            choice[p] = bc
    anchor = free_end if free_end in best else None
    if anchor is None:
        if not best:
            return []
        anchor = max(best, key=lambda p: (best[p], p))
    out: List[dict] = []
    p = anchor
    while p in choice:
        q = choice[p]
        w = struct.unpack_from(">H", pg, q)[0]
        ln = w & 0x7FFF
        out.append({"offset": q, "length": ln,
                    "deleted": bool(w & 0x8000),
                    "body": pg[q + ROW_HEADER_SIZE:q + ln],
                    "slot": -1, "src": "chain"})
        p = q
    out.reverse()
    return out


def _slot_rows(pg: bytes, page_size: int, free_end: int, *, tail=8, salvage=False):
    """Row candidates taken from the slot directory.

    The slot array lives at ``page_size - 8 - n_slot*2``; a slot is only
    accepted when the length word behind it yields a row that still fits
    into the row area, so stale slots are dropped instead of producing
    garbage rows.
    """
    n_slot = struct.unpack_from("<H", pg, 0x24)[0]
    if n_slot < 1:
        return []
    base = page_size - tail - n_slot * 2
    if base < ROW_AREA_START:
        return []
    out: List[dict] = []
    seen = set()
    for i in range(n_slot):
        o = struct.unpack_from("<H", pg, base + i * 2)[0]
        if o in seen or o < ROW_AREA_START or o >= free_end:
            continue
        if o + ROW_HEADER_SIZE > len(pg):
            continue
        seen.add(o)
        w = struct.unpack_from(">H", pg, o)[0]
        ln = w & 0x7FFF
        if ln < MIN_ROW_SIZE or o + ln > free_end:
            continue
        out.append({"offset": o, "length": ln, "deleted": bool(w & 0x8000),
                    "body": pg[o + ROW_HEADER_SIZE:o + ln],
                    "slot": i, "src": "slot"})
    out.sort(key=lambda r: r["offset"])
    if salvage:
        # A damaged high-water mark gives no reliable row-area anchor.
        # Require independent adjacent slots and unambiguous offsets.
        from collections import Counter
        counts = Counter(struct.unpack_from("<%dH" % n_slot, pg, base))
        starts = sorted(o for o in counts if ROW_AREA_START <= o < base)
        limit = dict(zip(starts, starts[1:] + [base]))
        out = [r for r in out if counts[r["offset"]] == 1
               and r["offset"] + r["length"] <= limit[r["offset"]]]
        heads = {r["offset"] for r in out}
        ends = {r["offset"] + r["length"] for r in out}
        out = [r for r in out if r["offset"] in ends
               or r["offset"] + r["length"] in heads]
        for r in out:
            r["src"] = "adjacent_slots"
    return out


def _merge_rows(chain: List[dict], slots: List[dict]) -> List[dict]:
    """Chain rows win; slot rows fill the holes (deleted rows whose space
    was already recycled are not part of the contiguous chain)."""
    out = list(chain)
    taken = [(r["offset"], r["offset"] + r["length"]) for r in chain]
    for r in slots:
        s, e = r["offset"], r["offset"] + r["length"]
        if any(s < te and ts < e for ts, te in taken):
            continue                      # overlaps a chain row
        out.append(r)
        taken.append((s, e))
    out.sort(key=lambda r: r["offset"])
    return out


def parse_page(data: bytes, off: int, page_size: int,
               protected: bool = False, *, salvage=False) -> Optional[DMPage]:
    """Parse one DM page at ``off``.  Returns None when the header does
    not look like a plausible DM page (used by the carver)."""
    if off < 0 or page_size not in VALID_PAGE_SIZES or off + page_size > len(data):
        return None
    pg = data[off:off + page_size]
    group_id, file_id, page_no = struct.unpack_from("<H H I", pg, 0)
    page_kind, = struct.unpack_from("<I", pg, 0x14)
    # NOTE: page-kind codes differ across DM builds (0x13/0x11 observed on a
    # DM8 build where 0x14 was the data-page code).  Do not hard-reject
    # unknown kinds - the row/slot validators below are the real gate, and a
    # strict whitelist silently skipped whole data pages on that build.
    if page_kind == 0 or page_kind == 0xFFFFFFFF:
        return None
    n_slot, free_end = struct.unpack_from("<H H", pg, 0x24)
    n_rec, free_row_head = struct.unpack_from("<H H", pg, 0x2C)
    tree_level, = struct.unpack_from("<H", pg, 0x38)
    storage_id, = struct.unpack_from("<I", pg, 0x3A)
    if n_slot == 0 or n_slot > page_size // 4:
        return None
    tail = protection_tail_size(page_size) if protected else 8
    slot_start = page_size - tail - n_slot * 2
    if slot_start < ROW_AREA_START:
        return None
    p = DMPage(page_no=page_no, group_id=group_id, file_id=file_id,
               page_kind=page_kind, n_slot=n_slot, n_rec=n_rec,
               free_end=free_end, free_row_head=free_row_head,
               tree_level=tree_level, storage_id=storage_id,
               page_size=page_size, slot_start=slot_start)
    if page_kind in (PAGE_KIND_DATA, PAGE_KIND_BTREE_INTERNAL):
        stale = page_kind == PAGE_KIND_BTREE_INTERNAL and tree_level >= 1
        damaged = not ROW_AREA_START <= free_end <= slot_start
        if damaged:
            p.damage.append("invalid_free_end")
            if not salvage or page_kind != PAGE_KIND_DATA:
                return p
        slots = _slot_rows(pg, page_size, slot_start if damaged else free_end,
                           tail=tail, salvage=damaged)
        p.bad_slots = n_slot - len(slots)
        rows = slots if damaged else _merge_rows(_chain_rows(pg, free_end), slots)
        by_offset = {r["offset"]: r for r in slots}
        for row in rows:
            match = by_offset.get(row["offset"])
            if match and match["length"] == row["length"]:
                row["slot"] = match["slot"]
        for r in rows:
            r["stale"] = stale
        p.rows = rows
        return p
    if free_row_head != 0xFFFF:
        for i in range(n_slot):
            r_off = struct.unpack_from("<H", pg, slot_start + i * 2)[0]
            if r_off < ROW_AREA_START or r_off >= slot_start:
                p.bad_slots += 1
                continue
            length, deleted = _row_state_word(pg, r_off, page_size)
            if length < TRX_TAIL_SIZE + 1 or r_off + length > slot_start:
                p.bad_slots += 1
                continue
            body = pg[r_off + ROW_HEADER_SIZE:r_off + length]
            p.rows.append({"offset": r_off, "length": length,
                           "deleted": deleted, "body": body, "slot": i})
        if p.bad_slots < n_slot and p.rows:
            return p
    if n_rec and ROW_AREA_START <= free_end <= slot_start:
        p.rows = _chain_rows(pg, free_end)
    return p


def iter_pages(data: bytes, page_size: int, protected: bool = False):
    """Yield (page_no_in_file, DMPage) for every plausible DM page."""
    for i in range(len(data) // page_size):
        p = parse_page(data, i * page_size, page_size, protected)
        if p is not None:
            yield i, p
