"""pgrec.types: PostgreSQL binary value decoding (zero dependency).

Covers the varlena header rules (1-byte / 4-byte, short-header non-alignment),
att_align_pointer semantics, and real decoders for the common type OIDs -
including a full numeric decoder (short/long header, base-10000 digits), the
time family (2000-01-01 epoch, infinity sentinels), uuid, bytea, json/jsonb
(fallback), and a pure-Python pglz decompressor (TOAST inline + WAL FPI).
"""
from __future__ import annotations

import datetime
import ipaddress
import math
import json
import struct
import uuid as _uuid
from typing import Any, Optional, Tuple

# pg_type OIDs
T_BOOL = 16
T_BYTEA = 17
T_INT8 = 20
T_INT2 = 21
T_INT4 = 23
T_TEXT = 25
T_OID = 26
T_JSON = 114
T_POINT, T_LSEG, T_PATH, T_BOX, T_POLYGON = 600, 601, 602, 603, 604
T_LINE, T_CIRCLE = 628, 718
GEOMETRY_WIDTH = {T_POINT:16, T_LSEG:32, T_PATH:-1, T_BOX:32,
                  T_POLYGON:-1, T_LINE:24, T_CIRCLE:24}
T_FLOAT4 = 700
T_FLOAT8 = 701
T_VARCHAR = 1043
T_DATE = 1082
T_TIME = 1083
T_TIMESTAMP = 1114
T_TIMESTAMPTZ = 1184
T_NUMERIC = 1700
T_UUID = 2950
T_JSONB = 3802
T_CHAR = 18
T_NAME = 19
T_INET = 869
T_XID = 28
T_CID = 29
T_CIDR = 650
T_MACADDR8 = 774
T_BIT = 1560
T_VARBIT = 1562
T_PG_LSN = 3220
T_TID = 27
T_INTERVAL = 1186
T_MACADDR = 829
T_TIMETZ = 1266
T_BPCHAR = 1042           # char(n)/bpchar: varlena, text with blank padding
T_INT16 = 4659            # KingBaseES int16: 16B, align d, signed 128-bit
T_KES_DATE = 8020         # KingBaseES `date`: 8B, align d, µs since 2000-01-01

TYPE_NAMES = {
    T_POINT: "point", T_LSEG: "lseg", T_PATH: "path", T_BOX: "box",
    T_POLYGON: "polygon", T_LINE: "line", T_CIRCLE: "circle",
    T_BPCHAR: "bpchar", T_BOOL: "bool", T_BYTEA: "bytea", T_CHAR: "char", T_NAME: "name",
    T_INT8: "int8", T_INT2: "int2", T_INT4: "int4", T_TEXT: "text",
    T_TID: "tid", T_INTERVAL: "interval",
    T_OID: "oid", T_JSON: "json", T_FLOAT4: "float4", T_FLOAT8: "float8",
    T_VARCHAR: "varchar", T_DATE: "date", T_TIME: "time",
    T_TIMESTAMP: "timestamp", T_TIMESTAMPTZ: "timestamptz",
    T_TIMETZ: "timetz", T_NUMERIC: "numeric", T_UUID: "uuid",
    T_JSONB: "jsonb", T_INET: "inet", T_MACADDR: "macaddr",
    T_INT16: "int16",
    T_XID: "xid", T_CID: "cid", T_CIDR: "cidr", T_MACADDR8: "macaddr8",
    T_BIT: "bit", T_VARBIT: "varbit", T_PG_LSN: "pg_lsn",
}

# Inline ArrayType, -1 denotes a variable-width element. The array datum itself uses
# int alignment unless the element requires double alignment.
ARRAY_ELEMENTS = {
    1183:(T_TIME,8), 1270:(T_TIMETZ,12), 1115:(T_TIMESTAMP,8), 1185:(T_TIMESTAMPTZ,8),
    1040:(T_MACADDR,6), 775:(T_MACADDR8,8), 3221:(T_PG_LSN,8),
    1011:(T_XID,4), 1012:(T_CID,4),
    1009:(T_TEXT,-1), 1015:(T_VARCHAR,-1), 1001:(T_BYTEA,-1), 1231:(T_NUMERIC,-1),
    1041:(T_INET,-1), 651:(T_CIDR,-1), 1561:(T_BIT,-1), 1563:(T_VARBIT,-1),
    1017:(T_POINT,16), 1018:(T_LSEG,32), 1020:(T_BOX,32),
    629:(T_LINE,24), 719:(T_CIRCLE,24), 1010:(T_TID,6), 1187:(T_INTERVAL,16),
    1000:(T_BOOL,1), 1005:(T_INT2,2), 1007:(T_INT4,4), 1016:(T_INT8,8),
    1021:(T_FLOAT4,4), 1022:(T_FLOAT8,8), 1028:(T_OID,4), 2951:(T_UUID,16),
}
TYPE_NAMES.update({oid: TYPE_NAMES[elem]+"[]" for oid,(elem,_) in ARRAY_ELEMENTS.items()})


# ---------------------------------------------------------------------------
# KingBase (人大金仓) 专属类型 —— oid 实测自真实 V9R3C011 实例
# (server_version 12.1, 192.168.220.137:54321, pg_type 查询 2026-10-25)。
# PGDER（数据库数据救援工具）的兼容路径即"heap 页结构沿用 PG 基准 +
# 系统表逐版本布局核验 + 衍生库专属类型表"；这里吸收其类型通路：
# KES 的 varlena 专属类型（blob/clob/...）与 PG text/bytea 物理格式一致，
# 解码前做语义归一化即可，无需新解码器。
# ---------------------------------------------------------------------------
KES_TYPE_NAMES = {
    8013: "blob",         # varlena, align i
    8014: "clob",         # varlena, align i
    8015: "nclob",        # varlena, align i
    8016: "bpcharbyte",   # varlena, align i（字节语义 bpchar）
    8018: "varcharbyte",  # varlena, align i（字节语义 varchar）
    8100: "tinyint",      # 1 字节, align c
    7014: "int1",         # 4 字节, align i
    7020: "tinytext",     # varlena, align i
    7023: "tinyblob",     # varlena, align i
    4659: "int16",        # 16 字节, align d（KES numeric 内部定长变体）
    8020: "date8",        # 8 字节, align d（KES 的 date 关键字，见下）
}

# KES 专属类型的物理规格 (typlen, typalign)。--cols 显式声明时按此解析，
# 避免用 PG 的同名类型规格（如 PG date 是 4B/align i）去切 KES 的定长列。
KES_TYPE_PHYS = {
    **{oid: (-1, "d" if elem in (T_INT8,T_FLOAT8,T_INTERVAL,T_TIME,T_TIMETZ,
                                T_TIMESTAMP,T_TIMESTAMPTZ,T_PG_LSN) or elem in GEOMETRY_WIDTH else "i")
       for oid,(elem,_) in ARRAY_ELEMENTS.items()},
    # Shared PG/KES --cols overrides for double-aligned geometric types.
    **{oid: (width, "d") for oid, width in GEOMETRY_WIDTH.items()},
    8013: (-1, "i"), 8014: (-1, "i"), 8015: (-1, "i"),
    8016: (-1, "i"), 8018: (-1, "i"), 7020: (-1, "i"), 7023: (-1, "i"),
    8100: (1, "c"), 7014: (4, "i"), 4659: (16, "d"),
    8020: (8, "d"),
}

# 语义归一化：KES oid -> 物理/语义等价的 PG oid
#
# 8020 = KES 的 ``date``（sys_type 里与 1082 并存：1082 是 4 字节的 PG 兼容
# 定义，8020 是 8 字节的"新 date"，SQL 里的 date 关键字解析到 8020）。
# 实测 V009R001C001B0030：``date '2026-01-02'`` 的 datum 为
# 0x0002ea5b28bfc000 = 820627200000000 µs，即与 PG timestamp 完全同构
# （自 2000-01-01 起的微秒数），因此按 timestamp 解码，输出形态与
# ksql 的显示一致（'2026-01-02 00:00:00'）。
KES_TYPE_SEMANTICS = {
    8013: T_BYTEA, 7023: T_BYTEA,
    8014: T_TEXT, 8015: T_TEXT, 8016: T_TEXT, 8018: T_TEXT, 7020: T_TEXT,
    7014: T_INT4,
    8020: T_TIMESTAMP,
}


def semantic_oid(oid: int) -> int:
    """Map a KingBase-specific oid onto its PG semantic equivalent."""
    return KES_TYPE_SEMANTICS.get(oid, oid)

_EPOCH = datetime.datetime(2000, 1, 1)
_INF_DATE = 0x7FFFFFFF
_INF_TS = 0x7FFFFFFFFFFFFFFF


class DecodeError(Exception):
    pass


# ---------------------------------------------------------------------------
# varlena
# ---------------------------------------------------------------------------
def varlena_read(buf: bytes, off: int) -> Tuple[bytes, int]:
    """Read one datum at ``off``; returns (payload_bytes, total_consumed).

    Handles 1-byte headers (short varlena, plain and external/compressed
    escapes) and 4-byte headers with the size<<2 encoding."""
    if off >= len(buf):
        raise DecodeError("varlena past end")
    first = buf[off]
    if first & 0x01:                                  # 1-byte header
        if first == 0x01:                             # 1B external (TOAST)
            if off + 18 > len(buf):
                raise DecodeError("toast pointer past end")
            return buf[off + 4:off + 18], 18          # raw 14B pointer payload
        total = (first >> 1) & 0x7F                   # includes the header
        if off + total > len(buf):
            raise DecodeError("truncated short varlena")
        payload = buf[off + 1:off + total]
        return payload, total
    # 4-byte header (plain: total<<2 | 0; compressed 4B-C: total<<2 | 0x02)
    if off + 4 > len(buf):
        raise DecodeError("varlena past end")
    raw = struct.unpack_from("<I", buf, off)[0]
    total = raw >> 2
    if total < 4 or off + total > len(buf):
        raise DecodeError("bad varlena length %d" % total)
    body = buf[off + 4:off + total]
    if first & 0x02:                                  # VARATT_IS_4B_C
        if len(body) >= 4:
            rawsize = struct.unpack_from("<I", body, 0)[0]
            try:
                body = pglz_decompress(body[4:], rawsize)
            except Exception:
                pass
    return body, total


def varlena_is_toast(payload_header_byte: int) -> bool:
    return payload_header_byte == 0x01


def att_align_pointer(off: int, attlen: int, align: str, buf: bytes,
                      cur: int) -> int:
    """att_align_pointer: varlena (attlen == -1) columns may start unaligned
    when the next byte is not a pad byte (short header).  ``buf``/``cur`` is
    the position of the *next* byte in the tuple body."""
    if attlen == -1:
        if cur < len(buf) and buf[cur] != 0:
            return off                                # no alignment needed
    if align == "c":
        return off
    if align == "i":
        return (off + 3) & ~3
    if align == "d":
        return (off + 7) & ~7
    if align == "s":
        return (off + 1) & ~1
    return off


# ---------------------------------------------------------------------------
# pglz (pure Python) - used by TOAST inline compression and WAL FPIs
# ---------------------------------------------------------------------------
def pglz_decompress(src: bytes, expect: int, *, strict=False) -> bytes:
    """PostgreSQL pglz decompression (src/include/common/pg_lzcompress.h)."""
    out = bytearray()
    sp = 0
    n = len(src)
    while sp < n and len(out) < expect:
        ctrl = src[sp]
        sp += 1
        for bit in range(8):
            if sp >= n or len(out) >= expect:
                break
            if ctrl & (1 << bit):                     # match command
                if strict and sp + 1 >= n:
                    raise DecodeError("short pglz match")
                if sp + 1 >= n + 1:
                    break
                b1 = src[sp]
                b2 = src[sp + 1] if sp + 1 < n else 0
                sp += 2
                length = (b1 & 0x0F) + 3
                offset = ((b1 >> 4) << 8) | b2
                if length == 18:                      # extended length
                    if sp >= n:
                        break
                    length += src[sp]
                    sp += 1
                if strict and (not 0 < offset <= len(out) or len(out)+length > expect):
                    raise DecodeError("invalid pglz match")
                for _ in range(length):
                    if len(out) >= expect or offset > len(out):
                        break
                    out.append(out[-offset])
            else:                                     # literal byte
                out.append(src[sp])
                sp += 1
    if strict and (sp != n or len(out) != expect):
        raise DecodeError("pglz length mismatch")
    return bytes(out[:expect])


def _lz4_block(src: bytes, expect: int) -> bytes:
    """Decode a bounded raw LZ4 block as stored in a compressed datum."""
    out = bytearray()
    offset = 0

    def length(value):
        nonlocal offset
        if value == 15:
            while True:
                if offset == len(src):
                    raise DecodeError("truncated LZ4 length")
                extra = src[offset]
                offset += 1
                value += extra
                if value > expect:
                    raise DecodeError("LZ4 length exceeds datum size")
                if extra != 255:
                    break
        return value

    while offset < len(src):
        token = src[offset]
        offset += 1
        literals = length(token >> 4)
        if offset+literals > len(src) or len(out)+literals > expect:
            raise DecodeError("invalid LZ4 literal range")
        out.extend(src[offset:offset+literals])
        offset += literals
        if offset == len(src):
            if len(out) == expect:
                return bytes(out)
            break
        if offset+2 > len(src):
            raise DecodeError("truncated LZ4 offset")
        distance = int.from_bytes(src[offset:offset+2], "little")
        offset += 2
        match = length(token & 15)+4
        if not 0 < distance <= len(out) or len(out)+match > expect:
            raise DecodeError("invalid LZ4 match")
        start = len(out)-distance
        seed = bytes(out[start:start+min(distance, match)])
        repeats, remainder = divmod(match, distance)
        out.extend(seed*repeats + seed[:remainder])
    raise DecodeError("LZ4 length mismatch")


def decompress_varlena(payload: bytes, *, limit: int, expected=None, method=None) -> bytes:
    """Validate the compression header and decode exactly one datum."""
    if len(payload) < 5:
        raise DecodeError("short compression header")
    word, = struct.unpack_from("<I", payload)
    size, codec = word & 0x3fffffff, word >> 30
    if not 0 < size <= limit or (expected is not None and size != expected):
        raise DecodeError("invalid compressed datum size")
    if method is not None and codec != method:
        raise DecodeError("TOAST compression header disagrees with pointer")
    if codec == 0:
        return pglz_decompress(payload[4:], size, strict=True)
    if codec == 1:
        return _lz4_block(payload[4:], size)
    raise DecodeError("unsupported datum compression method")


def decompress_datum(payload: bytes, compressed_id: int = 0) -> bytes:
    """Decompress an inline-compressed varlena payload (pglz by default)."""
    if payload and payload[0] == 0x03 and len(payload) >= 5:
        # TOAST compressed inline: 4B raw header consumed already; body is
        # [1B tag? no] -> pglz format: 4B rawsize + data (PG14 pglz)
        rawsize = struct.unpack_from("<I", payload, 0)[0]
        return pglz_decompress(payload[4:], rawsize)
    return payload


# ---------------------------------------------------------------------------
# numeric
# ---------------------------------------------------------------------------
def decode_numeric(d: bytes) -> str:
    """Decode packed NumericData without converting the result to a Python int."""
    if len(d) < 2 or len(d) % 2:
        raise DecodeError("truncated numeric")
    header, = struct.unpack_from("<H", d)
    if header & 0xc000 == 0xc000:
        special = {0xc000: "NaN", 0xd000: "Infinity", 0xf000: "-Infinity"}
        if header not in special or len(d) not in (2, 4):
            raise DecodeError("invalid numeric special")
        return special[header]
    if header & 0x8000:
        negative = header & 0x2000
        scale = (header >> 7) & 63
        weight = (header & 63) - (header & 64)
        offset = 2
    else:
        # NumericLong stores sign/scale then a signed weight. The enclosing
        # datum length determines the number of base-10000 digits.
        if len(d) < 4:
            raise DecodeError("short numeric weight")
        negative = header & 0x4000
        scale = header & 0x3fff
        weight, = struct.unpack_from("<h", d, 2)
        offset = 4
    groups = []
    for (digit,) in struct.iter_unpack("<H", d[offset:]):
        if digit >= 10000:
            raise DecodeError("invalid numeric digit")
        groups.append(f"{digit:04d}")
    split = weight + 1
    integer = "".join(groups[:max(split, 0)]).ljust(max(split, 0)*4, "0")
    fraction = "0000"*max(-split, 0) + "".join(groups[max(split, 0):])
    if fraction[scale:].strip("0"):
        raise DecodeError("numeric digits beyond scale")
    result = integer.lstrip("0") or "0"
    if scale:
        result += "." + fraction[:scale].ljust(scale, "0")
    return "-" + result if negative and result.strip("0.") else result


# ---------------------------------------------------------------------------
# time family
# ---------------------------------------------------------------------------
def _fmt_ts(us: int, tz: str = "") -> str:
    if us == _INF_TS:
        return "infinity"
    if us == -0x8000000000000000:
        return "-infinity"
    dt = _EPOCH + datetime.timedelta(microseconds=us)
    return dt.isoformat(sep=" ", timespec="seconds") + \
        (".%06d" % (dt.microsecond) if dt.microsecond else "") + tz


def decode_date(d: bytes) -> str:
    v = struct.unpack("<i", d[:4])[0]
    if v == _INF_DATE:
        return "infinity"
    if v == -0x80000000:
        return "-infinity"
    return (_EPOCH + datetime.timedelta(days=v)).strftime("%Y-%m-%d")


def decode_time(d: bytes) -> str:
    us = struct.unpack("<q", d[:8])[0]
    micro = us % 1000000
    secs = us // 1000000
    if not 0 <= us <= 86400000000:
        raise DecodeError("time outside 00:00..24:00")
    h = secs // 3600
    m = (secs // 60) % 60
    s = secs % 60
    return "%02d:%02d:%02d" % (h, m, s) + (".%06d" % micro if micro else "")


def decode_timetz(d: bytes) -> str:
    us = struct.unpack("<q", d[:8])[0]
    zone = struct.unpack("<i", d[8:12])[0]
    base = decode_time(d[:8])
    sign = "+" if zone <= 0 else "-"
    # TimeTzADT stores seconds west of UTC, independently of time precision.
    zsec = abs(zone)
    if zsec >= 16*3600:
        raise DecodeError("invalid timetz displacement")
    result = "%s%s%02d:%02d" % (base, sign, zsec // 3600, (zsec % 3600) // 60)
    return result + (":%02d" % (zsec % 60) if zsec % 60 else "")


def decode_timestamp(d: bytes) -> str:
    return _fmt_ts(struct.unpack("<q", d[:8])[0])


def decode_timestamptz(d: bytes) -> str:
    return _fmt_ts(struct.unpack("<q", d[:8])[0], "+00")


# ---------------------------------------------------------------------------
# dispatch
# ---------------------------------------------------------------------------
def decode_int16(data: bytes) -> Any:
    """KingBaseES ``int16`` (oid 4659): 16-byte LE signed 128-bit integer.

    Real bytes from KingBaseES V009R003C011 (192.168.220.171:54321,
    ``ore_kes_cal (id int, v int16)``), SQL truth -> heap datum::

        0                                  -> 00 * 16
        1                                  -> 01 00 ... 00
        -1                                 -> ff * 16
        170141183460469231731687303715884105727  -> ff * 15 7f
        -170141183460469231731687303715884105728 -> 00 * 15 80
        123456789012345678901234567890   -> d20a3f4eeee073c3f60fe98e01000000

    ``pg_attribute``: typlen=16, typalign='d', typbyval=false, typinput=int16in.
    A short datum is not padded into a plausible number - it stays hex.
    """
    if len(data) < 16:
        return "\\x" + data.hex()
    return int.from_bytes(data[:16], "little", signed=True)


def _geometry(oid, data):
    """Decode bounded, little-endian inline geometric values as SQL input text."""
    def numbers(offset, count):
        if count <= 0 or len(data) != offset + 8*count:
            raise DecodeError("geometry length mismatch")
        values = struct.unpack_from(f"<{count}d", data, offset)
        if not all(math.isfinite(x) for x in values):
            raise DecodeError("nonfinite geometry")
        return values

    def fmt(x):
        return repr(x).removesuffix(".0")

    def point(x, y):
        return f"({fmt(x)},{fmt(y)})"

    if oid in (T_PATH, T_POLYGON):
        if len(data) < 4:
            raise DecodeError("short geometry header")
        count, = struct.unpack_from("<i", data)
        offset = 12 if oid == T_PATH else 36
        coords = numbers(offset, count*2)
        closed = 1
        if oid == T_PATH:
            closed, = struct.unpack_from("<i", data, 4)
            if closed not in (0, 1):
                raise DecodeError("invalid path closure")
        else:
            bounds = struct.unpack_from("<4d", data, 4)
            xs, ys = coords[::2], coords[1::2]
            if bounds != (max(xs), max(ys), min(xs), min(ys)):
                raise DecodeError("polygon bounds disagree with vertices")
        points = ",".join(point(coords[i], coords[i+1]) for i in range(0,len(coords),2))
        return f"({points})" if closed else f"[{points}]"

    values = numbers(0, GEOMETRY_WIDTH[oid]//8)
    x, y = values[:2]
    if oid == T_POINT:
        return point(x,y)
    if oid == T_LINE:
        if x == y == 0:
            raise DecodeError("degenerate line")
        return "{" + ",".join(map(fmt, values)) + "}"
    if oid == T_CIRCLE:
        if values[2] < 0:
            raise DecodeError("negative circle radius")
        return f"<{point(x,y)},{fmt(values[2])}>"
    a, b = values[2:]
    pair = f"{point(x,y)},{point(a,b)}"
    if oid == T_LSEG:
        return f"[{pair}]"
    if x < a or y < b:
        raise DecodeError("inverted box bounds")
    return pair


def _array_var_element(elem, data, pos, encoding):
    """Decode one inline element and advance over its own INTALIGN padding."""
    if pos >= len(data) or data[pos] == 1 or data[pos] & 3 == 2:
        raise DecodeError("missing, external or compressed array element")
    payload, consumed = varlena_read(data, pos)
    end = pos+consumed
    next_pos = (end+3) & ~3
    if next_pos > len(data) or any(data[end:next_pos]):
        raise DecodeError("invalid array element padding")
    if elem in (T_TEXT, T_VARCHAR):
        try:
            value = payload.decode(encoding, "strict")
        except UnicodeDecodeError as exc:
            raise DecodeError(f"invalid {encoding} array element") from exc
        if "\x00" in value:
            raise DecodeError("NUL in text array")
    else:
        value = decode_by_oid(elem, payload)
    # Array input must distinguish literal NULL, empty strings and SQL NULL.
    if elem in (T_TEXT, T_VARCHAR, T_BYTEA) or not value:
        value = '"' + value.replace('\\', '\\\\').replace('"', '\\"') + '"'
    return value, next_pos


def _array_text(oid, data, encoding="utf-8"):
    """Preserve dimensions and SQL NULLs in PostgreSQL array text syntax."""
    elem, width = ARRAY_ELEMENTS[oid]
    if len(data) < 12:
        raise DecodeError("short array header")
    ndim, offset, actual = struct.unpack_from("<iiI", data)
    if actual != elem or not 0 <= ndim <= 6 or len(data) < 12+8*ndim:
        raise DecodeError("invalid array descriptor")
    if not ndim:
        if offset or len(data) != 12:
            raise DecodeError("invalid empty array")
        return "{}"
    dims = struct.unpack_from(f"<{ndim}i", data, 12)
    lower = struct.unpack_from(f"<{ndim}i", data, 12+4*ndim)
    count = 1
    for size, start in zip(dims, lower):
        count *= size
        if size <= 0 or count > 65536 or start+size > 2147483647:
            raise DecodeError("invalid or oversized array dimensions")
    # dataoffset counts the original four-byte varlena header even when
    # the tuple stores a short datum. MAXALIGN is eight on this layout.
    header = 12+8*ndim
    bitmap = (count+7)//8 if offset else 0
    aligned = (header+4+bitmap+7) & ~7
    if offset not in (0, aligned) or aligned-4 > len(data):
        raise DecodeError("invalid array bitmap extent")
    pos = aligned-4
    remaining = 4 << 20  # bound expansion of large numeric weights
    items = []
    for i in range(count):
        if offset and not data[header+i//8] & (1 << (i%8)):
            items.append("NULL")
            continue
        if width == -1:
            value, pos = _array_var_element(elem, data, pos, encoding)
            remaining -= len(value)
            if remaining < 0:
                raise DecodeError("array text expansion limit")
            items.append(value)
            continue
        # TimeTzADT stores 12 bytes but each non-NULL array item
        # occupies a double-aligned slot, including the last one.
        stride = 16 if elem == T_TIMETZ else width
        if pos+stride > len(data):
            raise DecodeError("truncated array element")
        try:
            value = decode_by_oid(elem, data[pos:pos+width])
        except OverflowError as exc:
            raise DecodeError("array element out of range") from exc
        pos += stride
        if isinstance(value, float) and not math.isfinite(value):
            value = "NaN" if math.isnan(value) else ("Infinity" if value > 0 else "-Infinity")
        # Geometry and TID include delimiters. Interval includes spaces.
        # These scalar encoders emit only numeric components and fixed syntax.
        if elem in GEOMETRY_WIDTH or elem in (T_TID, T_INTERVAL, T_TIMESTAMP, T_TIMESTAMPTZ):
            value = f'"{value}"'
        items.append(str(value))
    if pos != len(data):
        raise DecodeError("trailing array bytes")
    delimiter = ";" if elem == T_BOX else ","
    for size in reversed(dims):
        items = ["{"+delimiter.join(items[i:i+size])+"}" for i in range(0,len(items),size)]
    prefix = ""
    if any(start != 1 for start in lower):
        prefix = "".join(f"[{a}:{a+n-1}]" for a,n in zip(lower,dims))+"="
    return prefix+items[0]


def decode_by_oid(oid: int, data: bytes, typmod: int = 0) -> Any:
    """Decode one datum (already de-varlena'd / fixed-length slice)."""
    if oid in ARRAY_ELEMENTS:
        return _array_text(oid, data)
    if oid in GEOMETRY_WIDTH:
        return _geometry(oid, data)
    if oid == 8100:                       # KES tinyint: 1 byte signed
        return struct.unpack("<b", data[:1])[0]
    if oid == T_INT16:                    # KES int16: 16B LE signed 128-bit
        return decode_int16(data)
    if oid == T_KES_DATE:                 # KES date: int64 µs since 2000-01-01
        return decode_timestamp(data)
    if oid == T_BOOL:
        if len(data) != 1 or data[0] not in (0, 1):
            raise DecodeError("invalid boolean")
        return "t" if data[0] else "f"
    if oid == T_TID:
        high, low, slot = struct.unpack("<HHH", data)
        return "(%d,%d)" % ((high << 16) | low, slot)
    if oid == T_INTERVAL:
        # Independent signed components preserve calendar months and days.
        us, days, months = struct.unpack("<qii", data)
        return "%+d mons %+d days %+d microseconds" % (months, days, us)
    if oid == T_PG_LSN:
        low, high = struct.unpack("<II", data)
        return f"{high:X}/{low:X}"
    if oid in (T_OID, T_XID, T_CID):
        return struct.unpack("<I", data[:4])[0]
    if oid == T_INT2:
        return struct.unpack("<h", data[:2])[0]
    if oid == T_INT4:
        return struct.unpack("<i", data[:4])[0]
    if oid == T_INT8:
        return struct.unpack("<q", data[:8])[0]
    if oid == T_FLOAT4:
        return struct.unpack("<f", data[:4])[0]
    if oid == T_FLOAT8:
        return struct.unpack("<d", data[:8])[0]
    if oid in (T_TEXT, T_VARCHAR, T_BPCHAR):
        return _text(data)
    if oid == T_CHAR:
        return data[:1].decode("utf-8", "replace")
    if oid == T_NAME:
        return data.split(b"\x00")[0].decode("utf-8", "replace")
    if oid == T_JSON:
        return _text(data)
    if oid == T_JSONB:
        return decode_jsonb(data)
    if oid == T_NUMERIC:
        return decode_numeric(data)
    if oid == T_DATE:
        return decode_date(data)
    if oid == T_TIME:
        return decode_time(data)
    if oid == T_TIMETZ:
        return decode_timetz(data)
    if oid == T_TIMESTAMP:
        return decode_timestamp(data)
    if oid == T_TIMESTAMPTZ:
        return decode_timestamptz(data)
    if oid == T_UUID:
        return str(_uuid.UUID(bytes=data[:16]))
    if oid == T_BYTEA:
        return "\\x" + data.hex()
    if oid in (T_INET, T_CIDR):
        return decode_inet(data, network=oid == T_CIDR)
    if oid in (T_MACADDR, T_MACADDR8):
        if len(data) != (6 if oid == T_MACADDR else 8):
            raise DecodeError("invalid MAC width")
        return data.hex(":")
    if oid in (T_BIT, T_VARBIT):
        if len(data) < 4:
            raise DecodeError("missing bit length")
        count, = struct.unpack_from("<i", data)
        if count < 0 or (count+7)//8 != len(data)-4:
            raise DecodeError("invalid bit length")
        if typmod > 0 and (count > typmod or (oid == T_BIT and count != typmod)):
            raise DecodeError("bit width disagrees with layout")
        if count % 8 and data[-1] & ((1 << (-count % 8))-1):
            raise DecodeError("nonzero bit padding")
        return "".join(f"{b:08b}" for b in data[4:])[:count]
    return r"\x" + data.hex()


def decode_inet(data: bytes, *, network=False) -> str:
    """Family byte, prefix length, then a packed address in network order."""
    if len(data) < 2 or {2: 6, 3: 18}.get(data[0]) != len(data):
        raise DecodeError("invalid network family or width")
    ip = ipaddress.ip_address(data[2:])
    bits = data[1]
    width = (len(data)-2)*8
    if bits > width or (network and int(ip) & ((1 << (width-bits))-1)):
        raise DecodeError("invalid network prefix or host bits")
    return f"{ip}/{bits}" if network or bits != width else str(ip)


def _text(d: bytes) -> str:
    try:
        return d.decode("utf-8")
    except UnicodeDecodeError:
        return d.decode("utf-8", "replace")


# jsonb container / JEntry layout, byte-verified against six real PG16.2
# jsonb datums on ora133 (object, array, string, numeric, bool, null, nested).
_JB_FSCALAR = 0x1
_JB_FOBJECT = 0x2
_JB_FARRAY = 0x4
_JB_SCALAR_FLAGS = 0x5         # PG marks scalar containers with 0x5
_JE_HAS_OFF = 0x8              # low 28 bits are a cumulative end offset
_JE_TYPE_MASK = 0x7


def _jsonb_numeric(raw: bytes) -> str:
    """A jsonb numeric is a full PG numeric datum, normally preceded by a
    4-byte varlena header and up to 3 bytes of alignment padding."""
    for off in range(0, min(4, max(1, len(raw) - 3))):
        hdr = struct.unpack_from("<I", raw, off)[0]
        if (hdr & 0x3) == 0 and (hdr >> 2) == len(raw) - off:
            return decode_numeric(raw[off + 4:])
    return decode_numeric(raw)


def _jsonb_string(raw: bytes) -> str:
    return json.dumps(_text(raw), ensure_ascii=False)


def _jsonb_container(d: bytes) -> str:
    """Decode one raw JsonbContainer (no varlena header, no version byte).

    Format::

        u32 header = (flags << 28) | count
        JEntry[count]                 array/scalar
        JEntry[2 * count]             object: ALL keys first, then ALL values
        concatenated element data

    JEntry = ``(typ << 28) | (length or cumulative end offset)``.  ``typ``
    0..5 = string/numeric/false/true/null/container; bit 0x8 means the low
    bits are a cumulative end offset rather than a length.
    """
    if len(d) < 4:
        raise DecodeError("jsonb short container")
    header = struct.unpack_from("<I", d, 0)[0]
    flags = (header >> 28) & 0xF
    count = header & 0x0FFFFFFF
    if count > 100000:
        raise DecodeError("jsonb implausible arity")
    nentries = count * 2 if flags == _JB_FOBJECT else count
    data_off = 4 + 4 * nentries
    if data_off > len(d):
        raise DecodeError("jsonb entry array past end")
    entries = [struct.unpack_from("<I", d, 4 + i * 4)[0]
               for i in range(nentries)]
    data = d[data_off:]

    lens = []
    prev = 0
    for e in entries:
        typ = (e >> 28) & 0xF
        val = e & 0x0FFFFFFF
        if typ & _JE_HAS_OFF:
            ln = val - prev
            prev = val
        else:
            ln = val
            prev += ln
        if ln < 0 or prev > len(data):
            raise DecodeError("jsonb element past end")
        lens.append(ln)
    elems = []
    off = 0
    for ln in lens:
        elems.append(data[off:off + ln])
        off += ln

    def render(e: int, raw: bytes) -> str:
        typ = (e >> 28) & _JE_TYPE_MASK
        if typ == 0:
            return _jsonb_string(raw)
        if typ == 1:
            return _jsonb_numeric(raw)
        if typ == 2:
            return "false"
        if typ == 3:
            return "true"
        if typ == 4:
            return "null"
        if typ == 5:
            return _jsonb_container(raw)
        raise DecodeError("jsonb type %d" % typ)

    if flags == _JB_FOBJECT:
        pairs = []
        for i in range(count):
            pairs.append("%s: %s" % (
                _jsonb_string(elems[i]),
                render(entries[count + i], elems[count + i])))
        return "{" + ", ".join(pairs) + "}"
    if flags == _JB_FARRAY:
        return "[" + ", ".join(
            render(e, r) for e, r in zip(entries, elems)) + "]"
    if flags in (_JB_FSCALAR, _JB_SCALAR_FLAGS):
        return render(entries[0], elems[0]) if entries else ""
    raise DecodeError("jsonb container flags %d" % flags)


def decode_jsonb(d: bytes) -> str:
    """Decode a PG jsonb varlena *payload*.

    There is NO 1-byte version header on disk: the payload starts with the
    4-byte JsonbContainer header.  The old parser skipped one byte, which
    turned every jsonb value into a mix of binary bytes and text.
    """
    if not d:
        return ""
    try:
        return _jsonb_container(d)
    except (DecodeError, struct.error, IndexError, ValueError):
        # Honest raw evidence instead of plausible-looking garbage.
        return "\\x" + d.hex()


def _jsonb_value(b: bytes, off: int) -> Tuple[str, int]:
    """Backward-compatible wrapper: parse the container starting at ``off``."""
    return _jsonb_container(b[off:]), len(b)


def json_str(raw: bytes) -> str:
    s = _text(raw)
    if s and (s[0] not in '"{[-0123456789tfno' ):
        return '"%s"' % s.replace('"', '\\"')
    return s
