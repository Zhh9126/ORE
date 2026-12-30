"""MySQL binary log (v4) reader with ROW image decoding.

Standard library only.  Supported events:

  * FORMAT_DESCRIPTION_EVENT - binlog version, header length, checksum algorithm
  * QUERY_EVENT             - DDL and statements (TRUNCATE / DROP / DELETE ...)
  * TABLE_MAP_EVENT         - column types, metadata and (optionally) names
  * WRITE/UPDATE/DELETE_ROWS_EVENT (v1 + v2) - decoded row images
  * XID_EVENT               - transaction boundary

Why this module exists (recovery semantics):

  DELETE    -> carries a full *before image* of every deleted row, so an
               inverse INSERT can be generated (flashback).
  TRUNCATE  -> pure DDL, one Query event, **no row image at all**.
  DROP      -> pure DDL, one Query event, **no row image at all**.

That asymmetry is the reason TRUNCATE / DROP cannot be flashed back row by
row: they must be recovered either by PITR (backup + binlog replay up to the
DDL, see mysqlrec.pitr) or by salvaging the leftover InnoDB pages (see
mysqlrec.innodb).
"""
from __future__ import annotations

import datetime
import json
import re
import struct
import zlib
from typing import Any, Dict, Iterator, List, Optional, Sequence, Tuple

from core.constants import LOG
from mysqlrec.decoders import (
    decimal_storage_size, decode_datetime2, decode_decimal as _decode_packed_decimal,
    decode_json, decode_text_strict, decode_time2, decode_timestamp2, decode_year,
)

MAGIC = b"\xfebin"

_COMPLETION = re.compile(r"(COMMIT|ROLLBACK)(?: WORK)?(?: AND (NO )?CHAIN)?(?: (NO )?RELEASE)?")


def transaction_completion(statement):
    """Return a transaction verb and whether a new transaction starts."""
    if not statement.isascii():
        return None
    text = " ".join(statement.strip().removesuffix(";").split()).upper()
    marker = _COMPLETION.fullmatch(text)
    if marker is None:
        return None
    chained = " AND CHAIN" in text
    if chained and text.endswith(" RELEASE") and not text.endswith(" NO RELEASE"):
        return None
    return marker.group(1), chained

# ---------------------------------------------------------------------------
# event type codes
# ---------------------------------------------------------------------------
UNKNOWN_EVENT = 0x00
START_EVENT_V3 = 0x01
QUERY_EVENT = 0x02
STOP_EVENT = 0x03
ROTATE_EVENT = 0x04
INTVAR_EVENT = 0x05
LOAD_EVENT = 0x06
RAND_EVENT = 0x0D
USER_VAR_EVENT = 0x0E
FORMAT_DESCRIPTION_EVENT = 0x0F
XID_EVENT = 0x10
TABLE_MAP_EVENT = 0x13
WRITE_ROWS_EVENT_V1 = 0x17
UPDATE_ROWS_EVENT_V1 = 0x18
DELETE_ROWS_EVENT_V1 = 0x19
ROWS_QUERY_EVENT = 0x1D
WRITE_ROWS_EVENT = 0x1E
UPDATE_ROWS_EVENT = 0x1F
DELETE_ROWS_EVENT = 0x20
GTID_LOG_EVENT = 0x21
ANONYMOUS_GTID_LOG_EVENT = 0x22
PREVIOUS_GTIDS_LOG_EVENT = 0x23
TRANSACTION_CONTEXT_EVENT = 0x24
VIEW_CHANGE_EVENT = 0x25
XA_PREPARE_LOG_EVENT = 0x26
PARTIAL_UPDATE_ROWS_EVENT = 0x27
TRANSACTION_PAYLOAD_EVENT = 0x28

EVENT_NAMES: Dict[int, str] = {
    UNKNOWN_EVENT: "Unknown",
    START_EVENT_V3: "Start_v3",
    QUERY_EVENT: "Query",
    STOP_EVENT: "Stop",
    ROTATE_EVENT: "Rotate",
    INTVAR_EVENT: "Intvar",
    LOAD_EVENT: "Load",
    RAND_EVENT: "Rand",
    USER_VAR_EVENT: "User_var",
    FORMAT_DESCRIPTION_EVENT: "Format_desc",
    XID_EVENT: "Xid",
    TABLE_MAP_EVENT: "Table_map",
    WRITE_ROWS_EVENT_V1: "Write_rows_v1",
    UPDATE_ROWS_EVENT_V1: "Update_rows_v1",
    DELETE_ROWS_EVENT_V1: "Delete_rows_v1",
    ROWS_QUERY_EVENT: "Rows_query",
    WRITE_ROWS_EVENT: "Write_rows",
    UPDATE_ROWS_EVENT: "Update_rows",
    DELETE_ROWS_EVENT: "Delete_rows",
    GTID_LOG_EVENT: "Gtid",
    ANONYMOUS_GTID_LOG_EVENT: "Anonymous_Gtid",
    PREVIOUS_GTIDS_LOG_EVENT: "Previous_gtids",
    TRANSACTION_CONTEXT_EVENT: "Transaction_context",
    VIEW_CHANGE_EVENT: "View_change",
    XA_PREPARE_LOG_EVENT: "Xa_prepare",
    PARTIAL_UPDATE_ROWS_EVENT: "Partial_update_rows",
    TRANSACTION_PAYLOAD_EVENT: "Transaction_payload",
}

ROW_EVENT_KIND: Dict[int, str] = {
    WRITE_ROWS_EVENT_V1: "insert",
    UPDATE_ROWS_EVENT_V1: "update",
    DELETE_ROWS_EVENT_V1: "delete",
    WRITE_ROWS_EVENT: "insert",
    UPDATE_ROWS_EVENT: "update",
    DELETE_ROWS_EVENT: "delete",
    PARTIAL_UPDATE_ROWS_EVENT: "update",
}

# ---------------------------------------------------------------------------
# column types
# ---------------------------------------------------------------------------
TYPE_DECIMAL = 0
TYPE_TINY = 1
TYPE_SHORT = 2
TYPE_LONG = 3
TYPE_FLOAT = 4
TYPE_DOUBLE = 5
TYPE_NULL = 6
TYPE_TIMESTAMP = 7
TYPE_LONGLONG = 8
TYPE_INT24 = 9
TYPE_DATE = 10
TYPE_TIME = 11
TYPE_DATETIME = 12
TYPE_YEAR = 13
TYPE_NEWDATE = 14
TYPE_VARCHAR = 15
TYPE_BIT = 16
TYPE_TIMESTAMP2 = 17
TYPE_DATETIME2 = 18
TYPE_TIME2 = 19
TYPE_NEWDECIMAL = 246
TYPE_JSON = 245
TYPE_ENUM = 247
TYPE_SET = 248
TYPE_TINY_BLOB = 249
TYPE_MEDIUM_BLOB = 250
TYPE_LONG_BLOB = 251
TYPE_BLOB = 252
TYPE_VAR_STRING = 253
TYPE_STRING = 254
TYPE_GEOMETRY = 255

class JsonText(str):
    """A JSON column value as JSON text (already serialised).

    Keeping the text form means a scalar document such as ``"str"`` is still
    written back as ``'"str"'`` - a bare Python str would be embedded as
    ``'str'`` and MySQL would reject it as invalid JSON.
    """


# number of metadata bytes stored per column in the TABLE_MAP event
META_SIZE: Dict[int, int] = {
    TYPE_DECIMAL: 2,
    TYPE_FLOAT: 1,
    TYPE_DOUBLE: 1,
    TYPE_VARCHAR: 2,
    TYPE_BIT: 2,
    TYPE_TIMESTAMP2: 1,
    TYPE_DATETIME2: 1,
    TYPE_TIME2: 1,
    TYPE_NEWDECIMAL: 2,
    TYPE_JSON: 1,
    TYPE_ENUM: 2,
    TYPE_SET: 2,
    TYPE_TINY_BLOB: 1,
    TYPE_MEDIUM_BLOB: 1,
    TYPE_LONG_BLOB: 1,
    TYPE_BLOB: 1,
    TYPE_VAR_STRING: 2,
    TYPE_STRING: 2,
    TYPE_GEOMETRY: 1,
}

DATETIMEF_INT_OFS = 0x8000000000
TIMEF_INT_OFS = 0x800000
_EPOCH = datetime.datetime(1970, 1, 1)
_INTEGER_BYTES = {TYPE_TINY: 1, TYPE_SHORT: 2, TYPE_INT24: 3,
                  TYPE_LONG: 4, TYPE_LONGLONG: 8}
_SIGNEDNESS_TYPES = {*_INTEGER_BYTES, TYPE_YEAR, TYPE_FLOAT, TYPE_DOUBLE,
                     TYPE_DECIMAL, TYPE_NEWDECIMAL}


class BinlogError(Exception):
    """Raised when the binlog cannot be parsed."""


# ---------------------------------------------------------------------------
# small binary helpers
# ---------------------------------------------------------------------------
def _u16(buf: bytes, pos: int = 0) -> int:
    return struct.unpack_from("<H", buf, pos)[0]


def _u24(buf: bytes, pos: int = 0) -> int:
    return buf[pos] | (buf[pos + 1] << 8) | (buf[pos + 2] << 16)


def _u32(buf: bytes, pos: int = 0) -> int:
    return struct.unpack_from("<I", buf, pos)[0]


def _u48(buf: bytes, pos: int = 0) -> int:
    """6-byte little-endian unsigned (table_id)."""
    return struct.unpack_from("<Q", buf[pos:pos + 6] + b"\x00\x00", 0)[0]


def _read_lenenc(buf: bytes, pos: int) -> Tuple[Optional[int], int]:
    """MySQL length-encoded integer.  0xFB means SQL NULL."""
    if pos >= len(buf):
        raise BinlogError("truncated length-encoded integer")
    first = buf[pos]
    pos += 1
    if first < 0xFB:
        return first, pos
    if first == 0xFB:
        return None, pos
    if first == 0xFC:
        return _u16(buf, pos), pos + 2
    if first == 0xFD:
        return _u24(buf, pos), pos + 3
    if first == 0xFE:
        return struct.unpack_from("<Q", buf, pos)[0], pos + 8
    raise BinlogError("invalid length-encoded integer prefix 0x%02x" % first)


def _bitmap(buf: bytes, nbits: int) -> List[bool]:
    return [bool(buf[i // 8] & (1 << (i % 8))) for i in range(nbits)]


# ---------------------------------------------------------------------------
# packed temporal / decimal decoding
# ---------------------------------------------------------------------------
def _unpack_date(v: int) -> datetime.date | str:
    day = v & 31
    month = (v >> 5) & 15
    year = v >> 9
    if year > 9999 or month > 12:
        raise BinlogError("invalid legacy DATE fields")
    try:
        return datetime.date(year, month, day)
    except ValueError:
        # SQL mode can permit zero components and non-calendar combinations.
        return "%04d-%02d-%02d" % (year, month, day)


def _unpack_time(v: int) -> str:
    neg = "-" if v < 0 else ""
    v = abs(v)
    return "%s%02d:%02d:%02d" % (neg, v // 10000, (v // 100) % 100, v % 100)


def _unpack_datetime(v: int) -> str:
    datepart, timepart = divmod(v, 1000000)
    year, monthday = divmod(datepart, 10000)
    month, day = divmod(monthday, 100)
    hour, minsec = divmod(timepart, 10000)
    minute, second = divmod(minsec, 100)
    if year > 9999 or month > 12 or day > 31 or hour > 23 or minute > 59 or second > 59:
        raise BinlogError("invalid legacy DATETIME fields")
    return "%04d-%02d-%02d %02d:%02d:%02d" % (year, month, day, hour, minute, second)


_TEMPORAL2 = {
    TYPE_TIMESTAMP2: (4, decode_timestamp2),
    TYPE_DATETIME2: (5, decode_datetime2),
    TYPE_TIME2: (3, decode_time2),
}


def _decode_temporal2(ctype, meta, buf, pos):
    fsp = meta[0] if meta else 0
    width, decoder = _TEMPORAL2[ctype]
    end = pos + width + (fsp + 1) // 2
    try:
        value = decoder(buf[pos:end], fsp, strict=True)
    except (OSError, ValueError) as exc:
        raise BinlogError(str(exc)) from exc
    if value is None:
        raise BinlogError("invalid packed temporal value")
    return value, end


def decode_decimal(raw: bytes, precision: int, scale: int) -> str:
    """Decode a MySQL binary (packed) DECIMAL value - public entry point."""
    return _decimal(raw, precision, scale)


_DIG2BYTES = (0, 1, 1, 2, 2, 3, 3, 4, 4, 4)


def _decimal(raw: bytes, precision: int, scale: int) -> str:
    intg0, intg0x = divmod(precision - scale, 9)
    frac0, frac0x = divmod(scale, 9)
    sign = "" if (raw[0] & 0x80) else "-"
    pos = 0

    def chunk(nb: int, first: bool) -> int:
        nonlocal pos
        v = int.from_bytes(raw[pos:pos + nb], "big")
        if first:
            # the top bit of the first byte is the *inverted* sign flag
            v &= (1 << (8 * nb - 1)) - 1
        pos += nb
        return v

    digits = ""
    if intg0x:
        digits += str(chunk(_DIG2BYTES[intg0x], pos == 0)).zfill(intg0x)
    for _ in range(intg0):
        digits += str(chunk(4, pos == 0)).zfill(9)
    fdig = ""
    for _ in range(frac0):
        fdig += str(chunk(4, pos == 0)).zfill(9)
    if frac0x:
        fdig += str(chunk(_DIG2BYTES[frac0x], pos == 0)).zfill(frac0x)
    digits = digits.lstrip("0") or "0"
    if fdig:
        digits += "." + fdig
    return sign + digits


# ---------------------------------------------------------------------------
# value decoder
# ---------------------------------------------------------------------------
def decode_value(ctype: int, meta: bytes, buf: bytes, pos: int,
                 charset: str = "utf-8", *, unsigned: bool = False) -> Tuple[Any, int]:
    """Decode one column value.  Returns (value, new_pos).

    Unknown types raise rather than guessing their width. The reader uses
    the requested CHARSET when per-column decoding metadata is unavailable.
    """
    n = len(buf)
    if ctype in _INTEGER_BYTES:
        end = pos + _INTEGER_BYTES[ctype]
        return int.from_bytes(buf[pos:end], "little", signed=not unsigned), end
    if ctype == TYPE_FLOAT:
        return struct.unpack_from("<f", buf, pos)[0], pos + 4
    if ctype == TYPE_DOUBLE:
        return struct.unpack_from("<d", buf, pos)[0], pos + 8
    if ctype == TYPE_TIMESTAMP:
        v = _u32(buf, pos)
        if not v:
            return "0000-00-00 00:00:00", pos + 4
        if v > 0x7fffffff:
            raise BinlogError("legacy TIMESTAMP outside MySQL range")
        try:
            # The binlog stores UTC seconds while the server displays
            # TIMESTAMP in the session timezone: formatting the epoch as UTC
            # shifted every restored TIMESTAMP by the UTC offset (regression
            # seen as 2019-12-31 16:00:01 for a stored 2020-01-01 00:00:01).
            return datetime.datetime.fromtimestamp(v).strftime(
                "%Y-%m-%d %H:%M:%S"), pos + 4
        except (OverflowError, ValueError, OSError) as exc:
            raise BinlogError("invalid legacy TIMESTAMP value") from exc
    if ctype == TYPE_YEAR:
        return decode_year(buf[pos:pos+1]), pos + 1
    if ctype == TYPE_DATE:
        return _unpack_date(_u24(buf, pos)), pos + 3
    if ctype == TYPE_TIME:
        end = pos + 3
        v = int.from_bytes(buf[pos:end], "little", signed=True)
        hours, rest = divmod(abs(v), 10000)
        minutes, seconds = divmod(rest, 100)
        if end > n or hours > 838 or minutes > 59 or seconds > 59:
            raise BinlogError("invalid legacy TIME value")
        return _unpack_time(v), end
    if ctype == TYPE_DATETIME:
        return _unpack_datetime(struct.unpack_from("<Q", buf, pos)[0]), pos + 8
    if ctype in _TEMPORAL2:
        return _decode_temporal2(ctype, meta, buf, pos)
    if ctype == TYPE_NEWDECIMAL:
        if len(meta) != 2:
            raise BinlogError("invalid DECIMAL layout")
        precision, scale = meta
        if not 1 <= precision <= 65 or scale > min(precision, 30):
            raise BinlogError("invalid DECIMAL layout")
        end = pos + decimal_storage_size(precision, scale)
        try:
            return _decode_packed_decimal(buf[pos:end], precision, scale, strict=True), end
        except ValueError as exc:
            raise BinlogError(str(exc)) from exc
    if ctype == TYPE_JSON:
        nbytes = meta[0] if meta else 4
        start = pos + nbytes
        if not 1 <= nbytes <= 4 or start > n:
            raise BinlogError("invalid JSON length prefix")
        end = start + int.from_bytes(buf[pos:start], "little")
        if end > n:
            raise BinlogError("truncated binary JSON")
        try:
            value = decode_json(buf[start:end], strict=True, allow_opaque=False)
        except ValueError as exc:
            raise BinlogError(str(exc)) from exc
        return JsonText(json.dumps(value, ensure_ascii=False, separators=(",", ":"))), end
    if ctype in (TYPE_VARCHAR, TYPE_VAR_STRING):
        maxlen = _u16(meta) if len(meta) >= 2 else 255
        nbytes = 2 if maxlen > 255 else 1
        start = pos + nbytes
        if start > n:
            raise BinlogError("truncated VARCHAR length prefix")
        length = int.from_bytes(buf[pos:start], "little")
        end = start + length
        if length > maxlen or end > n:
            raise BinlogError("invalid VARCHAR payload length")
        return _as_text(buf[start:end], charset), end
    if ctype in (TYPE_TINY_BLOB, TYPE_MEDIUM_BLOB, TYPE_LONG_BLOB, TYPE_BLOB,
                 TYPE_GEOMETRY):
        # TABLE_MAP stores the exact length-prefix width. Clamping malformed
        # metadata (0 or >4) changes the row boundary and can decode following
        # columns as part of this value, producing a plausible but wrong row.
        if len(meta) != 1 or meta[0] not in (1, 2, 3, 4):
            raise BinlogError("invalid BLOB/GEOMETRY length-prefix width")
        nbytes = meta[0]
        start = pos + nbytes
        if start > n:
            raise BinlogError("truncated BLOB/GEOMETRY length prefix")
        length = int.from_bytes(buf[pos:start], "little")
        end = start + length
        if end > n:
            raise BinlogError("truncated BLOB/GEOMETRY payload")
        if ctype == TYPE_GEOMETRY:
            return buf[start:end], end
        return _as_text(buf[start:end], charset), end
    if ctype == TYPE_STRING:
        # metadata = (real type, packed length).  ENUM/SET are transmitted as
        # STRING with the real type in meta[0] and are *integer indexes* in
        # the row image: replaying the index is what MySQL expects (it maps
        # it back to the member), while reading it as text produced "" / \x02.
        real = meta[0] if len(meta) >= 1 else 0
        if real in (TYPE_ENUM, TYPE_SET):
            if len(meta) != 2:
                raise BinlogError("invalid ENUM/SET storage metadata")
            size = meta[1]
            valid = (1, 2) if real == TYPE_ENUM else tuple(range(1, 9))
            if size not in valid:
                raise BinlogError("invalid %s storage width" %
                                  ("ENUM" if real == TYPE_ENUM else "SET"))
            end = pos + size
            if end > n:
                raise BinlogError("truncated ENUM/SET value")
            return int.from_bytes(buf[pos:end], "little"), end
        # The first metadata byte carries the inverted high bits of the
        # maximum length. Wide CHAR columns have a two-byte row prefix
        # even when a particular value is short.
        maxlen = meta[1] | (((real & 0x30) ^ 0x30) << 4) if len(meta) >= 2 else 255
        nbytes = 2 if maxlen > 255 else 1
        start = pos + nbytes
        if start > n:
            raise BinlogError("truncated CHAR length prefix")
        length = int.from_bytes(buf[pos:start], "little")
        end = start + length
        if length > maxlen or end > n:
            raise BinlogError("invalid CHAR payload length")
        return _as_text(buf[start:end], charset), end
    if ctype in (TYPE_ENUM, TYPE_SET):
        if len(meta) != 2:
            raise BinlogError("invalid ENUM/SET storage metadata")
        size = meta[1]
        valid = (1, 2) if ctype == TYPE_ENUM else tuple(range(1, 9))
        if size not in valid:
            raise BinlogError("invalid %s storage width" %
                              ("ENUM" if ctype == TYPE_ENUM else "SET"))
        end = pos + size
        if end > n:
            raise BinlogError("truncated ENUM/SET value")
        return int.from_bytes(buf[pos:end], "little"), end
    if ctype == TYPE_BIT:
        remainder, whole = meta
        width = whole * 8 + remainder
        if remainder >= 8 or not 1 <= width <= 64:
            raise BinlogError("invalid BIT width")
        end = pos + (width + 7) // 8
        value = int.from_bytes(buf[pos:end], "big")
        if value >= 1 << width:
            raise BinlogError("nonzero BIT padding")
        return value, end
    raise BinlogError("unsupported column type %d" % ctype)


def _as_text(raw: bytes, charset: str = "utf-8") -> Any:
    if charset == "binary":
        return raw
    text = decode_text_strict(raw, charset)
    return raw if text is None else text


# ---------------------------------------------------------------------------
# event container
# ---------------------------------------------------------------------------
# MySQL collation IDs, independent of the connection charset. Preserve
# bytes for binary or unfamiliar collations instead of guessing UTF-8.
_COLLATIONS = {
    8: "latin1", 47: "latin1", 11: "ascii", 28: "gbk", 87: "gbk",
    33: "utf-8", 45: "utf-8", 46: "utf-8", 83: "utf-8", 255: "utf-8",
    54: "utf-16-be", 55: "utf-16-be", 56: "utf-16-le", 63: "binary",
    60: "utf-32-be", 61: "utf-32-be", 224: "utf-8", 246: "utf-8",
}


def _column_metadata(tag, data, kinds, codecs, domains):
    pos = 0

    def number():
        nonlocal pos
        value, pos = _read_lenenc(data, pos)
        if value is None or pos > len(data):
            raise BinlogError("invalid table_map metadata integer")
        return value

    if tag in (2, 3):
        # Indices here count only character columns, excluding ENUM/SET.
        columns = [i for i, k in enumerate(kinds) if k in (
            TYPE_STRING, TYPE_VARCHAR, TYPE_VAR_STRING, TYPE_BLOB,
            TYPE_TINY_BLOB, TYPE_MEDIUM_BLOB, TYPE_LONG_BLOB)]
        if tag == 2:
            default = number()
            ids = [default] * len(columns)
            changed = set()
            while pos < len(data):
                index = number()
                if index >= len(columns) or index in changed:
                    raise BinlogError("invalid table_map charset override")
                changed.add(index)
                ids[index] = number()
        else:
            ids = [number() for _ in columns]
        for col, cid in zip(columns, ids):
            codecs[col] = _COLLATIONS.get(cid, "binary")
    else:
        target = TYPE_SET if tag == 5 else TYPE_ENUM
        for col, kind in enumerate(kinds):
            if kind != target:
                continue
            count = number()
            if not 1 <= count <= (64 if tag == 5 else 65535):
                raise BinlogError("invalid table_map member count")
            for _ in range(count):
                length = number()
                pos += length
                if pos > len(data):
                    raise BinlogError("truncated table_map member")
            domains[col] = (1 << count) - 1 if tag == 5 else count
    if pos != len(data):
        raise BinlogError("table_map optional column count mismatch")


class BinlogEvent:
    """One decoded binlog event."""

    def __init__(self, type_code: int, start_pos: int, end_pos: int,
                 timestamp: int, server_id: int, flags: int):
        self.type_code = type_code
        self.type_name = EVENT_NAMES.get(type_code, "Unknown(0x%02x)" % type_code)
        self.start_pos = start_pos
        self.end_pos = end_pos
        self.timestamp = timestamp
        self.server_id = server_id
        self.flags = flags
        # QUERY_EVENT
        self.schema = ""
        self.statement = ""
        self.query_type = ""      # "ddl" / "dml" / "" (set for Query events)
        # TABLE_MAP_EVENT / ROWS_EVENT
        self.table_id: Optional[int] = None
        self.table = ""           # qualified `schema`.`table`
        self.table_name = ""
        self.columns: List[str] = []
        self.column_types: List[int] = []
        # ROWS_EVENT
        self.kind = ""            # insert / update / delete
        self.rows: List[Tuple[Optional[List[Any]], Optional[List[Any]]]] = []
        # Per-row column-presence bitmaps: needed to reject MINIMAL images
        # that cannot safely reconstruct a complete historical row.
        self.row_presence: List[Tuple[List[bool], List[bool]]] = []
        # XID_EVENT
        self.xid: Optional[int] = None
        self.gtid: Optional[str] = None
        self.integrity_error: Optional[str] = None

    @property
    def when(self) -> str:
        try:
            return (_EPOCH + datetime.timedelta(seconds=self.timestamp)
                    ).strftime("%Y-%m-%d %H:%M:%S")
        except (OverflowError, ValueError):
            return str(self.timestamp)

    def is_row_event(self) -> bool:
        return self.kind in ("insert", "update", "delete")

    def __repr__(self) -> str:                                # pragma: no cover
        return "<BinlogEvent %s %d-%d %s>" % (self.type_name, self.start_pos,
                                              self.end_pos, self.table)


# ---------------------------------------------------------------------------
# reader
# ---------------------------------------------------------------------------
class BinlogReader:
    """Streaming reader for one binlog file."""

    def __init__(self, path: str, charset: str = "utf-8"):
        self.path = str(path)
        self.charset = charset or "utf-8"
        self.fh = None
        self.binlog_version = 4
        self.server_version = ""
        self.header_len = 19
        self.checksum_alg = 0
        self.checksum_len = 0
        self.post_header_len: Dict[int, int] = {}
        self.file_size = 0
        self.framing_error: Optional[str] = None
        self._table_maps: Dict[int, BinlogEvent] = {}

    # ------------------------------------------------------------------ open
    def __enter__(self) -> "BinlogReader":
        return self.open()

    def __exit__(self, *exc) -> None:
        self.close()

    def open(self) -> "BinlogReader":
        try:
            self.fh = open(self.path, "rb")
        except OSError as e:
            raise BinlogError("cannot open binlog %s: %s" % (self.path, e))
        magic = self.fh.read(4)
        if magic != MAGIC:
            self.close()
            raise BinlogError("not a MySQL binlog file (bad magic): %s"
                              % self.path)
        self.file_size = self.fh.seek(0, 2)
        try:
            self._read_fde()
        except (OSError, BinlogError):
            self.close()
            raise
        return self

    def close(self) -> None:
        if self.fh is not None:
            try:
                self.fh.close()
            except OSError:                                   # pragma: no cover
                pass
            self.fh = None

    # ------------------------------------------------------------------- FDE
    def _read_fde(self) -> None:
        self.fh.seek(4)
        hdr = self.fh.read(19)
        if len(hdr) < 19:
            raise BinlogError("binlog too short: %s" % self.path)
        _ts, code, _sid, size, _pos, _flags = struct.unpack("<IBIIIH", hdr)
        if (code != FORMAT_DESCRIPTION_EVENT or not 19+57+20 <= size <= 19+57+100+5
                or size > self.file_size-4):
            raise BinlogError("invalid FORMAT_DESCRIPTION event size: %s" % self.path)
        body = self.fh.read(size - 19)
        if code != FORMAT_DESCRIPTION_EVENT or len(body) < 57 + 20:
            raise BinlogError("first event is not FORMAT_DESCRIPTION: %s"
                              % self.path)
        for cksum in (4, 0):
            raw = body[:len(body) - cksum] if cksum else body
            if len(raw) < 57 + 20:
                continue
            ver = _u16(raw, 0)
            hlen = raw[56]
            if ver == 4 and hlen == 19:
                n_types = len(raw) - 57 - (1 if cksum else 0)
                if not 20 <= n_types <= 100:
                    continue
                self.binlog_version = ver
                self.header_len = hlen
                self.server_version = raw[2:52].split(b"\0")[0].decode(
                    "ascii", "replace")
                alg = raw[57 + n_types] if cksum else 0
                self.checksum_alg = alg
                self.checksum_len = 4 if alg == 1 else 0
                self.post_header_len = {i + 1: raw[57 + i]
                                        for i in range(n_types)}
                break
        else:
            raise BinlogError("cannot decode FORMAT_DESCRIPTION_EVENT")
        LOG.debug("binlog %s: server %s, checksum_len=%d",
                  self.path, self.server_version, self.checksum_len)

    # --------------------------------------------------------------- iterate
    def events(self, start_pos: int = 4, stop_pos: Optional[int] = None
               ) -> Iterator[BinlogEvent]:
        """Yield complete events in [start_pos, stop_pos), ending at EOF by default."""
        if self.fh is None:
            raise BinlogError("reader is not open")
        pos = max(int(start_pos or 4), 4)
        self._table_maps.clear()
        self.framing_error = None
        self.fh.seek(pos)
        while stop_pos is None or pos < stop_pos:
            if stop_pos is not None and stop_pos - pos < self.header_len:
                break
            hdr = self.fh.read(self.header_len)
            if not hdr:
                break
            if len(hdr) != self.header_len:
                self.framing_error = "truncated event header at position %d" % pos
                break
            ts, code, sid, size, _log_pos, flags = struct.unpack(
                "<IBIIIH", hdr[:19])
            if size < self.header_len + self.checksum_len:
                self.framing_error = "invalid event size %d at position %d" % (size, pos)
                break
            if stop_pos is not None and pos + size > stop_pos:
                break
            if size > self.file_size-pos:
                self.framing_error = "truncated event at position %d" % pos
                break
            body = self.fh.read(size - self.header_len)
            if len(body) < size - self.header_len:
                self.framing_error = "truncated event at position %d" % pos
                break
            # The FORMAT_DESCRIPTION_EVENT checksum is computed by the server
            # before the checksum-algorithm byte is appended, so it never
            # matches a plain CRC over the stored bytes - skip it.
            integrity_error = None
            if self.checksum_len and code != FORMAT_DESCRIPTION_EVENT:
                stored = int.from_bytes(body[-self.checksum_len:], "little")
                if (zlib.crc32(hdr + body[:-self.checksum_len]) & 0xFFFFFFFF
                        != stored):
                    integrity_error = "CRC mismatch at position %d" % pos
                    LOG.warning("binlog: %s", integrity_error)
                body = body[:-self.checksum_len]
            ev = BinlogEvent(code, pos, pos + size, ts, sid, flags)
            ev.integrity_error = integrity_error
            try:
                if integrity_error:
                    self._table_maps.clear()
                else:
                    self._decode(ev, body)
            except Exception as e:                            # keep streaming
                # Record the failure on the event as well: a damaged/unknown
                # row event used to vanish with only a stderr warning while
                # the run still reported "rows: N", i.e. silently missing
                # data in the recovery output.
                ev.decode_error = str(e)
                ev.rows = []
                self.decode_errors = getattr(self, "decode_errors", 0) + 1
                LOG.warning("binlog: cannot decode %s at %d: %s",
                            ev.type_name, pos, e)
            if (code in (XID_EVENT, GTID_LOG_EVENT, ANONYMOUS_GTID_LOG_EVENT,
                         STOP_EVENT, ROTATE_EVENT, FORMAT_DESCRIPTION_EVENT)
                    or (code in ROW_EVENT_KIND and len(body) >= 8 and body[6] & 1)):
                # Table IDs identify tables only within a row statement.
                self._table_maps.clear()
            yield ev
            pos += size
            self.fh.seek(pos)
        if self.framing_error:
            self._table_maps.clear()
            ev = BinlogEvent(UNKNOWN_EVENT, pos, pos+len(hdr), 0, 0, 0)
            ev.integrity_error = self.framing_error
            LOG.warning("binlog: %s", self.framing_error)
            yield ev

    # ---------------------------------------------------------------- decode
    def _decode(self, ev: BinlogEvent, body: bytes) -> None:
        code = ev.type_code
        if code == QUERY_EVENT:
            self._decode_query(ev, body)
        elif code == TABLE_MAP_EVENT:
            self._decode_table_map(ev, body)
        elif code in ROW_EVENT_KIND:
            self._decode_rows(ev, body)
        elif code == XID_EVENT:
            if len(body) != 8:
                raise BinlogError("invalid XID event size")
            ev.xid = struct.unpack_from("<Q", body, 0)[0]
        elif code in (GTID_LOG_EVENT, ANONYMOUS_GTID_LOG_EVENT):
            # GTID event: commit flag, SID (16 bytes), GNO (8 bytes).
            if len(body) < 25:
                raise BinlogError("truncated GTID transaction marker")
            if code == GTID_LOG_EVENT:
                sid = body[1:17].hex()
                gno = struct.unpack_from("<Q", body, 17)[0]
                if not 0 < gno < 2**63:
                    raise BinlogError("invalid GTID sequence number")
                ev.gtid = "%s:%d" % (sid, gno)

    def _decode_query(self, ev: BinlogEvent, body: bytes) -> None:
        # post-header: slave_proxy_id(4) exec_time(4) schema_len(1)
        #              error_code(2) status_vars_len(2)
        if len(body) < 13:
            raise BinlogError("truncated query header")
        schema_len = body[8]
        status_len = _u16(body, 11)
        pos = 13 + status_len
        stop = pos + schema_len
        if stop >= len(body) or body[stop] != 0:
            raise BinlogError("invalid query schema terminator")
        schema = decode_text_strict(body[pos:stop], self.charset)
        statement = decode_text_strict(body[stop+1:], self.charset)
        if schema is None or statement is None or "\x00" in schema or "\x00" in statement:
            raise BinlogError("invalid query text")
        ev.schema = schema
        ev.statement = statement
        ev.query_type = "ddl" if _looks_like_ddl(ev.statement) else "dml"
        boundary = " ".join(statement.rstrip().rstrip(";").upper().split())
        if boundary in ("BEGIN", "BEGIN WORK", "START TRANSACTION") or transaction_completion(statement):
            self._table_maps.clear()

    def _decode_table_map(self, ev: BinlogEvent, body: bytes) -> None:
        ev.table_id = _u48(body, 0)
        self._table_maps.pop(ev.table_id, None)
        if ev.integrity_error:
            return
        pos = 8                       # table_id(6) + flags(2)
        def identifier(offset):
            if offset >= len(body):
                raise BinlogError("missing table_map identifier")
            end = offset + 1 + body[offset]
            if end >= len(body) or body[end] != 0:
                raise BinlogError("truncated table_map identifier")
            name = decode_text_strict(body[offset+1:end], self.charset)
            if not name or "\x00" in name:
                raise BinlogError("invalid table_map identifier")
            return name, end + 1

        schema, pos = identifier(pos)
        table, pos = identifier(pos)
        ncol, pos = _read_lenenc(body, pos)
        if not ncol or pos + ncol > len(body):
            raise BinlogError("invalid table_map column count")
        types = list(body[pos:pos + ncol]); pos += ncol
        mlen, pos = _read_lenenc(body, pos)
        if mlen is None or pos + mlen + (ncol + 7) // 8 > len(body):
            raise BinlogError("truncated table_map metadata")
        meta_blob = body[pos:pos + mlen]
        pos += mlen + (ncol + 7) // 8            # skip null bitmap
        metas = self._split_metadata(types, meta_blob)
        ev.schema = schema
        ev.table_name = table
        ev.table = "`%s`.`%s`" % (schema.replace("`", "``"), table.replace("`", "``"))
        ev.column_types = types
        kinds = [m[0] if t == TYPE_STRING and m[0] in (TYPE_SET, TYPE_ENUM) else t
                 for t, m in zip(types, metas)]
        ev._codecs, ev._domains = {}, {}
        ev.columns, ev._unsigned = self._optional_metadata(
            body, pos, kinds, ev._codecs, ev._domains)
        ev._meta = metas                                      # type: ignore
        self._table_maps[ev.table_id] = ev

    @staticmethod
    def _split_metadata(types: Sequence[int], blob: bytes) -> List[bytes]:
        """Cut the packed metadata blob into one slice per column."""
        out: List[bytes] = []
        pos = 0
        for t in types:
            n = META_SIZE.get(t, 0)
            out.append(blob[pos:pos + n])
            pos += n
        if pos != len(blob):
            raise BinlogError("table_map column metadata width mismatch")
        return out

    def _optional_metadata(self, body: bytes, pos: int, types: Sequence[int],
                           codecs, domains) -> Tuple[List[str], set[int]]:
        names: List[str] = []
        unsigned: set[int] = set()
        seen = set()
        while pos < len(body):
            ftype = body[pos]
            flen, pos = _read_lenenc(body, pos + 1)
            if flen is None or pos + flen > len(body):
                raise BinlogError("truncated optional table_map metadata")
            data = body[pos:pos + flen]
            pos += flen
            if ftype in (2, 3) and seen.intersection((2, 3)):
                raise BinlogError("conflicting table_map charset metadata")
            if ftype in (1, 4, 5, 6) and ftype in seen:
                raise BinlogError("duplicate optional table_map metadata")
            seen.add(ftype)
            if ftype == 1:                         # SIGNEDNESS, MSB first
                columns = [i for i, kind in enumerate(types) if kind in _SIGNEDNESS_TYPES]
                if len(data) != (len(columns) + 7) // 8:
                    raise BinlogError("invalid table_map signedness bitmap")
                unsigned = {col for i, col in enumerate(columns)
                            if data[i // 8] & (0x80 >> (i % 8))}
            elif ftype in (2, 3, 5, 6):
                _column_metadata(ftype, data, types, codecs, domains)
            elif ftype == 4:                       # COLUMN_NAME
                p = 0
                while p < len(data):
                    slen, p = _read_lenenc(data, p)
                    if not slen or p + slen > len(data):
                        raise BinlogError("invalid table_map column name")
                    name = decode_text_strict(data[p:p + slen], self.charset)
                    if name is None:
                        raise BinlogError("cannot decode table_map column name")
                    names.append(name)
                    p += slen
                if len(names) != len(types):
                    raise BinlogError("table_map column name count mismatch")
        return names, unsigned

    def _decode_rows(self, ev: BinlogEvent, body: bytes) -> None:
        ev.kind = ROW_EVENT_KIND[ev.type_code]
        if ev.type_code == PARTIAL_UPDATE_ROWS_EVENT:
            raise BinlogError("partial JSON update row event is unsupported")
        if ev.type_code in (WRITE_ROWS_EVENT_V1, UPDATE_ROWS_EVENT_V1,
                            DELETE_ROWS_EVENT_V1):
            pos = 8                                  # table_id(6) + flags(2)
        else:
            extra = _u16(body, 8)
            if extra < 2:
                raise BinlogError("invalid row event extra header size")
            pos = 8 + extra
        ev.table_id = _u48(body, 0)
        tm = self._table_maps.get(ev.table_id)
        if tm is None:
            raise BinlogError("row event without preceding table_map")
        ev.table = tm.table
        ev.table_name = tm.table_name
        ev.schema = tm.schema
        ev.columns = list(tm.columns)
        ev.column_types = list(tm.column_types)
        metas = getattr(tm, "_meta", [])
        ncol, pos = _read_lenenc(body, pos)
        if ncol != len(ev.column_types):
            raise BinlogError("row column count disagrees with table_map")
        nb = (ncol + 7) // 8
        cols1 = _bitmap(body[pos:pos + nb], ncol); pos += nb
        cols2 = cols1
        if ev.kind == "update":
            cols2 = _bitmap(body[pos:pos + nb], ncol); pos += nb
        ev.rows = []
        ev.row_presence = []
        if not any(cols1) or not any(cols2) or pos >= len(body):
            raise BinlogError("row event contains no row image")
        def image(offset, present):
            return self._decode_image(body, offset, present, metas,
                                      ev.column_types, tm)

        while pos < len(body):
            if ev.kind == "update":
                before, pos = image(pos, cols1)
                after, pos = image(pos, cols2)
                ev.rows.append((before, after))
                ev.row_presence.append((list(cols1), list(cols2)))
            elif ev.kind == "insert":
                after, pos = image(pos, cols1)
                ev.rows.append((None, after))
                ev.row_presence.append(([], list(cols1)))
            else:
                before, pos = image(pos, cols1)
                ev.rows.append((before, None))
                ev.row_presence.append((list(cols1), []))

    def _decode_image(self, buf: bytes, pos: int, present: Sequence[bool],
                      metas: Sequence[bytes], types: Sequence[int], tm
                      ) -> Tuple[List[Any], int]:
        n = len(present)
        nb = (sum(present) + 7) // 8
        nulls = buf[pos:pos + nb]
        if len(nulls) != nb:
            raise BinlogError("truncated row NULL bitmap")
        pos += nb
        values: List[Any] = []
        bit = 0
        for i in range(n):
            if not present[i]:
                values.append(None)
                continue
            is_null = nulls[bit // 8] & (1 << (bit % 8))
            bit += 1
            if is_null:
                values.append(None)
                continue
            meta = metas[i] if i < len(metas) else b""
            v, end = decode_value(types[i], meta, buf, pos, tm._codecs.get(i, self.charset),
                                  unsigned=i in tm._unsigned)
            if i in tm._domains and v > tm._domains[i]:
                raise BinlogError("ENUM/SET value outside table_map domain")
            if not pos < end <= len(buf):
                raise BinlogError("truncated row column %d" % (i + 1))
            pos = end
            values.append(v)
        return values, pos


def _looks_like_ddl(stmt: str) -> bool:
    s = stmt.strip().lower()
    if s.startswith("/*"):
        # strip a leading /*!version */ comment
        idx = s.find("*/")
        if idx >= 0:
            s = s[idx + 2:].strip()
    for p in ("create ", "alter ", "drop ", "truncate ", "rename "):
        if s.startswith(p):
            return True
    return False
