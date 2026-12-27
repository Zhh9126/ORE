"""Row-level (kdr) parsing of Oracle table data blocks.

Layered above OracleBlock: parses what follows the 20-byte kcbh header of a
transactional (type 0x02) block:

    20  ktbbhtyp (1B, ==1 transactional)
    21  ktbbh flags (1B, 0x01 = extended header present)
    22  seg/obj - data object id (2B or 4B, layout auto-detected)
    ..  itl count + ITL slots (24B each)
    ..  optional ktbbh extension (brn/bdba/ver/opc/inc/exflg)
    ..  ktbdb: flg/typ/fsbo/fseo/avsp/tosp (10B)
    ..  ntab (1B) + per-table {nrow, frre, row offsets[nrow+1]} (row directory)
    ..  row pieces at the offsets held by the row directory

The exact header size varies across versions (sid field width, flg-E
extension length), so the parser self-validates candidate layouts against
ktbdb.fsbo and the row directory before accepting one.

Column values are kept as raw bytes; decode_* helpers render them as strings.
The classic formats are supported: NUMBER, VARCHAR2/CHAR, DATE, TIMESTAMP,
in-row CLOB/BLOB, RAW (hex).  Trailing-null (0xFF) and long-column (0xFE)
length markers are honoured.
"""
from __future__ import annotations

import codecs
import struct
from typing import List, Optional

from core import constants as C

# kdrh row flags (fb) - authoritative definitions from DSI402e
# ("Data Types and Block Structures", ch.3, kdr.h):
ROW_FLAG_CLUSTER_KEY = 0x80      # KDRHFK - cluster key
ROW_FLAG_CLUSTERED = 0x40        # KDRHFC - clustered table member
ROW_FLAG_HEAD = 0x20             # KDRHFH - head piece of row
ROW_FLAG_DELETED = 0x10          # KDRHFD - deleted row
ROW_FLAG_FIRST = 0x08            # KDRHFF - first data piece
ROW_FLAG_LAST = 0x04             # KDRHFL - last data piece
ROW_FLAG_CONT_PREV = 0x02        # KDRHFP - first column continues from previous piece
ROW_FLAG_KEY = 0x80              # KDRHFK - cluster key row (tab 0)
ROW_FLAG_CLUSTERED = 0x40        # KDRHFC - clustered-table data row (cki follows)
ROW_FLAG_CONT_NEXT = 0x01        # KDRHFN - last column continues in next piece

# column length markers (DSI402e row format):
#   0xFF = a single NULL column in mid-row (a NULL between populated columns);
#          trailing NULLs are simply not stored
#   0xFE + u16 = column longer than 250 bytes
COLLEN_NULL = 0xFF
COLLEN_LONG = 0xFE

# Oracle type codes (subset)
TYPE_VARCHAR2 = 1
TYPE_NUMBER = 2
TYPE_LONG = 8
TYPE_DATE = 12
TYPE_RAW = 23
TYPE_LONG_RAW = 24
TYPE_TIMESTAMP = 180
TYPE_CHAR = 96
TYPE_NCHAR = 109
TYPE_NVARCHAR2 = 119
TYPE_CLOB = 112
TYPE_BLOB = 113
TYPE_TIMESTAMP_TZ = 181
TYPE_TIMESTAMP_LTZ = 231
# Real 11.2.0.4 DUMP(col,1016) type codes, cross-checked against the bytes
# actually stored in the row pieces of ore_cal01.dbf.  Note that DUMP on a
# SQL *literal* reports different (PL/SQL) codes - 187/189/190 - so only the
# table-column values may be used as evidence for on-disk layouts.
TYPE_BINARY_FLOAT = 100
TYPE_BINARY_DOUBLE = 101
TYPE_INTERVAL_YM = 182
TYPE_INTERVAL_DS = 183

_ROWID_ALPHABET = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/"

# Oracle NLS_CHARACTERSET name -> Python codec.  A wrong charset silently
# turns every Chinese column into replacement characters, so CHARSET= must
# be honoured exactly (no auto-fallback) and unknown names must be rejected
# instead of being quietly ignored.
ORACLE_CHARSETS = {
    "ZHS16GBK": "gbk",
    "ZHS16CGB231280": "gb2312",
    "ZHS32GB18030": "gb18030",
    "ZHT16BIG5": "big5",
    "ZHT16MSWIN950": "cp950",
    "ZHT32EUC": "euc_tw",
    "AL32UTF8": "utf-8",
    "UTF8": "utf-8",
    # Oracle AL16UTF16 is BIG-endian UCS2 (real 11.2.0.4 NCHAR bytes for
    # "中文" are 4e 2d 65 87).  Only AL16UTF16LE stores little-endian.
    "AL16UTF16": "utf-16-be",
    "AL16UTF16LE": "utf-16-le",
    "US7ASCII": "ascii",
    "WE8ISO8859P1": "latin-1",
    "WE8ISO8859P15": "iso8859-15",
    "WE8MSWIN1252": "cp1252",
    "JA16SJIS": "shift_jis",
    "JA16EUC": "euc_jp",
    "KO16KSC5601": "euc_kr",
    "KO16MSWIN949": "cp949",
    "RU8PC866": "cp866",
    "CL8ISO8859P5": "iso8859-5",
}


def resolve_charset(name) -> Optional[str]:
    """Map an Oracle charset name (or an explicit Python codec) to a codec.

    Returns None for an empty value (auto-detection).  Unknown names raise
    ValueError: guessing here would produce silently wrong business data.
    """
    if name is None or str(name).strip() == "":
        return None
    key = str(name).strip().upper()
    if key in ORACLE_CHARSETS:
        return ORACLE_CHARSETS[key]
    try:
        codecs.lookup(key.lower())
    except LookupError:
        raise ValueError("unknown charset %r (use e.g. ZHS16GBK / "
                         "AL32UTF8 / WE8ISO8859P1, or a Python codec name)"
                         % name)
    return key.lower()


# ---------------------------------------------------------------------------
# value decoders
# ---------------------------------------------------------------------------
def decode_oracle_number_str(raw: bytes) -> str:
    """Decode an Oracle NUMBER into an exact decimal string.

    Internal format: exponent byte + 100-base digit bytes.
      positive: exp byte = 0xC1 + exp, digit byte = digit + 1, 0x80 terminator
      negative: exp byte = 0x3F - exp, digit byte = 101 - digit, 0x66 terminator
    Returns "" for a NULL/empty input.
    """
    if not raw:
        return ""
    b0 = raw[0]
    if b0 == 0x80:
        return "0"
    if b0 & 0x80:                      # positive
        exp = b0 - 0xC1
        digits: List[int] = []
        for d in raw[1:]:
            if d == 0x80:
                break
            if not 1 <= d <= 100:
                break                  # not a digit byte (raw-offset guard)
            digits.append(d - 1)
        sign = ""
    else:                              # negative
        exp = 0x3E - b0                # exponent group = 62 - first byte
        digits = []
        for d in raw[1:]:
            if d == 0x66:
                break
            if not 2 <= d <= 101:
                break                  # not a complemented digit byte
            digits.append(101 - d)
        sign = "-"
    if not digits or any(d < 0 or d > 99 for d in digits):
        return "0x" + raw.hex()        # not a valid number - show raw bytes
    return _format_digits(digits, exp, sign)


def _format_digits(digits: List[int], exp: int, sign: str) -> str:
    """digits x 100^exp, rendered as an exact decimal string.

    Each digit group renders as exactly 2 chars (leading zeros included), so
    the decimal point sits after (exp+1) digit groups.
    """
    s = "".join("%02d" % d for d in digits)
    point = (exp + 1) * 2              # number of integer digits
    if point <= 0:
        s = "0." + "0" * (-point) + s
    elif point >= len(s):
        s = s + "0" * (point - len(s))
    else:
        s = s[:point] + "." + s[point:]
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    int_part = s.split(".")[0]
    if len(int_part) > 1 and int_part.startswith("0"):
        s = int_part.lstrip("0") + s[len(int_part):]
    if sign and s != "0":
        s = sign + s
    return s


def decode_oracle_date(raw: bytes) -> str:
    """Decode the 7-byte Oracle DATE: century+100, yy+100, mon, day, h+1, m+1, s+1."""
    if len(raw) < 7:
        return "0x" + raw.hex()
    year = (raw[0] - 100) * 100 + (raw[1] - 100)
    return "%04d-%02d-%02d %02d:%02d:%02d" % (
        year, raw[2], raw[3], raw[4] - 1, raw[5] - 1, raw[6] - 1)


def decode_oracle_timestamp(raw: bytes, endian: str = ">") -> str:
    """Decode TIMESTAMP: 7-byte DATE + 4 fraction bytes.

    The fraction is an unsigned BIG-endian 32-bit *nanosecond* count (verified
    against "alter system dump": 28 77 35 08 -> 678901000 ns -> .678901).
    The old code read it little-endian and treated it as a fraction of 2**32,
    so ".678901" came out as ".032066" on every timestamp.

    Oracle trims trailing zero bytes of the fraction, so 7..10 bytes are valid
    and the stored bytes are the HIGH bytes of the 32-bit value.
    """
    base = decode_oracle_date(raw[:7])
    if len(raw) < 8:
        return base
    frac_bytes = raw[7:11]
    if not frac_bytes:
        return base
    # honour the file byte order: in a byte-swapped image the whole 4-byte
    # fraction field is reversed, so it must be read little-endian there
    bo = "little" if endian == "<" else "big"
    ns = int.from_bytes(frac_bytes, bo)
    ns <<= 8 * (4 - len(frac_bytes))          # left-align trimmed bytes
    if ns > 999999999:
        return base
    return "%s.%06d" % (base, ns // 1000)


def _ieee_from_oracle(raw: bytes, width: int,
                      endian: str) -> Optional[float]:
    """Undo Oracle's order-preserving transform on IEEE754 scalar bytes.

    Real 11.2.0.4 evidence (``DUMP(col,1016)`` == row-piece bytes)::

        1.5     BINARY_FLOAT  -> bf c0 00 00  (3f c0 00 00 | sign bit)
        -12.25  BINARY_FLOAT  -> 3e bb ff ff  (~c1 44 00 00)
        0.0     BINARY_DOUBLE -> 80 00 00 00 00 00 00 00
        3.14159 BINARY_DOUBLE -> c0 09 21 f9 f0 1b 86 6e

    Non-negative values keep the IEEE bits with the top bit forced on;
    negative values store the bitwise complement of the IEEE bits.
    """
    if len(raw) != width:
        return None
    bo = "little" if endian == "<" else "big"
    u = int.from_bytes(raw, bo)
    top = 1 << (8 * width - 1)
    bits = (u & ~top) if u & top else ((~u) & ((1 << (8 * width)) - 1))
    fmt = ">f" if width == 4 else ">d"
    return struct.unpack(fmt, bits.to_bytes(width, "big"))[0]


def _format_ieee(v: Optional[float], raw: bytes) -> str:
    if v is None:
        return "0x" + raw.hex()
    if v != v:
        return "NaN"
    if v == float("inf"):
        return "Inf"
    if v == float("-inf"):
        return "-Inf"
    return repr(v)


def decode_binary_float(raw: bytes, endian: str = ">") -> str:
    """BINARY_FLOAT (type 100): 4-byte Oracle IEEE754 single."""
    return _format_ieee(_ieee_from_oracle(raw, 4, endian), raw)


def decode_binary_double(raw: bytes, endian: str = ">") -> str:
    """BINARY_DOUBLE (type 101): 8-byte Oracle IEEE754 double."""
    return _format_ieee(_ieee_from_oracle(raw, 8, endian), raw)


def decode_interval_ym(raw: bytes, endian: str = ">") -> str:
    """INTERVAL YEAR TO MONTH (type 182): 5 bytes.

    Real 11g: ``+01-02`` -> ``80 00 00 01 3e``,
    ``-03-07`` -> ``7f ff ff fd 35``.  The year is a u32 biased by
    ``0x80000000`` and the month a byte biased by 60; a negative interval
    biases every component below its zero point.
    """
    if len(raw) != 5:
        return "0x" + raw.hex()
    bo = "little" if endian == "<" else "big"
    year = int.from_bytes(raw[:4], bo) - 0x80000000
    month = raw[4] - 60
    sign = "-" if year < 0 or month < 0 else "+"
    return "%s%02d-%02d" % (sign, abs(year), abs(month))


def decode_interval_ds(raw: bytes, endian: str = ">") -> str:
    """INTERVAL DAY TO SECOND (type 183): 11 bytes.

    Real 11g: ``+01 02:03:04.567890`` ->
    ``80 00 00 01 3e 3f 40 a1 d9 50 50``.  Day is a u32 biased by
    ``0x80000000``, hour/minute/second are bytes biased by 60 and the
    fraction is nanoseconds in a u32 biased by ``0x80000000``.
    """
    if len(raw) != 11:
        return "0x" + raw.hex()
    bo = "little" if endian == "<" else "big"
    day = int.from_bytes(raw[:4], bo) - 0x80000000
    hh, mi, ss = (b - 60 for b in raw[4:7])
    ns = int.from_bytes(raw[7:11], bo) - 0x80000000
    sign = "-" if min(day, hh, mi, ss, ns) < 0 else "+"
    return "%s%02d %02d:%02d:%02d.%06d" % (
        sign, abs(day), abs(hh), abs(mi), abs(ss), abs(ns) // 1000)


def decode_inline_lob(raw: bytes, type_code: int, endian: str = ">",
                      charset: Optional[str] = None,
                      blob_limit: int = 0) -> str:
    """Decode an in-row LOB column.

    Two on-disk shapes are honoured:

    * real 11.2.0.4 BASICFILE in-row locator - a 36-byte header starting
      with ``00 54``, a big-endian u32 payload length at offset 26 and the
      payload at offset 36.  CLOB payloads are AL16UTF16 (UCS2) even in a
      ZHS16GBK database; BLOB payloads are raw bytes.  Verified against
      four CLOB + four BLOB rows of a real 11g calibration table.
    * the legacy synthetic ``[u32 length][u32 csid (CLOB only)][data]``
      shape used by the offline fixtures.

    Anything else falls back to hex instead of producing plausible garbage.
    """
    if len(raw) < 4:
        return "0x" + raw.hex()
    bo = "little" if endian == "<" else "big"
    if raw[:2] == b"\x00\x54" and len(raw) >= 36:
        ln = int.from_bytes(raw[26:30], bo)
        data = raw[36:]
        if ln != len(data):            # header/data mismatch -> do not guess
            return "0x" + raw.hex()
        if type_code == TYPE_BLOB:
            shown = data[:blob_limit] if blob_limit > 0 else data
            suffix = ("...(truncated %d/%d bytes)" % (blob_limit, ln)
                      if blob_limit > 0 and len(data) > blob_limit else "")
            return "0x" + shown.hex() + suffix
        if type_code == TYPE_CLOB:
            try:
                text = data.decode("utf-16-be")
            except UnicodeDecodeError:
                return "0x" + raw.hex()
            if "\ufffd" in text or "\x00" in text:
                return "0x" + raw.hex()
            return text
        return "0x" + raw.hex()
    ln = struct.unpack(endian + "I", raw[:4])[0]
    off = 4
    if type_code == TYPE_CLOB and len(raw) >= 8:
        off = 8                        # skip the charset id
    data = raw[off:off + ln]
    if len(data) != ln:
        return "0x" + raw.hex()        # header/length mismatch - raw bytes
    if type_code == TYPE_BLOB:
        shown = data[:blob_limit] if blob_limit > 0 else data
        suffix = ("...(truncated %d/%d bytes)" % (blob_limit, ln)
                  if blob_limit > 0 and len(data) > blob_limit else "")
        return "0x" + shown.hex() + suffix
    return decode_text(data, charset)


def decode_outrow_lob(raw: bytes, type_code: int, resolver,
                      blob_limit: int = 0,
                      ncharset: Optional[str] = None) -> Optional[str]:
    """Render a 20-byte out-of-row BASICFILE locator via a ``LobResolver``.

    Calibrated on real 11.2.0.4 BASICFILE blocks (see
    ``recovery.outrow_lob``).  The resolver uses the LOB index for the exact
    length and verifies every chunk address/ordinal before returning bytes.
    ``None`` means "not enough trustworthy evidence": the caller must keep
    the hex fallback rather than emit a plausible but wrong value.
    """
    # Imported lazily: recovery.* depends on core.rowdata, not the reverse.
    from recovery.outrow_lob import (BLOB_MARK, CLOB_MARK,
                                     is_outrow_locator)
    if not is_outrow_locator(raw):
        return None
    kind = BLOB_MARK if type_code == TYPE_BLOB else CLOB_MARK
    data = resolver.resolve(raw, kind)
    if data is None:
        return None
    if type_code == TYPE_BLOB:
        shown = data[:blob_limit] if blob_limit > 0 else data
        suffix = ("...(truncated %d/%d bytes)" % (blob_limit, len(data))
                  if blob_limit > 0 and len(data) > blob_limit else "")
        return "0x" + shown.hex() + suffix
    codec = ncharset or "utf-16-be"
    try:
        text = data.decode(codec)
    except (UnicodeDecodeError, LookupError):
        return None
    if "\ufffd" in text or "\x00" in text:
        return None
    return text


def looks_like_number(raw: bytes) -> bool:
    """Cheap structural test for Oracle NUMBER internal bytes."""
    if not raw:
        return False
    b0 = raw[0]
    if b0 == 0x80:
        return len(raw) == 1
    if b0 & 0x80:                      # positive: digit bytes 1..100 or 0x80 end
        rest = raw[1:]
        return all(1 <= d <= 100 or d == 0x80 for d in rest)
    if b0 <= 0x3F:                     # negative: complemented digits or 0x66 end
        rest = raw[1:]
        return all(2 <= d <= 101 or d == 0x66 for d in rest)
    return False


def looks_like_date(raw: bytes) -> bool:
    """Cheap structural test for the 7-byte DATE layout."""
    if len(raw) != 7:
        return False
    return (119 <= raw[0] <= 220 and 100 <= raw[1] <= 228
            and 1 <= raw[2] <= 12 and 1 <= raw[3] <= 31
            and 1 <= raw[4] <= 24 and 1 <= raw[5] <= 60 and 1 <= raw[6] <= 60)


def looks_like_text(raw: bytes) -> bool:
    if not raw:
        return False
    for b in raw:
        if not (b in (0x09, 0x0A, 0x0D) or 0x20 <= b or b == 0x00):
            return False
    return any(b != 0x00 for b in raw)


def decode_ntext(raw: bytes, ncharset: str) -> str:
    """Decode NCHAR / NVARCHAR2 with the *national* character set.

    Oracle keeps NCHAR data in NLS_NCHAR_CHARACTERSET, which is independent
    of NLS_CHARACTERSET: a ZHS16GBK database normally stores NCHAR as
    AL16UTF16.  Using ``CHARSET=`` on those columns yields plausible-looking
    garbage, so the national codec is a separate, explicit option.
    """
    if not raw:
        return ""
    return raw.decode(ncharset, "replace")


def decode_text(raw: bytes, charset: Optional[str] = None) -> str:
    """Decode Oracle VARCHAR2/CHAR text.

    ``charset`` forces one codec (no auto-detection) - this is what the
    operator picks after inspecting a preview.  Without it, real 11g
    Chinese installs (ZHS16GBK) would otherwise decode as U+FFFD: try
    UTF-8 strict, then GBK strict, then a replace-decode so salvage never
    crashes on a torn column.
    """
    if not raw:
        return ""
    if charset:
        return raw.decode(charset, "replace")
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        pass
    try:
        return raw.decode("gbk")
    except UnicodeDecodeError:
        pass
    return raw.decode("utf-8", "replace")


def decode_column_value(raw: Optional[bytes], type_code: int = 0,
                        endian: str = ">", charset: Optional[str] = None,
                        blob_limit: int = 0,
                        ncharset: Optional[str] = None,
                        lob_resolver=None) -> str:
    """Render a raw column value as a display string.

    type_code 0 selects auto-detection (NUMBER / DATE / TIMESTAMP / text / hex).
    ``charset`` forces the database text codec; ``ncharset`` forces the
    *national* codec used by NCHAR/NVARCHAR2; ``blob_limit`` truncates BLOB hex.
    ``lob_resolver`` (a ``recovery.outrow_lob.LobResolver``) enables real
    out-of-row BASICFILE CLOB/BLOB reassembly; without it a 20-byte locator
    stays hex instead of being guessed.

    When a layout contains N-columns but no ``ncharset`` was supplied we keep
    the historical behaviour (database charset) instead of guessing - the
    layout resolver emits an explicit warning in that case.

    Auto-detection deliberately does NOT guess BINARY_FLOAT/BINARY_DOUBLE or
    INTERVAL: their fixed 4/8/5/11-byte shapes are indistinguishable from
    RAW, so those types require an explicit ``DDL=`` or ``TYPES=`` layout.
    """
    if raw is None:
        return ""
    if not raw:
        return ""                      # explicit NULL (zero-length column)
    if type_code == TYPE_NUMBER:
        return decode_oracle_number_str(raw)
    if type_code in (TYPE_NCHAR, TYPE_NVARCHAR2):
        return decode_ntext(raw, ncharset) if ncharset \
            else decode_text(raw, charset)
    if type_code in (TYPE_VARCHAR2, TYPE_CHAR):
        return decode_text(raw, charset)
    if type_code == TYPE_DATE:
        return decode_oracle_date(raw)
    # Oracle internal scalars are network-order regardless of the platform /
    # datafile-header byte order; only the LOB length prefix uses the
    # caller-supplied endian.  decode_oracle_timestamp() keeps its own endian
    # argument for explicitly byte-swapped images, but a column read must not
    # inherit the file header's byte order.
    if type_code in (TYPE_TIMESTAMP, TYPE_TIMESTAMP_TZ, TYPE_TIMESTAMP_LTZ):
        return decode_oracle_timestamp(raw, ">")
    if type_code == TYPE_BINARY_FLOAT:
        return decode_binary_float(raw, ">")
    if type_code == TYPE_BINARY_DOUBLE:
        return decode_binary_double(raw, ">")
    if type_code == TYPE_INTERVAL_YM:
        return decode_interval_ym(raw, ">")
    if type_code == TYPE_INTERVAL_DS:
        return decode_interval_ds(raw, ">")
    if type_code in (TYPE_CLOB, TYPE_BLOB):
        if lob_resolver is not None:
            out = decode_outrow_lob(raw, type_code, lob_resolver,
                                    blob_limit, ncharset)
            if out is not None:
                return out
        return decode_inline_lob(raw, type_code, endian, charset, blob_limit)
    if type_code in (TYPE_RAW, TYPE_LONG_RAW, TYPE_LONG):
        return "0x" + raw.hex()
    # ---- auto-detect
    if looks_like_number(raw):
        return decode_oracle_number_str(raw)
    if looks_like_date(raw):
        return decode_oracle_date(raw)
    if len(raw) in (8, 9, 10, 11) and looks_like_date(raw[:7]):
        return decode_oracle_timestamp(raw, ">")
    if looks_like_text(raw):
        return decode_text(raw, charset)
    return "0x" + raw.hex()


def ext_rowid(dataobj: int, rfile: int, block: int, slot: int) -> str:
    """18-char extended rowid: OOOOOOFFFBBBBBBRRR (Oracle base64)."""
    def enc(v: int, n: int) -> str:
        return "".join(_ROWID_ALPHABET[(v >> (6 * i)) & 0x3F]
                       for i in range(n - 1, -1, -1))
    return (enc(dataobj & 0xFFFFFFFF, 6) + enc(rfile & 0x3FF, 3)
            + enc(block & 0xFFFFFFFF, 6) + enc(slot & 0xFFFF, 3))


# ---------------------------------------------------------------------------
# block parsing
# ---------------------------------------------------------------------------
class RowPiece:
    """One row piece (a full single-piece row is one piece)."""

    __slots__ = ("slot", "offset", "length", "fb", "lb", "cc", "cols",
                 "corrupt", "trailing_nulls", "nrid", "nrid_rfile", "cki", "is_key")

    def __init__(self) -> None:
        self.slot = 0
        self.offset = 0
        self.length = 0
        self.fb = 0
        self.lb = 0
        self.cc = 0
        self.cols: List[Optional[bytes]] = []
        self.corrupt = False
        self.trailing_nulls = False
        self.nrid = None          # (block, slot) of the next row piece
        self.nrid_rfile = None    # relative file number carried by the NRID
        self.cki = None           # cluster key instance (cluster data rows)
        self.is_key = False       # cluster key row (tab 0, K bit)

    @property
    def deleted(self) -> bool:
        return bool(self.fb & ROW_FLAG_DELETED)

    @property
    def head(self) -> bool:
        return bool(self.fb & ROW_FLAG_HEAD)

    @property
    def first(self) -> bool:
        return bool(self.fb & ROW_FLAG_FIRST)

    @property
    def last(self) -> bool:
        return bool(self.fb & ROW_FLAG_LAST)

    @property
    def cont_prev(self) -> bool:
        return bool(self.fb & ROW_FLAG_CONT_PREV)

    @property
    def cont_next(self) -> bool:
        return bool(self.fb & ROW_FLAG_CONT_NEXT)

    def flags_str(self) -> str:
        # logical dump order (e.g. "--H-FL--"): K C H D F L P N
        names = ((ROW_FLAG_CLUSTER_KEY, "K"), (ROW_FLAG_CLUSTERED, "C"),
                 (ROW_FLAG_HEAD, "H"), (ROW_FLAG_DELETED, "D"),
                 (ROW_FLAG_FIRST, "F"), (ROW_FLAG_LAST, "L"),
                 (ROW_FLAG_CONT_PREV, "P"), (ROW_FLAG_CONT_NEXT, "N"))
        return "-".join(ch for bit, ch in names if self.fb & bit) or "-"


class TableDataBlock:
    """Parsed transactional table data block (type 0x02 or 0x06, both are
    'trans data'; 0x06 is the common format since Oracle8)."""

    def __init__(self, data: bytes, block_size: int, endian: str = ">"):
        self.data = data
        self.block_size = int(block_size)
        self.endian = endian if endian in ("<", ">") else ">"
        self.valid = False
        self.reason = ""
        self.rdba = 0
        self.block_no = 0
        self.typ = 0                 # ktbbh type (1 = transactional)
        self.flags = 0               # ktbbh flags (0x01 = extended header)
        self.sid = 0                 # seg/obj (data object id)
        self.itc = 0                 # ITL slot count
        self.itl_off = 0             # first ITL entry offset (0 = unknown)
        self.ktbdb_off = 0           # ktbdb offset (0 = unknown)
        self.kdbh_off = 0            # real kdbh data-header offset (0 = legacy)
        self.rowdir_off = 0          # row directory start (0 = unknown)
        self.fsbo = 0                # header size (free space begin)
        self.fseo = 0                # free space end
        self.ntab = 0
        self.tables: List[dict] = []  # per table: {nrow, frre, offsets: [int]}
        self.rows: List[RowPiece] = []
        self.key_map: Dict[int, List[Optional[bytes]]] = {}
        if len(data) >= C.KCBH_SIZE and block_size > 0:
            self.parse()

    # ------------------------------------------------------------------ parse
    def _u8(self, off: int) -> int:
        return self.data[off]

    def _u16(self, off: int) -> int:
        return struct.unpack_from(self.endian + "H", self.data, off)[0]

    def _u32(self, off: int) -> int:
        return struct.unpack_from(self.endian + "I", self.data, off)[0]

    @property
    def scn(self) -> int:
        """Block SCN from the kcbh header (bas @8, wrap @12)."""
        try:
            return (self._u16(12) << 32) | self._u32(8)
        except struct.error:
            return 0

    def parse(self) -> None:
        try:
            from core.oracle import OracleBlock
            ob = OracleBlock(self.data, self.block_size, self.endian)
        except C.ObfError as e:
            self.reason = str(e)
            return
        self.rdba = ob.rdba
        self.block_no = ob.rdba & 0x3FFFFF
        if ob.type not in (0x02, 0x06):
            self.reason = "not a table block (type=0x%02x)" % ob.type
            return
        self.typ = self._u8(20)
        if self.typ != 1:
            self.reason = "not transactional (ktbbhtyp=%d)" % self.typ
            return
        self.flags = self._u8(21)

        # 1) real Oracle layout: the kdbh (data header) follows the ktbbh/ITL
        #    area and is found by scanning for a self-consistent header
        #    (see _try_real_kdbh).  Tried first because it is the only layout
        #    that occurs on real datafiles.
        if self._try_real_kdbh_scan():
            self.valid = True
            return

        # 2) legacy synthetic layout (seg/obj width x ktbbh-extension size)
        if self.flags & 0x01:
            ext_sizes = (11, 13)
        else:
            ext_sizes = (0,)
        for sid_size in (4, 2):
            itc_off = 22 + sid_size
            itc = self._u16(itc_off)
            if itc > 255:
                continue
            base = itc_off + 2 + 24 * itc
            for ext in ext_sizes:
                if self._try_layout(base + ext, sid_size, itc):
                    self.valid = True
                    self.kdbh_off = 0
                    return
        self.reason = "no consistent header layout found"

    # ------------------------------------------------------- real kdbh layout
    def _try_real_kdbh_scan(self) -> bool:
        """Locate and validate a real Oracle kdbh data header.

        Byte-calibrated against an 11.2.0.4 block dump:

            kdbh (14 bytes, at block offset c):
              +0  kdbhflag
              +1  kdbhntab   (number of tables, usually 1)
              +2  kdbhnrow   (u16 total row count)
              +4  kdbhfrre   (s16 first free row, -1 when none)
              +6  kdbhfsbo   (u16 free space begin, relative to c)
              +8  kdbhfseo   (u16 free space end,   relative to c)
              +10 kdbhavsp   (u16)
              +12 kdbhtosp   (u16)
              +14 kdbt[ntab] 4 bytes each: nrow(u16), offs(u16)
              then the row directory: nrow * u16, relative to c

        The row directory must end exactly at c+fsbo, which gives the strong
        invariant  fsbo == 14 + 4*ntab + 2*nrow  used as a cheap pre-filter.
        """
        # Only a *real* Oracle data block has a genuine kcbh at offset 0, and
        # its frmt byte (offset 1) is one of {0x62,0x82,0xA2,0xC2,0xE2} for
        # 2K..32K blocks.  Legacy/synthetic fixtures use a different signature
        # (e.g. frmt 0x02) and must take the legacy layout path, otherwise the
        # kdbh scan produces false positives on their row directory.
        if C.block_size_from_frmt(self.data[1]) == 0:
            return False
        limit = min(len(self.data) - 14, self.block_size // 2, 1024)
        for c in range(24, limit):
            ntab = self._u8(c + 1)
            # cluster blocks keep one kdbt entry per cluster key present in
            # the block - a dense C_OBJ# block easily holds 50+ keys, so the
            # old ntab<=16 cap rejected every such block wholesale
            if not (1 <= ntab <= 255):
                continue
            nrow = self._u16(c + 2)
            if nrow == 0 or nrow > self.block_size // 4:
                continue
            fsbo = self._u16(c + 6)
            if fsbo != 14 + 4 * ntab + 2 * nrow:
                continue
            if self._try_real_kdbh(c, ntab, nrow, fsbo):
                return True
        return False

    def _try_real_kdbh(self, c: int, ntab: int, nrow: int, fsbo: int) -> bool:
        """Validate one candidate kdbh position; commit the layout on success."""
        fseo = self._u16(c + 8)
        if not (0 < fsbo <= fseo):
            return False
        if c + fseo > self.block_size - 4:
            return False
        try:
            frre = struct.unpack_from(self.endian + "h", self.data, c + 4)[0]
        except struct.error:
            return False
        if frre < -1 or frre >= nrow:
            return False

        off = c + 14
        tables: List[dict] = []
        total = 0
        for _ in range(ntab):
            if off + 4 > len(self.data):
                return False
            # kdbt = { kdbtoffs (u16), kdbtnrow (u16) } - offs comes FIRST,
            # as confirmed by "0xe:pti[0] nrow=14 offs=0" in a real block dump
            toffs = self._u16(off)
            tnrow = self._u16(off + 2)
            off += 4
            if tnrow > self.block_size // 4:
                return False
            if toffs > nrow:
                return False
            tables.append({"nrow": tnrow, "frre": frre, "offsets": []})
            total += tnrow
        if total != nrow:
            return False

        for t in tables:
            for _i in range(t["nrow"]):
                if off + 2 > len(self.data):
                    return False
                rel = self._u16(off)
                off += 2
                # rows live between fseo and the tailchk, all relative to c.
                # A slot outside that range has been freed and its directory
                # entry reused by Oracle's free-slot chain, so it no longer
                # points at a row.  Skipping such a slot keeps the live rows
                # of a dense block (E2E: 8K block with 190 live rows + 15
                # freed slots decoded as 0 rows when the whole block was
                # rejected).
                if fseo <= rel <= self.block_size - 4 - c:
                    t["offsets"].append(rel + c)  # store absolute offset
                else:
                    t["offsets"].append(None)
        if off != c + fsbo:
            return False

        self.sid = self._u32(24)                  # ktbbh sid: seg/obj @24
        self.itc = 0
        self.itl_off = 44
        self.ktbdb_off = c
        self.kdbh_off = c
        self.rowdir_off = c + 14 + 4 * ntab
        self.fsbo = c + fsbo
        self.fseo = c + fseo
        self.ntab = ntab
        self.tables = tables
        self._parse_rows()
        if not self.rows:
            return False
        return True

    def _try_layout(self, c: int, sid_size: int, itc: int) -> bool:
        """Validate one candidate header layout against fsbo + row offsets."""
        if c + 10 > len(self.data):
            return False
        sid = self._u32(22) if sid_size == 4 else self._u16(22)
        ktbdb_typ = self._u8(c + 1)
        if ktbdb_typ != 1:             # 1 = table data
            return False
        fsbo = self._u16(c + 2)
        fseo = self._u16(c + 4)
        if not (0 < fsbo < self.block_size and 0 < fseo <= self.block_size
                and fseo >= fsbo):
            return False
        ntab_off = c + 10
        if ntab_off >= len(self.data):
            return False
        ntab = self._u8(ntab_off)
        if not (1 <= ntab <= 16):
            return False
        off = ntab_off + 1
        tables: List[dict] = []
        for _ in range(ntab):
            if off + 4 > len(self.data):
                return False
            nrow = self._u16(off)
            frre = off + 2
            val_frre = self._u16(frre)
            off += 4
            max_rows = self.block_size // 4
            if nrow > max_rows:
                return False
            offsets: List[int] = []
            for i in range(nrow + 1):
                if off + 2 > len(self.data):
                    return False
                offsets.append(self._u16(off))
                off += 2
            tables.append({"nrow": nrow, "frre": val_frre, "offsets": offsets})
        layout_end = off
        if layout_end != fsbo:
            return False               # strict: header must fill up to fsbo
        # row offsets must land inside the data area
        for t in tables:
            for o in t["offsets"][:t["nrow"]]:
                if not (fsbo <= o <= self.block_size - 4):
                    return False
        self.sid = sid
        self.itc = itc
        self.itl_off = 22 + (4 if sid_size == 4 else 2) + 2
        self.ktbdb_off = c
        self.rowdir_off = ntab_off
        self.fsbo = fsbo
        self.fseo = fseo
        self.ntab = ntab
        self.tables = tables
        self._parse_rows()
        return True

    def _parse_rows(self) -> None:
        self.rows = []
        # NOTE: legacy row directories store nrow+1 entries (a trailing
        # sentinel); only the first nrow entries are real rows.  The real
        # Oracle layout stores exactly nrow entries.  Iterating over nrow
        # keeps both layouts correct and ignores the sentinel.
        # Row boundaries: a real kdrh carries no length prefix, so a row ends
        # at the next directory entry in *physical* order.  Plain blocks run
        # ascending or descending, but CLUSTER blocks (ntab > 1) keep one row
        # directory per cluster key and those directories are NOT monotonic -
        # so the neighbour is computed over the merged, sorted offsets of the
        # whole block.  Rows never overlap physically, which makes the sorted
        # neighbour exact for both layouts.  Freed slots carry None (real
        # layout) - they have no row bytes addressable via the directory.
        all_offs = sorted(o for t in self.tables
                          for o in t["offsets"][:t["nrow"]] if o is not None)
        index = {o: i for i, o in enumerate(all_offs)}
        for t in self.tables:
            offs = t["offsets"]
            n = t["nrow"]
            for slot in range(n):
                off = offs[slot]
                if off is None:
                    continue
                end = 0
                if self.kdbh_off:
                    # real kdrh rows carry no length prefix - the sorted
                    # neighbour gives the exact boundary
                    i = index.get(off)
                    end = (all_offs[i + 1] if i is not None
                           and i + 1 < len(all_offs)
                           else self.block_size - 4)
                piece = self._parse_row_piece(off, slot, end)
                piece.slot = slot
                self.rows.append(piece)
        # cluster key values: key rows (tab 0, K bit) are indexed by their
        # slot, which is exactly the cki that clustered data rows reference
        self.key_map = {p.slot: p.cols for p in self.rows if p.is_key}

    @property
    def is_cluster(self) -> bool:
        return any(p.cki is not None or p.is_key for p in self.rows)

    def full_cols(self, row: RowPiece) -> List[Optional[bytes]]:
        """Row columns with the cluster key columns prepended (plain blocks
        return row.cols unchanged)."""
        if row.cki is not None and row.cki in self.key_map:
            return list(self.key_map[row.cki]) + list(row.cols)
        return row.cols

    def _parse_row_piece(self, off: int, slot: int, row_end_hint: int = 0) -> RowPiece:
        p = RowPiece()
        p.offset = off
        p.slot = slot
        try:
            if row_end_hint:
                # real kdrh: [flag][lock][cc] with no length prefix
                fb_off = off
                p.length = row_end_hint - off
            else:
                tl = self._u8(off)
                if tl & 0x80:
                    p.length = ((tl & 0x7F) << 16) | self._u16(off + 1)
                    fb_off = off + 3
                else:
                    p.length = tl
                    fb_off = off + 1
            if p.length <= 0 or off + p.length > self.block_size:
                p.corrupt = True
                return p
            p.fb = self._u8(fb_off)
            p.lb = self._u8(fb_off + 1)
            # column count is always 1 byte (DSI402e: rows with more than
            # 255 columns are stored as multiple row pieces, each with its
            # own 1-byte cc)
            p.cc = self._u8(fb_off + 2)
            col_off = fb_off + 3
            # Cluster blocks (byte-calibrated against an 11.2.0.4 dump of a
            # C_USER# block): a key row (fb & 0x80, lives in kdbt table 0)
            # carries "curc(2) comc(2) pk(6) nk(6)" = 16 extra bytes between
            # cc and the key columns; a clustered data row (fb & 0x40) stores
            # a 1-byte cluster-key-instance (cki) after cc and OMITS the
            # leading cluster-key columns (they come from the key row).
            if p.fb & ROW_FLAG_KEY:
                p.is_key = True
                if col_off + 16 <= off + p.length:
                    col_off += 16
            elif p.fb & ROW_FLAG_CLUSTERED:
                if col_off < off + p.length:
                    p.cki = self._u8(col_off)
                    col_off += 1
            # Chained / multi-piece row: EVERY piece that is not the last data
            # piece carries a 6-byte "nrid" (next piece: BE dba(4) + BE
            # slot(2)) right after the row header and BEFORE the column list.
            # Verified against "alter system dump datafile 8 block 188":
            #   tl: 192 fb: --H-F--- cc: 46
            #   nrid: 0x020000bc.0
            #   col 0: [ 3] c2 0b 2f
            # Without this skip, all columns of chained rows (>255 columns or
            # rows wider than a block) were shifted by 6 bytes -> garbage.
            if row_end_hint and not (p.fb & ROW_FLAG_LAST):
                if col_off + 6 <= off + p.length:
                    dba = int.from_bytes(self.data[col_off:col_off + 4], "big")
                    p.nrid_rfile = dba >> 22
                    p.nrid = (dba & 0x3FFFFF,
                              int.from_bytes(self.data[col_off + 4:col_off + 6],
                                             "big"))
                    col_off += 6
            row_end = off + p.length
            cols: List[Optional[bytes]] = []
            remaining = p.cc
            while remaining > 0 and col_off < row_end:
                ln = self._u8(col_off)
                col_off += 1
                if ln == COLLEN_NULL:
                    # a single NULL column between populated ones; trailing
                    # NULLs are simply not stored
                    cols.append(None)
                    remaining -= 1
                    continue
                if ln == COLLEN_LONG:
                    if col_off + 2 > row_end:
                        p.corrupt = True
                        break
                    ln = self._u16(col_off)
                    col_off += 2
                if col_off + ln > row_end:
                    p.corrupt = True
                    break
                cols.append(self.data[col_off:col_off + ln])
                col_off += ln
                remaining -= 1
            while len(cols) < p.cc:
                cols.append(None)      # trailing nulls
            p.cols = cols
            # migrated/chained row stubs: cc == 0 with a 6-byte nrid
            # (next DBA + row slot) right after the row header (DSI402e)
            if p.cc == 0 and row_end - col_off >= 6:
                p.trailing_nulls = True   # keep the field name meaningful:
                # mark that extra non-column data follows (nrid)
        except (IndexError, struct.error):
            p.corrupt = True
        return p

    # ---------------------------------------------------------------- helpers
    def summary(self) -> str:
        if not self.valid:
            return "block %d: not a parsable table block (%s)" % (
                self.block_no, self.reason)
        return ("block %d: objd=%d itc=%d ntab=%d rows=%d fsbo=0x%X fseo=0x%X"
                % (self.block_no, self.sid, self.itc, self.ntab,
                   sum(t["nrow"] for t in self.tables), self.fsbo, self.fseo))

    def rowid(self, row: RowPiece) -> str:
        rfile = self.rdba >> 22
        block = self.rdba & 0x3FFFFF
        return ext_rowid(self.sid, rfile, block, row.slot)
