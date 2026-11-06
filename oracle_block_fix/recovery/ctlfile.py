"""Control file (.ctl) offline parser - no DBMS, read-only.

Layout (byte-calibrated on Oracle 11.2.0.4 Linux x86-64, little-endian):

  block 0        control file header, block size u32 @0x14 (16384 for 8K dbs)
  block 1        DATABASE record: DBID u32 @+28, db name char[8] @+32
  record blocks  16KB, each opening with
                 [15 c2 00 00][u32 seq][u32 ?][ff ff 01 04][u32 first]
  entries (stride 524 bytes)
                 [u16 kind 3=redo 4=datafile 7=tempfile][u16 id]
                 [6 pad bytes][name path...][zero padding]
  tablespace entries (stride 204)
                 [u16 idx][u16 0][u16 ts#][u16 0][u16 name_len]
                 [name ... 30 bytes][zero padding]

Older/newer versions keep the same entry shapes; the parser validates each
candidate entry instead of trusting fixed offsets, so unknown records are
skipped rather than mis-parsed.
"""
from __future__ import annotations

import os
import re
import struct
from typing import Dict, List, Optional, Tuple

_CONTROL_BS_CANDIDATES = (16384, 8192, 4096, 32768)
_KIND_NAMES = {3: "logfile", 4: "datafile", 7: "tempfile"}


class ControlFile:
    """Parsed view of one control file copy."""

    def __init__(self, path: str):
        self.path = str(path)
        self.data = open(self.path, "rb").read()
        self.endian = "<"
        self.block_size = self._detect_block_size()
        self.dbid = 0
        self.dbname = ""
        self.datafiles: List[Tuple[int, str]] = []   # (file#, name)
        self.tempfiles: List[Tuple[int, str]] = []
        self.logfiles: List[Tuple[int, str]] = []    # (group#, name)
        self.tablespaces: List[Tuple[int, str]] = []  # (ts#, name)
        self._parse()

    # ------------------------------------------------------------- helpers
    def _u16(self, off: int) -> int:
        return struct.unpack_from(self.endian + "H", self.data, off)[0]

    def _u32(self, off: int) -> int:
        return struct.unpack_from(self.endian + "I", self.data, off)[0]

    def _detect_block_size(self) -> int:
        # block size u32 @0x14 (same field the datafile header uses)
        for endian in ("<", ">"):
            for bs in _CONTROL_BS_CANDIDATES:
                try:
                    v = struct.unpack_from(endian + "I", self.data, 0x14)[0]
                except struct.error:
                    continue
                if v == bs and len(self.data) % bs == 0:
                    self.endian = endian
                    return bs
        return _CONTROL_BS_CANDIDATES[0]

    # --------------------------------------------------------------- parse
    def _parse(self) -> None:
        self._parse_database_record()
        self._scan_file_entries()
        self._scan_tablespaces()

    def _parse_database_record(self) -> None:
        bs = self.block_size
        if len(self.data) < 2 * bs + 48:
            return
        rec = self.data[bs:2 * bs]
        try:
            dbid = struct.unpack_from(self.endian + "I", rec, 28)[0]
        except struct.error:
            return
        name = rec[32:40].split(b"\x00", 1)[0]
        if dbid and re.fullmatch(rb"[A-Za-z0-9_$#]{1,8}", name or b""):
            self.dbid = dbid
            self.dbname = name.decode("ascii")

    def _scan_file_entries(self) -> None:
        """Path entries: [u16 kind][u16 id][6 zero bytes][path...]."""
        seen = {"datafile": set(), "tempfile": set(), "logfile": set()}
        n = len(self.data)
        pat = re.compile(rb"[/\\][\w .:/\\\-$#]{5,513}?"
                         rb"\.(?:dbf|DBF|ora|ORA|log|LOG)\x00")
        for m in pat.finditer(self.data):
            name_off = m.start()
            if name_off < 10:
                continue
            kind = self._u16(name_off - 10)
            ident = self._u16(name_off - 8)
            if self.data[name_off - 6:name_off] != b"\x00" * 6:
                continue
            if kind not in _KIND_NAMES or ident == 0 or ident > 65534:
                continue
            name = m.group(0)[:-1].decode("ascii", "replace")
            if name in seen[_KIND_NAMES[kind]]:
                continue
            seen[_KIND_NAMES[kind]].add(name)
            entry = (ident, name)
            if kind == 4:
                self.datafiles.append(entry)
            elif kind == 7:
                self.tempfiles.append(entry)
            else:
                self.logfiles.append(entry)
        self.datafiles.sort()
        self.tempfiles.sort()
        self.logfiles.sort()

    def _scan_tablespaces(self) -> None:
        """Tablespace entries: [u16 idx][u16 0][u16 ts#][u16 0][u16 len]
        [name <= 30][zero padding]."""
        seen = set()
        n = len(self.data)
        name_re = re.compile(rb"[A-Za-z0-9_$#]{1,30}")
        for m in name_re.finditer(self.data):
            off = m.start()
            ln = len(m.group(0))
            if off < 10 or off + ln + 8 > n:
                continue
            if self._u16(off - 2) != ln:
                continue
            if self.data[off + ln:off + ln + 8] != b"\x00" * 8:
                continue
            if self._u16(off - 4) != 0 or self._u16(off - 8) != 0:
                continue
            ts_no = self._u16(off - 6)
            if ts_no > 65534:
                continue
            name = m.group(0).decode("ascii")
            if (ts_no, name) in seen:
                continue
            seen.add((ts_no, name))
            self.tablespaces.append((ts_no, name))
        self.tablespaces.sort()

    # ---------------------------------------------------------------- info
    def info(self) -> Dict[str, object]:
        return {
            "path": self.path,
            "dbid": self.dbid,
            "dbname": self.dbname,
            "block_size": self.block_size,
            "datafiles": self.datafiles,
            "tempfiles": self.tempfiles,
            "logfiles": self.logfiles,
            "tablespaces": self.tablespaces,
        }
