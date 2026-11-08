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
    """Parse one MySQL binary JSON value (little-endian, per json_binary.cc).

    Layout (verified against real 8.0.46 output): one type byte, then for
    object/array a u16 count + u16 payload-size (small) / u32+u32 (large),
    then key entries ([off u16, len u16] small), then value entries
    ([type u8, data u16] small) - "data" is an *inline* value for the
    16-bit types and literals, else an offset relative to ``pos + 1``.
    """
    if pos >= len(buf):
        return None, pos
    t = buf[pos]
    payload = pos + 1                       # offsets are relative to here
    if t in (0x00, 0x02):                   # object: small / large
        large = t == 0x02
        n = struct.unpack_from("<I" if large else "<H", buf, pos + 1)[0]
        kes = 8 if large else 4
        ves = 5 if large else 3
        kent = payload + (8 if large else 4)
        vent = kent + n * kes
        keys = []
        for i in range(n):
            off, ln = struct.unpack_from("<H H" if not large else "<I I",
                                         buf, kent + i * kes)
            keys.append(buf[payload + off:payload + off + ln]
                        .decode("utf-8", "replace"))
        obj = {}
        for i in range(n):
            vt = buf[vent + i * ves]
            data = buf[vent + i * ves + 1:vent + i * ves + (5 if large else 3)]
            obj[keys[i]] = _json_leaf_or_ref(buf, payload, vt, data, large)
        return obj, len(buf) if n else vent
    if t in (0x01, 0x03):                   # array: small / large
        large = t == 0x03
        n = struct.unpack_from("<I" if large else "<H", buf, pos + 1)[0]
        ves = 5 if large else 3
        vent = payload + (8 if large else 4)
        arr = []
        for i in range(n):
            vt = buf[vent + i * ves]
            data = buf[vent + i * ves + 1:vent + i * ves + (5 if large else 3)]
            arr.append(_json_leaf_or_ref(buf, payload, vt, data, large))
        return arr, len(buf)
    return _json_leaf(buf, pos, t)


def _json_leaf_or_ref(buf: bytes, payload: int, vt: int, data: bytes,
                      large: bool):
    """Interpret a value entry: inline for 16-bit types and literals,
    else a reference to a nested value."""
    if vt == 0x05:
        return struct.unpack_from("<h", data, 0)[0]
    if vt == 0x06:
        return struct.unpack_from("<H", data, 0)[0]
    if vt == 0x04:
        lit = data[0] if data else 0
        return {0: None, 1: True, 2: False}.get(lit)
    off = struct.unpack_from("<I" if large else "<H", data, 0)[0]
    val, _ = _json_value(buf, payload + off)
    return val


def _json_leaf(buf: bytes, pos: int, t: int) -> Tuple[Any, int]:
    if t == 0x04:                           # literal (null/true/false)
        lit = buf[pos + 1] if len(buf) > pos + 1 else 0
        return {0: None, 1: True, 2: False}.get(lit), pos + 2
    if t == 0x05:
        return struct.unpack_from("<h", buf, pos + 1)[0], pos + 3
    if t == 0x06:
        return struct.unpack_from("<H", buf, pos + 1)[0], pos + 3
    if t == 0x07:
        return struct.unpack_from("<i", buf, pos + 1)[0], pos + 5
    if t == 0x08:
        return struct.unpack_from("<I", buf, pos + 1)[0], pos + 5
    if t == 0x09:
        return struct.unpack_from("<q", buf, pos + 1)[0], pos + 9
    if t == 0x0a:
        return struct.unpack_from("<Q", buf, pos + 1)[0], pos + 9
    if t == 0x0b:
        return struct.unpack_from("<d", buf, pos + 1)[0], pos + 9
    if t == 0x0f:                           # string
        ln = struct.unpack_from("<H", buf, pos + 1)[0]
        s = buf[pos + 3:pos + 3 + ln].decode("utf-8", "replace")
        return s, pos + 3 + ln
    if t == 0x1f:                           # opaque (custom type)
        ln = struct.unpack_from("<H", buf, pos + 1)[0] if len(buf) > pos + 3 else 0
        return {"_opaque": buf[pos + 3:pos + 3 + ln].hex()}, pos + 3 + ln
    return "0x" + buf[pos:pos + 16].hex(), pos + 1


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


def decode_text_strict(raw: bytes, charset: str = "utf-8") -> Optional[str]:
    """Strict variant: return ``None`` instead of replacement characters.

    InnoDB's ``decode_text`` is free to degrade to utf-8/replace because a
    page image is evidence.  Binlog row images used to keep the raw bytes on
    a decode error; that contract is preserved here so both consumers share
    exactly one charset-name -> python-codec table.
    """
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
