"""InnoDB page-level salvage (the "no backup, no binlog window" path).

TRUNCATE rebuilds the tablespace and DROP removes the .ibd, but the old
pages are usually still on disk for a while (file system snapshot, disk
image, deleted-but-open file, or simply an .ibd copied before the accident).
This scanner walks FIL_PAGE_INDEX pages and decodes COMPACT / DYNAMIC
records straight out of the raw bytes.

Record layout, verified byte-by-byte against MySQL 8.0.46
---------------------------------------------------------
A clustered-index record looks like this in memory (low -> high address):

    [varlen lengths, reverse column order][NULL bitmap][5 extra bytes][data]

With ``origin`` = first byte of the column data:

    origin-5 .. origin-3 : 3-byte big-endian field
        bits 23-20 : info bits  (0x2 = delete-marked)
        bits 19-16 : n_owned
        bits 15-3  : heap_no
        bits  2-0  : status     (0 ordinary, 2 infimum, 3 supremum)
    origin-2 .. origin-1 : signed 16-bit "next" offset, relative to origin
    origin-6             : last byte of the NULL bitmap
    origin-7, -8, ...    : variable-length field lengths (reverse col order)

Column data (clustered index):

    [primary key columns][trx_id 6 bytes][roll_ptr 7 bytes][rest of columns]

Value encodings (all verified on 8.0.46):

    integers   : big-endian with the sign bit flipped (subtract 2**(8*n-1))
    varchar    : 1- or 2-byte length prefix (max byte length > 255 -> 2)
    date       : 3 bytes big-endian, top bit = sign (1 = positive)
                 year = (v & 0x7FFFFF) >> 9, month = (v >> 5) & 15, day = v & 31
    timestamp  : 4 bytes big-endian UTC seconds
    datetime   : 5 bytes big-endian, packed + 2**39
                 ymd = (v-2**39) >> 17, hms = (v-2**39) & 0x1FFFF
                 day = ymd & 31, ym = ymd >> 5, year = ym // 13, month = ym % 13
    float/double : IEEE 754 little-endian
"""
from __future__ import annotations

import datetime
from bisect import bisect_right
import hashlib
import math
import re
import struct
from typing import Any, Dict, List, Optional, Sequence

from core.constants import LOG
from mysqlrec.decoders import (
    _EPOCH, _DIG2BYTES, decimal_storage_size, decode_decimal,
    decode_date, decode_time2, decode_datetime2, decode_timestamp2,
    decode_year, decode_bit, decode_enum, decode_set, decode_json,
    decode_geometry, decode_text, charset_for_collation,
)

FIL_PAGE_INDEX = 0x45BF
FIL_PAGE_SDI = 0x45BD
FIL_NULL = 0xFFFFFFFF    # end of a FIL sibling chain
DATETIME_OFS = 1 << 39

# FIL header / trailer layout
F_CHECKSUM = 0           # 4 bytes, big-endian
F_PAGE_NO = 4            # 4 bytes, big-endian
F_PREV = 8               # 4 bytes, sibling chain (FIL_NULL = end of chain)
F_NEXT = 12              # 4 bytes
F_LSN = 16               # 8 bytes
F_SPACE_ID = 34          # 4 bytes
F_TRAILER = 8            # last 8 bytes: checksum(4) + low 4 bytes of LSN

# MySQL 8.0 fil0fil.h page types (only the ones that matter for recovery)
PAGE_TYPES = {
    0x0000: "ALLOCATED", 0x0002: "UNDO_LOG", 0x0003: "INODE",
    0x0004: "IBUF_FREE_LIST", 0x0005: "IBUF_BITMAP", 0x0006: "SYS",
    0x0007: "TRX_SYS", 0x0008: "FSP_HDR", 0x0009: "XDES", 0x000A: "BLOB",
    0x000B: "ZBLOB", 0x000C: "ZBLOB2", 0x000D: "UNUSED",
    0x000E: "COMPRESSED", 0x000F: "ENCRYPTED",
    0x0010: "COMPRESSED_ENCRYPTED", 0x0011: "ENCRYPTED_RTREE",
    0x0012: "SDI_BLOB", 0x0013: "SDI_ZBLOB", 0x0014: "LEGACY_DBLWR",
    0x0015: "RSEG_ARRAY", 0x0016: "LOB_INDEX", 0x0017: "LOB_DATA",
    0x0018: "LOB_FIRST", 0x0019: "ZLOB_FIRST", 0x001A: "ZLOB_DATA",
    0x001B: "ZLOB_INDEX", 0x001C: "ZLOB_FRAG", 0x001D: "ZLOB_FRAG_ENTRY",
    0x45BD: "SDI", 0x45BE: "RTREE", 0x45BF: "INDEX",
}

STATUS_ORDINARY = 0
STATUS_INFIMUM = 2
STATUS_SUPREMUM = 3
INFO_DELETED = 0x2

# offsets inside a FIL page
F_PAGE_TYPE = 24
F_PAGE_N_RECS = 54
F_PAGE_LEVEL = 64
F_PAGE_INDEX_ID = 66
F_INFIMUM = 99
F_FIRST_USER = 120
TRX_ROLL_LEN = 13          # trx_id(6) + roll_ptr(7)


class InnoDBError(Exception):
    """Raised when a tablespace cannot be scanned."""


# ---------------------------------------------------------------------------
# CRC32C (Castagnoli) - InnoDB's default page checksum
#
# Verified against MySQL 8.0.46: value = crc32c(page[4:26]) ^ crc32c(page[38:
# page_size-8]), written BIG-endian at offset 0 and again at page_size-8.
# ---------------------------------------------------------------------------
def _build_crc32c_table() -> List[int]:
    tab = []
    for i in range(256):
        c = i
        for _ in range(8):
            c = (c >> 1) ^ (0x82F63B78 if c & 1 else 0)
        tab.append(c)
    return tab


_CRC32C_TAB = _build_crc32c_table()


def crc32c(data: bytes, crc: int = 0xFFFFFFFF) -> int:
    """Standard CRC-32C (init 0xFFFFFFFF, reflected poly 0x82F63B78)."""
    tab = _CRC32C_TAB
    for b in data:
        crc = (crc >> 8) ^ tab[(crc ^ b) & 0xFF]
    return (crc ^ 0xFFFFFFFF) & 0xFFFFFFFF


def page_checksum(page: bytes, page_size: Optional[int] = None) -> int:
    """Recompute the checksum of one raw page."""
    ps = page_size or len(page)
    return crc32c(page[4:26]) ^ crc32c(page[38:ps - F_TRAILER])


def page_stored_checksum(page: bytes, page_size: Optional[int] = None) -> int:
    ps = page_size or len(page)
    return struct.unpack_from(">I", page, F_CHECKSUM)[0]


def write_checksum(page: bytearray, page_size: Optional[int] = None
                   ) -> bytearray:
    """Recompute and write the checksum into header + trailer (in place)."""
    ps = page_size or len(page)
    val = page_checksum(bytes(page), ps)
    struct.pack_into(">I", page, F_CHECKSUM, val)
    struct.pack_into(">I", page, ps - F_TRAILER, val)
    return page


# ---------------------------------------------------------------------------
# column specification
# ---------------------------------------------------------------------------
class Column:
    """One column of the table being salvaged."""

    KINDS = ("int", "uint", "varchar", "char", "blob", "date", "datetime",
             "timestamp", "time", "decimal", "float", "double", "hex",
             "year", "bit", "enum", "set", "json", "geometry")

    def __init__(self, name: str, kind: str, size: int = 0,
                 nullable: bool = True, precision: int = 0, scale: int = 0,
                 collation_id: int = 0, fsp: int = 0,
                 enum_values: Optional[Sequence[str]] = None,
                 is_unsigned: bool = False, type_id: int = 0,
                 version_added: int = 0, version_dropped: int = 0):
        self.name = name
        self.kind = kind
        self.size = size
        self.nullable = nullable
        self.precision = precision
        self.scale = scale
        self.collation_id = collation_id
        self.fsp = fsp
        self.enum_values = list(enum_values) if enum_values else []
        self.is_unsigned = is_unsigned
        self.type_id = type_id
        self.version_added = version_added
        self.version_dropped = version_dropped

    @property
    def is_varlen(self) -> bool:
        if self.kind in ("varchar", "blob", "json", "geometry"):
            return True
        if self.kind == "char":
            # InnoDB stores CHAR(N) as a length-prefixed *variable* field when
            # the charset is multi-byte (mbmaxlen > 1: utf8mb4/utf8/ucs2/utf16/
            # gbk/big5/cp932/euckr...) - it is NOT padded to N*maxlen.  Only
            # single-byte charsets (latin1/ascii/binary) keep CHAR fixed-size.
            # Treating a utf8mb4 CHAR as fixed skipped its length byte in the
            # varlen header, shifting every subsequent column.
            cs = self.charset
            return cs not in ("latin-1", "latin1", "ascii", "iso-8859-1", "binary")
        return False

    @property
    def fixed_size(self) -> int:
        if self.kind == "bit":
            return (self.size + 7) // 8 if self.size else 1
        if self.kind == "year":
            return 1
        if self.kind == "set":
            count = len(self.enum_values)
            return 8 if count > 32 else max(1, (count + 7) // 8)
        if self.kind == "enum":
            return 2 if len(self.enum_values) > 255 else 1
        # temporal types with fractional seconds: base bytes + (fsp+1)//2.
        # The old code returned only the base (3/5/4) and let the fsp bytes
        # leak into the next column, shifting every subsequent field.
        if self.kind == "time":
            return 3 + ((self.fsp + 1) // 2 if self.fsp else 0)
        if self.kind == "datetime":
            return 5 + ((self.fsp + 1) // 2 if self.fsp else 0)
        if self.kind == "timestamp":
            return 4 + ((self.fsp + 1) // 2 if self.fsp else 0)
        if self.kind == "decimal":
            # DECIMAL storage = int_bytes + frac_bytes (packed binary), NOT
            # the column's char "size".  The old fallback returned size or 4
            # (= 4 for every DECIMAL), under-counting by 1+ bytes and shifting
            # every subsequent column.
            return decimal_storage_size(self.precision, self.scale)
        return {"int": self.size or 4, "uint": self.size or 4,
                "char": self.size or 1, "date": 3, "float": 4, "double": 8,
                "hex": self.size or 4}.get(self.kind, self.size or 4)

    @property
    def charset(self) -> str:
        return charset_for_collation(self.collation_id)

    def __repr__(self) -> str:                                # pragma: no cover
        return "<Column %s %s(%s)%s>" % (self.name, self.kind, self.size,
                                         "" if self.nullable else " NOT NULL")


_INT_SIZE = {"tinyint": 1, "smallint": 2, "mediumint": 3, "int": 4,
             "bigint": 8}


def _split_spec(spec: str) -> List[str]:
    """Split on commas, but keep commas inside parentheses (decimal(10,2))."""
    out: List[str] = []
    depth = 0
    cur = ""
    for ch in spec or "":
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth = max(0, depth - 1)
        if ch == "," and depth == 0:
            out.append(cur)
            cur = ""
        else:
            cur += ch
    if cur:
        out.append(cur)
    return out


def parse_columns(spec: str) -> List[Column]:
    """Parse ``name:type[(size|p,s)][!]`` pairs separated by commas.

    A trailing ``!`` marks a NOT NULL column.  Examples::

        id:int4!,name:varchar(20),amt:decimal(10,2),created:datetime
        count:bigint unsigned,ratio:float(53),elapsed:time_old,created:datetime_old
        state:enum(Open,Closed),flags:set(A,B,C),key:binary(8),data:varbinary(256)
    """
    cols: List[Column] = []
    for part in _split_spec(spec):
        part = part.strip()
        if not part:
            continue
        nullable = True
        if part.endswith("!"):
            nullable = False
            part = part[:-1]
        if ":" in part:
            name, typ = part.split(":", 1)
        else:
            name, typ = part, "varchar"
        name = name.strip()
        original = typ.strip()
        typ = original.lower()
        # SQL display widths are not byte counts. Preserve ORE's existing
        # int(1/2/3/4/6/8) shorthand; use INTEGER(n) for ambiguous SQL widths.
        integer = re.fullmatch(
            r"(tinyint|smallint|mediumint|int|integer|bigint)(?:\s*\((\d+)\))?"
            r"(?:\s+(unsigned|signed))?(?:\s+(zerofill))?", typ)
        if integer:
            base, width, sign, fill = integer.groups()
            if fill and sign == "signed":
                raise ValueError("conflicting integer modifiers")
            if width and not 1 <= int(width) <= 255:
                raise ValueError("invalid integer display width")
            if not (base == "int" and width and int(width) in (1,2,3,4,6,8)
                    and not sign and not fill):
                kind = "uint" if sign == "unsigned" or fill else "int"
                cols.append(Column(name or "col%d" % (len(cols)+1), kind,
                                   _INT_SIZE.get(base, 4), nullable))
                continue
        if typ in ("time_old", "datetime_old"):
            cols.append(Column(name or "col%d" % (len(cols)+1), typ,
                               3 if typ == "time_old" else 8, nullable))
            continue
        if typ.startswith(("time_old", "datetime_old")):
            raise ValueError("legacy temporal types do not accept precision")
        precision = re.fullmatch(r"float\s*\((\d+)\)", typ)
        if precision:
            bits = int(precision.group(1))
            if bits > 53:
                raise ValueError("invalid FLOAT precision")
            typ = "double" if bits >= 25 else "float"
        size = 0
        sz_raw = ""
        if "(" in typ and typ.endswith(")"):
            typ, sz_raw = typ[:-1].split("(", 1)
            try:
                size = int(sz_raw)
            except ValueError:
                size = 0       # e.g. decimal(10,2) - handled below
        # COLS uses a literal comma-separated domain, not SQL expressions.
        # Keep label case intact and reject ambiguous declarations.
        labels = []
        if typ in ("enum", "set"):
            if not sz_raw:
                raise ValueError("ENUM/SET requires a member list")
            labels = [v.strip() for v in original[:-1].split("(", 1)[1].split(",")]
            if (len(labels) > (64 if typ == "set" else 65535)
                    or len(set(labels)) != len(labels)
                    or any(not v or any(c in v for c in "()'\"") for v in labels)):
                raise ValueError("invalid ENUM/SET members, use unquoted labels")
            size = 0
        if typ == "bit":
            if "(" not in original:
                size = 1
            if not 1 <= size <= 64:
                raise ValueError("invalid BIT width")
        binary = typ in ("binary", "varbinary")
        if binary:
            if typ == "binary" and "(" not in original:
                size = 1
            if not 1 <= size <= (255 if typ == "binary" else 65535):
                raise ValueError("invalid binary width")
            typ = "hex" if typ == "binary" else "varchar"
        # Common SQL spellings that are NOT canonical InnoDB kinds.  They
        # used to fall through to kind="hex" (fixed 4 bytes), which silently
        # shifted every following column: "amt:dec(10,2)" produced
        # b'\x80\x00\x00c' and "txt:text" produced raw bytes instead of an
        # error.  Aliases first, then an explicit error for the unknown rest.
        _ALIAS = {"dec": "decimal", "numeric": "decimal", "number": "decimal",
                  "text": "blob", "tinytext": "blob", "mediumtext": "blob",
                  "longtext": "blob", "blob2": "blob", "real": "double",
                  "bool": "int", "boolean": "int", "tinyint": "int",
                  "smallint": "int", "mediumint": "int", "int2": "int",
                  "int3": "int", "int8": "int", "bigint": "int",
                  "uint2": "uint", "uint3": "uint", "uint4": "uint",
                  "uint8": "uint", "long": "int", "datetime2": "datetime",
                  "timestamp2": "timestamp", "time2": "time"}
        _INTSZ = {"tinyint": 1, "int2": 2, "smallint": 2, "int3": 3,
                  "mediumint": 3, "int4": 4, "int8": 8, "bigint": 8,
                  "long": 8, "uint2": 2, "uint3": 3, "uint4": 4,
                  "uint8": 8, "bool": 1, "boolean": 1}
        kind = ""
        if typ in _ALIAS:
            kind = _ALIAS[typ]
            if typ in _INTSZ and not size:
                size = _INTSZ[typ]
        else:
            # longest first, otherwise "datetime"/"timestamp" would be
            # swallowed by the "date"/"time" prefixes
            for k in sorted(Column.KINDS, key=len, reverse=True):
                if typ.startswith(k):
                    kind = k
                    break
        if not kind:
            raise ValueError("unknown column type %r (use one of: %s, or "
                             "dec(p,s)/text aliases)"
                             % (typ, ", ".join(Column.KINDS)))
        if kind in ("int", "uint") and not size:
            _m = re.fullmatch(r"(u?int)([0-9]+)", typ)
            if _m:
                _n = int(_m.group(2))
                size = _n if _n in (1, 2, 3, 4, 6, 8) else 4
            else:
                size = _INT_SIZE.get(typ, 4)
        if kind == "char" and not size:
            size = 1
        if kind in ("varchar", "blob") and not size:
            size = 255
        prec = scale_ = 0
        if kind == "decimal":
            if "," in str(sz_raw):
                p, s = str(sz_raw).split(",", 1)
                prec, scale_ = int(p or 10), int(s or 0)
            else:
                prec, scale_ = (int(sz_raw) if sz_raw else 10), 0
            size = decimal_storage_size(prec, scale_)
        # time(n)/datetime(n)/timestamp(n): the parenthesised value is the
        # fractional-seconds precision, not a display width.  Without it
        # fixed_size under-counts the (fsp+1)//2 extra bytes and every
        # subsequent column in a hand-specified COLS spec shifts.
        fsp = size if kind in ("time", "datetime", "timestamp") else 0
        if fsp:
            size = 0        # fixed_size computes from fsp, not from size
        cols.append(Column(name or "col%d" % (len(cols) + 1), kind, size,
                           nullable, prec, scale_, 63 if binary else 0, fsp, labels))
    return cols


# ---------------------------------------------------------------------------
# value decoding
# ---------------------------------------------------------------------------
def _decode_int(raw: bytes, unsigned: bool = False) -> int:
    """Big-endian integer.  InnoDB stores signed ints with the sign bit
    flipped; unsigned ints are stored verbatim."""
    if unsigned:
        return int.from_bytes(raw, "big", signed=False)
    v = int.from_bytes(raw, "big", signed=False)
    return v - (1 << (8 * len(raw) - 1))


def decode_value(col: Column, raw: bytes) -> Any:
    """Decode one already-extracted column value (raw bytes -> python).

    Delegates to the shared :mod:`mysqlrec.decoders` so the on-page path and
    the binlog path cannot drift apart again (TIME2 / DATETIME2 now use the
    correct 5.6+ binary format, not the legacy HHMMSS integer form)."""
    k = col.kind
    if k in ("time_old", "datetime_old"):
        # Explicit sign-biased InnoDB integer layout, never infer from TIME2.
        from mysqlrec.decoders import decode_time_old, decode_datetime_old
        if len(raw) != (3 if k == "time_old" else 8):
            raise ValueError("short legacy temporal value")
        packed = _decode_int(raw)
        date, clock = divmod(abs(packed), 1000000)
        if clock % 100 > 59 or clock // 100 % 100 > 59:
            raise ValueError("invalid legacy minute or second")
        if k == "time_old":
            if abs(packed) // 10000 > 838:
                raise ValueError("invalid legacy hour")
            return decode_time_old(packed.to_bytes(3, "big", signed=True))
        if (packed < 0 or date // 10000 > 9999 or date // 100 % 100 > 12
                or date % 100 > 31 or clock // 10000 > 23):
            raise ValueError("invalid legacy DATETIME")
        # Preserve zero and partially specified dates without inventing NULLs.
        return decode_datetime_old(raw) or "%04d-%02d-%02d %02d:%02d:%02d" % (
            date // 10000, date // 100 % 100, date % 100,
            clock // 10000, clock // 100 % 100, clock % 100)
    if k == "int":
        return _decode_int(raw, col.is_unsigned)
    if k == "uint":
        return int.from_bytes(raw, "big", signed=False)
    if k == "date":
        return decode_date(raw)
    if k == "datetime":
        return decode_datetime2(raw, col.fsp)
    if k == "timestamp":
        return decode_timestamp2(raw, col.fsp)
    if k == "time":
        return decode_time2(raw, col.fsp)
    if k == "year":
        return decode_year(raw)
    if k == "bit":
        return decode_bit(raw, col.size)
    if k == "enum":
        return decode_enum(raw, col.enum_values)
    if k == "set":
        return decode_set(raw, col.enum_values)
    if k == "json":
        return decode_json(raw)
    if k == "geometry":
        return decode_geometry(raw)
    if k == "float":
        return struct.unpack("<f", raw[:4])[0]
    if k == "double":
        return struct.unpack("<d", raw[:8])[0]
    if k == "decimal":
        try:
            return decode_decimal(raw[:col.fixed_size], col.precision,
                                  col.scale)
        except Exception:                                     # pragma: no cover
            return "0x" + raw.hex()
    if k == "blob":
        # TEXT-family columns reach this branch too (MySQL types them as
        # blob): decode with the column charset unless the value looks
        # like a 20-byte off-page pointer (DYNAMIC format) or the charset
        # is binary - those stay bytes so LOB stitching can work on them.
        cs = (col.charset or "").lower()
        if cs and cs != "binary" and len(raw) != 20:
            return decode_text(raw, col.charset)
        return raw                            # keep bytes for off-page patching
    if k == "hex":
        return raw                            # BINARY(n) raw bytes
    # varchar / char -> text decoded with the column's own charset
    if k in ("varchar", "char"):
        return raw if col.charset == "binary" else decode_text(raw, col.charset)
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return "0x" + raw.hex()


# backwards-compatible aliases for tests / external callers (the decoders
# module is now the single source; these wrap the 5.6+ binary formats).
_decode_date = decode_date
_decode_datetime = decode_datetime2
_decode_timestamp = decode_timestamp2
_decode_time = decode_time2


# ---------------------------------------------------------------------------
# scanner
# ---------------------------------------------------------------------------
class InnodbScanner:
    """Scan a tablespace / raw image for index pages and decode records."""

    def __init__(self, path: str, page_size: int = 16384):
        self.path = str(path)
        self.page_size = int(page_size or 16384)
        if self.page_size not in (4096, 8192, 16384, 32768, 65536):
            raise InnoDBError("unsupported page size: %d" % self.page_size)
        try:
            with open(self.path, "rb") as fh:
                self.data = fh.read()
        except OSError as e:
            raise InnoDBError("cannot read %s: %s" % (self.path, e))
        if len(self.data) < self.page_size:
            raise InnoDBError("file shorter than one page: %s" % self.path)

    @classmethod
    def from_bytes(cls, data: bytes, page_size: int = 16384) -> "InnodbScanner":
        """Scanner over an in-memory image (a page carved out of a disk)."""
        obj = cls.__new__(cls)
        obj.path = "<memory>"
        obj.page_size = int(page_size or 16384)
        obj.data = data
        return obj

    @property
    def num_pages(self) -> int:
        return len(self.data) // self.page_size

    def page(self, n: int) -> bytes:
        off = n * self.page_size
        return self.data[off:off + self.page_size]

    def index_pages(self) -> List[int]:
        """Page numbers with ordinary or transparent-compressed index data."""
        from mysqlrec.pagereader import logical_page_type

        out = []
        for n in range(self.num_pages):
            if logical_page_type(self.page(n)) == FIL_PAGE_INDEX:
                out.append(n)
        return out

    def chained_pages(self) -> set:
        """Index pages whose FIL sibling links are mutually consistent.

        A page abandoned by a page split, a crash or a rebuild keeps
        FIL_PAGE_INDEX and a full record chain, but no neighbour points back
        at it.  Its rows are *stale copies* of rows that a chained page still
        holds: counting them as live inflates the row count and duplicates
        every value in the export.  Detection is purely local (page X says
        prev=P / next=N, so P must say next=X and N must say prev=X), so it
        never needs a working root page or a valid checksum.
        """
        pages = set(self.index_pages())
        out = set()
        for pn in pages:
            prev = self._fil_link(pn, F_PREV)
            nxt = self._fil_link(pn, F_NEXT)
            if prev != FIL_NULL and (prev not in pages or
                                     self._fil_link(prev, F_NEXT) != pn):
                continue
            if nxt != FIL_NULL and (nxt not in pages or
                                    self._fil_link(nxt, F_PREV) != pn):
                continue
            out.add(pn)
        return out

    def _fil_link(self, n: int, off: int) -> int:
        pg = self.page(n)
        if len(pg) < off + 4:
            return FIL_NULL
        return struct.unpack_from(">I", pg, off)[0]

    def page_info(self, n: int) -> Dict[str, int]:
        pg = self.page(n)
        return {"page": n,
                "level": struct.unpack_from(">H", pg, F_PAGE_LEVEL)[0],
                "n_recs": struct.unpack_from(">H", pg, F_PAGE_N_RECS)[0]}

    def view_page(self, n: int) -> bytes:
        """A page with transparent compression undone (FIL_PAGE_COMPRESSED).

        Non-compressed pages pass through unchanged, so callers that already
        hold a valid INDEX page see no difference.  Encrypted pages are
        returned as-is (decryption needs the keyring - reported separately)."""
        pg = self.page(n)
        from mysqlrec.pagereader import (
            decompress_page, is_encrypted, FIL_PAGE_COMPRESSED,
            FIL_PAGE_ENCRYPTED, FIL_PAGE_COMPRESSED_ENCRYPTED, PageError,
        )
        if is_encrypted(pg):
            raise InnoDBError("encrypted InnoDB page requires tablespace keyring decryption")
        page_type = struct.unpack_from(">H", pg, 24)[0] if len(pg) >= 26 else 0
        if page_type in (FIL_PAGE_ENCRYPTED, FIL_PAGE_COMPRESSED_ENCRYPTED):
            raise InnoDBError("encrypted InnoDB page cannot be decoded without its keyring")
        try:
            return decompress_page(pg, self.page_size)
        except Exception as exc:
            if page_type == FIL_PAGE_COMPRESSED:
                raise InnoDBError("transparent compressed page is corrupt or unsupported: %s" % exc) from exc
            raise
    def view_page_zip(self, n: int, *, logical_page_size: int = 16384,
                      max_output: Optional[int] = None) -> Dict[str, Any]:
        """Decode native ROW_FORMAT=COMPRESSED Page-Zip frame metadata.

        Separate from view_page(), which handles transparent
        FIL_PAGE_COMPRESSED pages. The frame decoder validates the zlib
        stream and dense directory; it does not yet synthesize InnoDB
        records or replay the page modification log.
        """
        from mysqlrec.pagezip import PageZipError, decode_page_zip_frame
        try:
            return decode_page_zip_frame(
                self.page(n), logical_page_size=logical_page_size,
                max_output=max_output)
        except PageZipError as exc:
            raise InnoDBError("InnoDB Page-Zip decode failed: %s" % exc) from exc
    def view_page_zip_records(self, n: int, *, index_is_clustered: bool,
                              logical_page_size: int = 16384,
                              max_output: Optional[int] = None, resolve_external=False,
                              max_lob_bytes=64*1024*1024, leaf_image=None, trusted_lobs=None,
                              resolve_deleted=True) -> Dict[str, Any]:
        """Reconstruct raw record bodies on supported clustered and secondary Page-Zip leaves."""
        from mysqlrec.pagezip import (reconstruct_secondary_leaf_page, decode_page_zip_frame,
                                      PageZipError)
        image = bytes(self.page(n) if leaf_image is None else leaf_image)
        try:
            frame = decode_page_zip_frame(image, logical_page_size=logical_page_size,
                                          max_output=max_output)
        except PageZipError as exc:
            raise InnoDBError("InnoDB Page-Zip decode failed: %s" % exc) from exc
        try:
            result = reconstruct_secondary_leaf_page(image, frame,
                                                     index_is_clustered=index_is_clustered)
        except ValueError as exc:
            raise InnoDBError("InnoDB Page-Zip record reconstruction failed: %s" % exc) from exc
        if resolve_external:
            from mysqlrec.lob import read_lob_checked, LobError, PartialZlobError
            space = int.from_bytes(result["page"][34:38], "big")
            for record in result["records"]:
                if record["deleted"] and not resolve_deleted:
                    continue
                for field in record.get("external", []):
                    try:
                        field["pages"] = []
                        tail = read_lob_checked(self, field["ref"], self.page_size,
                                                max_lob_bytes=max_lob_bytes, zip_space=space,
                                                trace=field["pages"], trusted=trusted_lobs)
                        field["value"] = field["prefix"] + tail
                        field["length"] = len(field["value"])
                        field["sha256"] = hashlib.sha256(field["value"]).hexdigest()
                        max_lob_bytes -= len(tail)
                    except LobError as exc:
                        field["error"] = str(exc)
                        if isinstance(exc, PartialZlobError):
                            field["pieces"] = exc.pieces
                            for part in exc.pieces:
                                part["offset"] += len(field["prefix"])
                                max_lob_bytes -= part["length"]
        # The frame decoder only locates the zlib trailing bytes. Mark the
        # log as decoded only after record reconstruction has validated its
        # terminator and every operation against the reconstructed heap.
        replayed = bool(result.get("modification_log_replayed"))
        frame["modification_log_decoded"] = replayed
        frame["modification_log_replay_status"] = (
            "replayed" if replayed else "not_applicable")
        frame["modification_log_terminated"] = bool(
            result.get("modification_log_terminated"))
        frame["modification_log_operation_count"] = int(
            result.get("modification_log_operation_count", 0))
        result["frame"] = frame
        return result
    def iter_zip_evidence(self, index_id, space_id, cols, pk_count=1,
                          include_deleted=False, resolve_external=False, *,
                          start_page=0, stop_page=None, stats=None,
                          manifest=None, text_codec=None, lob_dir=None):
        """Yield JSON-ready evidence for a complete single-space compressed file.

        Optional manifest lob_pages is exhaustive for accessed external pages.
        Each entry has page and sha256. Both pages and lob_pages may name
        copies (up to eight physical slots in the same image with the original
        logical header and digest). Intervals apply to logical leaves only.
        Both lists allow byte_offsets (absolute byte positions of full copies),
        spans ([page, offset, length] in output order), and xor_pages (stripe
        donors). Replica repair tries majority, sectors and disjoint changes.
        verified_lob_pages counts distinct digest matches, not decoded values.
        """
        if (not 0 < index_id < 2**64 or not 0 <= space_id < 2**32
                or self.page_size not in (1024, 2048, 4096, 8192)
                or not 0 < pk_count <= len(cols) or any(c.nullable for c in cols[:pk_count])
                or len(set(c.name for c in cols)) != len(cols)):
            raise ValueError("invalid Page-Zip identity, layout or physical size")
        total = self.num_pages + int(bool(len(self.data) % self.page_size))
        expected = {}
        trusted_lobs = None
        if manifest is not None:
            if (not isinstance(manifest, dict) or any(type(manifest.get(k)) is not int
                    or manifest[k] != v for k,v in (("index_id",index_id),("space_id",space_id),
                                                    ("page_size",self.page_size)))
                    or not isinstance(manifest.get("pages"), list) or not manifest["pages"]):
                raise ValueError("manifest identity or page list invalid")
            for entry in manifest["pages"]:
                if (not isinstance(entry, dict) or type(entry.get("page")) is not int
                        or not 0 <= entry["page"] < 2**32 or entry["page"] in expected
                        or type(entry.get("records")) is not int or not 0 <= entry["records"] <= 8192
                        or not isinstance(entry.get("sha256"), str)
                        or not re.fullmatch("[0-9a-f]{64}", entry["sha256"])):
                    raise ValueError("invalid or duplicate manifest page")
                expected[entry["page"]] = entry
            if "lob_pages" in manifest:
                if not resolve_external or not isinstance(manifest["lob_pages"], list):
                    raise ValueError("lob_pages requires a list and BLOB=1")
                trusted_lobs = {}
                for entry in manifest["lob_pages"]:
                    if (not isinstance(entry, dict) or type(entry.get("page")) is not int
                            or not 0 < entry["page"] < 0xffffffff
                            or entry["page"] in expected or entry["page"] in trusted_lobs
                            or not isinstance(entry.get("sha256"), str)
                            or not re.fullmatch("[0-9a-f]{64}", entry["sha256"])):
                        raise ValueError("invalid or conflicting manifest LOB page")
                    trusted_lobs[entry["page"]] = entry
            claimed = set(expected) | set(trusted_lobs or {})
            for group in (expected, trusted_lobs or {}):
                for entry in group.values():
                    # Physical page numbers in the same read-only image.
                    if "xor_pages" in entry:
                        donors = entry["xor_pages"]
                        if (not isinstance(donors, list) or not 2 <= len(donors) <= 16
                                or any(type(n) is not int or not 0 <= n < 2**32 for n in donors)
                                or len(set(donors)) != len(donors)):
                            raise ValueError("invalid page XOR stripe")
                    if "spans" in entry:
                        spans = entry["spans"]
                        if not isinstance(spans, list) or not 1 <= len(spans) <= 32:
                            raise ValueError("invalid page span list")
                        for span in spans:
                            if (not isinstance(span, list) or len(span) != 3
                                    or any(type(v) is not int for v in span)
                                    or not 0 <= span[0] < 2**32 or span[1] < 0
                                    or span[2] <= 0 or span[1]+span[2] > self.page_size):
                                raise ValueError("invalid page physical span")
                        if sum(span[2] for span in spans) != self.page_size:
                            raise ValueError("page span coverage mismatch")
                    offsets = entry.get("byte_offsets", [])
                    if (not isinstance(offsets, list) or len(offsets) > 8
                            or any(type(x) is not int or not 0 <= x < 2**32*self.page_size
                                   for x in offsets)):
                        raise ValueError("invalid absolute page byte offsets")
                    copies = entry.get("copies", [])
                    if not isinstance(copies, list) or len(copies) > 8:
                        raise ValueError("invalid page copy list")
                    for source in copies:
                        if type(source) is not int or not 0 <= source < 2**32 or source in claimed:
                            raise ValueError("invalid or conflicting copy location")
                        claimed.add(source)
        stop = (max(total, max(expected, default=-1)+1) if stop_page is None else stop_page)
        if expected:
            total = max(total, max(expected)+1)
        if type(start_page) is not int or type(stop) is not int or not 0 <= start_page < stop <= total:
            raise ValueError("invalid physical page interval")
        if lob_dir is not None:
            import os
            os.mkdir(lob_dir, 0o700)
        if stats is None:
            stats = {}
        stats.clear()
        stats.update(start=start_page, stop=stop, total=total, scanned=0, matched=0,
                     skipped_deleted=0, failed_ranges=[], next_page=stop if stop < total else None)
        numbers = range(start_page, min(stop, self.num_pages))
        if expected:
            numbers = sorted(n for n in expected if start_page <= n < stop)
            stats.update(expected_pages=len(numbers), verified_pages=0, leaf_fallbacks=0)
        checked, failed = set(), set()
        if trusted_lobs is not None:
            stats.update(verified_lob_pages=0, failed_lob_pages=[], lob_fallbacks=0)
        for n in numbers:
            stats["scanned"] += 1
            source_page = n
            repair = None
            if expected:
                from mysqlrec.lob import _BoundedScanner, LobError
                trace = []
                # Per leaf: original + 8 replicas + 16 offset reads + 32 spans + 16 XOR.
                reader = _BoundedScanner(self, self.page_size, 73, trace, {n: expected[n]},
                                         leaf_identity=(space_id, index_id))
                try:
                    pg = reader.page(n)
                except LobError:
                    reason = ("missing_or_short_leaf" if n >= self.num_pages
                              else "leaf_digest_mismatch")
                    yield dict(page=n, error=reason, evidence=trace[0])
                    continue
                source_page = trace[0]["source_page"]
                repair = trace[0].get("repair")
                stats["leaf_fallbacks"] += int(source_page != n)
                if (pg[24:26] != bytes([69,191]) or pg[64:66] != bytes(2)
                        or int.from_bytes(pg[66:74], "big") != index_id):
                    yield dict(page=n, error="unexpected_leaf_header")
                    continue
            else:
                pg = bytes(self.page(n))
            if pg[24:26] != b"\x45\xbf" or int.from_bytes(pg[66:74], "big") != index_id:
                continue
            if pg[64:66] != bytes(2):
                continue
            stats["matched"] += 1
            base = dict(page=n, source_page=source_page, index_id=index_id, space_id=space_id,
                        sha256=hashlib.sha256(pg).hexdigest())
            if repair:
                base["leaf_repair"] = repair
            if (int.from_bytes(pg[4:8], "big") != n or
                    int.from_bytes(pg[34:38], "big") != space_id):
                yield dict(base, error="page_identity")
                continue
            try:
                result = self.view_page_zip_records(n, index_is_clustered=True,
                                                    resolve_external=resolve_external,
                                                    leaf_image=pg, trusted_lobs=trusted_lobs,
                                                    resolve_deleted=include_deleted)
            except InnoDBError as exc:
                yield dict(base, error=str(exc))
                continue
            if expected:
                if len(result["records"]) != expected[n]["records"]:
                    yield dict(base, error="leaf_record_count_mismatch",
                               actual=len(result["records"]), expected=expected[n]["records"])
                    continue
                stats["verified_pages"] += 1
            desc = result["frame"]["field_descriptor"]
            for rec in result["records"]:
                if rec["deleted"] and not include_deleted:
                    stats["skipped_deleted"] += 1
                    continue
                row = dict(base, offset=rec["offset"], deleted=rec["deleted"],
                           trx_id=rec["trx_id"], roll_ptr=rec["roll_ptr"].hex(),
                           raw_hex=rec["raw"].hex(), candidate=True)
                missing = {}
                export_failed = False
                if resolve_external and rec["external"]:
                    row["lobs"] = []
                    for item in rec["external"]:
                        if trusted_lobs is not None:
                            for evidence in item["pages"]:
                                if evidence.get("cached"):
                                    continue
                                logical = evidence["page"]
                                if evidence.get("verified"):
                                    if logical in failed:
                                        failed.remove(logical)
                                        stats["failed_lob_pages"].remove(logical)
                                    checked.add(logical)
                                    stats["lob_fallbacks"] += int(logical != evidence["source_page"])
                                elif logical not in checked and logical not in failed:
                                    failed.add(logical)
                                    stats["failed_lob_pages"].append(logical)
                            stats["verified_lob_pages"] = len(checked)
                        info = dict(group=item["field_group"], pages=item["pages"],
                                    ref_hex=item["ref"].hex(), prefix_hex=item["prefix"].hex())
                        if "value" in item:
                            info.update(length=len(item["value"]),
                                        sha256=hashlib.sha256(item["value"]).hexdigest())
                            counter = "lob_resolved"
                        else:
                            info["error"] = item["error"]
                            if "pieces" in item:
                                info["pieces"] = item["pieces"]
                                for part in item["pieces"]:
                                    metric = ("zlob_missing_bytes" if "gap" in part
                                              else "zlob_salvaged_bytes")
                                    stats[metric] = stats.get(metric, 0) + part["length"]
                            counter = "lob_failed"
                        stats[counter] = stats.get(counter, 0) + 1
                        for piece in info.get("pieces", ()):
                            if "gap" in piece:
                                for target in piece["pages"] or [piece["start_page"]]:
                                    retry = stats.setdefault("zlob_retry", {}).setdefault(str(target), [])
                                    retry.append(dict(leaf=row["page"], record=row["offset"],
                                                      group=info["group"], fragment=piece["fragment"],
                                                      range=[piece["offset"], piece["offset"] + piece["length"]]))
                        if lob_dir is not None:
                            stem = f'{row["page"]}-{row["offset"]}-{len(row["lobs"])}'
                            info["exports"], failures = _export_zip_lob(lob_dir, stem, item)
                            if failures:
                                info["export_errors"] = failures
                                stats["lob_export_failed"] = stats.get("lob_export_failed", 0) + 1
                                export_failed = True
                        row["lobs"].append(info)
                try:
                    values = _zip_values(rec, desc, cols, pk_count, text_codec,
                                         missing, row)
                    if missing:
                        row.update(partial_values=values, missing_columns=missing,
                                   error=("invalid scalar" if "invalid_scalar_hex" in row else
                                          "invalid JSON" if "invalid_json_hex" in row else
                                          "unresolved external columns"))
                    else:
                        row["values"] = values
                except (ValueError, IndexError, OverflowError, struct.error, InnoDBError) as exc:
                    row["error"] = str(exc)
                if export_failed:
                    row.setdefault("error", "LOB sidecar export failed")
                yield row
        if not expected and stop > self.num_pages:
            stats["scanned"] += 1
            yield dict(page=self.num_pages, error="partial_physical_page",
                       bytes=len(self.data) % self.page_size)

    def resolve_lob_columns(self, row: Dict[str, Any], cols: Sequence[Column],
                            external_columns: Sequence[str], *,
                            max_lob_pages: int = 4096,
                            max_lob_bytes: int = 256 * 1024 * 1024) -> Dict[str, Any]:
        """Resolve only caller-designated external LOB references in one row.

        Explicit column selection avoids guessing that an arbitrary 20-byte
        inline BLOB is an external reference. A selected non-NULL value must
        be an exact 20-byte InnoDB reference and the bounded reader must return
        the declared complete payload.
        """
        if not isinstance(row, dict):
            raise InnoDBError("LOB row must be a mapping")
        if (not isinstance(external_columns, (list, tuple)) or not external_columns
                or any(not isinstance(name, str) or not name for name in external_columns)):
            raise InnoDBError("explicit external_columns are required")
        if len(set(external_columns)) != len(external_columns):
            raise InnoDBError("duplicate external LOB column selection")
        by_name = {column.name: column for column in cols}
        resolved = dict(row)
        for name in external_columns:
            column = by_name.get(name)
            if column is None or column.kind not in ("blob", "json", "geometry"):
                raise InnoDBError("external LOB column is unknown or not LOB-compatible: %s" % name)
            value = resolved.get(name)
            if value is None:
                continue
            if not isinstance(value, (bytes, bytearray, memoryview)) or len(value) != 20:
                # A large-object column can still be stored inline. Only the
                # exact 20-byte representation is a candidate reference.
                continue
            try:
                from mysqlrec.lob import LobError, read_lob_checked, _LOB_TYPES
                space_id, page_no = struct.unpack_from(">II", bytes(value), 0)
                if page_no >= self.num_pages:
                    continue
                root = self.page(page_no)
                if (len(root) != self.page_size or
                        struct.unpack_from(">I", root, F_PAGE_NO)[0] != page_no or
                        struct.unpack_from(">I", root, F_SPACE_ID)[0] != space_id):
                    continue
                if struct.unpack_from(">H", root, F_PAGE_TYPE)[0] not in _LOB_TYPES:
                    raise InnoDBError("selected external LOB root has an invalid page type: %s" % name)
                payload = read_lob_checked(
                    self, bytes(value), page_size=self.page_size,
                    max_pages=max_lob_pages, max_lob_bytes=max_lob_bytes)
            except (LobError, ValueError, OSError) as exc:
                raise InnoDBError("external LOB recovery failed for %s: %s" % (name, exc)) from exc
            if column.kind == "blob" and getattr(column, "charset", "binary") not in (
                    "binary", "latin1", "latin-1", "ascii"):
                resolved[name] = decode_text(payload, column.charset)
            else:
                resolved[name] = payload
        return resolved

    def iter_rows(self, cols: Sequence[Column], pk_count: int = 1,
                  include_deleted: bool = False, limit: int = 0,
                  pages: Optional[Sequence[int]] = None,
                  skip_corrupt: bool = True,
                  external_columns: Optional[Sequence[str]] = None,
                  max_lob_pages: int = 4096,
                  max_lob_bytes: int = 256 * 1024 * 1024,
                  on_rejected=None, index_id=None) -> Any:
        """Streaming variant of :meth:`scan`:
yields parsed rows lazily so callers can write them out incrementally instead of holding every row of a multi-GB salvage in memory at once (AIDBM-BUG12: list-based scan peaked >1.6 GB anon RSS and was OOM-killed on 2 GB hosts)."""
        emitted = 0
        cand = list(pages if pages is not None else self.index_pages())
        # Pages outside the sibling chain are still scanned (post-delete
        # images live there) but a row they share with a chained page is the
        # stale copy, not a second row.  The identity set is only built when
        # such a page exists, so a healthy tablespace pays nothing.
        dangling: List[int] = []
        seen: Optional[set] = None
        if pages is None:
            chained = self.chained_pages()
            dangling = [p for p in cand if p not in chained]
            if dangling:
                LOG.warning("innodb: %d index page(s) outside the sibling "
                            "chain (stale copies suppressed): %s",
                            len(dangling), dangling[:8])
                seen = set()
            cand = [p for p in cand if p in chained] + dangling
        for pn in cand:
            try:
                pg = self.view_scan_page(pn, skip_corrupt, index_id,
                                         report_checksum=on_rejected is not None)
            except InnoDBError as exc:
                if on_rejected is not None:
                    on_rejected(pn, None, str(exc))
                else:
                    LOG.warning("innodb: page %d skipped: %s", pn, exc)
                continue
            if pg is None:
                continue
            records = self._records_on_page(pg)
            origins = sorted(r["origin"] for r in records)
            heap_top = struct.unpack_from(">H", pg, 40)[0]
            slots = struct.unpack_from(">H", pg, 38)[0]
            page_end = len(pg) - F_TRAILER - 2 * slots
            if F_FIRST_USER <= heap_top <= page_end:
                page_end = heap_top
            for rec in records:
                if rec["deleted"] and not include_deleted:
                    continue
                origin = rec["origin"]
                header_size = 6 if rec["format"] == "redundant" else 5
                idx = bisect_right(origins, origin)
                end = min(page_end, origins[idx] - header_size) if idx < len(origins) else page_end
                try:
                    if rec["format"] == "redundant":
                        parsed = self._parse_record_redundant(pg, origin, cols, pk_count, end=end)
                    else:
                        parsed = self._parse_record_compact(
                            pg, origin, cols, pk_count, end=end,
                            lob_limits=None if external_columns else (max_lob_pages, max_lob_bytes))
                except InnoDBError as exc:
                    if on_rejected is not None:
                        on_rejected(pn, origin, str(exc))
                    continue
                if parsed is None:
                    if on_rejected is not None:
                        on_rejected(pn, origin, "record does not fit the physical layout")
                    continue
                if external_columns:
                    parsed = self.resolve_lob_columns(
                        parsed, cols, external_columns,
                        max_lob_pages=max_lob_pages,
                        max_lob_bytes=max_lob_bytes)
                if seen is not None:
                    key = (pg[F_SPACE_ID:F_SPACE_ID+4], pg[F_PAGE_INDEX_ID:F_PAGE_INDEX_ID+8],
                           _row_key(parsed, cols, rec["deleted"]))
                    if key in seen:
                        continue
                    seen.add(key)
                parsed["_page"] = pn
                parsed["_deleted"] = rec["deleted"]
                yield parsed
                emitted += 1
                if limit and emitted >= limit:
                    return

    # ------------------------------------------------------------- records
    def view_scan_page(self, number, skip_corrupt=True, index_id=None, *, report_checksum=False):
        """Return a usable logical leaf page for the ordinary file scanner."""
        from mysqlrec.pagereader import FIL_PAGE_COMPRESSED

        raw = self.page(number)
        compressed = len(raw) >= 26 and struct.unpack_from(">H", raw, F_PAGE_TYPE)[0] == FIL_PAGE_COMPRESSED
        pg = self.view_page(number) if compressed else raw
        if len(pg) != self.page_size:
            raise InnoDBError("short index page")
        if (struct.unpack_from(">H", pg, F_PAGE_TYPE)[0] != FIL_PAGE_INDEX
                or struct.unpack_from(">H", pg, F_PAGE_LEVEL)[0]
                or (index_id is not None and struct.unpack_from(">Q", pg, F_PAGE_INDEX_ID)[0] != index_id)):
            return None
        if (skip_corrupt or compressed) and not page_report(pg, self.page_size)["ok"]:
            if compressed:
                raise InnoDBError("decompressed page checksum mismatch")
            if report_checksum:
                raise InnoDBError("checksum mismatch")
            LOG.warning("innodb: page %d failed checksum, skipped", number)
            return None
        return pg

    def records(self, page_no: int) -> List[Dict[str, Any]]:
        """Raw records of one page (origin + heap_no + deleted flag).

        Auto-detects COMPACT vs REDUNDANT row format (PAGE_N_HEAP bit 15) so
        5.7 system tables / legacy tables now decode instead of mis-parsing
        under the compact-only assumption."""
        return self._records_on_page(self.view_page(page_no))

    def _records_on_page(self, pg):
        try:
            from mysqlrec import rowfmt
            fmt = rowfmt.detect_format(pg)
            start = (rowfmt.F_INFIMUM_REDUNDANT if fmt == "redundant"
                     else F_INFIMUM)
            hdr_len = (rowfmt.REC_HEADER_REDUNDANT if fmt == "redundant"
                       else 5)
        except Exception:
            fmt, start, hdr_len = "compact", F_INFIMUM, 5
        out: List[Dict[str, Any]] = []
        off = start
        seen = set()
        first_user = F_FIRST_USER + (2 if fmt == "redundant" else 0)
        while start <= off and off + hdr_len <= self.page_size:
            if off in seen:
                break
            seen.add(off)
            if fmt == "redundant":
                field = int.from_bytes(pg[off - 6:off - 2], "big")
                nxt = int.from_bytes(pg[off - 2:off], "big")
                status = STATUS_ORDINARY
                deleted = bool((field >> 29) & 1)
                heap_no = (field >> 11) & 0x1FFF
            else:
                field = int.from_bytes(pg[off - 5:off - 2], "big")
                nxt = int.from_bytes(pg[off - 2:off], "big", signed=True)
                status = field & 0x7
                deleted = bool((field >> 20) & INFO_DELETED)
                heap_no = (field >> 3) & 0x1FFF
            if status == STATUS_ORDINARY and off >= first_user:
                out.append({"origin": off, "heap_no": heap_no,
                            "deleted": deleted, "format": fmt})
            if nxt == 0:
                break
            off = nxt if fmt == "redundant" else (off + nxt) & 0xffff
        return out

    # --------------------------------------------------------------- parse
    def parse_record(self, page_no: int, origin: int,
                     cols: Sequence[Column], pk_count: int = 1, *,
                     page_image=None, external_fields=None
                     ) -> Optional[Dict[str, Any]]:
        """Decode one record into {column: value} using the column spec.

        Dispatches on row format (COMPACT/DYNAMIC vs REDUNDANT)."""
        pg = self.view_page(page_no) if page_image is None else page_image
        if origin <= 0 or origin >= self.page_size:
            return None
        try:
            from mysqlrec import rowfmt
            fmt = rowfmt.detect_format(pg)
        except Exception:
            fmt = "compact"
        if fmt == "redundant":
            return self._parse_record_redundant(pg, origin, cols, pk_count)
        return self._parse_record_compact(pg, origin, cols, pk_count,
                                          external_fields=external_fields)

    def _parse_record_compact(self, pg: bytes, origin: int,
                              cols: Sequence[Column], pk_count: int = 1,
                              *, end=None, lob_limits=None,
                              external_fields=None) -> Optional[Dict[str, Any]]:
        """Decode reversed lengths, consuming entries only for non-NULL fields."""
        end = len(pg) if end is None else end
        bitmap_bytes = (sum(c.nullable for c in cols) + 7) // 8
        bitmap = origin - 5 - bitmap_bytes
        if bitmap < 0 or origin > end:
            return None
        length_byte = bitmap - 1
        nullable_idx = 0
        pos = origin
        out = {}
        for idx, col in enumerate(cols):
            if idx == pk_count:
                pos += TRX_ROLL_LEN
                if pos > end:
                    return None
            if col.nullable:
                is_null = pg[origin - 6 - nullable_idx // 8] & (1 << (nullable_idx % 8))
                nullable_idx += 1
                if is_null:
                    out[col.name] = None
                    continue
            external = False
            if col.is_varlen:
                if length_byte < 0:
                    return None
                length = pg[length_byte]
                length_byte -= 1
                if (col.size > 255 or col.kind in ("blob", "json", "geometry")) and length & 0x80:
                    if length_byte < 0:
                        return None
                    external = bool(length & 0x40)
                    length = ((length & 0x3f) << 8) | pg[length_byte]
                    length_byte -= 1
            else:
                length = col.fixed_size
            if length < 0 or pos + length > end or (external and length < 20):
                return None
            raw = pg[pos:pos + length]
            pos += length
            if external:
                if lob_limits is None:
                    if external_fields is not None:
                        external_fields.add(col.name)
                    out[col.name] = raw
                    continue
                raw = self._restore_compact_lob(raw, pg, *lob_limits)
                if col.kind == "blob" and col.charset != "binary":
                    out[col.name] = decode_text(raw, col.charset)
                    continue
            out[col.name] = decode_value(col, raw)
        return out

    def _restore_compact_lob(self, raw, pg, max_pages, max_bytes):
        from mysqlrec.lob import LobError, PT_BLOB, read_lob_checked

        prefix, ref = raw[:-20], raw[-20:]
        space, root, header, size = struct.unpack(">IIIQ", ref)
        if (header != 38 or not size or len(prefix) + size > max_bytes
                or space != struct.unpack_from(">I", pg, F_SPACE_ID)[0]):
            raise InnoDBError("unsupported or invalid external BLOB reference")

        scanner = self

        class LegacyPages:
            remaining = size
            previous = None

            def page(self, number):
                page = scanner.page(number)
                if (len(page) != scanner.page_size
                        or struct.unpack_from(">I", page, F_PAGE_NO)[0] != number
                        or struct.unpack_from(">I", page, F_SPACE_ID)[0] != space
                        or struct.unpack_from(">H", page, F_PAGE_TYPE)[0] != PT_BLOB):
                    raise LobError("external BLOB page identity or payload bounds")
                if number != self.previous:
                    length, nxt = struct.unpack_from(">II", page, 38)
                    if not 0 < length <= min(self.remaining, len(page)-46-F_TRAILER):
                        raise LobError("external BLOB chunk length mismatch")
                    self.remaining -= length
                    if (nxt in (0, FIL_NULL)) != (self.remaining == 0):
                        raise LobError("external BLOB chain length mismatch")
                    self.previous = number
                return page

        try:
            return prefix + read_lob_checked(
                LegacyPages(), ref, self.page_size, max_pages=max_pages,
                max_lob_bytes=max_bytes - len(prefix))
        except LobError as exc:
            raise InnoDBError("external BLOB page %d: %s" % (root, exc)) from exc

    def _parse_record_redundant(self, pg: bytes, origin: int,
                                cols: Sequence[Column], pk_count: int = 1,
                                *, end=None) -> Optional[Dict[str, Any]]:
        """Decode REDUNDANT cumulative offsets, including the two system fields."""
        if origin < 6:
            return None
        field = int.from_bytes(pg[origin - 6:origin - 2], "big")
        count = len(cols) + 2
        width = 1 if field & 1 else 2
        if ((field >> 1) & 0x3ff) != count or origin - 6 - count * width < 0:
            return None
        end = len(pg) if end is None else end
        out = {}
        pos = origin
        layout = [*cols[:pk_count], None, None, *cols[pk_count:]]
        for i, col in enumerate(layout):
            addr = origin - 6 - width * (i + 1)
            entry = int.from_bytes(pg[addr:addr + width], "big")
            is_null = bool(entry & (0x80 if width == 1 else 0x8000))
            if width == 2 and entry & 0x4000:
                return None
            stop = origin + (entry & (0x7f if width == 1 else 0x3fff))
            if not pos <= stop <= end:
                return None
            raw = pg[pos:stop]
            pos = stop
            if col is None:
                if is_null or len(raw) != (6 if i == pk_count else 7):
                    return None
            elif is_null:
                if not col.nullable:
                    return None
                out[col.name] = None
            else:
                if not col.is_varlen and len(raw) != col.fixed_size:
                    return None
                out[col.name] = decode_value(col, raw)
        return out

    # --------------------------------------------------------------- check
    def page_report(self, n: int) -> Dict[str, Any]:
        """Checksum / structural report of one page."""
        rep = page_report(self.page(n), self.page_size)
        rep["page"] = n
        return rep

    def check(self) -> Dict[str, Any]:
        """Page-level health check of the whole file."""
        types: Dict[str, int] = {}
        bad: List[Dict[str, Any]] = []
        used = 0
        for n in range(self.num_pages):
            pg = self.page(n)
            if len(pg) < self.page_size:
                break
            rep = page_report(pg, self.page_size)
            if rep["empty"]:
                continue
            used += 1
            types[rep["type_name"]] = types.get(rep["type_name"], 0) + 1
            if not rep["ok"]:
                rep["page"] = n
                bad.append(rep)
        return {"file": self.path, "page_size": self.page_size,
                "pages_total": self.num_pages, "pages_used": used,
                "types": types, "bad_pages": bad}

    def fix_page(self, n: int) -> bytes:
        """Return page ``n`` with a recomputed checksum (page bytes only)."""
        buf = bytearray(self.page(n))
        write_checksum(buf, self.page_size)
        return bytes(buf)

    # ---------------------------------------------------------------- scan
    def scan(self, cols: Sequence[Column], pk_count: int = 1,
             include_deleted: bool = False, limit: int = 0,
             pages: Optional[Sequence[int]] = None,
             skip_corrupt: bool = True,
             external_columns: Optional[Sequence[str]] = None,
             max_lob_pages: int = 4096,
             max_lob_bytes: int = 256 * 1024 * 1024) -> List[Dict[str, Any]]:
        """Salvage rows from every leaf (level 0) index page.

        Pages whose own checksum does not validate are skipped by default:
        their record chain is unreliable and produces garbage rows.  Pass
        ``skip_corrupt=False`` to try them anyway.
        """
        return list(self.iter_rows(cols, pk_count=pk_count,
                                   include_deleted=include_deleted,
                                   limit=limit, pages=pages,
                                   skip_corrupt=skip_corrupt,
                                   external_columns=external_columns,
                                   max_lob_pages=max_lob_pages,
                                   max_lob_bytes=max_lob_bytes))


# ---------------------------------------------------------------------------
# module level helpers (usable on a single page carved out of a raw image)
# ---------------------------------------------------------------------------
def _zip_scalar(col, value, text_codec):
    """A present field must never silently become a SQL NULL."""
    if col.kind in ("varchar", "char"):
        if col.size and len(value) > col.size:
            raise ValueError("text exceeds declared byte width")
        if col.collation_id == 63:
            return value.hex()
        codec = text_codec or col.charset
        if codec == "binary":
            return value.hex()
        if codec == "latin1":
            return decode_text(value, codec)
        return value.decode(codec, "strict")
    if col.kind in ("enum", "set", "bit"):
        code = int.from_bytes(value, "big")
        if col.kind == "enum" and not 1 <= code <= len(col.enum_values):
            raise ValueError("unknown ENUM ordinal")
        if col.kind == "set" and code.bit_length() > len(col.enum_values):
            raise ValueError("unknown SET member")
        if col.kind == "bit" and col.size and code.bit_length() > col.size:
            raise ValueError("BIT padding is nonzero")
    if col.kind == "decimal":
        return decode_decimal(value, col.precision, col.scale, strict=True)
    if col.kind == "date":
        return decode_date(value, strict=True)
    if col.kind in ("time", "datetime", "timestamp"):
        decoder = {"time": decode_time2, "datetime": decode_datetime2,
                   "timestamp": decode_timestamp2}[col.kind]
        result = decoder(value, col.fsp, strict=True)
    else:
        result = decode_value(col, value)
    if result is None or (isinstance(result, float) and not math.isfinite(result)):
        raise ValueError("invalid " + col.kind)
    return result


def _zip_values(rec, desc, cols, pk_count, text_codec=None, missing=None, evidence=None,
                *, binary_exact=False):
    """Expand coalesced fixed fields, enforcing boundaries on both sides of TRX."""
    result = {}
    idx = pos = 0
    external = {e["field_group"]: e for e in rec["external"]}
    raw = rec["raw"]
    for j, (field, length) in enumerate(zip(desc["fields"], rec["group_lengths"])):
        if j == desc["trx_id_column"]:
            if idx != pk_count or length is None or length < 13:
                raise ValueError("primary key width mismatch")
            pos += 13
            length -= 13
            if not length:
                continue
        end = pos + (length or 0)
        while True:
            if idx >= len(cols):
                raise ValueError("missing schema column")
            col = cols[idx]
            if col.nullable == field["not_null"] or col.is_varlen != (field["kind"] == "variable"):
                raise ValueError("column layout mismatch")
            idx += 1
            if length is None:
                result[col.name] = None
                break
            width = length if col.is_varlen else col.fixed_size
            if (not col.is_varlen and width <= 0) or pos+width > end or end > len(raw):
                raise ValueError("field exceeds group")
            value = raw[pos:pos+width]
            if j in external:
                item = external[j]
                if "value" not in item:
                    if missing is not None and "error" in item:
                        missing[col.name] = item["error"]
                        pos = end
                        break
                    raise ValueError(item.get("error", "external field requires BLOB=1"))
                value = item["value"]
            if binary_exact and (col.kind in ("blob", "hex") or
                                 (col.kind == "varchar" and col.charset == "binary")):
                if col.kind == "varchar" and len(value) > col.size:
                    raise ValueError("binary field exceeds declared width")
                result[col.name] = {"hex": value.hex()}
            elif col.kind == "json":
                try:
                    result[col.name] = decode_json(value, strict=True)
                except ValueError as exc:
                    if missing is None:
                        raise
                    missing[col.name] = str(exc)
                    if evidence is not None:
                        evidence.setdefault("invalid_json_hex", {})[col.name] = value.hex()
                else:
                    if result[col.name] is None and evidence is not None:
                        evidence.setdefault("json_null_columns", []).append(col.name)
            else:
                try:
                    result[col.name] = _zip_scalar(col, value, text_codec)
                except (ValueError, OverflowError, struct.error) as exc:
                    if missing is None:
                        raise
                    missing[col.name] = str(exc)
                    if evidence is not None:
                        evidence.setdefault("invalid_scalar_hex", {})[col.name] = value.hex()
            pos += width
            if pos == end:
                break
            if col.nullable or col.is_varlen:
                raise ValueError("unexpected grouped field")
    if idx != len(cols) or pos != len(raw):
        raise ValueError("schema does not cover record")
    return result


def _row_key(parsed: Dict[str, Any], cols: Sequence[Column],
             deleted: bool) -> bytes:
    """Hash of one decoded row (every column + delete flag).

    Only used to tell a stale page copy from a genuinely distinct row, so an
    8-byte digest keeps a million-row salvage in tens of MB instead of the
    hundreds a tuple set would cost.
    """
    h = hashlib.blake2b(digest_size=8)
    for c in cols:
        v = parsed.get(c.name)
        h.update(b"\x00" if v is None else str(v).encode("utf-8", "replace"))
        h.update(b"\x01")
    h.update(b"\x02" if deleted else b"\x03")
    return h.digest()


def parse_record_bytes(pg: bytes, origin: int, cols: Sequence[Column],
                       pk_count: int = 1, page_size: int = 0
                       ) -> Optional[Dict[str, Any]]:
    """Decode one record of a raw page image (no scanner / file needed)."""
    return InnodbScanner.from_bytes(pg, page_size or len(pg)).parse_record(
        0, origin, cols, pk_count)


def page_report(pg: bytes, page_size: int = 0) -> Dict[str, Any]:
    """Structural + checksum report of one raw page.

    ``empty``  - page is all zero (never allocated / freshly truncated)
    ``ok``     - checksum matches and the header fields look sane
    """
    ps = page_size or len(pg)
    if len(pg) < ps:
        return {"empty": True, "ok": False, "type": 0, "type_name": "SHORT",
                "page_no": -1, "space_id": -1, "stored": 0, "calc": 0,
                "reason": "truncated"}
    ptype = struct.unpack_from(">H", pg, F_PAGE_TYPE)[0]
    page_no = struct.unpack_from(">I", pg, F_PAGE_NO)[0]
    space_id = struct.unpack_from(">I", pg, F_SPACE_ID)[0]
    lsn = struct.unpack_from(">Q", pg, F_LSN)[0]
    # truly empty = EVERY byte zero.  The old prefix check (header+trailer
    # area) misjudged a page whose front half was overwritten (its records
    # in the upper half are still carvable - deep record carving) as
    # "empty" and silently dropped it.
    empty = not any(pg)
    if empty:
        return {"empty": True, "ok": True, "type": ptype,
                "type_name": PAGE_TYPES.get(ptype, "UNKNOWN"), "page_no": -1,
                "space_id": -1, "stored": 0, "calc": 0, "reason": "empty"}
    stored = page_stored_checksum(pg, ps)
    calc = page_checksum(pg, ps)
    # only a checksum mismatch means "damaged": an unrecognised page type is
    # just a type this tool does not know, never a corruption verdict
    ok = (stored == calc)
    reason = "" if ok else "checksum mismatch"
    index_id = -1
    if ptype == FIL_PAGE_INDEX and ps >= F_PAGE_INDEX_ID + 8:
        index_id = struct.unpack_from(">Q", pg, F_PAGE_INDEX_ID)[0]
    return {"empty": False, "ok": ok, "type": ptype,
            "type_name": PAGE_TYPES.get(ptype, "UNKNOWN(0x%04X)" % ptype),
            "page_no": page_no, "space_id": space_id, "lsn": lsn,
            "index_id": index_id, "level": (
                struct.unpack_from(">H", pg, F_PAGE_LEVEL)[0]
                if ptype == FIL_PAGE_INDEX else -1),
            "stored": stored, "calc": calc, "reason": reason}

def _export_zip_lob(directory, stem, item):
    """Write independent contiguous runs. Never fill gaps or publish torn files."""
    import os
    from tempfile import TemporaryDirectory
    exports = []
    errors = []

    def emit(offset, data, suffix):
        name = f"{stem}-{offset}.{suffix}"
        path = os.path.join(directory, name)
        try:
            with TemporaryDirectory(dir=directory, prefix=".lob-") as staging:
                temporary = os.path.join(staging, "piece")
                with open(temporary, "wb") as stream:
                    stream.write(data)
                os.link(temporary, path)
        except OSError as exc:
            errors.append(dict(file=name, offset=offset, length=len(data), error=str(exc)))
            return
        exports.append(dict(file=name, offset=offset, length=len(data),
                            sha256=hashlib.sha256(data).hexdigest()))

    if "value" in item:
        emit(0, item["value"], "bin")
    else:
        start = 0
        run = bytearray(item["prefix"])
        for piece in item.get("pieces", ()):
            if piece["offset"] != start + len(run):
                raise ValueError("noncontiguous ZLOB map")
            if "gap" in piece:
                if run:
                    emit(start, run, "part")
                run.clear()
                start = piece["offset"] + piece["length"]
            else:
                run.extend(bytes.fromhex(piece["hex"]))
        if run:
            emit(start, run, "part")
    return exports, errors

