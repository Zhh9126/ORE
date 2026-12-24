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
T_TID = 27
T_INTERVAL = 1186
T_MACADDR = 829
T_TIMETZ = 1266
T_BPCHAR = 1042           # char(n)/bpchar: varlena, text with blank padding
T_INT16 = 4659            # KingBaseES int16: 16B, align d, signed 128-bit
T_KES_DATE = 8020         # KingBaseES `date`: 8B, align d, µs since 2000-01-01

TYPE_NAMES = {
    T_BPCHAR: "bpchar", T_BOOL: "bool", T_BYTEA: "bytea", T_CHAR: "char", T_NAME: "name",
    T_INT8: "int8", T_INT2: "int2", T_INT4: "int4", T_TEXT: "text",
    T_TID: "tid", T_INTERVAL: "interval",
    T_OID: "oid", T_JSON: "json", T_FLOAT4: "float4", T_FLOAT8: "float8",
    T_VARCHAR: "varchar", T_DATE: "date", T_TIME: "time",
    T_TIMESTAMP: "timestamp", T_TIMESTAMPTZ: "timestamptz",
    T_TIMETZ: "timetz", T_NUMERIC: "numeric", T_UUID: "uuid",
    T_JSONB: "jsonb", T_INET: "inet", T_MACADDR: "macaddr",
    T_INT16: "int16",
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
    8020: "date8",        # 8 字节, align d（KES 的 date 关键字，见下）
}

# KES 专属类型的物理规格 (typlen, typalign)。--cols 显式声明时按此解析，
# 避免用 PG 的同名类型规格（如 PG date 是 4B/align i）去切 KES 的定长列。
KES_TYPE_PHYS = {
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
    # A negative weight means the first digit starts at 10000**weight, so
    # (-weight - 1) all-zero base-10000 groups must precede it.  Real PG16.2
    # bytes for -0.000001 are 7e a3 64 00 (weight=-2, digit=100): without
    # this padding the value came out as -0.010000.
    if weight < 0:
        frac += "0000" * (-weight - 1)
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


def decode_by_oid(oid: int, data: bytes, typmod: int = 0) -> Any:
    """Decode one datum (already de-varlena'd / fixed-length slice)."""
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
    if oid == T_OID:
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
    if oid == T_INET:
        return decode_inet(data)
    if oid == T_MACADDR:
        return ":".join("%02x" % b for b in data[:6])
    return "\\x" + data.hex()


def decode_inet(data: bytes) -> str:
    """PG inet datum: ``[family][bits][4 or 16 address bytes]``.

    Real PG16.2 heap bytes, byte-verified against SQL truth on ora133::

        02 18 c0 a8 01 0a          -> 192.168.1.10/24
        03 40 20 01 0d b8 ... 01  -> 2001:db8::1/64
        02 20 7f 00 00 01          -> 127.0.0.1   (default /32 omitted)

    The old branch required ``len(data) == 7`` and then indexed ``data[7]``,
    which can never match a real IPv4 (6-byte) or IPv6 (18-byte) datum.
    """
    if len(data) < 2:
        return "\\x" + data.hex()
    family, bits = data[0], data[1]
    addr = data[2:]
    try:
        if family == 2 and len(addr) >= 4:
            ip = ".".join(str(b) for b in addr[:4])
            return ip if bits == 32 else "%s/%d" % (ip, bits)
        if family == 3 and len(addr) >= 16:
            ip = str(ipaddress.IPv6Address(addr[:16]))
            return ip if bits == 128 else "%s/%d" % (ip, bits)
    except ValueError:
        pass
    return "\\x" + data.hex()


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
