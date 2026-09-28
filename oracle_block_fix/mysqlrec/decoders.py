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


def decode_decimal(raw: bytes, precision: int, scale: int) -> str:
    """Decode a MySQL packed-binary DECIMAL to its string form.

    Distilled from ibd2sql B2DECIMAL: negative numbers carry sign-bit 0 and
    store every digit byte 1's-complemented.  Decode by flipping all bytes
    when negative, stripping the sign bit from byte 0, then reading each
    9-digit group as an unsigned big-endian integer.  The old code read the
    complemented bytes directly (101-d per digit) which mishandled negatives."""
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

    def chunk(nb: int) -> int:
        nonlocal pos
        v = int.from_bytes(raw[pos:pos + nb], "big")
        pos += nb
        return v

    digits = ""
    if intg0x:
        digits += str(chunk(_DIG2BYTES[intg0x])).zfill(intg0x)
    for _ in range(intg0):
        digits += str(chunk(4)).zfill(9)
    fdig = ""
    for _ in range(frac0):
        fdig += str(chunk(4)).zfill(9)
    if frac0x:
        fdig += str(chunk(_DIG2BYTES[frac0x])).zfill(frac0x)
    int_part = digits.lstrip("0") or "0"
    sign = "-" if negative else ""
    if scale:
        frac = fdig.rstrip("0")
        return "%s%s.%s" % (sign, int_part, frac) if frac else "%s%s" % (sign, int_part)
    return "%s%s" % (sign, int_part)


# ---------------------------------------------------------------------------
# temporal types
# ---------------------------------------------------------------------------
def decode_date(raw: bytes) -> Optional[str]:
    if len(raw) < 3:
        return None
    v = int.from_bytes(raw[:3], "big")
    if not (v & 0x800000):
        return None
    v &= 0x7FFFFF
    year, month, day = v >> 9, (v >> 5) & 15, v & 31
    if not (year and month and day):
        return None
    return "%04d-%02d-%02d" % (year, month, day)


def _frac_str(frac: int, fsp: int) -> str:
    """Render the fractional-seconds as a fixed-width fsp-digit string.

    MySQL stores the fsp as a big-endian integer in (fsp+1)//2 bytes; ibd2sql
    renders it as ``str(frac).zfill(fsp)[:fsp]`` - i.e. take the first fsp
    digits, NOT frac % 10**fsp.  0.789 (TIME(3)) stores as 0x1ED2=7890 and
    renders "789"."""
    if not fsp:
        return ""
    return "." + str(frac).zfill(fsp)[:fsp]


def decode_time2(raw: bytes, fsp: int = 0) -> Optional[str]:
    """5.6+ TIME(1-6) - 3-byte signed bitfield + optional fsp.

    Bitfield (distilled from ibd2sql B2TIME): sign in top bit, hour in bits
    12-22, minute in bits 6-11, second in bits 0-5.  Negative values use the
    1's-complement form (2047-hour, 63-minute, 63-second).  The old code used
    the legacy HHMMSS integer decode which is wrong for 5.6+ TIME2."""
    if len(raw) < 3:
        return None
    t = int.from_bytes(raw[:3], "big") - 0x800000     # ibd2sql B2INT3 (bit23=sign, 1=positive)
    n = (fsp + 1) // 2 if fsp else 0
    frac = int.from_bytes(raw[3:3 + n], "big") if n and len(raw) >= 3 + n else 0
    if t < 0:
        neg = "-"
        hour = 2047 - ((t & 0x7FF000) >> 12)
        minute = 63 - ((t & 0xFC0) >> 6)
        second = 63 - (t & 0x3F)
        if fsp and frac:
            frac = (1 << ((fsp + 1) // 2 * 8)) - frac
        elif fsp:
            second += 1
            frac = 0
    else:
        neg = ""
        hour = (t & 0x7FF000) >> 12
        minute = (t & 0xFC0) >> 6
        second = t & 0x3F
    out = "%s%02d:%02d:%02d" % (neg, hour, minute, second)
    return out + _frac_str(frac, fsp) if fsp else out


def decode_time_old(raw: bytes) -> str:
    """Pre-5.6 TIME stored as a signed HHMMSS integer (1-3 byte?)."""
    v = int.from_bytes(raw, "big", signed=True)
    neg = "-" if v < 0 else ""
    v = abs(v)
    return "%s%02d:%02d:%02d" % (neg, v // 10000, (v // 100) % 100, v % 100)


def decode_datetime2(raw: bytes, fsp: int = 0) -> Optional[str]:
    """5.6+ DATETIME(1-6) - 5-byte packed bitfield + optional fsp.

    Distilled from ibd2sql B2DATETIME: t = (u32<<8)|u8, months = t>>22
    (year=months//13, month=months%13), day @17, hour @12, minute @6,
    second @0.  The old code subtracted a DATETIMEF offset which shifted
    every field."""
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
    if not (year and month and day):
        return None
    out = "%04d-%02d-%02d %02d:%02d:%02d" % (year, month, day, hour,
                                              minute, second)
    return out + _frac_str(frac, fsp) if fsp else out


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


def decode_timestamp2(raw: bytes, fsp: int = 0) -> Optional[str]:
    """5.6+ TIMESTAMP - 4-byte big-endian seconds since epoch + fsp.

    ibd2sql uses ``time.localtime`` (server local timezone), not UTC - a
    TIMESTAMP stores UTC seconds but is *displayed* in the session timezone.
    The old code used UTC which was 8 hours off on a CST server."""
    if len(raw) < 4:
        return None
    import time
    secs = int.from_bytes(raw[:4], "big")
    n = (fsp + 1) // 2 if fsp else 0
    frac = int.from_bytes(raw[4:4 + n], "big") if n and len(raw) >= 4 + n else 0
    try:
        t = time.localtime(secs)
        out = "%04d-%02d-%02d %02d:%02d:%02d" % (t.tm_year, t.tm_mon,
                                                  t.tm_mday, t.tm_hour,
                                                  t.tm_min, t.tm_sec)
    except (OverflowError, ValueError):
        return None
    return out + _frac_str(frac, fsp) if fsp else out


def decode_year(raw: bytes) -> Optional[int]:
    """YEAR(4) is 1 byte: 0 = 0000, otherwise year = byte + 1900."""
    if not raw:
        return None
    v = raw[0]
    return None if v == 0 else 1900 + v


# ---------------------------------------------------------------------------
# BIT / ENUM / SET
# ---------------------------------------------------------------------------
def decode_bit(raw: bytes, nbits: int = 0) -> str:
    """BIT(n) stored as ceil(n/8) bytes big-endian.  Return a 0b string."""
    v = int.from_bytes(raw, "big") if raw else 0
    width = nbits if nbits else len(raw) * 8
    return "0b" + format(v, "0%d b" % width).replace(" ", "")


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
def decode_json(raw: bytes) -> Any:
    """Parse a MySQL binary JSON value into a Python object.

    Falls back to best-effort (hex / latin1) on malformed input rather than
    raising - a salvaged BLOB may be truncated.
    """
    if not raw:
        return None
    try:
        return _json_value(raw, 0)[0]
    except Exception:
        # last resort: maybe it is already text JSON
        try:
            return _json.loads(raw.decode("utf-8", "replace"))
        except Exception:
            return "0x" + raw.hex()


_JSON_LITERAL_FALSE = b"\x00\x00\x00\x00"
_JSON_LITERAL_TRUE = b"\x01\x00\x00\x00"
_JSON_LITERAL_NULL = b"\x00\x00\x00\x00"


def _json_value(buf: bytes, pos: int) -> Tuple[Any, int]:
    if pos >= len(buf):
        return None, pos
    t = buf[pos]
    pos += 1
    if t in (0x00, 0x02):                      # small / large object
        large = t == 0x02
        sz = struct.unpack_from(">H" if not large else ">I", buf, pos)[0]
        pos += 4 if large else 2
        n = struct.unpack_from(">I" if large else ">H", buf, pos)[0]
        pos += 4 if large else 2
        obj = {}
        keys, vals = [], []
        kbase = pos
        for i in range(n):
            klen = struct.unpack_from(">H", buf, kbase + i * 2)[0]
            kpos = kbase + n * 2 + sum(keys) if keys else kbase + n * 2
            keys.append(klen)
            obj[buf[kpos:kpos + klen].decode("utf-8", "replace")] = None
        vpos = kbase + n * 2 + sum(keys)
        for k in list(obj):
            val, vpos = _json_value(buf, vpos)
            obj[k] = val
        return obj, vpos
    if t in (0x01, 0x03):                      # small / large array
        large = t == 0x03
        sz = struct.unpack_from(">H" if not large else ">I", buf, pos)[0]
        pos += 4 if large else 2
        n = struct.unpack_from(">I" if large else ">H", buf, pos)[0]
        pos += 4 if large else 2
        arr = []
        for _ in range(n):
            val, pos = _json_value(buf, pos)
            arr.append(val)
        return arr, pos
    if t == 0x04:                              # literal
        lit = buf[pos:pos + 4]
        pos += 4
        if lit == _JSON_LITERAL_TRUE:
            return True, pos
        if lit == _JSON_LITERAL_FALSE:
            return False, pos
        return None, pos
    if t == 0x05:                              # int16
        v = struct.unpack_from(">h", buf, pos)[0]; pos += 2; return v, pos
    if t == 0x06:                              # uint16
        v = struct.unpack_from(">H", buf, pos)[0]; pos += 2; return v, pos
    if t == 0x07:                              # int32
        v = struct.unpack_from(">i", buf, pos)[0]; pos += 4; return v, pos
    if t == 0x08:                              # uint32
        v = struct.unpack_from(">I", buf, pos)[0]; pos += 4; return v, pos
    if t == 0x09:                              # int64
        v = struct.unpack_from(">q", buf, pos)[0]; pos += 8; return v, pos
    if t == 0x0a:                              # uint64
        v = struct.unpack_from(">Q", buf, pos)[0]; pos += 8; return v, pos
    if t == 0x0b:                              # double
        v = struct.unpack_from(">d", buf, pos)[0]; pos += 8; return v, pos
    if t == 0x0f:                              # string
        ln = struct.unpack_from(">H", buf, pos)[0]; pos += 2
        s = buf[pos:pos + ln].decode("utf-8", "replace"); pos += ln
        return s, pos
    return None, pos                            # unknown json type byte


# ---------------------------------------------------------------------------
# character sets  (collation id -> python codec name)
# ---------------------------------------------------------------------------
# Distilled from ibd2sql charset tables + MySQL 8.0 collations.  Python's
# builtin codecs already know all of these names, so we only map id->name.
_COLLATION_TO_CHARSET = {
    1: "big5", 2: "latin2", 3: "dec8", 4: "cp850", 5: "latin1", 6: "hp8",
    7: "koi8_r", 8: "latin1", 9: "latin2", 10: "swe7", 11: "ascii",
    12: "euc_jp", 13: "cp932", 14: "cp1251", 15: "hebrew", 16: "tis620",
    17: "gbk", 18: "cp1250", 19: "gbk", 20: "latin2", 21: "cp1047",
    22: "latin1", 23: "cp1250", 24: "cp1250", 25: "cp1257", 26: "latin5",
    27: "latin5", 28: "cp1257", 29: "cp1257", 30: "latin1", 31: "latin1",
    32: "latin1", 33: "cp1250", 34: "cp1257", 35: "cp1257", 36: "cp1257",
    37: "cp1257", 38: "cp1250", 39: "cp1250", 40: "cp1250", 41: "utf8mb3",
    42: "cp1251", 43: "cp1251", 44: "cp1251", 45: "utf8mb4", 46: "utf8mb4",
    47: "latin1", 48: "latin1", 49: "latin1", 50: "cp1251", 51: "cp1251",
    52: "cp1251", 53: "utf8mb3", 54: "utf8mb3", 55: "utf8mb3", 56: "cp1250",
    57: "cp1250", 58: "cp1250", 59: "cp1250", 60: "cp1250", 61: "cp1250",
    62: "cp1250", 63: "cp1250", 64: "cp1250", 65: "cp1250", 66: "cp1250",
    67: "cp1250", 68: "cp1250", 69: "cp1250", 70: "cp1250", 71: "cp1250",
    72: "cp1250", 73: "cp1250", 74: "cp1250", 75: "cp1250", 76: "cp1250",
    77: "cp1250", 78: "cp1250", 79: "cp1250", 80: "cp1250", 81: "cp1250",
    82: "cp1250", 83: "utf8mb3", 84: "utf8mb3", 85: "utf8mb4", 86: "utf8mb4",
    87: "utf8mb3", 88: "utf8mb3", 89: "utf8mb3", 90: "utf8mb3", 91: "utf8mb3",
    92: "utf8mb3", 93: "utf8mb3", 94: "utf8mb3", 95: "utf8mb3", 96: "utf8mb3",
    97: "utf8mb3", 98: "utf8mb3", 99: "utf8mb3", 100: "utf8mb3",
    101: "utf8mb3", 102: "utf8mb3", 103: "utf8mb3", 104: "utf8mb3",
    105: "utf8mb3", 106: "utf8mb3", 107: "utf8mb3", 108: "utf8mb3",
    109: "utf8mb3", 110: "utf8mb3", 111: "utf8mb3", 112: "utf8mb3",
    113: "utf8mb3", 114: "utf8mb3", 115: "utf8mb3", 116: "utf8mb3",
    117: "utf8mb3", 118: "utf8mb3", 119: "utf8mb3", 120: "utf8mb3",
    121: "utf8mb3", 122: "utf8mb3", 123: "utf8mb3", 124: "utf8mb3",
    125: "utf8mb3", 126: "utf8mb3", 127: "utf8mb3", 128: "utf8mb3",
    129: "utf8mb3", 130: "utf8mb3", 131: "utf8mb3", 132: "utf8mb3",
    133: "utf8mb3", 134: "utf8mb3", 135: "utf8mb3", 136: "utf8mb3",
    137: "utf8mb3", 138: "utf8mb3", 139: "utf8mb3", 140: "utf8mb3",
    141: "utf8mb3", 142: "utf8mb3", 143: "utf8mb3", 144: "utf8mb3",
    145: "utf8mb3", 146: "utf8mb3", 147: "utf8mb3", 148: "utf8mb3",
    149: "utf8mb3", 150: "utf8mb3", 151: "utf8mb3", 152: "utf8mb3",
    153: "utf8mb3", 154: "utf8mb3", 155: "utf8mb3", 156: "utf8mb3",
    157: "utf8mb3", 158: "utf8mb3", 159: "utf8mb3", 160: "utf8mb3",
    161: "utf8mb3", 162: "utf8mb3", 163: "utf8mb3", 164: "utf8mb3",
    165: "utf8mb3", 166: "utf8mb3", 167: "utf8mb3", 168: "utf8mb3",
    169: "utf8mb3", 170: "utf8mb3", 171: "utf8mb3", 172: "utf8mb3",
    173: "utf8mb3", 174: "utf8mb3", 175: "utf8mb3", 176: "utf8mb3",
    177: "utf8mb3", 178: "utf8mb3", 179: "utf8mb3", 180: "utf8mb3",
    181: "utf8mb3", 182: "utf8mb3", 183: "utf8mb3", 184: "utf8mb3",
    185: "utf8mb3", 186: "utf8mb3", 187: "utf8mb3", 188: "utf8mb3",
    189: "utf8mb3", 190: "utf8mb3", 191: "utf8mb3", 192: "utf8mb3",
    193: "utf8mb3", 194: "utf8mb3", 195: "utf8mb3", 196: "utf8mb3",
    197: "utf8mb3", 198: "utf8mb3", 199: "utf8mb3", 200: "utf8mb3",
    201: "utf8mb3", 202: "utf8mb3", 203: "utf8mb3", 204: "utf8mb3",
    205: "utf8mb3", 206: "utf8mb3", 207: "utf8mb3", 208: "utf8mb3",
    209: "utf8mb3", 210: "utf8mb3", 211: "utf8mb3", 212: "utf8mb3",
    213: "utf8mb3", 214: "utf8mb3", 215: "utf8mb3", 216: "utf8mb3",
    217: "utf8mb3", 218: "utf8mb3", 219: "utf8mb3", 220: "utf8mb3",
    221: "utf8mb3", 222: "utf8mb3", 223: "utf8mb3", 224: "utf8mb3",
    225: "utf8mb3", 226: "utf8mb3", 227: "utf8mb3", 228: "utf8mb3",
    229: "utf8mb3", 230: "utf8mb3", 231: "utf8mb3", 232: "utf8mb3",
    233: "utf8mb3", 234: "utf8mb3", 235: "utf8mb3", 236: "utf8mb3",
    237: "utf8mb3", 238: "utf8mb3", 239: "utf8mb3", 240: "utf8mb3",
    241: "utf8mb3", 242: "utf8mb3", 243: "utf8mb3", 244: "utf8mb3",
    245: "utf8mb3", 246: "utf8mb4", 247: "utf8mb4", 248: "utf8mb4",
    249: "utf8mb4", 250: "utf8mb4", 255: "utf8mb4",
    # 8.0 utf8mb4 family (0..255 used above; 8.0 adds 0..255 already).  extras:
    56: "cp1250",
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


def decode_text(raw: bytes, charset: str = "utf-8") -> str:
    """Decode bytes with a MySQL charset name or python codec name."""
    cs = _PY_CODEC.get(charset, charset)
    try:
        return raw.decode(cs)
    except (UnicodeDecodeError, LookupError):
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
    "charset_for_collation", "decode_text",
]
