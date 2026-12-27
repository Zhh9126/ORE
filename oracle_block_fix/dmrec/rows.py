"""dmrec.rows: DM row body decoding.

Row body (the bytes behind the 2-byte length word)::

    [ceil(ncols/4) bytes of 2-bit column metadata]
    [fixed-length columns]
    [variable-length columns]
    [transaction tail]

Column metadata states (2 bits per column, least significant pair first)::

    00 = inline value    01 = out-of-line / LOB locator
    10 = unsupported     11 = NULL (omitted or reserved in legacy rows)

Variable-length value encoding::

    0x80        = empty value (length 0, not NULL)
    0x81..0xFE  = short value, length = marker - 0x80
    < 0x80      = first byte of a 2-byte BIG-ENDIAN length

The transaction tail is *not* a fixed size: the rollback pointer it carries
grows and shrinks with the row history (18 bytes on the production sample,
19 bytes on the calibration sample), so the decoder treats whatever is left
after the columns as the tail and only checks that it has a plausible size.
"""
from __future__ import annotations

import struct
import math
from typing import Any, Dict, List, Optional, Sequence, Tuple

META_INLINE = 0
META_LOB = 1
META_REJECT = 2
META_NULL = 3

TRX_TAIL_SIZE = 19
MIN_TAIL_SIZE = 8
MAX_TAIL_SIZE = 40

#: width of the fixed-width column types (CHAR uses its declared size)
FIXED_WIDTH = {
    "int": 4, "int4": 4, "int8": 8, "bigint": 8, "int2": 2, "short": 2,
    "float4": 4, "float": 4, "float8": 8, "double": 8, "byte": 1, "int1": 1,
}


class DmRowError(Exception):
    pass


def fixed_size(col: Dict) -> int:
    """Storage width of a fixed-width column (0 for variable ones)."""
    kind = col.get("type", "varchar")
    if kind == "char":
        return int(col.get("size") or 0)
    return FIXED_WIDTH.get(kind, 0)


def is_fixed(col: Dict) -> bool:
    return fixed_size(col) > 0


def physical_orders(cols: Sequence[Dict]) -> List[List[Dict]]:
    """Candidate physical orders of the columns of a table.

    DM stores the fixed-width columns first and the variable-width ones
    after them, each in declaration order.  Some builds interleave the
    CHAR columns, so the declaration order is kept as a fallback.
    """
    fixed = [c for c in cols if is_fixed(c)]
    var = [c for c in cols if not is_fixed(c)]
    out = [fixed + var, list(cols)]
    seen = set()
    uniq = []
    for cand in out:
        key = tuple(c.get("name") for c in cand)
        if key in seen:
            continue
        seen.add(key)
        uniq.append(cand)
    return uniq


def split_metadata(body: bytes, ncols: int):
    """Return (metadata_list, offset_after_metadata)."""
    nbytes = (ncols + 3) // 4
    if len(body) < nbytes:
        raise DmRowError("metadata truncated")
    out: List[int] = []
    for i in range(ncols):
        byte = body[i // 4]
        out.append((byte >> (2 * (i % 4))) & 0x03)
    return out, nbytes


def bitmap_states(body: bytes, meta_bytes: int, ncols: int) -> Optional[List[int]]:
    """Decode the 2-bit-per-column metadata bitmap.

    The bitmap is stored least-significant-pair first (column *i* uses the
    bits 2*(i%4) / 2*(i%4)+1 of byte i//4).
    """
    if meta_bytes <= 0:
        return None
    raw = body[:meta_bytes]
    lsb: List[int] = []
    for i in range(ncols):
        byte = raw[i // 4] if i // 4 < len(raw) else 0
        lsb.append((byte >> (2 * (i % 4))) & 0x03)
    return lsb


def strip_trx_tail(body: bytes):
    """Remove the 19-byte transaction/MVCC tail.  Returns
    ``(value_area, facts)`` where facts carries clu_rowid / roll pointer /
    trx_id."""
    if len(body) < TRX_TAIL_SIZE:
        raise DmRowError("row shorter than the transaction tail")
    tail = body[-TRX_TAIL_SIZE:]
    value_area = body[:-TRX_TAIL_SIZE]
    clu_rowid = int.from_bytes(tail[0:6], "little")
    roll_file = tail[6]
    roll_page = struct.unpack_from("<I", tail, 7)[0]
    roll_off = struct.unpack_from("<H", tail, 11)[0]
    trx_id = int.from_bytes(tail[13:19], "little")
    facts = {"clu_rowid": clu_rowid, "roll_file": roll_file,
             "roll_page": roll_page, "roll_offset": roll_off,
             "trx_id": trx_id}
    return value_area, facts


def read_varlen(buf: bytes, off: int) -> "tuple[bytes, int]":
    """Read one variable-length value.  Returns (payload, bytes_consumed).
    Raises DmRowError on out-of-bounds."""
    if off >= len(buf):
        raise DmRowError("varlen past end")
    marker = buf[off]
    if marker == 0x80:
        return b"", 1
    if marker >= 0x81:
        ln = marker - 0x80
        off2 = off + 1
    else:
        if off + 2 > len(buf):
            raise DmRowError("2-byte length truncated")
        ln = struct.unpack_from(">H", buf, off)[0]
        off2 = off + 2
    if off2 + ln > len(buf):
        raise DmRowError("varlen payload truncated")
    return buf[off2:off2 + ln], off2 + ln - off


def _fixed_read(kind: str, buf: bytes, off: int) -> "tuple[Any, int]":
    if kind in ("int", "int4"):
        return struct.unpack_from("<i", buf, off)[0], 4
    if kind == "int8" or kind == "bigint":
        return struct.unpack_from("<q", buf, off)[0], 8
    if kind == "int1":
        return struct.unpack_from("<b", buf, off)[0], 1
    if kind in ("int2", "short"):
        return struct.unpack_from("<h", buf, off)[0], 2
    if kind in ("float4", "float"):
        return struct.unpack_from("<f", buf, off)[0], 4
    if kind in ("float8", "double"):
        return struct.unpack_from("<d", buf, off)[0], 8
    if kind == "byte":
        return buf[off], 1
    raise DmRowError("unknown fixed type: %s" % kind)


def _dm_format(digits: str, n_exp: int, sign: int) -> str:
    """digits = digit pairs concatenated; value = 0.digits * 10**(2*n_exp)."""
    e = 2 * n_exp - len(digits)
    mag = digits.lstrip("0") or "0"
    if e >= 0:
        s = mag + "0" * e
    else:
        e = -e
        if e >= len(mag):
            s = "0." + "0" * (e - len(mag)) + mag
        else:
            s = mag[:len(mag) - e] + "." + mag[len(mag) - e:]
    return ("-" if sign < 0 and s != "0" else "") + s


def _dm_number(raw: bytes) -> str:
    """Decode the DM8 binary DECIMAL (calibrated on a live DM8 server with
    controlled values 0.01/1.00/2.00/10.00/123.45/999999.99 - all verified).

    Layout: [byte0 = 0xC0 + digit-pair exponent][pair bytes, each = the
    two-digit decimal pair + 1].  value = 0.<pairs> * 10**(2*exp).
    Zero rows are all-zero bytes.  Negative numbers use a different
    (complement) first-byte range.
    """
    if not raw or raw[0] == 0x80:
        return "0"                       # empty / zero marker
    if all(b == 0 for b in raw):
        return "0"
    b0 = raw[0]
    if b0 >= 0xC0:
        n_exp = b0 - 0xC0
        digits = "".join("%02d" % (b - 1) for b in raw[1:])
        return _dm_format(digits, n_exp, 1)
    if b0 < 0x40:
        # negative: byte0 = 0x3F - n (bitwise NOT of the positive marker),
        # pair bytes = 101 - pair, terminator 0x66 marks the implicit -1 pair
        n_exp = 0x3F - b0
        pairs = []
        for b in raw[1:]:
            p = 101 - b
            if p < 0:
                break                      # 0x66 terminator
            pairs.append(p)
        digits = "".join("%02d" % p for p in pairs)
        return _dm_format(digits, n_exp, -1)
    return "0x" + raw.hex()


def _decode_columns(body: bytes, cols: List[dict], charset: str,
                    states: Optional[List[int]] = None,
                    off0: Optional[int] = None, warnings=None):
    """Decode the columns of a row body.

    Returns ``(values, off, violations)``.  ``off`` is the offset behind
    the last column - the transaction tail starts there.  ``states`` holds
    the per-column metadata of the leading bitmap (11 = NULL -> the column
    stores NO bytes at all).
    """
    vals: List[Any] = []
    off = off0 if off0 is not None else 0
    viol = 0
    n = len(body)
    if states is not None and len(states) < len(cols):
        states = None
    def text_value(payload, index):
        try:
            return payload.decode(charset)
        except UnicodeDecodeError:
            if warnings is not None:
                warnings.append(dict(column=index+1, error="invalid_text", hex=payload.hex()))
            return payload.decode(charset, "replace")

    for ci, col in enumerate(cols):
        if states is not None and states[ci] == META_NULL:
            vals.append(None)               # NULL: no bytes stored
            continue
        kind = col.get("type", "varchar")
        if off >= n:
            vals.append(None)
            viol += 1
            continue
        if kind in ("int", "int4"):
            if off + 4 > n:
                return None, 0, viol + 1
            vals.append(struct.unpack_from("<i", body, off)[0])
            off += 4
        elif kind in ("int8", "bigint"):
            if off + 8 > n:
                return None, 0, viol + 1
            vals.append(struct.unpack_from("<q", body, off)[0])
            off += 8
        elif kind == "int1":
            vals.append(struct.unpack_from("<b", body, off)[0])
            off += 1
        elif kind in ("int2", "short"):
            if off + 2 > n:
                return None, 0, viol + 1
            vals.append(struct.unpack_from("<h", body, off)[0])
            off += 2
        elif kind in ("float4", "float"):
            if off + 4 > n:
                return None, 0, viol + 1
            value = struct.unpack_from("<f", body, off)[0]
            if not math.isfinite(value):
                value = _warning_value(warnings, ci, "nonfinite_float", body[off:off+4])
            vals.append(value)
            off += 4
        elif kind in ("float8", "double"):
            if off + 8 > n:
                return None, 0, viol + 1
            value = struct.unpack_from("<d", body, off)[0]
            if not math.isfinite(value):
                value = _warning_value(warnings, ci, "nonfinite_float", body[off:off+8])
            vals.append(value)
            off += 8
        elif kind == "byte":
            vals.append(body[off])
            off += 1
        elif kind == "char":
            ln = int(col.get("size") or 0)
            if ln <= 0:
                vals.append("")
                continue
            if off + ln > n:
                return None, 0, viol + 1
            vals.append(text_value(body[off:off + ln], ci))
            off += ln
        elif kind in ("varchar", "text"):
            marker = body[off]
            if marker == 0x80:
                vals.append("")
                off += 1
                continue
            if marker >= 0x81:
                ln = marker - 0x80
                used = 1
            else:
                if off + 2 > n:
                    return None, 0, viol + 1
                ln = struct.unpack_from(">H", body, off)[0]
                used = 2
            if off + used + ln > n:
                viol += 1
                vals.append(text_value(body[off + used:n], ci))
                off = n
            else:
                vals.append(text_value(body[off + used:off + used + ln], ci))
                off += used + ln
        elif kind.split("(")[0].strip().lower() in \
                ("numeric", "decimal", "number", "dec"):
            marker = body[off]
            if marker == 0x80:
                vals.append("0")
                off += 1
                continue
            if marker >= 0x81:
                ln = marker - 0x80
                used = 1
            else:
                if off + 2 > n:
                    return None, 0, viol + 1
                ln = struct.unpack_from(">H", body, off)[0]
                used = 2
            if off + used + ln > n:
                viol += 1
                vals.append(_dm_number(body[off + used:n]))
                off = n
            else:
                vals.append(_dm_number(body[off + used:off + used + ln]))
                off += used + ln
        else:
            # unknown type: length-prefixed hex fallback - the row is never
            # abandoned, matching the pgder "decode('hex')" doctrine
            marker = body[off]
            if marker == 0x80:
                vals.append("0x")
                off += 1
                continue
            if marker >= 0x81:
                ln = marker - 0x80
                used = 1
            else:
                if off + 2 > n:
                    return None, 0, viol + 1
                ln = struct.unpack_from(">H", body, off)[0]
                used = 2
            if off + used + ln > n:
                viol += 1
                vals.append("0x" + body[off + used:n].hex())
                off = n
            else:
                vals.append("0x" + body[off + used:off + used + ln].hex())
                off += used + ln
    return vals, off, viol


def _value_quality(vals: List[Any], cols: List[dict]) -> int:
    """Loser-count for tie-breaks between layouts that all close the row:
    a numeric column that collapsed to a hex fallback and a string column
    full of control bytes are almost always the wrong interpretation."""
    penal = 0
    for v, col in zip(vals, cols):
        kind = col.get("type", "varchar")
        if isinstance(v, str) and kind.split("(")[0].strip().lower() in \
                ("numeric", "decimal", "number", "dec") and v.startswith("0x"):
            penal += 2                     # numeric read as raw bytes
        elif isinstance(v, str) and kind in ("varchar", "char", "text") and v:
            ctrl = sum(1 for ch in v if ord(ch) < 0x20)
            if ctrl > len(v) // 3:
                penal += 1                 # string full of control bytes
        elif v is None:
            penal += 1                     # unexpected NULL
    return penal


def decode_row_v2(body: bytes, cols: List[dict], charset: str = "gbk",
                  meta_bytes: Optional[int] = None,
                  off0: Optional[int] = None,
                  states: Optional[List[int]] = None):
    """Decode a row body with an explicit layout.

    ``meta_bytes`` is the size of the column metadata bitmap and ``off0``
    the offset where the first column starts.  Whatever is left behind the
    last column is the transaction tail - its size varies between builds,
    so it is reported instead of being assumed.
    """
    n_meta = (len(cols) + 3) // 4
    meta = n_meta if meta_bytes is None else meta_bytes
    if meta > len(body):
        raise DmRowError("row shorter than the metadata bitmap")
    if states is None:
        states = bitmap_states(body, meta, len(cols))
    warnings = []
    vals, off, viol = _decode_columns(body, cols, charset, states,
                                       meta if off0 is None else off0, warnings)
    if vals is None:
        raise DmRowError("column layout does not fit the row")
    tail = body[off:]
    return {"values": vals, "warnings": warnings, "tail": tail.hex(), "tail_len": len(tail),
            "layout": {"meta_bytes": meta, "off": off, "viol": viol}}


def _layout_candidates(cols: List[dict], max_off: int = 24):
    """Yield (meta_bytes, off0, states) variants worth trying."""
    n_meta = (len(cols) + 3) // 4
    for meta in (n_meta, 0):
        states = bitmap_states(b"", meta, len(cols)) if meta else None
        for off0 in range(meta, meta + max_off):
            yield meta, off0, states


def _score_layout(dec: Dict, cols: List[dict]) -> Tuple:
    """Ranking key of a decoded row: lower is better."""
    tail_len = dec["tail_len"]
    tail_ok = 0 if MIN_TAIL_SIZE <= tail_len <= MAX_TAIL_SIZE else 1
    return (dec["layout"]["viol"], tail_ok,
            _value_quality(dec["values"], cols),
            abs(tail_len - TRX_TAIL_SIZE))


def calibrate_layout(bodies: Sequence[bytes], cols: List[dict],
                     charset: str = "gbk",
                     max_off: int = 24) -> Optional[Dict]:
    """Find the layout (bitmap size, column start, column order) of a table.

    DM clustered tables prepend the cluster key to the row, so the user
    columns start at an offset that depends on the index key and not on the
    column count.  The layout is calibrated on a few sample rows and then
    reused for the whole table.

    The score combines three independent signals, so a wrong guess stays
    visible to the operator instead of silently wrong:

    * ``violations`` - how many columns failed their own type check;
    * ``tail`` - whether the columns end with a transaction tail of a
      plausible size (the tail size varies between rows and builds);
    * ``value quality`` - printable/plausible values.
    """
    if not bodies or not cols:
        return None
    best = None
    for body in bodies[:4]:
        for order in physical_orders(cols):
            for meta, off0, states in _layout_candidates(order, max_off):
                try:
                    dec = decode_row_v2(body, order, charset, meta, off0,
                                        states)
                except DmRowError:
                    continue
                key = _score_layout(dec, order)
                if best is None or key < best[0]:
                    best = (key, meta, off0, order, dec)
    if best is None:
        return None
    key, meta, off0, order, dec = best
    return {"meta_bytes": meta, "off0": off0,
            "order": [c.get("name") for c in order],
            "violations": key[0], "tail_size": dec["tail_len"],
            "quality": key[2]}


def decode_row_real(body: bytes, cols: List[dict],
                    charset: str = "gbk", *, salvage=False) -> dict:
    """Decode one row body in the REAL DM8 layout (auto-fit).

    Prefer the typed decoder when the calibrated rollback sentinel anchors
    the transaction tail. Other layouts remain available as review evidence.
    """
    if len(body) >= TRX_TAIL_SIZE and body[-13:-6] == b"\xff\xff\xff\xff\x7f\xff\xff":
        try:
            decoded = decode_row(body, cols, charset, salvage=salvage)
        except DmRowError:
            # A row may have a cluster prefix or a different column layout.
            # Keep the heuristic result separate from a fully closed layout.
            pass
        else:
            meta_size = (len(cols) + 3) // 4
            decoded.update(tail=body[-TRX_TAIL_SIZE:].hex(), tail_len=TRX_TAIL_SIZE,
                           layout=dict(meta_bytes=meta_size, off0=meta_size,
                                       off=len(body)-TRX_TAIL_SIZE, viol=0))
            return decoded
    best = None
    for order in physical_orders(cols):
        for meta, off0, states in _layout_candidates(order):
            try:
                dec = decode_row_v2(body, order, charset, meta, off0, states)
            except DmRowError:
                continue
            key = _score_layout(dec, order)
            if best is None or key < best[0]:
                best = (key, dec, meta, off0, order)
    if best is None:
        raise DmRowError("no column layout matches the trx tail")
    key, dec, meta, off0, order = best
    if key[0] > max(1, len(cols) // 3):
        raise DmRowError("too many column violations (%d/%d) - layout "
                         "mismatch, row skipped" % (key[0], len(cols)))
    out = dict(dec)
    # Score physical order, but expose values and diagnostics in caller order.
    positions = {id(col): i for i,col in enumerate(order)}
    out["values"] = [dec["values"][positions[id(col)]] for col in cols]
    logical = {id(col): i for i,col in enumerate(cols,1)}
    out["warnings"] = [dict(w, column=logical[id(order[w["column"]-1])])
                       for w in dec.get("warnings", [])]
    out["warnings"].append({"error": "layout_not_verified"})
    out["layout"] = {"meta_bytes": meta, "off": dec["layout"]["off"],
                     "viol": key[0], "off0": off0}
    return out


def decode_row(body: bytes, cols: List[dict],
               charset: str = "utf-8", *, salvage=False) -> dict:
    """Decode one row body against a column spec (legacy dmdul interface).

    Each column spec: {"name": str, "type": "int|int2|int8|bigint|float4|"
    "float|float8|double|byte|char|varchar|text|raw"}.  ``char`` columns
    carry ``size`` (storage bytes, blank-padded); everything else fixed is
    machine-width. Explicit physical types include signed int1/short,
    binary(N), varbinary, decimal and varchar:gbk/utf-8/gb18030.
    For known application binary layouts only: uuid_be, epoch_ms_le (UTC),
    ymd_le (unsigned YYYYMMDD), flag8 (0/1), utf16le(N) and bcd:S(N)
    where N counts bytes including the packed sign and S is decimal scale.
    The first n_fixed columns are the fixed block (storage
    order), the rest the variable block.

    ``charset`` used to be hard-coded to utf-8 here while ``decode_row_v2``
    honoured CHARSET= (default gbk), so ``LAYOUT=dmdul`` silently mojibake'd
    real DM8 GBK rows.  The caller now passes the same codec to both paths;
    the legacy default stays utf-8 so direct callers keep their contract.
    Character columns are decoded to ``str`` on both paths (dmdul used to
    return raw bytes for fixed ``char(n)``).
    """
    meta, meta_len = split_metadata(body, len(cols))
    if META_REJECT in meta:
        raise DmRowError("unsupported row metadata state 10")
    value_area, trx = strip_trx_tail(body[meta_len:])
    # Legacy samples use either fully omitted NULLs or reserved storage
    # (fixed bytes and a zero-length marker). Require exact coverage.
    modes = (False, True) if META_NULL in meta else (False,)
    candidates = []
    for reserved in modes:
        try:
            result = _legacy_values(value_area, cols, meta, charset, reserved,
                                    salvage=salvage and len(modes) == 1)
        except DmRowError:
            if len(modes) == 1:
                raise
            continue
        candidates.append(result)
    if not candidates:
        raise DmRowError("no matching NULL storage layout")
    if len(candidates) != 1:
        raise DmRowError("ambiguous NULL storage layout")
    values, warnings = candidates[0]
    return dict(values=values, trx=trx, meta=meta, value_area_len=len(value_area),
                warnings=warnings)


def _warning_value(warnings, index, reason, payload):
    if warnings is not None:
        warnings.append(dict(column=index+1, error=reason, hex=payload.hex()))
    return {"hex": payload.hex(), "error": reason}


def _legacy_decimal(payload, index, warnings):
    # Validate the calibrated pair encoding before formatting. An unknown
    # exponent or damaged pair must not become a plausible numeric string.
    if not payload or not any(payload) or payload == bytes([128]):
        return "0"
    marker, pairs = payload[0], payload[1:]
    if marker < 0x40 and pairs.endswith(b"\x66"):
        pairs = pairs[:-1]
    if pairs and ((marker >= 0xc0 and all(1 <= b <= 100 for b in pairs))
                  or (marker < 0x40 and all(2 <= b <= 101 for b in pairs))):
        return _dm_number(payload)
    return _warning_value(warnings, index, "invalid_decimal", payload)


# Opt-in interpretations of application binary fields, not native DM type IDs.
_BINARY_WIDTHS = {"uuid_be":16, "epoch_ms_le":8, "ymd_le":4, "flag8":1}


def _business_value(kind, payload):
    from datetime import date, datetime, timedelta
    from uuid import UUID

    if kind == "uuid_be":
        return str(UUID(bytes=bytes(payload)))
    if kind == "epoch_ms_le":
        millis = int.from_bytes(payload, "little", signed=True)
        instant = datetime(1970,1,1) + timedelta(milliseconds=millis)
        return instant.isoformat(timespec="milliseconds")+"Z"
    if kind == "ymd_le":
        year, md = divmod(int.from_bytes(payload, "little"), 10000)
        return date(year, md//100, md%100).isoformat()
    if kind == "flag8":
        if payload[0] > 1:
            raise ValueError("invalid flag")
        return payload[0]
    if kind == "utf16le":
        return payload.decode("utf-16-le", "strict")
    # Packed decimal, trailing C/F positive or D negative sign nibble.
    digits, sign = payload.hex()[:-1], payload[-1] & 15
    if not digits.isdecimal() or sign not in (12,13,15):
        raise ValueError("invalid packed decimal")
    scale = int(kind[4:])
    whole = (digits[:len(digits)-scale]).lstrip("0") or "0"
    prefix = "-" if sign == 13 and digits.strip("0") else ""
    return prefix + whole + ("."+digits[-scale:] if scale else "")


def _legacy_values(area, cols, meta, charset, reserved, *, salvage=False):
    widths = []
    for col, state in zip(cols, meta):
        kind = col["type"]
        if kind in _BINARY_WIDTHS:
            width = _BINARY_WIDTHS[kind]
        elif kind == "utf16le" or kind.startswith("bcd:"):
            width = int(col.get("size") or 0)
            if kind == "utf16le":
                if not 2 <= width <= 32768 or width % 2:
                    raise DmRowError("utf16le requires even byte width")
            else:
                scale = kind[4:]
                if (not 1 <= width <= 20 or not 1 <= len(scale) <= 2
                        or not scale.isdecimal() or int(scale) > 2*width-1):
                    raise DmRowError("invalid packed decimal width or scale")
        elif kind == "binary":
            width = int(col.get("size") or 0)
            if width <= 0:
                raise DmRowError("binary requires positive byte width")
        else:
            width = fixed_size(col)
        widths.append(0 if state == META_LOB or (not reserved and state == META_NULL) else width)
    if any(w < 0 for w in widths) or sum(widths) > len(area):
        raise DmRowError("fixed columns past end")
    fixed, variable = 0, sum(widths)
    values, warnings = [], []
    lost_boundary = False
    for i, (col, state, width) in enumerate(zip(cols, meta, widths)):
        kind = col["type"]
        if state == META_NULL and not reserved:
            values.append(None)
            continue
        if width:
            payload = area[fixed:fixed+width]
            fixed += width
        else:
            if lost_boundary:
                values.append({"error": "unknown_boundary"})
                continue
            try:
                payload, used = read_varlen(area, variable)
            except DmRowError:
                # Never guess the start of a subsequent variable column.
                # Fixed columns have an independent cursor and remain usable.
                if not salvage:
                    raise
                values.append(_warning_value(warnings, i, "broken_varlen", area[variable:]))
                variable = len(area)
                lost_boundary = True
                continue
            variable += used
        if state == META_NULL:
            if not width and payload:
                raise DmRowError("nonempty NULL placeholder")
            value = None
        elif state == META_LOB:
            value = {"_lob": payload.hex()}
            warnings.append(dict(column=i+1, error="unresolved_lob", hex=payload.hex()))
        elif kind in _BINARY_WIDTHS or kind == "utf16le" or kind.startswith("bcd:"):
            try:
                value = _business_value(kind, payload)
            except (ValueError, OverflowError):
                value = _warning_value(warnings, i, "invalid_"+kind, payload)
        elif kind in ("numeric","decimal","number","dec"):
            value = _legacy_decimal(payload, i, warnings)
        elif kind in ("char","varchar","text") or kind.startswith(("varchar:", "text:")):
            codec = charset
            if ":" in kind:
                codec = kind.split(":", 1)[1].lower()
                if codec not in ("utf-8", "utf8", "gbk", "gb18030", "big5", "utf-16-le"):
                    raise DmRowError("unsupported column encoding")
            try:
                value = payload.decode(codec)
            except UnicodeDecodeError:
                warnings.append(dict(column=i+1, error="invalid_text", hex=payload.hex()))
                value = payload.decode(codec, "replace")
        elif kind in ("raw", "binary", "varbinary"):
            value = payload
        elif width:
            value, _ = _fixed_read(kind, payload, 0)
            if isinstance(value, float) and not math.isfinite(value):
                value = _warning_value(warnings, i, "nonfinite_float", payload)
        else:
            raise DmRowError("unknown type: %s" % kind)
        values.append(value)
    if lost_boundary and all(isinstance(value, dict) for value in values):
        raise DmRowError("no independently decoded column")
    if variable != len(area):
        raise DmRowError("unconsumed row payload")
    return values, warnings
