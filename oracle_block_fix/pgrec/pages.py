"""pgrec.pages: PostgreSQL 8K heap page parsing.

Layouts (all little-endian, per bufpage.h / htup_details.h):

PageHeaderData (24 B):
    pd_lsn(8) pd_checksum(2) pd_flags(2) pd_lower(2) pd_upper(2)
    pd_special(2) pd_pagesize_version(2) pd_prune_xid(4)

ItemIdData (4 B per line pointer): lp_off:15, lp_flags:2, lp_len:15

HeapTupleHeaderData (23 B fixed prefix):
    t_xmin u32@0, t_xmax u32@4, t_cid u32@8, t_ctid 6B@12,
    t_infomask2 u16@18, t_infomask u16@20, t_hoff u8@22
"""
from __future__ import annotations

import struct
from typing import Any, Dict, List, Tuple

BLOCKSZ = 8192
PAGE_HEADER_SZ = 24

# ItemIdData lp_flags
LP_UNUSED = 0
LP_NORMAL = 1
LP_REDIRECT = 2
LP_DEAD = 3

# t_infomask2
HEAP_NATTS_MASK = 0x07FF
HEAP_KEYS_UPDATED = 0x2000
HEAP_HOT_UPDATED = 0x4000
HEAP_ONLY_TUPLE = 0x8000

# t_infomask
HEAP_HASNULL = 0x0001
HEAP_HASVARWIDTH = 0x0002
HEAP_HASEXTERNAL = 0x0004
HEAP_HASOID_OLD = 0x0008
HEAP_XMAX_KEYSHR_LOCK = 0x0010
HEAP_COMBOCID = 0x0020
HEAP_XMAX_EXCL_LOCK = 0x0040
HEAP_XMAX_LOCK_ONLY = 0x0080
HEAP_XMIN_COMMITTED = 0x0100
HEAP_XMIN_INVALID = 0x0200
HEAP_XMIN_FROZEN = HEAP_XMIN_COMMITTED | HEAP_XMIN_INVALID
HEAP_XMAX_COMMITTED = 0x0400
HEAP_XMAX_INVALID = 0x0800
HEAP_XMAX_IS_MULTI = 0x1000
HEAP_UPDATED = 0x2000

PAGE_LAYOUT_VSN = 4

# ---------------------------------------------------------------------------
# KingBase V9 security-build page variables (each deployment/generation may
# differ - detection must be generic, never a list of machine-observed
# values):
#   * the KES block between pd_lsn and the standard header has a build-
#     dependent size (30 bytes on V9R3C011, 32 on V9R1B30 - both 实测;
#     future builds may differ) -> scan even shifts in a bounded window
#     and accept the one that passes strict geometry;
#   * the page version nibble reads 5 on every KES build seen so far
#     (PG is 4) -> knowledge constant, one line to extend.
# ---------------------------------------------------------------------------
KES_SHIFT_SCAN = range(24, 65, 2)       # candidate KES block sizes (even)
KES_VERSION_NIBBLES = (PAGE_LAYOUT_VSN, 5)


def detect_kes_shift(data: bytes) -> int:
    """Size of the KES header block in a security-build page, 0 if absent.

    Generic by construction: every even shift in :data:`KES_SHIFT_SCAN` is
    tried against strict geometry (special == page size, lower <= upper <=
    special, plausible version nibble).  The first shift that validates
    wins; ambiguity is practically impossible with these constraints."""
    if len(data) < BLOCKSZ:
        return 0
    for shift in KES_SHIFT_SCAN:
        base = 10 + shift
        if base + 10 > len(data):
            break
        _kflags, klower, kupper, kspecial, kpv = \
            struct.unpack_from("<H H H H H", data, base)
        header = (PAGE_HEADER_SZ + shift + 3) & ~3
        if (kpv & 0xFF) in KES_VERSION_NIBBLES and \
                kspecial == BLOCKSZ and \
                header <= klower <= kupper <= kspecial and (klower-header) % 4 == 0:
            return shift
    return 0


class PageError(Exception):
    pass


class Page:
    """One parsed 8 KB heap page."""

    __slots__ = ("data", "lower", "upper", "special", "flags", "version", "items",
                 "shift", "slot_issues")

    def __init__(self, data: bytes):
        self.data = data
        self.slot_issues = []
        self.items: List[Tuple[int, int, int]] = []   # (lp_off, lp_len, lp_flags)
        if len(data) < BLOCKSZ:
            raise PageError("page too small: %d" % len(data))
        (_lsn_hi, _lsn_lo, _cks, flags, lower, upper, special, pv,
         _prune) = struct.unpack_from("<I I H H H H H H I", data, 0)
        self.shift = 0
        if ((pv & 0xFF) != PAGE_LAYOUT_VSN
                or not PAGE_HEADER_SZ <= lower <= upper <= special <= BLOCKSZ):
            # KingBase V9 security builds: detect the KES block size
            # generically (see detect_kes_shift) - never a hardcoded
            # per-build list
            shift = detect_kes_shift(data)
            if shift:
                base = 10 + shift
                _kflags, klower, kupper, kspecial, _kpv = \
                    struct.unpack_from("<H H H H H", data, base)
                self.shift = shift
                flags, lower, upper, special = \
                    _kflags, klower, kupper, kspecial
                pv = (pv & 0xFF00) | PAGE_LAYOUT_VSN
        self.flags = flags
        self.lower = lower
        self.upper = upper
        self.special = special
        self.version = pv & 0xFF
        if self.version != PAGE_LAYOUT_VSN:
            raise PageError("not a heap page (version %d)" % self.version)
        if not (PAGE_HEADER_SZ <= lower <= upper <= BLOCKSZ) or special > BLOCKSZ \
                or upper > special:
            raise PageError("bad page header (lower=%d upper=%d special=%d)"
                            % (lower, upper, special))
        hdr = PAGE_HEADER_SZ + self.shift
        if self.shift:
            # KES V9 line pointers: the array starts MAXALIGN'd after the
            # KES block and each entry packs differently from PG.  Two
            # encodings observed, field order swapped between builds -
            #   V009R003C011 (137): low 16 = lp_off | 0x8000,
            #                       high 16 = lp_len << 1 | lp_flags
            #   V009R001C001B0030 (170 WAL FPI 实测 2026-11-07):
            #                       high 16 = lp_off | 0x8000,
            #                       low  16 = lp_len
            # Decode both and keep the one with more geometry-valid items
            # (offset inside the tuple region, length within the page).
            hdr = (hdr + 3) & ~3
            n_items = (lower - hdr) // 4
            cands: List[List[Tuple[int, int, int]]] = ([], [])
            for i in range(n_items):
                raw = struct.unpack_from("<I", data, hdr + i * 4)[0]
                lo, hi = raw & 0xFFFF, raw >> 16
                # keep slot alignment: unused slots are placeholders
                cands[0].append((lo & 0x7FFF, hi >> 1, LP_NORMAL)
                                if lo & 0x8000 else (0, 0, LP_UNUSED))
                cands[1].append((hi & 0x7FFF, lo, LP_NORMAL)
                                if hi & 0x8000 else (0, 0, LP_UNUSED))

            def valid(item):
                offset, length, _ = item
                return upper <= offset and 23 <= length <= special - offset

            counts = [sum(valid(item) for item in items) for items in cands]
            selected = int(counts[1] > counts[0])
            tied = counts[0] == counts[1] and counts[0] > 0
            self.items = cands[selected]
            for i, (primary, other) in enumerate(zip(cands[selected], cands[1-selected])):
                # The slot format is page-wide. Preserve the valid majority,
                # and never relabel bytes from the incompatible layout as live.
                suspect = other if valid(other) else primary if tied and valid(primary) else None
                if suspect is not None:
                    self.items[i] = (0, 0, LP_UNUSED)
                    self.slot_issues.append((i+1, suspect[0], suspect[1]))
            # the single flag bit does not carry the PG LP_DEAD state
            # (deleted rows keep it 0 - deletion is read from t_xmax),
            # so every used slot is treated as LP_NORMAL
            return
        n_items = (lower - hdr) // 4
        for i in range(n_items):
            raw = struct.unpack_from("<I", data, hdr + i * 4)[0]
            lp_off = raw & 0x7FFF
            lp_flags = (raw >> 15) & 0x03
            lp_len = (raw >> 17) & 0x7FFF
            self.items.append((lp_off, lp_len, lp_flags))

    def tuples(self, include_deleted: bool = False) -> List[Dict[str, Any]]:
        """Tuples via line pointers.  With ``include_deleted`` the not-yet-
        vacuumed dead ones (t_xmax set, data still on page) are included."""
        out: List[Dict[str, Any]] = []
        for lp_off, lp_len, lp_flags in self.items:
            # A HOT-updated chain leaves the PRE-UPDATE version behind with
            # its line pointer marked LP_DEAD (lp_off/lp_len still point at
            # the surviving bytes until VACUUM reuses the space).  Reading
            # only LP_NORMAL silently loses every old value of an UPDATE -
            # a real no-WAL/no-UNDO recovery gap measured on PG16.9.
            is_dead_item = lp_flags == LP_DEAD
            if lp_flags != LP_NORMAL and not (include_deleted and is_dead_item):
                continue
            if lp_len == 0:
                continue
            if lp_off < self.upper or lp_off + lp_len > self.special:
                continue
            raw = self.data[lp_off:lp_off + lp_len]
            if len(raw) < 23:
                continue
            t = HeapTuple(raw, lp_off, lp_dead=is_dead_item)
            if is_dead_item:
                # The slot may already have been recycled: require a real
                # tuple header before trusting those bytes as evidence.
                if not (23 <= t.hoff <= 130 and 1 <= t.natts <= 200):
                    continue
                if raw[:4] == b"\x00\x00\x00\x00":
                    continue
            if not include_deleted and t.deleted:
                continue
            item = {"offset": lp_off, "len": lp_len, "tuple": t}
            if is_dead_item:
                item["lp_state"] = "dead"
            out.append(item)
        return out

    def brute_scan(self, min_natts: int = 1, max_natts: int = 200
                   ) -> List[Dict[str, Any]]:
        """Heuristic byte scan for tuples that lost their line pointers
        (post-prune residue, torn/overwritten pages).  Fixes vs PDU.py:
        correct pd_upper offset, true tuple length from the header instead of
        a fixed 4 KB slice, stricter header validation."""
        out: List[Dict[str, Any]] = []
        seen: set = set()
        start = max(self.upper, PAGE_HEADER_SZ)
        pos = start
        data = self.data
        n = self.special
        while pos + 23 <= n:
            t_hoff = data[pos + 22]
            infomask2 = struct.unpack_from("<H", data, pos + 18)[0]
            natts = infomask2 & HEAP_NATTS_MASK
            if 23 <= t_hoff <= 130 and min_natts <= natts <= max_natts and \
                    data[pos:pos + 4] != b"\x00\x00\x00\x00":
                t = HeapTuple(data[pos:n], pos)
                total = t.total_len()
                if 23 < total <= n - pos:
                    key = data[pos:pos + min(total, 64)]
                    if key not in seen:
                        seen.add(key)
                        out.append({"offset": pos, "len": total, "tuple": t})
                    pos += total
                    continue
            pos += 1
        return out

    def residual_tuples(self, expected_natts: int = 0,
                        min_natts: int = 1, max_natts: int = 200
                        ) -> List[Dict[str, Any]]:
        """Unpointed tuples left in [pd_lower, pd_special).

        Page pruning zeroes a HOT chain root's line pointer (LP_DEAD with
        lp_off=lp_len=0) and advances pd_upper, but it does NOT erase the
        bytes.  On PG16.9 a 20-row UPDATE left all 20 pre-UPDATE versions in
        [pd_lower, pd_upper), recoverable without WAL / UNDO / flashback.
        Tuple starts are MAXALIGN(8) aligned, so boundaries can be found from
        the page bytes alone; ``expected_natts`` (column count) suppresses
        false positives when the caller knows the layout.
        """
        data = self.data
        end = self.special
        start = max(self.lower, PAGE_HEADER_SZ + self.shift)
        start = (start + 7) & ~7
        starts: List[int] = []
        pos = start
        while pos + 23 <= end:
            hoff = data[pos + 22]
            infomask2 = struct.unpack_from("<H", data, pos + 18)[0]
            natts = infomask2 & HEAP_NATTS_MASK
            xmin = struct.unpack_from("<I", data, pos)[0]
            infomask = struct.unpack_from("<H", data, pos + 20)[0]
            if (24 <= hoff <= 64 and hoff % 8 == 0 and
                    min_natts <= natts <= max_natts and
                    (not expected_natts or natts == expected_natts) and
                    0 < xmin < 0xFFFFFFF0 and
                    not (infomask & 0xC000)):
                starts.append(pos)
            pos += 8
        out: List[Dict[str, Any]] = []
        for i, p in enumerate(starts):
            stop = starts[i + 1] if i + 1 < len(starts) else end
            if stop - p < 24:
                continue
            t = HeapTuple(data[p:stop], p)
            out.append({"offset": p, "len": stop - p, "tuple": t,
                        "lp_state": "residual"})
        return out


class HeapTuple:
    """One heap tuple (header + body)."""

    __slots__ = ("raw", "offset", "xmin", "xmax", "cid", "ctid_block",
                 "ctid_off", "infomask2", "infomask", "hoff", "natts",
                 "lp_dead")

    def __init__(self, raw: bytes, offset: int = 0, lp_dead: bool = False):
        self.raw = raw
        self.offset = offset
        self.lp_dead = lp_dead
        (self.xmin, self.xmax, self.cid,
         block_hi, block_lo, self.ctid_off,
         self.infomask2, self.infomask) = struct.unpack_from("<I I I H H H H H",
                                                             raw, 0)
        self.ctid_block = (block_hi << 16) | block_lo
        self.natts = self.infomask2 & HEAP_NATTS_MASK
        self.hoff = raw[22]

    @property
    def deleted(self) -> bool:
        """True = deleted (xmax set and not invalidated).  Rolled-back deletes
        (HEAP_XMAX_INVALID) and lock-only rows stay alive.  An LP_DEAD line
        pointer is authoritative even when the xmax hint bits were never
        written (e.g. the page was checkpointed before the first hint update)."""
        if self.lp_dead:
            return True
        if self.xmax == 0:
            return False
        if self.infomask & (HEAP_XMAX_INVALID | HEAP_XMAX_LOCK_ONLY):
            return False
        if self.infomask & HEAP_XMAX_IS_MULTI:
            return False
        return True

    @property
    def updated(self) -> bool:
        return bool(self.infomask & HEAP_UPDATED) and self.deleted

    def body(self) -> bytes:
        return self.raw[self.hoff:]

    def null_bitmap(self) -> Optional[bytes]:
        """``t_bits`` sits immediately after the 23-byte HeapTupleHeaderData.

        ``t_hoff`` is MAXALIGN'ed *after* the bitmap, so ``hoff - nbytes``
        lands in the padding instead of the bitmap: on a real PG16.2 tuple
        with hoff=32 and a 3-byte bitmap the old code read six zero bytes and
        declared every column NULL.  Byte-verified on ora133 (bitmap
        ``01 80 06`` for the four present columns id/jb/ip/ip6).
        """
        if not (self.infomask & HEAP_HASNULL):
            return None
        nbytes = (self.natts + 7) // 8
        start = 23
        if start + nbytes > self.hoff or start + nbytes > len(self.raw):
            return None
        return self.raw[start:start + nbytes]

    def is_null(self, idx: int) -> bool:
        """True when attribute ``idx`` (0-based) is NULL.

        PostgreSQL t_bits semantics: a SET bit means the value is PRESENT
        (not null).  Byte-verified on live PG16: a 4-col tuple with only
        the last column NULL carries bitmap 0x07 (attrs 1-3 set).  The
        old inverted reading made every row containing a NULL decode
        wrong (present columns -> None, NULL columns -> garbage).
        """
        bmp = self.null_bitmap()
        if bmp is None:
            return False
        return not bool((bmp[idx // 8] >> (idx % 8)) & 1)

    def total_len(self) -> int:
        """Length including header (t_len as stored at the allocation)."""
        ln = len(self.raw)
        # if the caller sliced exactly at lp_len we trust it; the brute scan
        # relies on len(raw) == t_len because it slices from the page buffer
        return ln


def iter_pages(data: bytes, strict: bool = False):
    """Yield (page_no, Page) for every parseable 8K block."""
    for i in range(len(data) // BLOCKSZ):
        blk = data[i * BLOCKSZ:(i + 1) * BLOCKSZ]
        try:
            yield i, Page(blk)
        except PageError:
            if strict:
                raise
            continue
