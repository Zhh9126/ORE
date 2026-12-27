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

from pgrec.pages import (BLOCKSZ, PAGE_HEADER_SZ, HEAP_HASNULL, HEAP_HASOID_OLD, HeapTuple,
                         PAGE_LAYOUT_VSN, KES_VERSION_NIBBLES, LP_DEAD, LP_NORMAL, Page,
                         detect_kes_shift)
from pgrec.recover import RowDecoder, _metadata_names, _unpointed

# pd_pagesize_version lives at header offset 18 (uint16 LE): low byte is the
# layout version, constant for every page -> perfect byte-scan prefilter.
_PV_OFF = 18


def _geometry_ok(lower: int, upper: int, special: int, hdr: int) -> bool:
    # Heap pages have no special space: pd_special == BLCKSZ.  A random byte
    # pattern that happens to pass lower/upper bounds almost never hits 8192,
    # so this single check removes most false-positive pages in byte-level
    # scans without touching any legitimate heap page.
    if special != BLOCKSZ:
        return False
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
    # byte-level prefilter scan.  Standard PG puts the layout version byte
    # at header offset 18; KingBase V9 security pages shift the header by
    # 24..64 bytes and use version nibble 5.  Without those extra needles a
    # KES page in a residual image is invisible to align=1 (measured on
    # KES V9R3C011: pages_hit=0 while the 512 grid found the page).
    # Standard PG keeps the layout version at header offset 18; KES security
    # pages shift the header by 24..64 bytes and use version nibble 5.  The
    # high byte of their pd_pagesize_version is NOT 0x20 (build dependent),
    # so match the version byte only and let _plausible_page geometry + the
    # natts gate reject the resulting false-positive candidates.
    needles = [(bytes([PAGE_LAYOUT_VSN]), _PV_OFF)]
    try:
        from pgrec.pages import KES_VERSION_NIBBLES, KES_SHIFT_SCAN
        # KES security pages may carry EITHER version nibble (4 or 5) after
        # the build-dependent shift, so every combination is a candidate.
        for vsn in KES_VERSION_NIBBLES:
            for shift in KES_SHIFT_SCAN:
                needles.append((bytes([vsn]), _PV_OFF + shift))
    except Exception:
        pass
    pos = 0
    while pos < size:
        fh.seek(pos)
        buf = fh.read(chunk + BLOCKSZ)
        if len(buf) < BLOCKSZ:
            return
        max_start = len(buf) - BLOCKSZ        # inclusive: block must fit
        starts = set()
        for needle, poff in needles:
            idx = buf.find(needle, poff)
            while 0 <= idx:
                start = idx - poff
                if 0 <= start <= max_start:
                    starts.add(start)
                idx = buf.find(needle, idx + 1)
        for start in sorted(starts):
            yield pos + start, buf[start:start + BLOCKSZ]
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


def _slot_evidence(page):
    """Identify overlapping or contradictory slots before decoding any rows."""
    spans = {}
    for off, size, flags in page.items:
        if flags in (LP_NORMAL, LP_DEAD) and size and page.upper <= off < off+size <= page.special:
            spans.setdefault((off, off+size), set()).add(flags)
    ordered = sorted(spans)
    blocked = set()
    end = 0
    for i, (lo, hi) in enumerate(ordered):
        if (lo < end or (i+1 < len(ordered) and ordered[i+1][0] < hi)
                or len(spans[(lo, hi)]) > 1):
            blocked.add(lo)
        end = max(end, hi)
    return [dict(offset=lo, len=hi-lo) for lo, hi in ordered], blocked


def _valid_tuple_header(tup):
    header_end = 23
    if tup.infomask & HEAP_HASNULL:
        header_end += (tup.natts+7)//8
    if tup.infomask & HEAP_HASOID_OLD:
        header_end += 4
    return header_end <= tup.hoff <= len(tup.raw)


def carve(source: str, columns: Optional[List], out_path: str,
          step: int = 0, max_pages: int = 0,
          align: int = 512, hex_limit: int = 512, *, include_deleted: bool = True,
          output_format: str = "csv") -> Dict[str, Any]:
    """Scan ``source`` (file, raw device, or directory), decode heap pages,
    write CSV.

    ``align=512`` (default) really scans a 512-byte grid: unlinked pages
    rarely sit on an 8K boundary (a real PG16.9 unlink left the heap at a
    4K offset in the residual stream).  ``align=1`` uses the byte-level
    prefiltered scan for pages that lost even sector alignment.

    With ``columns`` the tuples are decoded against a user-supplied layout
    (no catalog needed).  With ``columns`` empty the tool falls back to
    *raw evidence* mode: every surviving tuple is emitted with its page
    offset, attribute count and bytes, without guessing types.  This is the
    last-resort path when the data file is all that remains.
    """
    if output_format not in ("csv", "json"):
        raise ValueError("raw heap carving supports CSV or JSON output")
    if out_path and os.path.lexists(out_path):
        raise FileExistsError("recovery output already exists: %s" % out_path)
    align = 1 if int(align) == 1 else 512
    if step <= 0:
        step = BLOCKSZ if align == 1 else 512
    if step < 512:
        step = 512
    raw_mode = not columns
    dec = None if raw_mode else RowDecoder(columns)
    rows: List[Dict[str, Any]] = []
    pages_hit = 0
    pages_seen = 0
    slot_conflicts = 0
    invalid_slots = 0
    undecodable_rows = 0
    source_errors = []
    sources: List[str] = []
    directory = os.path.isdir(source)
    if directory:
        # DROP/TRUNCATE unlinks the heap file: scan everything left in the
        # tablespace directory (and any raw residual stream) for heap pages.
        for root, _dirs, files in os.walk(source):
            for fn in sorted(files):
                p = os.path.join(root, fn)
                if os.path.isfile(p):
                    sources.append(p)
    else:
        sources = [source]
    for src in sources:
        provenance = os.path.relpath(src, source) if directory else os.path.basename(src)
        try:
            size = os.path.getsize(src)
            if size < BLOCKSZ:
                continue
            fh = open(src, "rb")
        except OSError as exc:
            source_errors.append(str(exc))
            continue
        with fh:
            # Phase 1 - collect plausible page starts.  A byte-level scan
            # yields many overlapping candidates inside ONE real page; a
            # streaming "suppress everything after the first hit" approach
            # lets a chance header hide the genuine page.  Only offsets and
            # line-pointer counts are kept, so this stays cheap.
            candidates: List[tuple] = []
            stopped = False
            for off, blk in _iter_candidates(fh, size, step, align):
                pages_seen += 1
                if max_pages and pages_seen > max_pages:
                    stopped = True
                    break
                if not _plausible_page(blk):
                    continue
                try:
                    pg = Page(blk)
                except Exception:
                    continue
                # Score by tuples that actually match the supplied layout.
                # A chance header can fake a large line-pointer array, but
                # its "tuples" almost never carry the right attribute count.
                _, blocked = _slot_evidence(pg)
                tups = [item for item in pg.tuples(include_deleted=True)
                        if item["offset"] not in blocked and _valid_tuple_header(item["tuple"])]
                if columns:
                    score = sum(1 for it in tups
                                if it["tuple"].natts == len(columns) and
                                24 <= it["tuple"].hoff <= 64)
                else:
                    score = len(tups)
                candidates.append((off, score))
            # Phase 2 - greedy non-overlapping selection, real pages (many
            # matching tuples) win over chance byte patterns; legitimate tiny
            # synthetic pages survive because they do not overlap anything.
            chosen: List[int] = []
            for off, _n in sorted(candidates, key=lambda x: (-x[1], x[0])):
                if all(abs(off - c) >= BLOCKSZ for c in chosen):
                    chosen.append(off)
            for off in sorted(chosen):
                fh.seek(off)
                blk = fh.read(BLOCKSZ)
                if len(blk) < BLOCKSZ:
                    continue
                try:
                    pg = Page(blk)
                except Exception:
                    continue
                occupied, blocked = _slot_evidence(pg)
                slot_conflicts += len(blocked)
                slotted = {}
                for item in pg.tuples(include_deleted=True):
                    if item["offset"] in blocked:
                        continue
                    if not _valid_tuple_header(item["tuple"]):
                        invalid_slots += 1
                        continue
                    slotted[item["offset"]] = item
                items = list(slotted.values())
                if not occupied:
                    items.extend(_unpointed(pg, occupied, pg.brute_scan()))
                elif columns:
                    residues = pg.residual_tuples(expected_natts=len(columns))
                    items.extend(_unpointed(pg, occupied, residues))
                if not items:
                    continue
                pages_hit += 1
                versions = set()
                for item in items:
                    tup: HeapTuple = item["tuple"]
                    if (not include_deleted and tup.deleted) or not _valid_tuple_header(tup):
                        continue
                    if columns and tup.natts != len(columns):
                        continue
                    state = ("deleted" if tup.deleted else
                             "live" if item["offset"] in slotted else "residual")
                    if raw_mode:
                        rows.append({"values": _raw_evidence(
                            tup, off // BLOCKSZ, off, item["offset"], state,
                            hex_limit), "source": provenance})
                        continue
                    try:
                        vals = dec.decode(tup)
                    except Exception:
                        if item["offset"] in slotted:
                            undecodable_rows += 1
                        continue
                    version = (tup.xmin, tup.xmax, tup.cid, tup.ctid_block, tup.ctid_off,
                               tuple(map(str, vals)))
                    if item["offset"] not in slotted and version in versions:
                        continue
                    versions.add(version)
                    rows.append({"page": off // BLOCKSZ,
                                 "page_offset": off,
                                 "offset": item["offset"],
                                 "state": state,
                                 "source": provenance,
                                 "values": vals})
            if stopped:
                break
    if out_path:
        include_source = directory or output_format == "json"
        if raw_mode:
            names = list(RAW_COLUMNS) + (["_source"] if include_source else [])
            values = (r["values"] + ([r["source"]] if include_source else []) for r in rows)
        else:
            names = [c.name for c in columns]
            keys = ("_page", "_page_offset", "_state")
            if include_source:
                keys += ("_source",)
            if output_format == "json":
                keys += ("_offset",)
            names += _metadata_names(names, keys)
            values = (r["values"] + [r["page"], r["page_offset"], r["state"]]
                      + ([r["source"]] if include_source else [])
                      + ([r["offset"]] if output_format == "json" else []) for r in rows)
        with open(out_path, "x", newline="", encoding="utf-8") as fh:
            if output_format == "json":
                import json
                json.dump([dict(zip(names, row)) for row in values], fh,
                          ensure_ascii=False, default=str)
                fh.write("\n")
            else:
                import csv
                writer = csv.writer(fh)
                writer.writerow(names)
                writer.writerows(values)
    return {"pages_seen": pages_seen, "pages_hit": pages_hit,
            "rows": len(rows), "out": out_path, "raw": raw_mode,
            "slot_conflicts": slot_conflicts, "invalid_slots": invalid_slots,
            "undecodable_rows": undecodable_rows, "source_errors": source_errors}
