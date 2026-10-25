"""pgrec.types: PostgreSQL binary value decoding (zero dependency).

Covers the varlena header rules (1-byte / 4-byte, short-header non-alignment),
att_align_pointer semantics, and real decoders for the common type OIDs -
including a full numeric decoder (short/long header, base-10000 digits), the
time family (2000-01-01 epoch, infinity sentinels), uuid, bytea, json/jsonb
(fallback), and a pure-Python pglz decompressor (TOAST inline + WAL FPI).
"""
from __future__ import annotations

import datetime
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
T_MACADDR = 829
T_TIMETZ = 1266

TYPE_NAMES = {
    T_BOOL: "bool", T_BYTEA: "bytea", T_CHAR: "char", T_NAME: "name",
    T_INT8: "int8", T_INT2: "int2", T_INT4: "int4", T_TEXT: "text",
    T_OID: "oid", T_JSON: "json", T_FLOAT4: "float4", T_FLOAT8: "float8",
    T_VARCHAR: "varchar", T_DATE: "date", T_TIME: "time",
    T_TIMESTAMP: "timestamp", T_TIMESTAMPTZ: "timestamptz",
    T_TIMETZ: "timetz", T_NUMERIC: "numeric", T_UUID: "uuid",
    T_JSONB: "jsonb", T_INET: "inet", T_MACADDR: "macaddr",
}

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
}

# 语义归一化：KES oid -> 物理/语义等价的 PG oid
KES_TYPE_SEMANTICS = {
    8013: T_BYTEA, 7023: T_BYTEA,
    8014: T_TEXT, 8015: T_TEXT, 8016: T_TEXT, 8018: T_TEXT, 7020: T_TEXT,
    7014: T_INT4,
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
def pglz_decompress(src: bytes, expect: int) -> bytes:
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
                for _ in range(length):
                    if len(out) >= expect or offset > len(out):
                        break
                    out.append(out[-offset])
            else:                                     # literal byte
                out.append(src[sp])
                sp += 1
    return bytes(out[:expect])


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
    """NumericData per pg src/backend/utils/adt/numeric.c.

    Short header (bit15 set): bit14=sign, bits13-7=dscale, bit6=weight sign,
    bits5-0=weight; digits follow immediately.  Long header: n_header, then
    ndigits/weight int16, sign/dscale uint16, then base-10000 digits."""
    if len(d) < 2:
        return ""
    n_header = struct.unpack_from("<H", d, 0)[0]
    if n_header == 0xC000:
        return "NaN"
    if n_header == 0xD000:
        return "Infinity"
    if n_header == 0xF000:
        return "-Infinity"
    if n_header & 0x8000:                             # short header
        sign = -1 if (n_header & 0x2000) else 1
        dscale = (n_header & 0x1F80) >> 7
        weight = n_header & 0x003F
        if n_header & 0x0040:
            weight -= 64
        digits_off = 2
        ndigits = (len(d) - 2) // 2
    else:
        ndigits, weight = struct.unpack_from("<h h", d, 2)
        sign_field, dscale = struct.unpack_from("<H H", d, 6)
        if sign_field == 0xC000:
            return "NaN"
        if sign_field == 0xD000:
            return "Infinity"
        if sign_field == 0xF000:
            return "-Infinity"
        sign = -1 if (sign_field & 0x4000) else 1
        digits_off = 10
    digits = [struct.unpack_from("<H", d, digits_off + i * 2)[0]
              for i in range(ndigits)]
    # assemble decimal string
    int_groups = []
    if weight >= 0:
        for i in range(weight + 1):
            int_groups.append(digits[i] if i < ndigits else 0)
        int_part = int("".join("%04d" % g for g in int_groups) or "0")
    else:
        int_part = 0
    frac = ""
    for i in range(max(weight + 1, 0), ndigits):
        frac += "%04d" % digits[i]
    frac = frac[:dscale].ljust(dscale, "0") if dscale > 0 else ""
    s = str(int_part)
    res = s + ("." + frac if dscale > 0 else "")
    if int_part == 0 and dscale > 0:
        res = "0." + frac
    if sign < 0 and res.strip("0.") != "":
        res = "-" + res
    return res


# ---------------------------------------------------------------------------
# time family
# ---------------------------------------------------------------------------
def _fmt_ts(us: int, tz: str = "") -> str:
    if us == _INF_TS:
        return "infinity"
    if us == -0x8000000000000000:
        return "-infinity"
    dt = _EPOCH + datetime.timedelta(microseconds=us)
    return dt.strftime("%Y-%m-%d %H:%M:%S") + \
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
    h = (secs // 3600) % 24
    m = (secs // 60) % 60
    s = secs % 60
    return "%02d:%02d:%02d" % (h, m, s) + (".%06d" % micro if micro else "")


def decode_timetz(d: bytes) -> str:
    us = struct.unpack("<q", d[:8])[0]
    zone = struct.unpack("<i", d[8:12])[0]
    base = decode_time(d[:8])
    sign = "+" if zone <= 0 else "-"
    zsec = abs(zone) // 1000000
    return "%s%s%02d:%02d" % (base, sign, zsec // 3600, (zsec % 3600) // 60)


def decode_timestamp(d: bytes) -> str:
    return _fmt_ts(struct.unpack("<q", d[:8])[0])


def decode_timestamptz(d: bytes) -> str:
    return _fmt_ts(struct.unpack("<q", d[:8])[0], "+00")


# ---------------------------------------------------------------------------
# dispatch
# ---------------------------------------------------------------------------
def decode_by_oid(oid: int, data: bytes, typmod: int = 0) -> Any:
    """Decode one datum (already de-varlena'd / fixed-length slice)."""
    if oid == 8100:                       # KES tinyint: 1 byte signed
        return struct.unpack("<b", data[:1])[0]
    if oid == T_BOOL:
        return "t" if data and data[0] else "f"
    if oid == T_INT2:
        return struct.unpack("<h", data[:2])[0]
    if oid in (T_INT4, T_OID):
        return struct.unpack("<i", data[:4])[0]
    if oid == T_INT8:
        return struct.unpack("<q", data[:8])[0]
    if oid == T_FLOAT4:
        return struct.unpack("<f", data[:4])[0]
    if oid == T_FLOAT8:
        return struct.unpack("<d", data[:8])[0]
    if oid in (T_TEXT, T_VARCHAR):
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
    if oid == T_INET:
        if len(data) == 7:
            return ".".join(str(b) for b in data[4:8][:4]) if False else \
                "%d.%d.%d.%d/%d" % (data[4], data[5], data[6], data[7],
                                    data[3] if data[3] != 32 else 32)
        return "\\x" + data.hex()
    if oid == T_MACADDR:
        return ":".join("%02x" % b for b in data[:6])
    return "\\x" + data.hex()


def _text(d: bytes) -> str:
    try:
        return d.decode("utf-8")
    except UnicodeDecodeError:
        return d.decode("utf-8", "replace")


def decode_jsonb(d: bytes) -> str:
    """jsonb binary: 1-byte version header then a tree.  We implement the
    common scalar/object/array layout; on any structural surprise we fall
    back to extracting printable text so data is never lost."""
    if not d:
        return ""
    ver = d[0]
    if ver != 1:
        return _text(d)
    body = d[1:]
    try:
        val, _ = _jsonb_value(body, 0)
        return val
    except Exception:
        return _text(d)


def _jsonb_value(b: bytes, off: int) -> Tuple[str, int]:
    if off + 4 > len(b):
        raise DecodeError("jsonb short")
    ja = struct.unpack_from("<I", b, off)[0]
    typ = ja & 0x0F
    off += 4
    if typ == 0x0:                                    # scalar
        ln = ja >> 4
        raw = b[off:off + ln]
        # embedded numeric sub-header adjustment: jsonb scalars store the
        # payload directly (numeric values carry their own 4B header)
        q = json_str(raw)
        return q, off + ln
    if typ in (0x1, 0x2):                             # object / array
        n = ja >> 4
        if n > 100000:
            raise DecodeError("jsonb implausible arity")
        entries = [struct.unpack_from("<I", b, off + i * 4)[0]
                   for i in range(n)]
        off += 4 * n
        end_off = off
        parts = []
        for i in range(n):
            e = entries[i]
            ln = e >> 4
            if off + ln > len(b):
                raise DecodeError("jsonb element past end")
            elem = b[off:off + ln]
            off += ln
            if typ == 0x1:                            # object: key : value
                kv = _jsonb_value(elem, 0)
                parts.append(json_str(elem) if False else kv)
                if i % 2 == 0:
                    parts.append(": ")
            if typ == 0x2 and i > 0:
                parts.append(", ")
        # simpler robust path: decode elements linearly
        if typ == 0x1:
            vals = []
            off2 = end_off
            for i in range(n):
                ln = entries[i] >> 4
                vals.append(b[end_off:end_off + ln])
                end_off += ln
            pairs = []
            for i in range(0, n - 1, 2):
                k = json_str(vals[i])
                v, _ = _jsonb_value(vals[i + 1], 0)
                pairs.append("%s: %s" % (k, v))
            return "{" + ", ".join(pairs) + "}", off
        vals = []
        for i in range(n):
            ln = entries[i] >> 4
            v, _ = _jsonb_value(b[off:off + ln], 0)
            vals.append(v)
            off += ln
        return "[" + ", ".join(vals) + "]", off
    raise DecodeError("jsonb type %d" % typ)


def json_str(raw: bytes) -> str:
    s = _text(raw)
    if s and (s[0] not in '"{[-0123456789tfno' ):
        return '"%s"' % s.replace('"', '\\"')
    return s
