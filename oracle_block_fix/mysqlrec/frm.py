"""mysqlrec.frm - parse MySQL 5.6 / 5.7 ``.frm`` files for the data dictionary.

In MySQL 8.0 the dictionary moved into SDI JSON (see ``mysqlrec.sdi``); in 5.6/5.7
it still lived in the per-table ``.frm`` file.  This module turns a ``.frm`` into
the same :class:`~mysqlrec.innodb.Column` list the rest of the recovery pipeline
consumes, so ``unload`` / ``recover`` work identically across versions.

The layout implemented here was calibrated against a real MySQL 5.7.44 server
(the live test writes the table, copies the ``.frm`` and parses it back):

* ``frm_type``       2 bytes  @ 0     0x01FE = table, 0x5954 = view
* ``HEADER_FORMAT``  64 bytes @ 2     IO_SIZE / tmp_key_length / rec_length /
                                      key_info_length / MYSQL_VERSION_ID ...
* ``KEY``            @ IO_SIZE        index (and PRIMARY key) descriptors
* ``record``         computed        rec_header(26) + 54 bytes + column names
                                      + 17 bytes of metadata per column

The record block start is derived, not fixed::

    record_offset = IO_SIZE + tmp_key_length + rec_length
    block = ((record_offset + key_info_length) // IO_SIZE + 1) * IO_SIZE + 258

Column *names* live in the block right after ``rec_header``: each entry is a
1-byte length (counting its NUL) followed by that many bytes, padded to a
4-byte boundary except for the last entry.
"""
from __future__ import annotations

import os
import struct
from typing import List, Tuple

from core.constants import LOG
from mysqlrec.innodb import Column

# legacy MySQL field-type enum -> (recovery kind, fixed byte width)
# varchar/char widths come from the per-column field_length instead.
_FRM_TYPE = {
    0:   ("decimal", 0),   1:  ("int", 1),   2:  ("int", 2),
    3:   ("int", 4),       4:  ("float", 4), 5:  ("double", 8),
    6:   ("int", 1),       7:  ("timestamp", 4), 8: ("int", 8),
    9:   ("int", 3),      10:  ("date", 3),  11: ("time", 3),
    12:  ("datetime", 5), 13:  ("int", 1),   14: ("date", 3),
    15:  ("varchar", 0),  16:  ("hex", 1),   17: ("timestamp", 4),
    18:  ("datetime", 5), 19:  ("time", 3),  246: ("decimal", 0),
    247: ("int", 1),      248: ("int", 2),   249: ("blob", 255),
    250: ("blob", 256),   251: ("blob", 256), 252: ("blob", 256),
    253: ("varchar", 0),  254: ("char", 0),  255: ("blob", 256),
}

# field flags (see MySQL field.h)
_UNSIGNED_FLAG = 0x0020
# per-column "flags_extra" byte in the .frm record block: 0x40 == NOT NULL,
# 0x80 == nullable (verified against 5.7.44 across NOT NULL / nullable and
# PK / non-PK columns - it does *not* mark the primary key)
_NOT_NULL_EXTRA = 0x40

_FRM_TYPE_TABLE = 0x01FE
_HEADER_OFF = 2          # frm_type is 2 bytes, header follows
_REC_HEADER_LEN = 26     # 13 x uint16
_NAMES_PREFIX = 54       # 7 + fields_per_screen(1) + 46 bytes before the names
_COL_DATA_LEN = 17       # per-column metadata record


def _u16(data: bytes, off: int) -> int:
    return struct.unpack_from("<H", data, off)[0]


def parse_frm(path: str) -> Tuple[List[Column], int, str, str]:
    """Return ``(columns, pk_count, db_name, table_name)`` from a 5.6/5.7 .frm.

    ``pk_count`` is the number of user columns in the PRIMARY key (0 when the
    table has no explicit key); the record decoder uses it to skip the 6+7 byte
    DB_TRX_ID / DB_ROLL_PTR pair that InnoDB appends after the key columns.

    Raises ``ValueError`` on a file that is not a recognisable table .frm.
    """
    with open(path, "rb") as fh:
        data = fh.read()
    if len(data) < 0x200 or _u16(data, 0) != _FRM_TYPE_TABLE:
        raise ValueError("%s is not a MySQL table .frm (bad magic)" % path)

    io_size = _u16(data, _HEADER_OFF + 4)
    tmp_key_length = _u16(data, _HEADER_OFF + 12)
    rec_length = _u16(data, _HEADER_OFF + 14)
    key_info_length = _u16(data, _HEADER_OFF + 26)
    if not (512 <= io_size <= 65536):
        raise ValueError("%s: implausible IO_SIZE %d" % (path, io_size))

    record_offset = io_size + tmp_key_length + rec_length
    block = ((record_offset + key_info_length) // io_size + 1) * io_size + 258
    if block + _REC_HEADER_LEN > len(data):
        raise ValueError("%s: record block 0x%X past EOF" % (path, block))
    ncols = _u16(data, block)
    if not (1 <= ncols <= 4096):
        raise ValueError("%s: implausible column count %d" % (path, ncols))

    names, pos = _read_names(data, block + _REC_HEADER_LEN + _NAMES_PREFIX, ncols)
    if pos + ncols * _COL_DATA_LEN > len(data):
        raise ValueError("%s: column metadata past EOF" % path)

    cols: List[Column] = []
    for i in range(ncols):
        rec = data[pos + i * _COL_DATA_LEN: pos + (i + 1) * _COL_DATA_LEN]
        field_length = rec[2]
        flags = rec[8]
        extra = rec[9]
        field_type = rec[13]
        kind, size = _FRM_TYPE.get(field_type, ("blob", 256))
        if kind in ("varchar", "char"):
            size = field_length or 1
        if kind == "int" and (flags & _UNSIGNED_FLAG):
            kind = "uint"
        cols.append(Column(names[i], kind, size,
                           nullable=not (extra & _NOT_NULL_EXTRA)))

    pk = _primary_key_count(data, io_size)

    db_name = os.path.basename(os.path.dirname(os.path.abspath(path)))
    table_name = os.path.basename(path)
    if table_name.lower().endswith(".frm"):
        table_name = table_name[:-4]
    return cols, pk, db_name, table_name


def _primary_key_count(data: bytes, io_size: int) -> int:
    """Number of user columns in the PRIMARY key (0 == hidden DB_ROW_ID).

    The per-column metadata does not mark the key, so the KEY section at
    ``IO_SIZE`` is walked instead: each index descriptor is followed by its
    key parts (``field_num`` is 1-based) and then a 0xFF-delimited list of
    index names.  Only a key actually named ``PRIMARY`` counts - a table with
    merely a UNIQUE key still clusters on the hidden row id.
    """
    p = io_size
    if p >= len(data):
        return 0
    nk = data[p]
    p += 1
    if nk & 0x80:                       # > 127 keys: variable-length encoding
        if p >= len(data):
            return 0
        nk = (data[p] << 7) | (nk & 0x7F)
        p += 1 + 4
    else:
        p += 5
    keys: List[List[int]] = []
    for _ in range(nk):
        if p + 8 > len(data):
            break
        nparts = data[p + 4]
        p += 8
        parts: List[int] = []
        for _ in range(nparts):
            if p + 9 > len(data):
                break
            parts.append((_u16(data, p) & 0x3FFF) - 1)   # 1-based -> index
            p += 9
        keys.append(parts)
    if p < len(data) and data[p] == 0xFF:               # end of key section
        p += 1
    names: List[str] = []
    while len(names) < nk:
        end = data.find(b"\xFF", p)
        if end <= p:
            break
        names.append(data[p:end].decode("utf-8", "replace"))
        p = end + 1
    for name, parts in zip(names, keys):
        if name.upper() == "PRIMARY":
            return len(parts)
    return 0


def _read_names(data: bytes, off: int, ncols: int) -> Tuple[List[str], int]:
    """Parse the NUL-terminated column-name block; return (names, next offset).

    Each entry is ``[len:1][name:len-1][NUL]`` and, except for the final entry,
    is padded to a 4-byte boundary (so ``len + 3`` bytes total).
    """
    names: List[str] = []
    pos = off
    for i in range(ncols):
        ln = data[pos] if pos < len(data) else 0
        if ln == 0 or pos + ln > len(data):
            raise ValueError("bad column-name block at 0x%X" % pos)
        names.append(data[pos + 1:pos + ln].decode("utf-8", "replace"))
        pos += ln + (1 if i == ncols - 1 else 3)
    return names, pos
