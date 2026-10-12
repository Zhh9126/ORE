"""dmrec.rows: DM row body decoding.

Row body (after the 2-byte BE length/status word) layout::

    ceil(cols/4) bytes of 2-bit column metadata
    fixed-length columns (storage order)
    variable-length columns (storage order)
    19-byte transaction tail (clu_rowid + undo ptr + 48-bit trx_id)

Column metadata states:
    00 = inline value    01 = out-of-line / LOB locator
    10 = unsupported     11 = NULL

Variable-length value encoding:
    0x80        = empty value (length 0, not NULL)
    0x81..0xFE  = short value, length = marker - 0x80
    < 0x80      = first byte of a 2-byte BIG-ENDIAN length
"""
from __future__ import annotations

import struct
from typing import Any, List, Optional

from dmrec.pages import TRX_TAIL_SIZE

META_INLINE = 0
META_LOB = 1
META_REJECT = 2
META_NULL = 3


class DmRowError(Exception):
    pass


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
    if kind == "int2":
        return struct.unpack_from("<h", buf, off)[0], 2
    if kind == "float4" or kind == "float":
        return struct.unpack_from("<f", buf, off)[0], 4
    if kind == "float8" or kind == "double":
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
    (complement) first-byte range and are returned as 0x-hex for now.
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
        # (calibrated: -0.01/-1.00/-123.45/-999999.99 all verified)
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


def decode_row_real(body: bytes, cols: List[dict],
                    charset: str = "gbk") -> dict:
    """Decode one row body in the REAL DM8 layout (calibrated against a live
    DM8 server, docs/dmrec_calibration.md).

    body = row bytes AFTER the length/status word:
        [flag 1B] [columns...] [19B trx tail]
    Columns are stored back-to-back:
      * fixed ints: little-endian machine width
      * varchars / numerics / everything else: 1-byte prefix = 0x80 | len,
        followed by ``len`` raw bytes (strings decoded with ``charset``;
        unknown types are emitted as 0x-hex so no data is ever dropped)
    A prefix byte < 0x80 decodes as NULL (nothing consumed - verified on
    real rows; all observed prefixes carry the 0x80 bit).
    """
    TRX = 19
    out: List[Any] = []
    # calibrated on a real DM8 MAIN.DBF (t_recov, page 88): the row body
    # starts DIRECTLY with the first column value - there is no flag byte
    # (the old off=1 shifted every column by one and garbled all rows)
    off = 0
    end = max(0, len(body) - TRX)
    for col in cols:
        kind = col["type"]
        if off >= end:
            out.append(None)
            continue
        if kind in ("int", "int4"):
            out.append(struct.unpack_from("<i", body, off)[0])
            off += 4
        elif kind in ("int8", "bigint"):
            out.append(struct.unpack_from("<q", body, off)[0])
            off += 8
        elif kind == "int2":
            out.append(struct.unpack_from("<h", body, off)[0])
            off += 2
        elif kind in ("varchar", "char", "text"):
            n = body[off] & 0x7F
            off += 1
            out.append(body[off:off + n].decode(charset, "replace"))
            off += n
        elif kind in ("numeric", "decimal", "number") or \
                kind.startswith("decimal") or kind.startswith("numeric"):
            n = body[off] & 0x7F
            off += 1
            out.append(_dm_number(body[off:off + n]))
            off += n
        else:
            # unknown type: length-prefixed hex fallback - the row is never
            # abandoned, matching the pgder "decode('hex')" doctrine
            n = body[off] & 0x7F
            off += 1
            out.append("0x" + body[off:off + n].hex())
            off += n
    return {"values": out, "trx": body[end:][:TRX].hex()}


def decode_row(body: bytes, cols: List[dict]) -> dict:
    """Decode one row body against a column spec.

    Each column spec: {"name": str, "type": "int|int2|int8|bigint|float4|"
    "float|float8|double|byte|char|varchar|text|raw"}.  ``char`` columns
    carry ``size`` (storage bytes, blank-padded); everything else fixed is
    machine-width.  The first n_fixed columns are the fixed block (storage
    order), the rest the variable block.
    """
    meta, meta_len = split_metadata(body, len(cols))
    if META_REJECT in meta:
        raise DmRowError("unsupported row metadata state 10")
    value_area, trx = strip_trx_tail(body[meta_len:])
    out: List[Any] = []
    fixed_total = sum(
        {"int": 4, "int4": 4, "int8": 8, "bigint": 8, "int2": 2,
         "float4": 4, "float": 4, "float8": 8, "double": 8, "byte": 1}.get(
             c["type"], 0) + (c.get("size", 0) if c["type"] == "char" else 0)
        for c in cols)
    fixed_off = 0
    var_off = fixed_total
    for i, col in enumerate(cols):
        m = meta[i]
        if m == META_NULL:
            out.append(None)
            continue
        if m == META_LOB:
            # try the inline 21-byte locator envelope, else raw marker chain
            payload, used = read_varlen(value_area, var_off)
            var_off += used
            out.append({"_lob": payload.hex()})
            continue
        kind = col["type"]
        if kind in ("char", "varchar", "text", "raw"):
            if kind == "char" and col.get("size"):
                ln = col["size"]
                if fixed_off + ln > len(value_area):
                    raise DmRowError("fixed char past end: %s" % col["name"])
                out.append(value_area[fixed_off:fixed_off + ln])
                fixed_off += ln
            else:
                payload, used = read_varlen(value_area, var_off)
                var_off += used
                if kind in ("varchar", "text"):
                    out.append(payload.decode("utf-8", "replace"))
                else:
                    out.append(payload)
        else:
            n = 4 if kind in ("int", "int4", "float4", "float") else \
                8 if kind in ("int8", "bigint", "float8", "double") else \
                2 if kind == "int2" else 1
            if fixed_off + n > len(value_area):
                raise DmRowError("fixed column past end: %s" % col["name"])
            v, used = _fixed_read(kind, value_area, fixed_off)
            fixed_off += used
            out.append(v)
    return {"values": out, "trx": trx,
            "meta": meta, "value_area_len": len(value_area)}
