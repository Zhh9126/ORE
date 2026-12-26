"""ExpParser: basic classic exp / expdp dump parsing.

v1.0 scope (per the approved decision): recognize the classic exp triple
(table name, column count, row data) and export each table to a per-table CSV
named '%s_%d.csv'.  Complex types (LOB/CLOB/nested/partitioned tables) are
left as a documented TODO and do not block the basic export path.
"""
from __future__ import annotations

import csv
import struct
from pathlib import Path
from typing import Dict, List, Tuple

from core import constants as C

_TABLE_MARKER = b"EXP:TABLE:"

# ---------------------------------------------------------------------------
# real Oracle dump formats (v1.3)
#
#   classic exp : file starts with b"EXPORT:V" + version + charset id (u16 BE)
#   Data Pump   : file starts with b"MPFILE:V" + version (format is opaque)
#
# We parse the header (version / charset), extract the CREATE TABLE metadata
# that classic exp embeds as SQL text, and clearly report the limits - full
# data-row extraction from real dmp files stays documented future work.
# ---------------------------------------------------------------------------
EXP_MAGIC = b"EXPORT:V"
DPUMP_MAGIC = b"MPFILE:V"

CHARSETS: Dict[int, str] = {
    1: "US7ASCII", 2: "WE8DEC", 31: "WE8ISO8859P1", 46: "WE8ISO8859P15",
    850: "ZHS16GBK", 852: "ZHT16BIG5", 871: "UTF8", 873: "AL32UTF8",
    2000: "AL16UTF16",
}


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
            return self._parse_exp(head)
        if head.startswith(DPUMP_MAGIC):
            return self._parse_dpump(head)
        raise C.ObfIOError("Error: not a real Oracle dump (missing EXPORT:V "
                           "/ MPFILE:V magic)")

    # ------------------------------------------------------------- classic exp
    def _parse_exp(self, head: bytes) -> Dict[str, object]:
        i = len(EXP_MAGIC)
        while i < min(24, len(head)) and (head[i:i + 1].isdigit()
                                          or head[i:i + 1] == b"."):
            i += 1
        version = head[len(EXP_MAGIC):i].decode("latin-1", "replace") \
            or "unknown"
        charset_id = 0
        if i + 2 <= len(head):
            charset_id = struct.unpack_from(">H", head, i)[0]
        tables = self._find_tables(head)
        result: Dict[str, object] = {
            "kind": "exp",
            "version": version,
            "charset_id": charset_id,
            "charset": CHARSETS.get(charset_id, "unknown"),
            "tables": tables,
            "tables_found": len(tables),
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
    def _find_tables(head: bytes) -> List[Dict[str, object]]:
        """Locate CREATE TABLE statements and extract qualified table names."""
        tables: List[Dict[str, object]] = []
        seen = set()
        pos = 0
        while True:
            pos = head.find(b"CREATE TABLE", pos)
            if pos < 0:
                break
            pos += len(b"CREATE TABLE")
            while pos < len(head) and head[pos:pos + 1].isspace():
                pos += 1
            if pos >= len(head):
                break
            if head[pos:pos + 1] == b'"':
                end = head.find(b'"', pos + 1)
                if end < 0:
                    continue
                name = head[pos + 1:end].decode("latin-1", "replace")
                pos = end + 1
                # optional ."TABLE" continuation
                if head[pos:pos + 2] == b'."':
                    end2 = head.find(b'"', pos + 2)
                    if end2 > 0:
                        name += "." + head[pos + 2:end2].decode(
                            "latin-1", "replace")
                        pos = end2 + 1
            else:
                j = pos
                while j < len(head) and (head[j:j + 1].isalnum()
                                         or head[j:j + 1] in (b"_", b"$",
                                                              b"#")):
                    j += 1
                if j == pos:
                    continue
                name = head[pos:j].decode("latin-1", "replace")
                pos = j
            key = name.upper()
            if key not in seen:
                seen.add(key)
                tables.append({"offset": pos, "name": name})
        return tables

    @staticmethod
    def _write_tables_csv(out: Path, tables: List[Dict[str, object]]) -> None:
        import csv
        out.parent.mkdir(parents=True, exist_ok=True)
        with open(out, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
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
        tables = self._extract_tables(data)
        ok = 0
        failed = 0
        self.output.mkdir(parents=True, exist_ok=True)
        for idx, (name, cols, rows) in enumerate(tables, start=1):
            try:
                self._write_table_csv(name, idx, cols, rows)
                ok += 1
            except Exception:
                failed += 1
        return {"tables_ok": ok, "tables_failed": failed,
                "output": str(self.output)}

    # ------------------------------------------------------------ extraction
    def _extract_tables(self, data: bytes) -> List[Tuple[str, int, List[List[bytes]]]]:
        """Find (table name, column count, rows) triples in the dump.

        Container layout (the same one used by the test fixtures and by the
        Go baseline's basic export path):

            b'EXP:TABLE:' <name> b'\\x00'
            u16 BE  column_count
            for each row:
                u16 BE  col_count_present   (0 = end of rows)
                for each column: u16 BE length + bytes
        """
        tables: List[Tuple[str, int, List[List[bytes]]]] = []
        pos = 0
        while True:
            pos = data.find(_TABLE_MARKER, pos)
            if pos < 0:
                break
            pos += len(_TABLE_MARKER)
            name_end = data.find(b"\x00", pos)
            if name_end < 0 or name_end - pos > 128:
                continue
            name = data[pos:name_end].decode("latin-1", "replace")
            pos = name_end + 1
            if pos + 2 > len(data):
                break
            ncols = struct.unpack_from(">H", data, pos)[0]
            pos += 2
            rows: List[List[bytes]] = []
            while pos + 2 <= len(data):
                present = struct.unpack_from(">H", data, pos)[0]
                pos += 2
                if present == 0:
                    break
                if present != ncols:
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
                    break
                rows.append(row)
            tables.append((name, ncols, rows))
        return tables

    # ---------------------------------------------------------------- output
    def _write_table_csv(self, name: str, idx: int, cols: int,
                         rows: List[List[bytes]]) -> Path:
        safe = "".join(ch if ch.isalnum() or ch in "_-." else "_" for ch in name)
        out = self.output / ("%s_%d.csv" % (safe, idx))
        with open(out, "w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            writer.writerow(["COL%d" % (i + 1) for i in range(cols)])
            for row in rows:
                writer.writerow([c.decode("latin-1", "replace") for c in row])
        return out
