"""mysqlrec.decoders - shared binary value decoders for InnoDB & binlog paths.

Distilled from ibd2sql v2.x's ``utils/b2data.py`` / ``column_type.py`` / charset
tables.  Previously the two consumers (``innodb.py`` decode-on-page and
``binlog.py`` decode-on-event) each kept their own copy of the DECIMAL / TIME2 /
DIG2BYTES constants and drifted apart (innodb decoded TIME with the legacy
HHMMSS integer format while binlog used the correct TIME2 binary format).

This module is the single source of truth for:

* DECIMAL packed-binary decoding + storage-size table (``_DIG2BYTES``).
* Temporal types with fractional-second precision (TIME2 / DATETIME2 /
  TIMESTAMP2) and the legacy 5.5 formats, plus DATE / YEAR.
* BIT / ENUM / SET / JSON / GEOMETRY - types the old code mapped to ``blob``
  and returned as raw bytes.
* Character set decoding by MySQL collation id (40+ charsets) so a gbk /
  cp932 / latin1 column no longer silently degrades to ``0x..`` hex.

Everything here is pure standard library - no third-party dependency, so the
air-gapped incident host keeps working.
"""
from __future__ import annotations

import datetime
import math
import json as _json
import struct
from typing import Any, List, Optional, Sequence, Tuple

# ---------------------------------------------------------------------------
# shared constants (previously duplicated in innodb.py and binlog.py)
# ---------------------------------------------------------------------------
_EPOCH = datetime.datetime(1970, 1, 1)
DATETIMEF_INT_OFS = 0x8000000000      # 5-byte DATETIME2 offset (1<<39)
TIMEF_INT_OFS = 0x800000              # 3-byte TIME2 offset (1<<23)
_DIG2BYTES = (0, 1, 1, 2, 2, 3, 3, 4, 4, 4)


# ---------------------------------------------------------------------------
# DECIMAL  (packed binary, NEWDECIMAL on disk / binlog)
# ---------------------------------------------------------------------------
def decimal_storage_size(precision: int, scale: int) -> int:
    """Bytes InnoDB stores for DECIMAL(p,s).  Same packing as the binlog."""
    intg0, intg0x = divmod(max(precision - scale, 0), 9)
    frac0, frac0x = divmod(max(scale, 0), 9)
    return intg0 * 4 + _DIG2BYTES[intg0x] + frac0 * 4 + _DIG2BYTES[frac0x]


def decode_decimal(raw: bytes, precision: int, scale: int, *, strict: bool = False) -> str:
    """Decode a MySQL packed-binary DECIMAL to its string form.

    Distilled from ibd2sql B2DECIMAL: negative numbers carry sign-bit 0 and
    store every digit byte 1's-complemented.  Decode by flipping all bytes
    when negative, stripping the sign bit from byte 0, then reading each
    9-digit group as an unsigned big-endian integer.  The old code read the
    complemented bytes directly (101-d per digit) which mishandled negatives."""
    if strict and (not 0 <= scale <= min(precision, 30) or not 1 <= precision <= 65
                   or len(raw) != decimal_storage_size(precision, scale)):
        raise ValueError("invalid DECIMAL layout")
    if not raw:
        return "0"
    negative = not (raw[0] & 0x80)
    if negative:
        raw = bytes((~b) & 0xFF for b in raw)
    # strip the sign bit from byte 0 (both signs store it in the top bit)
    raw = bytes([raw[0] & 0x7F]) + raw[1:]
    intg0, intg0x = divmod(max(precision - scale, 0), 9)
    frac0, frac0x = divmod(max(scale, 0), 9)
    pos = 0

    def chunk(width: int) -> int:
        nonlocal pos
        nb = _DIG2BYTES[width]
        v = int.from_bytes(raw[pos:pos + nb], "big")
        if strict and v >= 10**width:
            raise ValueError("invalid DECIMAL digit group")
        pos += nb
        return v

    digits = ""
    if intg0x:
        digits += str(chunk(intg0x)).zfill(intg0x)
    for _ in range(intg0):
        digits += str(chunk(9)).zfill(9)
    fdig = ""
    for _ in range(frac0):
        fdig += str(chunk(9)).zfill(9)
    if frac0x:
        fdig += str(chunk(frac0x)).zfill(frac0x)
    int_part = digits.lstrip("0") or "0"
    sign = "-" if negative else ""
    if scale:
        frac = fdig if strict else fdig.rstrip("0")
        return "%s%s.%s" % (sign, int_part, frac) if frac else "%s%s" % (sign, int_part)
    return "%s%s" % (sign, int_part)


# ---------------------------------------------------------------------------
# temporal types
# ---------------------------------------------------------------------------
def decode_date(raw: bytes, *, strict: bool = False) -> Optional[str]:
    if len(raw) < 3:
        return None
    v = int.from_bytes(raw[:3], "big")
    if strict and not (v & 0x800000):
        raise ValueError("invalid DATE sign")
    if not (v & 0x800000):
        return None
    v &= 0x7FFFFF
    year, month, day = v >> 9, (v >> 5) & 15, v & 31
    if strict and (year > 9999 or month > 12):
        raise ValueError("invalid DATE fields")
    return "%04d-%02d-%02d" % (year, month, day)


def _frac_str(frac: int, fsp: int, strict: bool = False) -> str:
    """Odd precisions store one additional trailing decimal zero."""
    if strict and (not 0 <= fsp <= 6 or frac >= 10**(fsp + fsp % 2)
                   or (fsp % 2 and frac % 10)):
        raise ValueError("invalid fractional seconds")
    if not fsp:
        return ""
    return "." + str(frac // 10 if fsp % 2 else frac).zfill(fsp)


def decode_time2(raw: bytes, fsp: int = 0, *, strict: bool = False) -> Optional[str]:
    """Remove the TIME2 bias before separating signed magnitude and fraction."""
    if strict and (not 0 <= fsp <= 6 or len(raw) != 3 + (fsp+1)//2):
        raise ValueError("invalid temporal layout")
    n = (fsp + 1) // 2
    if len(raw) < 3 + n:
        return None
    packed = int.from_bytes(raw[:3+n], "big") - (TIMEF_INT_OFS << (8*n))
    hms, frac = divmod(abs(packed), 1 << (8*n))
    hour, minute, second = hms >> 12, (hms >> 6) & 63, hms & 63
    if strict and (hour > 838 or minute > 59 or second > 59):
        raise ValueError("invalid TIME fields")
    out = "%s%02d:%02d:%02d" % ("-" if packed < 0 else "", hour, minute, second)
    return out + _frac_str(frac, fsp, strict)


def decode_time_old(raw: bytes) -> str:
    """Pre-5.6 TIME stored as a signed HHMMSS integer (1-3 byte?)."""
    v = int.from_bytes(raw, "big", signed=True)
    neg = "-" if v < 0 else ""
    v = abs(v)
    return "%s%02d:%02d:%02d" % (neg, v // 10000, (v // 100) % 100, v % 100)


def decode_datetime2(raw: bytes, fsp: int = 0, *, strict: bool = False) -> Optional[str]:
    """5.6+ DATETIME(1-6) - 5-byte packed bitfield + optional fsp.

    Distilled from ibd2sql B2DATETIME: t = (u32<<8)|u8, months = t>>22
    (year=months//13, month=months%13), day @17, hour @12, minute @6,
    second @0.  The old code subtracted a DATETIMEF offset which shifted
    every field."""
    if strict and (not 0 <= fsp <= 6 or len(raw) != 5 + (fsp+1)//2):
        raise ValueError("invalid temporal layout")
    if len(raw) < 5:
        return None
    t = (int.from_bytes(raw[:4], "big") << 8) | raw[4]
    n = (fsp + 1) // 2 if fsp else 0
    frac = int.from_bytes(raw[5:5 + n], "big") if n and len(raw) >= 5 + n else 0
    months = (t & 549751619584) >> 22      # ibd2sql mask (bits 22+)
    year, month = months // 13, months % 13
    day = (t & 4063232) >> 17
    hour = (t & 126976) >> 12
    minute = (t & 4032) >> 6
    second = t & 63
    if strict and (t < DATETIMEF_INT_OFS or year > 9999 or hour > 23
                   or minute > 59 or second > 59):
        raise ValueError("invalid DATETIME fields")
    if t < DATETIMEF_INT_OFS:
        return None
    out = "%04d-%02d-%02d %02d:%02d:%02d" % (year, month, day, hour,
                                              minute, second)
    return out + _frac_str(frac, fsp, strict)


def decode_datetime_old(raw: bytes) -> Optional[str]:
    """Pre-5.6 DATETIME - 8 byte packed YYYYMMDDHHMMSS."""
    if len(raw) < 8:
        return None
    v = int.from_bytes(raw[:8], "big") - (1 << 63)
    neg = "-" if v < 0 else ""
    v = abs(v)
    datepart, timepart = v // 1000000, v % 1000000
    year = datepart // 10000
    month = (datepart // 100) % 100
    day = datepart % 100
    if not (year and month and day):
        return None
    return "%s%04d-%02d-%02d %02d:%02d:%02d" % (
        neg, year, month, day, timepart // 10000, (timepart // 100) % 100,
        timepart % 100)


def decode_timestamp2(raw: bytes, fsp: int = 0, *, strict: bool = False) -> Optional[str]:
    """5.6+ TIMESTAMP - 4-byte big-endian seconds since epoch + fsp.

    ibd2sql uses ``time.localtime`` (server local timezone), not UTC - a
    TIMESTAMP stores UTC seconds but is *displayed* in the session timezone.
    The old code used UTC which was 8 hours off on a CST server."""
    if strict and (not 0 <= fsp <= 6 or len(raw) != 4 + (fsp+1)//2):
        raise ValueError("invalid temporal layout")
    if len(raw) < 4:
        return None
    import time
    secs = int.from_bytes(raw[:4], "big")
    n = (fsp + 1) // 2 if fsp else 0
    frac = int.from_bytes(raw[4:4 + n], "big") if n and len(raw) >= 4 + n else 0
    if strict and secs > 0x7fffffff:
        raise ValueError("TIMESTAMP outside MySQL range")
    if not secs and not frac:
        return "0000-00-00 00:00:00" + _frac_str(0, fsp, strict)
    if strict and not secs:
        raise ValueError("fraction on zero TIMESTAMP")
    try:
        t = time.localtime(secs)
        out = "%04d-%02d-%02d %02d:%02d:%02d" % (t.tm_year, t.tm_mon,
                                                  t.tm_mday, t.tm_hour,
                                                  t.tm_min, t.tm_sec)
    except (OverflowError, ValueError):
        return None
    return out + _frac_str(frac, fsp, strict)


def decode_year(raw: bytes) -> Optional[int]:
    """YEAR(4) stores 0000 as zero and other years as an offset from 1900."""
    if not raw:
        return None
    return 1900 + raw[0] if raw[0] else 0


# ---------------------------------------------------------------------------
# BIT / ENUM / SET
# ---------------------------------------------------------------------------
def decode_bit(raw: bytes, nbits: int = 0) -> str:
    """BIT(n) stored as ceil(n/8) bytes big-endian.  Return a 0b string."""
    v = int.from_bytes(raw, "big") if raw else 0
    width = nbits if nbits else len(raw) * 8
    return "0b" + format(v, "0%db" % width)


def decode_enum(raw: bytes, elements: Sequence[str]) -> str:
    """ENUM stored as 1- or 2-byte index (1-based; 0 = empty/error)."""
    idx = int.from_bytes(raw, "big") if raw else 0
    if 1 <= idx <= len(elements):
        return elements[idx - 1]
    return ""


def decode_set(raw: bytes, elements: Sequence[str]) -> str:
    """SET stored as a bitmask, one bit per element (LSB first)."""
    v = int.from_bytes(raw, "big") if raw else 0
    picked = [e for i, e in enumerate(elements) if v & (1 << i)]
    return ",".join(picked)


# ---------------------------------------------------------------------------
# GEOMETRY  (return WKB hex - full WKB parsing is out of scope for salvage)
# ---------------------------------------------------------------------------
def decode_geometry(raw: bytes) -> str:
    return "0x" + raw.hex() if raw else ""


# ---------------------------------------------------------------------------
# MySQL binary JSON  (distilled from ibd2sql jsonob)
# ---------------------------------------------------------------------------
def decode_json(raw: bytes, *, strict=False, allow_opaque=True) -> Any:
    """Decode InnoDB binary JSON. Keep legacy text fallback outside strict scans."""
    try:
        if not raw:
            raise ValueError("empty binary JSON")
        value, end = _json_value(raw, raw[0], 1, len(raw), 0, allow_opaque)
        if end != len(raw):
            raise ValueError("trailing binary JSON bytes")
        return value
    except ValueError:
        if strict:
            raise
        if not raw:
            return None
        try:
            return _json.loads(raw.decode("utf-8"))
        except (ValueError, RecursionError):
            return "0x" + raw.hex()


def _json_opaque(kind, data):
    """Retain physical evidence even for vendor-specific opaque payloads."""
    result = {"_mysql_type": kind, "_opaque": data.hex()}
    try:
        if kind == 246 and len(data) >= 2:
            result["_decoded"] = decode_decimal(data[2:], data[0], data[1], strict=True)
        elif kind in (7, 10, 11, 12) and len(data) == 8:
            # Binary JSON uses signed little-endian packed time with a
            # 24-bit microsecond suffix. No timezone conversion is implied.
            packed = int.from_bytes(data, "little", signed=True)
            if kind == 11:
                raw = (packed + (TIMEF_INT_OFS << 24)).to_bytes(6, "big")
                result["_decoded"] = decode_time2(raw, 6, strict=True)
            else:
                if kind == 10 and packed & ((1 << 41) - 1):
                    return result
                raw = (packed + (DATETIMEF_INT_OFS << 24)).to_bytes(8, "big")
                stamp = decode_datetime2(raw, 6, strict=True)
                result["_decoded"] = stamp[:10] if kind == 10 else stamp
    except (OverflowError, ValueError):
        # Preserve the existing raw-only representation for untrusted layouts.
        pass
    return result


def _json_value(buf, tag, start, limit, depth, allow_opaque):
    """Offsets are relative to the container body. Entries already carry the tag."""
    if depth > 100:
        raise ValueError("JSON depth exceeded")

    def require(pos, size):
        if pos < start or pos + size > limit:
            raise ValueError("truncated JSON payload")

    def uint(pos, width):
        require(pos, width)
        return int.from_bytes(buf[pos:pos+width], "little")

    if tag == 4:
        literal = uint(start, 1)
        if literal > 2:
            raise ValueError("invalid JSON literal")
        return (None, True, False)[literal], start+1
    if 5 <= tag <= 11:
        fmt = "<" + "hHiIqQd"[tag-5]
        n = struct.calcsize(fmt)
        require(start, n)
        value = struct.unpack_from(fmt, buf, start)[0]
        if tag == 11 and not math.isfinite(value):
            raise ValueError("nonfinite JSON number")
        return value, start+n
    if tag in (12, 15):
        pos = start + int(tag == 15)
        length = 0
        for shift in range(0, 35, 7):
            byte = uint(pos, 1)
            pos += 1
            length |= (byte & 127) << shift
            if byte < 128:
                break
        if byte >= 128 or length > 0xffffffff:
            raise ValueError("invalid JSON length")
        require(pos, length)
        data = buf[pos:pos+length]
        if tag == 15:
            if not allow_opaque:
                raise ValueError("opaque JSON value cannot be replayed losslessly")
            return _json_opaque(buf[start], data), pos+length
        return data.decode("utf-8"), pos+length
    if tag not in (0, 1, 2, 3):
        raise ValueError("unknown binary JSON type")

    obj = tag < 2
    width = 4 if tag & 1 else 2
    count = uint(start, width)
    end = start + uint(start+width, width)
    keys = start + 2*width
    entries = keys + (count*(width+2) if obj else 0)
    body = entries + count*(width+1)
    if end > limit or body > end or count > 1000000:
        raise ValueError("invalid JSON directory")
    limit = end
    # Sort references for bounds only. In-place updates can move payloads
    # out of logical order and leave unused space between entries.
    labels = []
    refs = []
    values = [None] * count
    for i in range(count):
        if obj:
            key = keys + i*(width+2)
            offset = start + uint(key, width)
            length = uint(key+width, 2)
            if offset < body:
                raise ValueError("overlapping JSON key")
            require(offset, length)
            body = offset + length
            labels.append(buf[offset:body].decode("utf-8"))
        entry = entries + i*(width+1)
        kind = buf[entry]
        if kind in (4, 5, 6) or (width == 4 and kind in (7, 8)):
            values[i], _ = _json_value(buf, kind, entry+1, entry+1+width, depth+1, allow_opaque)
        else:
            refs.append((start + uint(entry+1, width), i, kind))
    refs.sort()
    for j, (offset, i, kind) in enumerate(refs):
        stop = refs[j+1][0] if j+1 < len(refs) else end
        if not body <= offset < stop <= end:
            raise ValueError("invalid JSON value offset")
        values[i], _ = _json_value(buf, kind, offset, stop, depth+1, allow_opaque)
    if not obj:
        return values, end
    result = dict(zip(labels, values))
    if len(result) != count:
        raise ValueError("duplicate JSON key")
    return result, end


# ---------------------------------------------------------------------------
# character sets  (collation id -> python codec name)
# ---------------------------------------------------------------------------
# Generated from a live MySQL 8.0.46 information_schema.COLLATIONS dump:
# id -> charset_name (primary collation id == charset id for the default).
# The previous hand-written table was wrong for most ids (e.g. 63=binary
# mapped to cp1250, 28=gbk to cp1257) and silently mojibake'd every non-utf8
# character set.
_COLLATION_TO_CHARSET = {
# Generated from a live MySQL 8.0.46 information_schema.COLLATIONS dump:
# id -> charset_name (primary collation id == charset id for the default).
# The previous hand-written table was wrong for most ids (e.g. 63=binary
# mapped to cp1250, 28=gbk to cp1257) and silently mojibake'd every non-utf8
# character set.
    1: "big5", 2: "latin2", 3: "dec8", 4: "cp850", 5: "latin1", 6: "hp8",
    7: "koi8r", 8: "latin1", 9: "latin2", 10: "swe7", 11: "ascii", 12: "ujis",
    13: "sjis", 14: "cp1251", 15: "latin1", 16: "hebrew", 18: "tis620", 19: "euckr",
    20: "latin7", 21: "latin2", 22: "koi8u", 23: "cp1251", 24: "gb2312", 25: "greek",
    26: "cp1250", 27: "latin2", 28: "gbk", 29: "cp1257", 30: "latin5", 31: "latin1",
    32: "armscii8", 33: "utf8mb3", 34: "cp1250", 35: "ucs2", 36: "cp866", 37: "keybcs2",
    38: "macce", 39: "macroman", 40: "cp852", 41: "latin7", 42: "latin7", 43: "macce",
    44: "cp1250", 45: "utf8mb4", 46: "utf8mb4", 47: "latin1", 48: "latin1", 49: "latin1",
    50: "cp1251", 51: "cp1251", 52: "cp1251", 53: "macroman", 54: "utf16", 55: "utf16",
    56: "utf16le", 57: "cp1256", 58: "cp1257", 59: "cp1257", 60: "utf32", 61: "utf32",
    62: "utf16le", 63: "binary", 64: "armscii8", 65: "ascii", 66: "cp1250", 67: "cp1256",
    68: "cp866", 69: "dec8", 70: "greek", 71: "hebrew", 72: "hp8", 73: "keybcs2",
    74: "koi8r", 75: "koi8u", 76: "utf8mb3", 77: "latin2", 78: "latin5", 79: "latin7",
    80: "cp850", 81: "cp852", 82: "swe7", 83: "utf8mb3", 84: "big5", 85: "euckr",
    86: "gb2312", 87: "gbk", 88: "sjis", 89: "tis620", 90: "ucs2", 91: "ujis",
    92: "geostd8", 93: "geostd8", 94: "latin1", 95: "cp932", 96: "cp932", 97: "eucjpms",
    98: "eucjpms", 99: "cp1250", 101: "utf16", 102: "utf16", 103: "utf16", 104: "utf16",
    105: "utf16", 106: "utf16", 107: "utf16", 108: "utf16", 109: "utf16", 110: "utf16",
    111: "utf16", 112: "utf16", 113: "utf16", 114: "utf16", 115: "utf16", 116: "utf16",
    117: "utf16", 118: "utf16", 119: "utf16", 120: "utf16", 121: "utf16", 122: "utf16",
    123: "utf16", 124: "utf16", 128: "ucs2", 129: "ucs2", 130: "ucs2", 131: "ucs2",
    132: "ucs2", 133: "ucs2", 134: "ucs2", 135: "ucs2", 136: "ucs2", 137: "ucs2",
    138: "ucs2", 139: "ucs2", 140: "ucs2", 141: "ucs2", 142: "ucs2", 143: "ucs2",
    144: "ucs2", 145: "ucs2", 146: "ucs2", 147: "ucs2", 148: "ucs2", 149: "ucs2",
    150: "ucs2", 151: "ucs2", 159: "ucs2", 160: "utf32", 161: "utf32", 162: "utf32",
    163: "utf32", 164: "utf32", 165: "utf32", 166: "utf32", 167: "utf32", 168: "utf32",
    169: "utf32", 170: "utf32", 171: "utf32", 172: "utf32", 173: "utf32", 174: "utf32",
    175: "utf32", 176: "utf32", 177: "utf32", 178: "utf32", 179: "utf32", 180: "utf32",
    181: "utf32", 182: "utf32", 183: "utf32", 192: "utf8mb3", 193: "utf8mb3", 194: "utf8mb3",
    195: "utf8mb3", 196: "utf8mb3", 197: "utf8mb3", 198: "utf8mb3", 199: "utf8mb3", 200: "utf8mb3",
    201: "utf8mb3", 202: "utf8mb3", 203: "utf8mb3", 204: "utf8mb3", 205: "utf8mb3", 206: "utf8mb3",
    207: "utf8mb3", 208: "utf8mb3", 209: "utf8mb3", 210: "utf8mb3", 211: "utf8mb3", 212: "utf8mb3",
    213: "utf8mb3", 214: "utf8mb3", 215: "utf8mb3", 223: "utf8mb3", 224: "utf8mb4", 225: "utf8mb4",
    226: "utf8mb4", 227: "utf8mb4", 228: "utf8mb4", 229: "utf8mb4", 230: "utf8mb4", 231: "utf8mb4",
    232: "utf8mb4", 233: "utf8mb4", 234: "utf8mb4", 235: "utf8mb4", 236: "utf8mb4", 237: "utf8mb4",
    238: "utf8mb4", 239: "utf8mb4", 240: "utf8mb4", 241: "utf8mb4", 242: "utf8mb4", 243: "utf8mb4",
    244: "utf8mb4", 245: "utf8mb4", 246: "utf8mb4", 247: "utf8mb4", 248: "gb18030", 249: "gb18030",
    250: "gb18030", 255: "utf8mb4", 256: "utf8mb4", 257: "utf8mb4", 258: "utf8mb4", 259: "utf8mb4",
    260: "utf8mb4", 261: "utf8mb4", 262: "utf8mb4", 263: "utf8mb4", 264: "utf8mb4", 265: "utf8mb4",
    266: "utf8mb4", 267: "utf8mb4", 268: "utf8mb4", 269: "utf8mb4", 270: "utf8mb4", 271: "utf8mb4",
    273: "utf8mb4", 274: "utf8mb4", 275: "utf8mb4", 277: "utf8mb4", 278: "utf8mb4", 279: "utf8mb4",
    280: "utf8mb4", 281: "utf8mb4", 282: "utf8mb4", 283: "utf8mb4", 284: "utf8mb4", 285: "utf8mb4",
    286: "utf8mb4", 287: "utf8mb4", 288: "utf8mb4", 289: "utf8mb4", 290: "utf8mb4", 291: "utf8mb4",
    292: "utf8mb4", 293: "utf8mb4", 294: "utf8mb4", 296: "utf8mb4", 297: "utf8mb4", 298: "utf8mb4",
    300: "utf8mb4", 303: "utf8mb4", 304: "utf8mb4", 305: "utf8mb4", 306: "utf8mb4", 307: "utf8mb4",
    308: "utf8mb4", 309: "utf8mb4", 310: "utf8mb4", 311: "utf8mb4", 312: "utf8mb4", 313: "utf8mb4",
    314: "utf8mb4", 315: "utf8mb4", 316: "utf8mb4", 317: "utf8mb4", 318: "utf8mb4", 319: "utf8mb4",
    320: "utf8mb4", 321: "utf8mb4", 322: "utf8mb4", 323: "utf8mb4",
}


# python codec aliases for MySQL charset names that differ
_PY_CODEC = {
    "utf8mb3": "utf-8", "utf8mb4": "utf-8", "utf8": "utf-8",
    "utf16": "utf-16-be", "utf16le": "utf-16-le", "utf32": "utf-32-be",
    "ucs2": "utf-16-be", "ujis": "euc_jp", "eucjpms": "cp932",
    "sjis": "cp932", "cp932": "cp932", "gb2312": "gbk", "gbk": "gbk",
}


def charset_for_collation(collation_id: int) -> str:
    """Return a Python codec name for a MySQL collation id (utf-8 fallback)."""
    cs = _COLLATION_TO_CHARSET.get(collation_id or 0, "utf-8")
    return _PY_CODEC.get(cs, cs)


# MySQL latin1 maps CP1252's five undefined bytes back to C1 controls.
_LATIN1_CONTROLS = {0xdc00 + value: value for value in (0x81, 0x8d, 0x8f, 0x90, 0x9d)}


def decode_text_strict(raw: bytes, charset: str = "utf-8") -> Optional[str]:
    """Strict variant: return ``None`` instead of replacement characters.

    InnoDB's ``decode_text`` is free to degrade to utf-8/replace because a
    page image is evidence.  Binlog row images used to keep the raw bytes on
    a decode error; that contract is preserved here so both consumers share
    exactly one charset-name -> python-codec table.
    """
    if charset == "latin1":
        return raw.decode("cp1252", errors="surrogateescape").translate(_LATIN1_CONTROLS)
    cs = _PY_CODEC.get(charset, charset)
    try:
        return raw.decode(cs)
    except (UnicodeDecodeError, LookupError):
        return None


def decode_text(raw: bytes, charset: str = "utf-8") -> str:
    """Decode bytes with a MySQL charset name or python codec name."""
    text = decode_text_strict(raw, charset)
    if text is not None:
        return text
    try:
        return raw.decode("utf-8", "replace")
    except Exception:
        return "0x" + raw.hex()


__all__ = [
    "_EPOCH", "DATETIMEF_INT_OFS", "TIMEF_INT_OFS", "_DIG2BYTES",
    "decimal_storage_size", "decode_decimal",
    "decode_date", "decode_time2", "decode_time_old", "decode_datetime2",
    "decode_datetime_old", "decode_timestamp2", "decode_year",
    "decode_bit", "decode_enum", "decode_set",
    "decode_geometry", "decode_json",
    "charset_for_collation", "decode_text", "decode_text_strict",
]
