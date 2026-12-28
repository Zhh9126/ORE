"""Inventory classic Oracle EXP metadata and export framed table streams."""
from __future__ import annotations

import csv
import mmap
import os
import re
import struct
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Dict, List

from core import constants as C

_TABLE_MARKER = b"EXP:TABLE:"

# ---------------------------------------------------------------------------
# real Oracle dump formats (v1.3)
#
#   classic exp : file starts with b"EXPORT:V" + version + charset id (u16 BE)
#   Data Pump   : file starts with b"MPFILE:V" + version (format is opaque)
#
# Classic EXP exposes readable CREATE TABLE metadata. Native row extraction
# and Data Pump metadata decoding are outside this parser's format support.
# ---------------------------------------------------------------------------
EXP_MAGIC = b"EXPORT:V"
DPUMP_MAGIC = b"MPFILE:V"

CHARSETS: Dict[int, str] = {
    1: "US7ASCII", 2: "WE8DEC", 31: "WE8ISO8859P1", 46: "WE8ISO8859P15",
    850: "ZHS16GBK", 852: "ZHT16BIG5", 871: "UTF8", 873: "AL32UTF8",
    2000: "AL16UTF16",
}

_EXP_CODECS = {1: "ascii", 31: "latin-1", 46: "iso8859-15",
               850: "gbk", 852: "big5", 873: "utf-8"}
_BARE_IDENT = rb"[A-Za-z][A-Za-z0-9_$#]{0,127}"
_IDENT = rb'(?:"(?:[^"\x00\r\n]|""){1,512}"|' + _BARE_IDENT + rb")"
_SPACE = rb"[ \t\r\n]{0,128}"
_CREATE_TABLE = re.compile(
    rb"(?<![^\x00\r\n;])[ \t]{0,128}CREATE[ \t\r\n]{1,128}TABLE[ \t\r\n]{1,128}("
    + _IDENT + rb")(?:" + _SPACE + rb"\." + _SPACE + rb"(" + _IDENT + rb"))?"
    + _SPACE + rb"\(", re.IGNORECASE)


@contextmanager
def _new_csv(out: Path):
    """Make a completed CSV visible without replacing any existing path."""
    out.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=out.parent, prefix=".dump-") as staging:
        candidate = Path(staging) / "export.csv"
        with candidate.open("w", newline="", encoding="utf-8") as stream:
            yield csv.writer(stream)
        os.link(candidate, out)


class RealDumpParser:
    """Header/metadata parser for real Oracle export dumps."""

    def __init__(self, path: str, output: str = ""):
        self.path = Path(path)
        self.output = Path(output) if output else None

    def parse(self) -> Dict[str, object]:
        if not self.path.exists():
            raise C.ObfIOError("Error: dump file not found: %s" % self.path)
        with open(self.path, "rb") as f:
            head = f.read(4096)
            if head.startswith(EXP_MAGIC):
                with mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as data:
                    return self._parse_exp(head, data)
        if head.startswith(DPUMP_MAGIC):
            return self._parse_dpump(head)
        raise C.ObfIOError("Error: not a real Oracle dump (missing EXPORT:V "
                           "/ MPFILE:V magic)")

    # ------------------------------------------------------------- classic exp
    def _parse_exp(self, head: bytes, data) -> Dict[str, object]:
        i = len(EXP_MAGIC)
        while i < min(24, len(head)) and (head[i:i + 1].isdigit()
                                          or head[i:i + 1] == b"."):
            i += 1
        version = head[len(EXP_MAGIC):i].decode("latin-1", "replace") \
            or "unknown"
        charset_id = 0
        if i + 2 <= len(head):
            charset_id = struct.unpack_from(">H", head, i)[0]
        tables, skipped = self._find_tables(data, _EXP_CODECS.get(charset_id, "ascii"))
        result: Dict[str, object] = {
            "kind": "exp",
            "version": version,
            "charset_id": charset_id,
            "charset": CHARSETS.get(charset_id, "unknown"),
            "tables": tables,
            "tables_found": len(tables),
            "undecodable_identifiers": skipped,
        }
        if self.output is not None:
            csv_path = self.output / (self.path.stem + "_tables.csv")
            self._write_tables_csv(csv_path, tables)
            result["csv"] = str(csv_path)
        return result

    # --------------------------------------------------------------- Data Pump
    def _parse_dpump(self, head: bytes) -> Dict[str, object]:
        i = len(DPUMP_MAGIC)
        while i < min(24, len(head)) and (head[i:i + 1].isdigit()
                                          or head[i:i + 1] == b"."):
            i += 1
        version = head[len(DPUMP_MAGIC):i].decode("latin-1", "replace") \
            or "unknown"
        return {
            "kind": "expdp",
            "version": version,
            "note": ("Data Pump format is proprietary/opaque; only the file "
                     "header is identified. Table metadata and row data "
                     "require a mounted source database or impdp."),
            "tables": [],
            "tables_found": 0,
        }

    # ------------------------------------------------------------- table meta
    @staticmethod
    def _find_tables(data, encoding):
        """Locate CREATE TABLE statements and extract qualified table names."""
        tables: List[Dict[str, object]] = []
        seen = set()
        skipped = 0
        for match in _CREATE_TABLE.finditer(data):
            parts = []
            display = []
            try:
                for token in match.groups():
                    if token is None:
                        continue
                    quoted = token.startswith(b'"')
                    if quoted:
                        token = token[1:-1].replace(b'""', b'"')
                    part = token.decode(encoding) if quoted else token.decode("ascii").upper()
                    parts.append(part)
                    if quoted and (not re.fullmatch(_BARE_IDENT, token) or part != part.upper()):
                        part = '"' + part.replace('"', '""') + '"'
                    display.append(part)
            except UnicodeDecodeError:
                skipped += 1
                continue
            key = tuple(parts)
            if key not in seen:
                seen.add(key)
                tables.append({"offset": match.end(match.lastindex), "name": ".".join(display)})
        return tables, skipped

    @staticmethod
    def _write_tables_csv(out: Path, tables: List[Dict[str, object]]) -> None:
        with _new_csv(out) as w:
            w.writerow(["name"])
            for t in tables:
                w.writerow([t["name"]])


class ExpParser:
    """Parses export dumps into per-table CSV files."""

    def __init__(self, path: str, output: str = ""):
        self.path = Path(path)
        self.output = Path(output) if output else self.path.parent

    # ------------------------------------------------------------------ parse
    def parse(self) -> Dict[str, object]:
        if not self.path.exists():
            raise C.ObfIOError("Error: dump file not found: %s" % self.path)
        with open(self.path, "rb") as f:
            data = f.read()
        ok = 0
        failures = []
        self.output.mkdir(parents=True, exist_ok=True)
        for idx, (name, cols, rows, error) in enumerate(self._extract_tables(data), start=1):
            path = None
            try:
                if not error or rows:
                    path = self._write_table_csv(name, idx, cols, rows, partial=bool(error))
            except OSError as exc:
                error = f"{error}; {exc}" if error else str(exc)
            if error:
                failures.append({"name": name, "reason": error, "csv": path})
            else:
                ok += 1
        return {"tables_ok": ok, "tables_failed": len(failures),
                "output": str(self.output), "failures": failures}

    # ------------------------------------------------------------ extraction
    def _extract_tables(self, data: bytes):
        """Find (table name, column count, rows) triples in the dump.

        Container layout (the same one used by the test fixtures and by the
        Go baseline's basic export path):

            b'EXP:TABLE:' <name> b'\\x00'
            u16 BE  column_count
            for each row:
                u16 BE  col_count_present   (0 = end of rows)
                for each column: u16 BE length + bytes
        """
        pos = 0
        while True:
            pos = data.find(_TABLE_MARKER, pos)
            if pos < 0:
                break
            pos += len(_TABLE_MARKER)
            name_end = data.find(b"\x00", pos, pos+129)
            if name_end <= pos:
                yield "<unreadable>", 0, [], "invalid or truncated table name"
                continue
            name = data[pos:name_end].decode("latin-1", "replace")
            pos = name_end + 1
            if pos + 2 > len(data):
                yield name, 0, [], "truncated column count"
                break
            ncols = struct.unpack_from(">H", data, pos)[0]
            pos += 2
            rows: List[List[bytes]] = []
            if not ncols:
                yield name, 0, rows, "invalid column count"
                continue
            error = "truncated table terminator"
            while pos + 2 <= len(data):
                row_start = pos
                present = struct.unpack_from(">H", data, pos)[0]
                pos += 2
                if present == 0:
                    error = ""
                    break
                if present != ncols:
                    error = "row column count does not match table header"
                    # Search for a new frame from the failed row boundary.
                    pos = row_start
                    break
                row: List[bytes] = []
                ok_row = True
                for _ in range(present):
                    if pos + 2 > len(data):
                        ok_row = False
                        break
                    ln = struct.unpack_from(">H", data, pos)[0]
                    pos += 2
                    if pos + ln > len(data):
                        ok_row = False
                        break
                    row.append(data[pos:pos + ln])
                    pos += ln
                if not ok_row:
                    error = "truncated row"
                    pos = row_start
                    break
                rows.append(row)
            yield name, ncols, rows, error

    # ---------------------------------------------------------------- output
    def _write_table_csv(self, name: str, idx: int, cols: int,
                         rows: List[List[bytes]], *, partial=False) -> Path:
        safe = "".join(ch if ch.isalnum() or ch in "_-." else "_" for ch in name)
        suffix = ".partial.csv" if partial else ".csv"
        out = self.output / ("%s_%d%s" % (safe, idx, suffix))
        with _new_csv(out) as writer:
            writer.writerow(["COL%d" % (i + 1) for i in range(cols)])
            for row in rows:
                writer.writerow([c.decode("latin-1", "replace") for c in row])
        return out
