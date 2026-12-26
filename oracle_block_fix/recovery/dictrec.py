"""DictRecovery: dictionary row scanning and undelete (TAB$/USER$/BOOTSTRAP$).

v1.0 implements a pragmatic heuristic for C_OBJ# cluster rows: a row starts
with a flag byte (0x2c = normal, 0x3c = deleted), a lock byte, and a 2-byte
column count, followed by a printable table/object name.
"""
from __future__ import annotations

import csv
import struct
from pathlib import Path
from typing import Dict, List, Optional

from core import constants as C
from core.blockio import BlockIO

_ACTIVE_FLAG = 0x2C
_DELETED_FLAG = 0x3C


class DictRecovery:
    """Scans and undeletes dictionary rows."""

    def __init__(self, io: BlockIO, force: bool = False):
        self.io = io
        self.force = force

    # ------------------------------------------------------------------ rows
    def _find_rows(self, data: bytes, blk: int) -> List[Dict[str, object]]:
        rows: List[Dict[str, object]] = []
        endian = self.io.endian
        for off in range(0, len(data) - 8, 2):
            flag = data[off]
            if flag not in (_ACTIVE_FLAG, _DELETED_FLAG):
                continue
            lock = data[off + 1]
            cols = struct.unpack_from(endian + "H", data, off + 2)[0]
            if not (1 <= cols <= 64):
                continue
            name = self._extract_name(data, off + 4)
            if name is None:
                continue
            rows.append({
                "blk": blk,
                "off": off,
                "flag": flag,
                "lock": lock,
                "cols": cols,
                "name": name,
                "deleted": flag == _DELETED_FLAG,
            })
        return rows

    @staticmethod
    def _extract_name(data: bytes, start: int) -> Optional[str]:
        window = data[start:start + 160]
        i = 0
        while i < len(window):
            b = window[i]
            if 0x20 <= b < 0x7F:
                j = i
                while j < len(window) and 0x20 <= window[j] < 0x7F:
                    j += 1
                name = window[i:j].decode("latin-1")
                if 1 <= len(name) <= 30:
                    return name
                i = j
            else:
                i += 1
        return None

    # --------------------------------------------------------------- scantab
    def scantab(self, output: str = "") -> List[Dict[str, object]]:
        """Scan the whole file for TAB$ (C_OBJ# cluster) rows."""
        results: List[Dict[str, object]] = []
        n = self.io.num_blocks()
        for blk in range(1, n):
            data = self.io.read_raw(blk)
            results.extend(self._find_rows(data, blk))
        if output:
            self._write_csv(Path(output), results, "tab")
        return results

    # ---------------------------------------------------------------- undel*
    def _scan_all_blocks(self) -> List[Dict[str, object]]:
        results: List[Dict[str, object]] = []
        n = self.io.num_blocks()
        for blk in range(1, n):
            data = self.io.read_raw(blk)
            results.extend(self._find_rows(data, blk))
        return results

    def _write_csv(self, out: Path, rows: List[Dict[str, object]], tag: str) -> Path:
        out.parent.mkdir(parents=True, exist_ok=True)
        with open(out, "w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            writer.writerow(["blk", "off", "flag", "lock", "cols", "name", "deleted"])
            for r in rows:
                writer.writerow([r["blk"], r["off"], "0x%02x" % r["flag"],
                                 r["lock"], r["cols"], r["name"], int(r["deleted"])])
        return out

    def undel_tab(self, output_dir: str = "", force: bool = False) -> Dict[str, object]:
        return self._undel_generic("tab", output_dir, force)

    def undel_user(self, output_dir: str = "", force: bool = False) -> Dict[str, object]:
        return self._undel_generic("user", output_dir, force)

    def undel_bootstrap(self, output_dir: str = "", force: bool = False) -> Dict[str, object]:
        return self._undel_generic("bootstrap", output_dir, force)

    def _undel_generic(self, tag: str, output_dir: str = "",
                       force: bool = False) -> Dict[str, object]:
        """Scan rows, write a per-row CSV, and (with FORCE) flip deleted flags
        back to active in the datafile."""
        rows = self._scan_all_blocks()
        deleted = [r for r in rows if r["deleted"]]

        dir_path = Path(output_dir) if output_dir else Path(".")
        dir_path.mkdir(parents=True, exist_ok=True)
        csv_path = dir_path / ("%s_%s_1.csv" % (self.io.path.stem, tag))
        self._write_csv(csv_path, rows, tag)

        recovered = 0
        written_back = False
        if deleted and (force or self.force):
            self.io.check_write_permission()
            endian = self.io.endian
            by_block: Dict[int, List[Dict[str, object]]] = {}
            for r in deleted:
                by_block.setdefault(r["blk"], []).append(r)
            for blk, blk_rows in by_block.items():
                original = self.io.read_raw(blk)
                data = bytearray(original)
                for r in blk_rows:
                    if data[r["off"]] == _DELETED_FLAG:
                        data[r["off"]] = _ACTIVE_FLAG
                        recovered += 1
                self.io.check_write_permission()
                self.io.backup_block(blk, original)
                self.io.write_block(blk, bytes(data), backup=False)
            written_back = True

        return {
            "tag": tag,
            "rows_found": len(rows),
            "deleted": len(deleted),
            "recovered": recovered,
            "written_back": written_back,
            "csv": str(csv_path),
        }

    def undel_dict(self, output_dir: str = "", force: bool = False) -> Dict[str, object]:
        """One-shot recovery of tab$ + user$ + bootstrap$ rows."""
        results = {
            "tab": self.undel_tab(output_dir, force),
            "user": self.undel_user(output_dir, force),
            "bootstrap": self.undel_bootstrap(output_dir, force),
        }
        total = sum(r["recovered"] for r in results.values())
        results["total_recovered"] = total
        return results
