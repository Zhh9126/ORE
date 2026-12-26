"""dmrec.layout: canonical DM row physical layout (pinned calibration).

This module is the single source of truth for the byte layout of a DM8/DM9
heap row.  Every offset below is verified by the executable calibration in
``tests/test_dm_layout.py`` and by the live-DM8 evidence recorded in
``docs/dmrec_calibration.md`` (page 88 of MAIN.DBF, 32K pages).

Row skeleton (byte offsets relative to the row start)::

    +0                    [length word]      2 bytes, BIG-endian u16
    +2                    [meta bitmap]      ceil(ncols/4) bytes, 2 bits/col
    +2+meta               [fixed area]       fixed-width columns, LE
    (fixed end)           [variable area]    length-prefixed columns
    (row end - 19)        [trx tail]         19 bytes, fixed size

1. Length word (2 bytes, BIG-endian)
    bit15      deleted flag (1 = row is deleted / recycled)
    bits 14:0  total row length INCLUDING the 2-byte word itself, so a row
               starting at ``s`` occupies ``[s, s+length)`` and the next
               row starts at ``s+length`` (rows tile the page row area).
    Live evidence: alice ``00 25`` = 37 (35B body + 2B word), deleted
    ``80 24`` = bit15 set + 36.  Some page rewrites leave the word in
    LITTLE-endian order (``25 00``); :func:`parse_length_word` accepts
    whichever order yields a plausible length and reports which one won.

2. Metadata bitmap (ceil(ncols/4) bytes, 2 bits per column)
    Column *i* occupies bits ``2*(i%4) .. 2*(i%4)+1`` of byte ``i//4``
    (least-significant pair first).  States::

        00 = inline value          01 = out-of-line / LOB locator
        10 = unsupported/reject    11 = NULL (column stores NO bytes)

3. Fixed / variable column areas
    Fixed-width columns are stored first (each in declaration order among
    the fixed ones), machine-width LITTLE-endian; ``char`` occupies its
    declared size, blank-padded.  Variable-width columns follow with the
    per-value prefix::

        0x80        empty value (length 0, not NULL)
        0x81..0xFE  short value, length = marker - 0x80
        < 0x80      first byte of a 2-byte BIG-endian length

4. Transaction tail (fixed 19 bytes)
    ======  ====  =========  =========================================
    offset  size  field      notes
    ======  ====  =========  =========================================
    0       6     clu_rowid  u48 LE, cluster rowid
    6       1     roll_file  undo/rollback segment file id
    7       4     roll_page  u32 LE, rollback page
    11      2     roll_off   u16 LE, rollback offset
    13      6     trx_id     u48 LE, inserting/deleting transaction
    ======  ====  =========  =========================================
    Production samples have shown 18-byte tails on some builds; the
    canonical size is 19 bytes and a deviation is reported as evidence by
    :func:`calibrate_row` instead of being silently assumed.
"""
from __future__ import annotations

import struct
from typing import Any, Dict, List, Optional, Sequence, Tuple

LENGTH_WORD_SIZE = 2
TRX_TAIL_SIZE = 19
META_INLINE = 0
META_LOB = 1
META_REJECT = 2
META_NULL = 3

#: width of the fixed-width column types (CHAR uses its declared size)
FIXED_WIDTH = {
    "int": 4, "int4": 4, "int8": 8, "bigint": 8, "int2": 2, "short": 2,
    "float4": 4, "float": 4, "float8": 8, "double": 8, "byte": 1, "int1": 1,
}

TAIL_FIELDS = (                  # (name, offset, size, byte order)
    ("clu_rowid", 0, 6, "little"),
    ("roll_file", 6, 1, None),
    ("roll_page", 7, 4, "little"),
    ("roll_offset", 11, 2, "little"),
    ("trx_id", 13, 6, "little"),
)

MIN_LENGTH = TRX_TAIL_SIZE + 2   # word + tail alone is the smallest row


def fixed_size(col: Dict) -> int:
    """Storage width of a fixed-width column (0 for variable ones)."""
    kind = col.get("type", "varchar")
    if kind == "char":
        return int(col.get("size") or 0)
    return FIXED_WIDTH.get(kind, 0)


def is_fixed(col: Dict) -> bool:
    return fixed_size(col) > 0


def split_fixed_var(cols: Sequence[Dict]) -> Tuple[List[Dict], List[Dict]]:
    """Storage split of a column list: fixed-width block first, then the
    variable-width block, each in declaration order."""
    return ([c for c in cols if is_fixed(c)],
            [c for c in cols if not is_fixed(c)])


def meta_bytes_for(ncols: int) -> int:
    """Size of the column metadata bitmap: ceil(ncols / 4) bytes."""
    return (ncols + 3) // 4


def parse_length_word(raw: bytes, off: int = 0,
                      page_size: int = 32768) -> Dict[str, Any]:
    """Decode the 2-byte length/status word at ``off``.

    Returns ``{"length", "deleted", "endian", "word", "plausible"}`` where
    ``endian`` is ``"big"`` or ``"little"`` (which order produced a
    plausible length; big wins ties - the canonical order) and
    ``plausible`` says whether a candidate fitted ``MIN_LENGTH``, the page
    size AND the remaining buffer (a length word never points past the
    buffer it lives in - this disambiguates the byte-swapped words left by
    some page rewrites).

    ``raw`` should cover the row itself (from its length word on); pass a
    whole page only when the row boundaries are unknown.
    """
    wle, = struct.unpack_from("<H", raw, off)
    wbe, = struct.unpack_from(">H", raw, off)
    for endian, w in (("big", wbe), ("little", wle)):
        ln = w & 0x7FFF
        if MIN_LENGTH <= ln <= page_size and off + ln <= len(raw):
            return {"length": ln, "deleted": bool(w & 0x8000),
                    "endian": endian, "word": w, "plausible": True}
    return {"length": wle & 0x7FFF, "deleted": bool(wle & 0x8000),
            "endian": "little", "word": wle, "plausible": False}


def parse_bitmap(body: bytes, ncols: int, off: int = 0) -> Dict[str, Any]:
    """Decode the column metadata bitmap at ``off``.

    Returns ``{"offset", "size", "states"}`` with one 2-bit state per
    column (LSB-first within each byte).
    """
    size = meta_bytes_for(ncols)
    if off + size > len(body):
        raise ValueError("metadata bitmap truncated")
    states: List[int] = []
    for i in range(ncols):
        states.append((body[off + i // 4] >> (2 * (i % 4))) & 0x03)
    return {"offset": off, "size": size, "states": states}


def parse_trx_tail(tail: bytes) -> Dict[str, Any]:
    """Decode the fixed 19-byte transaction tail.  Returns the field facts
    plus ``size``; raises ValueError when the tail is too short."""
    if len(tail) < TRX_TAIL_SIZE:
        raise ValueError("trx tail shorter than %d bytes" % TRX_TAIL_SIZE)
    facts: Dict[str, Any] = {"size": TRX_TAIL_SIZE}
    for name, off, size, order in TAIL_FIELDS:
        raw = tail[off:off + size]
        facts[name] = int.from_bytes(raw, order) if order else raw[0]
    return facts


def varlen_prefix(buf: bytes, off: int) -> Tuple[int, int]:
    """Return ``(length, prefix_size)`` of the variable-length prefix at
    ``off``: 0x80 = empty, 0x81..0xFE = short length, <0x80 = high byte of
    a 2-byte BIG-endian length."""
    if off >= len(buf):
        raise ValueError("varlen prefix past end")
    marker = buf[off]
    if marker == 0x80:
        return 0, 1
    if marker >= 0x81:
        return marker - 0x80, 1
    if off + 2 > len(buf):
        raise ValueError("2-byte length truncated")
    return struct.unpack_from(">H", buf, off)[0], 2


def calibrate_row(body: bytes, cols: Sequence[Dict],
                  deleted: Optional[bool] = None) -> Dict[str, Any]:
    """Decompose one row body (the bytes BEHIND the length word) into the
    four calibrated areas and report every measured offset.

    Columns are given in *storage* order (fixed block first) - use
    :func:`split_fixed_var` to obtain it.  Returns::

        {"meta": {...}, "fixed_area": {...}, "var_area": {...},
         "tail": {...}, "areas": [names], "offsets": {...}}

    The tail is whatever remains behind the last column; a size != 19 is
    surfaced as ``tail["size_deviation"]`` instead of breaking the row.
    """
    cols = list(cols)
    fixed_cols, var_cols = split_fixed_var(cols)
    meta = parse_bitmap(body, len(cols))
    fixed_start = meta["offset"] + meta["size"]

    fixed_total = sum(fixed_size(c) for c in fixed_cols)
    fixed_n = 0                                   # fixed columns present
    off = fixed_start
    for c in fixed_cols:
        if meta["states"][cols.index(c)] == META_NULL:
            continue
        w = fixed_size(c)
        if off + w > len(body):
            raise ValueError("fixed area truncated at column %s" % c.get("name"))
        off += w
        fixed_n += 1

    var_start = off
    var_lens = []
    for c in var_cols:
        if meta["states"][cols.index(c)] == META_NULL:
            var_lens.append(-1)                   # NULL: no bytes at all
            continue
        if off >= len(body):
            raise ValueError("variable area truncated at column %s"
                             % c.get("name"))
        ln, used = varlen_prefix(body, off)
        if off + used + ln > len(body):
            raise ValueError("variable value overruns row at column %s"
                             % c.get("name"))
        off += used + ln
        var_lens.append(ln)

    tail = body[off:]
    facts = parse_trx_tail(tail) if len(tail) >= TRX_TAIL_SIZE else \
        {"size": len(tail), "size_deviation": TRX_TAIL_SIZE - len(tail)}
    if facts["size"] != TRX_TAIL_SIZE:
        facts["size_deviation"] = TRX_TAIL_SIZE - facts["size"]
    return {
        "meta": meta,
        "fixed_area": {"offset": fixed_start, "size": fixed_total,
                       "columns": [c.get("name") for c in fixed_cols],
                       "decoded": fixed_n},
        "var_area": {"offset": var_start,
                     "columns": [c.get("name") for c in var_cols],
                     "value_lengths": var_lens},
        "tail": facts,
        "areas": ["length_word", "meta", "fixed", "variable", "trx_tail"],
        "offsets": {"meta": meta["offset"], "fixed": fixed_start,
                    "variable": var_start, "tail": off},
        "deleted": bool(deleted),
    }


def calibrate_rows(bodies: Sequence[bytes], cols: Sequence[Dict],
                   deleted_flags: Optional[Sequence[bool]] = None) -> Dict:
    """Pin the layout across a set of sample rows of the same table.

    Cross-checks every row and reports the layout that is consistent over
    the samples: bitmap size, fixed/var split, column order and the tail
    size.  ``consistent`` is False when the samples disagree - the per-row
    reports are then the evidence an operator needs.
    """
    reports: List[Dict] = []
    for i, body in enumerate(bodies):
        try:
            reports.append(calibrate_row(
                body, cols,
                deleted_flags[i] if deleted_flags else None))
        except ValueError as exc:
            reports.append({"error": str(exc)})
    tail_sizes = [r["tail"]["size"] for r in reports if "error" not in r]
    meta_sizes = {r["meta"]["size"] for r in reports if "error" not in r}
    fixed_starts = {r["offsets"]["fixed"] for r in reports
                    if "error" not in r}
    return {
        "meta_bytes": sorted(meta_sizes),
        "fixed_area_offset": sorted(fixed_starts),
        "tail_size": sorted(set(tail_sizes)),
        "tail_size_19": bool(tail_sizes) and
                        all(t == TRX_TAIL_SIZE for t in tail_sizes),
        "consistent": bool(reports) and all("error" not in r for r in reports)
                      and len(meta_sizes) == 1 and len(fixed_starts) == 1,
        "rows": reports,
    }
