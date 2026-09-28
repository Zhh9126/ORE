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
from typing import List, Optional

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


def _row_state_word(raw: bytes, off: int) -> "tuple[int, bool]":
    """Row length/status word is BIG-ENDIAN: low 15 bits = length,
    bit 15 = deleted flag.  (Both reference tools read it LE - wrong.)"""
    w = struct.unpack_from(">H", raw, off)[0]
    return w & 0x7FFF, bool(w & 0x8000)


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
    # rows
    for i in range(n_slot):
        r_off = struct.unpack_from("<H", pg, slot_start + i * 2)[0]
        if r_off < 0x40 or r_off >= slot_start:
            p.bad_slots += 1
            continue
        length, deleted = _row_state_word(pg, r_off)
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
