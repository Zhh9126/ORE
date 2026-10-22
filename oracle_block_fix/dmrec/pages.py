"""dmrec.pages: DM8/DM9 heap page parsing.

Page header (all little-endian), distilled from the dmdul research docs:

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
0x26    2     free_end       row-area end / free boundary
0x2C    2     n_rec          directory record counter (may lag)
0x2E    2     free_row_head  0xFFFF = no free chain
0x38    2     tree_level     0 = leaf
0x3A    4     storage_id      owning storage object
======  ====  =============  ====================================

Slot directory lives at the *tail* of the page::

    fixed_slot_start     = page_size - 8 - n_slot * 2
    protected_slot_start = page_size - protection_tail - n_slot * 2
    protection_tail      = (page_size / 4096 - 1) * 4 + 12      (16/32K pages)

Each slot is a little-endian u16 row offset.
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

    @property
    def is_data_page(self) -> bool:
        return self.page_kind == PAGE_KIND_DATA


def _row_state_word(raw: bytes, off: int):
    """Row length/status word is BIG-ENDIAN: low 15 bits = length,
    bit 15 = deleted flag.  (Both reference tools read it LE - wrong.)"""
    w = struct.unpack_from(">H", raw, off)[0]
    return w & 0x7FFF, bool(w & 0x8000)


def _row_state_word(raw: bytes, off: int, page_size: int = 32768):
    """Row length/status word.  Byte order is not fixed across page
    rewrites (same logical page observed both ``25 00`` and ``00 25``);
    accept whichever order yields a plausible length."""
    wle = struct.unpack_from("<H", raw, off)[0]
    wbe = struct.unpack_from(">H", raw, off)[0]
    for w in (wle, wbe):
        if 8 <= (w & 0x7FFF) <= page_size:
            return w & 0x7FFF, bool(w & 0x8000)
    return wle & 0x7FFF, bool(wle & 0x8000)


def _walk_rows(pg: bytes, n_rec: int, free_end: int):
    """Contiguous row-area walk for REAL DM8 server pages.

    Rows live back-to-back after the page header, each preceded by a u16
    length/status word (bit 15 = deleted).  The word's byte order is NOT
    fixed across page rewrites (the same logical page was observed with
    ``25 00`` on one copy and ``00 25`` on another after a DM checkpoint),
    so we try BOTH orders and keep whichever chain closes over more rows.
    The slot-directory model does not apply to these pages (all slots read
    as garbage), so we walk and resync instead.
    """
    # +4 slack: the last row may abut the free-space boundary exactly
    limit = free_end + 4 if 0 < free_end <= len(pg) - 4 else len(pg)
    best: List[dict] = []
    for strict in (True, False):
        for order in (">H", "<H"):
            rows = _walk_rows_order(pg, n_rec, limit, order, strict)
            key = (len(rows), sum(r["length"] for r in rows))
            if key > (len(best), sum(r["length"] for r in best)):
                best = rows
    return best


def _walk_rows_order(pg: bytes, n_rec: int, limit: int,
                     fmt: str, strict: bool = True) -> List[dict]:
    best: List[dict] = []
    start = 0x40
    want = n_rec if 0 < n_rec <= 4096 else 10 ** 9
    while start + 2 <= limit and len(best) < want:
        rows: List[dict] = []
        pos = start
        misses = 0
        while pos + 2 <= limit and misses < 0x40:
            w = struct.unpack_from(fmt, pg, pos)[0]
            length = w & 0x7FFF
            deleted = bool(w & 0x8000)
            # DM storage rule: records cannot span pages and are capped at
            # half the page size - reject anything longer so page-management
            # bytes never get carved as giant fake rows (valid for 4K..32K).
            if 20 <= length <= limit - pos and length <= len(pg) // 2:
                body = pg[pos + 2:pos + 2 + length]
                # strict (real-server): fixed-int first column and the first
                # varlen prefix exactly at body[4] - rejects the 1-byte
                # shifted false starts.  lenient: the synthetic-page layout
                # (older dmdul-style rows) keeps any 0x80 prefix in the
                # first 12 bytes.
                if strict:
                    # 2025-05 DM8 build: body = int32 col (LE, bytes 1..3
                    # zero for ids < 65536) + varlen columns from body[4].
                    # No magnitude cap on body[0]: ids >= 100 (0x64..0xFF)
                    # are legal; misaligned varlen prefixes still fail the
                    # body[1..3]==0 test.
                    ok = (len(body) >= 8 and
                          body[1] == 0 and body[2] == 0 and body[3] == 0 and
                          (body[4] & 0x80) and (body[4] & 0x7F) >= 1)
                else:
                    ok = (len(body) >= 6 and body[0] in (0, 1, 2, 3) and
                          any(body[i] & 0x80
                              for i in range(4, min(12, len(body)))))
                if ok:
                    rows.append({"offset": pos, "length": length,
                                 "deleted": deleted, "body": body,
                                 "slot": -1})
                    pos += length
                    misses = 0
                    continue
            pos += 1
            misses += 1
        if len(rows) > len(best):
            best = rows
        start += 1
        if len(best) >= 2:
            break
    return best


def _slot_rows(pg: bytes, page_size: int, protected: bool = False):
    """Row enumeration straight from the page slot directory.

    Slots hold little-endian u16 offsets to the row's 2-byte state word.
    Used as a fallback when the contiguous chain walk finds fewer rows
    than the page claims (NULL-heavy rows break the chain resync).  Each
    accepted row needs a plausible length in either byte order; the state
    word's byte order drifts per row the same way it does in the chain.
    """
    n_slot, free_end = struct.unpack_from("<H H", pg, 0x24)
    tail = protection_tail_size(page_size) if protected else 8
    slot_start = page_size - tail - n_slot * 2
    if slot_start < 0 or slot_start < free_end:
        return []
    base = page_size - 8 - n_slot * 2
    if base < 0x40:
        return []
    rows = []
    for i in range(n_slot):
        r_off = struct.unpack_from("<H", pg, base + i * 2)[0]
        if r_off < 0x40 or r_off >= slot_start:
            continue
        # state word: accept whichever byte order yields a plausible length
        wle = struct.unpack_from("<H", pg, r_off)[0]
        wbe = struct.unpack_from(">H", pg, r_off)[0]
        maxlen = slot_start - r_off - 2
        for w in (wle, wbe):
            length = w & 0x7FFF
            if 20 <= length <= maxlen:
                rows.append({"offset": r_off, "length": length,
                             "deleted": bool(w & 0x8000),
                             "body": pg[r_off + 2:r_off + 2 + length],
                             "slot": i, "src": "slot"})
                break
    return rows


def parse_page(data: bytes, off: int, page_size: int,
               protected: bool = False) -> Optional[DMPage]:
    """Parse one DM page at ``off``.  Returns None when the header does not
    look like a plausible DM page (used by the carver)."""
    if off + page_size > len(data):
        return None
    pg = data[off:off + page_size]
    group_id, file_id, page_no = struct.unpack_from("<H H I", pg, 0)
    page_kind, = struct.unpack_from("<I", pg, 0x14)
    if page_kind not in PAGE_KIND_NAMES:
        return None
    n_slot, free_end = struct.unpack_from("<H H", pg, 0x24)
    n_rec, free_row_head = struct.unpack_from("<H H", pg, 0x2C)
    tree_level, = struct.unpack_from("<H", pg, 0x38)
    storage_id, = struct.unpack_from("<I", pg, 0x3A)
    if n_slot == 0 or n_slot > page_size // 4:
        return None
    tail = protection_tail_size(page_size) if protected else 8
    slot_start = page_size - tail - n_slot * 2
    if slot_start < 0 or slot_start < free_end:
        return None
    p = DMPage(page_no=page_no, group_id=group_id, file_id=file_id,
               page_kind=page_kind, n_slot=n_slot, n_rec=n_rec,
               free_end=free_end, free_row_head=free_row_head,
               tree_level=tree_level, storage_id=storage_id,
               page_size=page_size, slot_start=slot_start)
    # rows - real DM8 2025-05 server pages keep rows in a contiguous chain
    # (validated row bodies); the slot directory of this build holds stale
    # pointers, so the chain walk runs FIRST for heap/btree row pages and
    # the dmdul slot model is only a fallback for synthetic pages
    if p.page_kind in (PAGE_KIND_DATA, PAGE_KIND_BTREE_INTERNAL) and \
            free_end and 0 < free_end <= page_size - TRX_TAIL_SIZE:
        wr = _walk_rows(pg, n_rec, free_end)
        stale = p.page_kind == PAGE_KIND_BTREE_INTERNAL and p.tree_level >= 1
        for r in wr:
            r["stale"] = stale
        # chain shorter than the page claims (NULL-heavy rows break the
        # resync)?  the slot directory of real server pages is reliable
        # ground truth - prefer it when it lists (nearly) every row back
        if n_rec and len(wr) < n_rec:
            sr = _slot_rows(pg, page_size, protected)
            if sr and len(sr) >= n_rec - 1:
                for r in sr:
                    r["stale"] = stale
                p.rows = sr
                p.bad_slots = 0
                return p
        if wr:
            p.rows = wr
            p.bad_slots = 0
            return p
    if free_row_head != 0xFFFF:
        for i in range(n_slot):
            r_off = struct.unpack_from("<H", pg, slot_start + i * 2)[0]
            if r_off < 0x40 or r_off >= slot_start:
                p.bad_slots += 1
                continue
            length, deleted = _row_state_word(pg, r_off, page_size)
            if length < TRX_TAIL_SIZE + 1 or r_off + length > slot_start:
                p.bad_slots += 1
                continue
            body = pg[r_off + 2:r_off + length]  # strip the 2-byte state word
            p.rows.append({"offset": r_off, "length": length,
                           "deleted": deleted, "body": body,
                           "slot": i})
        if p.bad_slots < n_slot and p.rows:
            return p
        # slot directory invalid (all slots garbage) or empty: fall back to
        # the contiguous walk - calibrated on a live MAIN.DBF whose slot
        # directory sits at page offset 0x30, not at the page tail
        if free_end and 0 < free_end <= page_size:
            p.rows = _walk_rows(pg, n_rec, free_end)
            p.bad_slots = 0
            if p.rows:
                return p
        return None
    if n_rec:
        p.rows = _walk_rows(pg, n_rec, free_end)
        return p
    for i in range(n_slot):
        r_off = struct.unpack_from("<H", pg, slot_start + i * 2)[0]
        if r_off < 0x40 or r_off >= slot_start:
            p.bad_slots += 1
            continue
        length, deleted = _row_state_word(pg, r_off, page_size)
        if length < TRX_TAIL_SIZE + 1 or r_off + length > slot_start:
            p.bad_slots += 1
            continue
        body = pg[r_off + 2:r_off + length]      # strip the 2-byte state word
        p.rows.append({"offset": r_off, "length": length,
                       "deleted": deleted, "body": body,
                       "slot": i})
    if p.bad_slots == n_slot:
        return None                       # every slot invalid: not a page
    return p


def iter_pages(data: bytes, page_size: int, protected: bool = False):
    """Yield (page_no_in_file, DMPage) for every plausible DM page."""
    for i in range(len(data) // page_size):
        p = parse_page(data, i * page_size, page_size, protected)
        if p is not None:
            yield i, p
