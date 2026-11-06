"""Unloader: row-level data unload (CSV / sql*loader) and heuristic
dictionary scanning, layered on core.rowdata.

Typical workflows (ODU-style):
  * unload block  : dump rows from a block range (no dictionary needed)
  * unload table  : dump all blocks whose seg/obj (ktbbh.sid) == data object id
  * unload user   : dump every table of one owner via a heuristic dict scan
  * dict scan     : heuristic obj$ / tab$ / col$ row classification
  * dict bootstrap: dump bootstrap$ rows (SQL text) near the file header

All output is read-only: nothing in this module writes to the datafile.
"""
from __future__ import annotations

import csv
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from core import constants as C
from core.blockio import BlockIO
from core.rowdata import (TableDataBlock, decode_column_value, decode_text,
                          looks_like_number, looks_like_text,
                          ROW_FLAG_HEAD, ROW_FLAG_FIRST, ROW_FLAG_LAST,
                          ROW_FLAG_CONT_PREV)

FORMATS = ("csv", "sqlldr")


# ---------------------------------------------------------------------------
# heuristic classification helpers
# ---------------------------------------------------------------------------
def _is_name(raw) -> bool:
    return (raw is not None and len(raw) > 0 and 1 <= len(raw) <= 128
            and looks_like_text(raw) and raw.decode("utf-8", "replace").strip()
            != "")


def _is_small_num(raw) -> bool:
    return looks_like_number(raw)


def _num_int(raw, default: int = 0) -> int:
    """Best-effort int() of a NUMBER column; never raises."""
    try:
        return int(decode_column_value(raw, 2) or default)
    except (ValueError, OverflowError):
        return default


class Unloader:
    """Row unload + heuristic dictionary scan over one datafile."""

    def __init__(self, io: BlockIO):
        self.io = io

    # ------------------------------------------------------------------ scan
    def parse_block(self, block_no: int) -> Optional[TableDataBlock]:
        """Return a parsed TableDataBlock, or None when not a table block."""
        if block_no < 0 or block_no >= self.io.num_blocks():
            return None
        odb = TableDataBlock(self.io.read_raw(block_no),
                             self.io.block_size, self.io.endian)
        return odb if odb.valid else None

    def iter_table_blocks(self, start: int = 2, end: int = 0):
        """Yield (block_no, TableDataBlock) for every parsable table block."""
        n = self.io.num_blocks()
        if end <= 0 or end >= n:
            end = n - 1
        for bno in range(max(2, start), end + 1):
            odb = self.parse_block(bno)
            if odb is not None:
                yield bno, odb

    # ---------------------------------------------------------------- unload
    def _collect_rows(self, blocks_iter, objd: Optional[int], types,
                      include_deleted: bool, limit: int,
                      extra_objd: bool = False,
                      scn_min: int = 0, scn_max: int = 0
                      ) -> Tuple[List[List[str]], int, int, int, int]:
        """Shared row collection: returns (rows, scanned, hit, del_skip, ncols).

        Chained / multi-piece rows are reassembled: every piece that is not
        the last data piece carries an nrid pointer, so a logical row is
        head -> nrid -> ... -> LAST.  Without this, a 10-piece row was emitted
        as 10 bogus rows (1 -> 10) and every column was 6 bytes misaligned.
        """
        rows_out: List[List[str]] = []
        blocks_hit = 0
        blocks_scanned = 0
        deleted_skipped = 0
        ncols_max = 0
        chained = 0
        orphans = 0

        # A chained row's pieces live in other blocks (and in other slots of
        # the same block), so buffer the pieces first, then follow the chain.
        pieces = []
        for bno, odb in blocks_iter:
            blocks_scanned += 1
            if scn_min > 0 and odb.scn < scn_min:
                continue
            if scn_max > 0 and odb.scn > scn_max:
                continue
            if objd is not None and odb.sid != objd:
                continue
            blocks_hit += 1
            for row in odb.rows:
                pieces.append((odb, row))

        by_addr = {}
        for odb_i, row_i in pieces:
            by_addr[(odb_i.rdba & 0x3FFFFF, row_i.slot)] = (odb_i, row_i)

        def load(blk: int, slot: int):
            key = (blk, slot)
            if key in by_addr:
                return by_addr[key]
            odb2 = self.parse_block(blk)
            if odb2 is None:
                return None
            for r in odb2.rows:
                if r.slot == slot:
                    by_addr[key] = (odb2, r)
                    return by_addr[key]
            return None

        def merge(chain) -> List[Optional[bytes]]:
            cols: List[Optional[bytes]] = []
            for _odb, row_i in chain:
                pc = list(row_i.cols)
                if (row_i.fb & ROW_FLAG_CONT_PREV) and cols and pc:
                    # first column of this piece continues the previous one
                    frag = pc.pop(0)
                    prev = cols[-1]
                    if prev is None:
                        cols[-1] = frag
                    elif frag is not None:
                        cols[-1] = prev + frag
                cols.extend(pc)
            return cols

        def emit(odb_i, row_i, cols) -> None:
            nonlocal ncols_max
            data = []
            for i, raw in enumerate(cols):
                tc = types[i] if types and i < len(types) else 0
                data.append(decode_column_value(raw, tc, self.io.endian))
            ncols_max = max(ncols_max, len(data))
            # keep the metadata OUT of the variable-width data part: in a
            # mixed scan rows have different column counts, so a trailing
            # _OBJD would land on a different CSV column for every row
            rows_out.append((odb_i.rowid(row_i), data,
                             odb_i.sid if extra_objd else None))

        # pass 1: follow the nrid chain from every head piece (HEAD or FIRST
        # bit).  Middle pieces carry KDRHFP/KDRHFN = 0 in this Oracle version
        # (fb == 0x00), so they must NOT be treated as heads.
        logical = []
        consumed = set()
        for odb, row in pieces:
            if not (row.fb & ROW_FLAG_HEAD or row.fb & ROW_FLAG_FIRST):
                continue
            key = (odb.rdba & 0x3FFFFF, row.slot)
            if key in consumed:
                continue
            consumed.add(key)
            chain = [(odb, row)]
            nxt = row.nrid
            guard = 0
            while nxt is not None and guard < 8192:
                guard += 1
                tgt = load(nxt[0], nxt[1])
                if tgt is None:
                    break
                t_odb, t_row = tgt
                tkey = (t_odb.rdba & 0x3FFFFF, t_row.slot)
                if tkey in consumed:
                    break
                consumed.add(tkey)
                chain.append(tgt)
                if t_row.fb & ROW_FLAG_LAST:
                    break
                nxt = t_row.nrid
            logical.append((odb, row, chain))

        # pass 2: pieces nobody points at (head outside the scanned range)
        for odb, row in pieces:
            key = (odb.rdba & 0x3FFFFF, row.slot)
            if key in consumed:
                continue
            consumed.add(key)
            orphans += 1
            logical.append((odb, row, [(odb, row)]))

        for odb, row, chain in logical:
            if row.deleted and not include_deleted:
                deleted_skipped += 1
                continue
            if len(chain) > 1:
                chained += 1
            emit(odb, row, merge(chain))
            if limit and len(rows_out) >= limit:
                break

        self.last_chain_stats = {"chained": chained, "orphans": orphans}
        # final layout: ROWID | COL_0..COL_n | [_OBJD]  (fixed positions)
        final: List[List[str]] = []
        for rid, data, objd in rows_out:
            row = [rid] + list(data)
            if len(row) - 1 < ncols_max:
                row += [""] * (ncols_max - (len(row) - 1))
            if extra_objd:
                row.append(objd if objd is not None else "")
            final.append(row)
        return final, blocks_scanned, blocks_hit, deleted_skipped, ncols_max

    @staticmethod
    def _header_for(colnames, ncols_max: int) -> List[str]:
        if colnames:
            header = ["ROWID"] + list(colnames)
            while len(header) < ncols_max + 1:
                header.append("COL_%d" % (len(header) - 1))
        else:
            header = ["ROWID"] + ["COL_%d" % i for i in range(ncols_max)]
        return header

    def _write_rows(self, rows_out: List[List[str]], header: List[str],
                    output: str, fmt: str, default_name: str,
                    table_label: str) -> Tuple[str, str]:
        fmt = fmt.lower()
        out_path = Path(output) if output else Path(default_name)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        ctl_path = ""
        if fmt == "sqlldr":
            dat_path = out_path.with_suffix(".dat")
            ctl_path_obj = out_path.with_suffix(".ctl")
            self._write_sqlldr(dat_path, header, rows_out,
                               ctl_path_obj, table_label)
            out_path = dat_path
            ctl_path = str(ctl_path_obj)
        else:
            self._write_csv(out_path, header, rows_out)
        return str(out_path), ctl_path

    def unload_blocks(self, start: int, end: int, objd: Optional[int] = None,
                      with_objd: bool = False,
                      output: str = "", fmt: str = "csv",
                      types: Optional[List[int]] = None,
                      colnames: Optional[List[str]] = None,
                      include_deleted: bool = False,
                      limit: int = 0,
                      table_label: str = "TABLE",
                      scn_min: int = 0, scn_max: int = 0) -> Dict[str, object]:
        """Unload rows from blocks [start, end] (0 = to EOF).

        When objd is given, only blocks whose seg/obj == objd are unloaded.
        scn_min/scn_max filter blocks by their kcbh block SCN (either bound
        0 = unbounded).  Returns stats: {rows, blocks_scanned, blocks_hit,
        deleted_skipped, output, ctl}.
        """
        fmt = fmt.lower()
        if fmt not in FORMATS:
            raise C.ArgError("Error: unknown format: %s (use csv|sqlldr)" % fmt)
        rows_out, scanned, hit, dskip, ncols = self._collect_rows(
            self.iter_table_blocks(start, end), objd, types,
            include_deleted, limit, extra_objd=with_objd,
            scn_min=scn_min, scn_max=scn_max)
        header = self._header_for(colnames, ncols)
        if with_objd:
            header = header + ["_OBJD"]
        out_path, ctl_path = self._write_rows(
            rows_out, header, output, fmt,
            "%s_%d_rows.csv" % (table_label.lower(), objd or start),
            table_label)
        return {
            "rows": len(rows_out),
            "blocks_scanned": scanned,
            "blocks_hit": hit,
            "deleted_skipped": dskip,
            "chained": getattr(self, "last_chain_stats", {}).get("chained", 0),
            "orphans": getattr(self, "last_chain_stats", {}).get("orphans", 0),
            "output": out_path,
            "ctl": ctl_path,
            "fmt": fmt,
        }

    def unload_block_list(self, block_nos: List[int],
                          objd: Optional[int] = None,
                          output: str = "", fmt: str = "csv",
                          types: Optional[List[int]] = None,
                          colnames: Optional[List[str]] = None,
                          include_deleted: bool = False,
                          limit: int = 0,
                          table_label: str = "SEGMENT",
                          scn_min: int = 0, scn_max: int = 0
                          ) -> Dict[str, object]:
        """Unload rows from an explicit block list (used by unload segment:
        the block list comes from the segment header's extent map)."""
        fmt = fmt.lower()
        if fmt not in FORMATS:
            raise C.ArgError("Error: unknown format: %s (use csv|sqlldr)" % fmt)
        n = self.io.num_blocks()
        seen = set()
        ordered: List[int] = []
        for b in sorted(block_nos):
            if 0 <= b < n and b not in seen:
                seen.add(b)
                ordered.append(b)

        def gen():
            for bno in ordered:
                odb = self.parse_block(bno)
                if odb is not None:
                    yield bno, odb

        rows_out, scanned, hit, dskip, ncols = self._collect_rows(
            gen(), objd, types, include_deleted, limit,
            scn_min=scn_min, scn_max=scn_max)
        header = self._header_for(colnames, ncols)
        out_path, ctl_path = self._write_rows(
            rows_out, header, output, fmt,
            "%s_%d_rows.csv" % (table_label.lower(), objd or 0),
            table_label)
        return {
            "rows": len(rows_out),
            "blocks_scanned": scanned,
            "blocks_hit": hit,
            "deleted_skipped": dskip,
            "chained": getattr(self, "last_chain_stats", {}).get("chained", 0),
            "orphans": getattr(self, "last_chain_stats", {}).get("orphans", 0),
            "blocks_requested": len(ordered),
            "output": out_path,
            "ctl": ctl_path,
            "fmt": fmt,
        }

    @staticmethod
    def _write_csv(out: Path, header: List[str],
                   rows: List[List[str]]) -> None:
        with open(out, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(header)
            for r in rows:
                while len(r) < len(header):
                    r.append("")
                w.writerow(r)

    @staticmethod
    def _write_sqlldr(dat: Path, header: List[str],
                      rows: List[List[str]], ctl: Path,
                      table_label: str) -> None:
        """sql*loader pair: pipe-delimited .dat + generated .ctl."""
        def esc(v) -> str:
            # rows may carry non-string cells (e.g. the numeric _objd column)
            if v is None:
                return ""
            if not isinstance(v, str):
                v = str(v)
            return v.replace("\\", "\\\\").replace("|", "\\|") \
                    .replace("\r\n", "\\n").replace("\n", "\\n")
        with open(dat, "w", encoding="utf-8", newline="") as f:
            for r in rows:
                while len(r) < len(header):
                    r.append("")
                f.write("|".join(esc(v) for v in r) + "\n")
        col_defs = ",\n".join('  %s CHAR' % h for h in header)
        ctl.write_text(
            "OPTIONS (SKIP=0)\n"
            "LOAD DATA\n"
            "INFILE '%s'\n"
            "BADFILE '%s.bad'\n"
            "DISCARDFILE '%s.dsc'\n"
            "INTO TABLE \"%s\"\n"
            "FIELDS TERMINATED BY '|'\n"
            "(\n%s\n)\n" % (dat.name, dat.stem, dat.stem, table_label,
                             col_defs),
            encoding="utf-8")

    # -------------------------------------------------------------- dict scan
    def dict_scan(self, output: str = "",
                  include_deleted: bool = False) -> Dict[str, object]:
        """Heuristic dictionary scan: classify rows as obj$ / tab$ / col$.

        Signatures (best-effort, version-dependent - documented in README):
          obj$ : col0..col4 numeric, col5 printable name   (obj#,dataobj#,owner#,
                 namespace,subtype$,NAME,...)
          tab$ : col0..col4 numeric, col5 numeric/not name (cluster key obj#,
                 DATAOBJ#, TS#, FILE#, BLOCK#, ...)
          col$ : col0 numeric, col1 name, col2..col4 numeric (obj#, NAME,
                 INTCOL#, SEGCOL#, TYPE#, ...)
        """
        objs: List[Dict[str, object]] = []
        tabs: List[Dict[str, object]] = []
        cols: List[Dict[str, object]] = []
        unclassified = 0
        for bno, odb in self.iter_table_blocks():
            for row in odb.rows:
                if row.deleted and not include_deleted:
                    continue
                c = row.cols
                if len(c) < 5 or c[0] is None or not _is_small_num(c[0]):
                    continue
                kind = self._classify(c)
                rec = {
                    "blk": bno, "slot": row.slot, "rowid": odb.rowid(row),
                    "obj": _num_int(c[0]),
                    "cc": row.cc, "deleted": row.deleted,
                }
                if kind == "obj$":
                    rec["name"] = _txt(c[5])
                    rec["owner"] = _num_int(c[2])
                    objs.append(rec)
                elif kind == "tab$":
                    rec["dataobj"] = _num_int(c[1])
                    tabs.append(rec)
                elif kind == "col$":
                    rec["name"] = _txt(c[1])
                    rec["intcol"] = _num_int(c[2])
                    rec["type"] = _num_int(c[4])
                    cols.append(rec)
                else:
                    unclassified += 1
        if output:
            self._write_dict_csv(Path(output), objs, tabs, cols)
        return {
            "objs": objs, "tabs": tabs, "cols": cols,
            "unclassified": unclassified,
            "counts": {"obj$": len(objs), "tab$": len(tabs),
                       "col$": len(cols), "unclassified": unclassified},
            "csv": output,
        }

    @staticmethod
    def _classify(c: List[Optional[bytes]]) -> str:
        if _is_name(c[1]):
            if _is_small_num(c[2]) and _is_small_num(c[3]) \
                    and _is_small_num(c[4]):
                return "col$"
            return ""
        if _is_small_num(c[1]) and _is_small_num(c[2]) \
                and _is_small_num(c[3]) and _is_small_num(c[4]):
            if _is_name(c[5]) if len(c) > 5 else False:
                return "obj$"
            return "tab$"
        return ""

    @staticmethod
    def _write_dict_csv(out: Path, objs, tabs, cols) -> None:
        out.parent.mkdir(parents=True, exist_ok=True)
        with open(out, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["kind", "blk", "slot", "rowid", "obj", "name",
                        "extra", "cc", "deleted"])
            for r in objs:
                w.writerow(["obj$", r["blk"], r["slot"], r["rowid"],
                            r["obj"], r["name"], "owner=%s" % r["owner"],
                            r["cc"], int(r["deleted"])])
            for r in tabs:
                w.writerow(["tab$", r["blk"], r["slot"], r["rowid"],
                            r["obj"], "", "dataobj=%s" % r["dataobj"],
                            r["cc"], int(r["deleted"])])
            for r in cols:
                w.writerow(["col$", r["blk"], r["slot"], r["rowid"],
                            r["obj"], r["name"],
                            "intcol=%s type=%s" % (r["intcol"], r["type"]),
                            r["cc"], int(r["deleted"])])

    # ------------------------------------------------------------- dict view
    def dict_maps(self) -> Tuple[Dict[int, str], Dict[int, int],
                                 Dict[int, List[str]]]:
        """name->obj#, obj#->dataobj#, obj#->[column names] from dict_scan."""
        scan = self.dict_scan()
        name_to_obj: Dict[int, str] = {}
        obj_to_dataobj: Dict[int, int] = {}
        obj_to_cols: Dict[int, List[Tuple[int, str]]] = {}
        for o in scan["objs"]:
            name = str(o["name"] or "").upper()
            if name:
                name_to_obj.setdefault(name, int(o["obj"]))
        for t in scan["tabs"]:
            obj_to_dataobj.setdefault(int(t["obj"]), int(t["dataobj"]))
        for cn in scan["cols"]:
            obj_to_cols.setdefault(int(cn["obj"]), []).append(
                (int(cn["intcol"]), str(cn["name"])))
        cols_named = {k: [n for _, n in sorted(v)] for k, v in obj_to_cols.items()}
        return name_to_obj, obj_to_dataobj, cols_named

    def find_object(self, name: str) -> Tuple[int, int, List[str]]:
        """Resolve NAME -> (obj#, dataobj#, column names) via dict scan."""
        target = name.upper()
        name_to_obj, obj_to_dataobj, obj_to_cols = self.dict_maps()
        if target not in name_to_obj:
            raise C.ObfIOError("Error: object not found in dictionary "
                               "scan: %s" % name)
        obj = name_to_obj[target]
        dataobj = obj_to_dataobj.get(obj, obj)
        return obj, dataobj, obj_to_cols.get(obj, [])

    def find_user_tables(self, owner: int) -> List[Tuple[str, int, int]]:
        """OWNER# -> [(name, obj#, dataobj#)] via dict scan."""
        scan = self.dict_scan()
        tabs_by_obj = {int(t["obj"]): int(t["dataobj"]) for t in scan["tabs"]}
        out: List[Tuple[str, int, int]] = []
        for o in scan["objs"]:
            if int(o.get("owner", -1)) != owner or o["deleted"]:
                continue
            obj = int(o["obj"])
            name = str(o["name"] or "OBJ%d" % obj)
            out.append((name, obj, tabs_by_obj.get(obj, obj)))
        return out

    # ----------------------------------------------------------- dict boot
    def dict_bootstrap(self, blocks: List[int]) -> List[Dict[str, object]]:
        """Dump rows of the given blocks (default bootstrap$ area) as text."""
        out: List[Dict[str, object]] = []
        for bno in blocks:
            odb = self.parse_block(bno)
            if odb is None:
                continue
            for row in odb.rows:
                texts = []
                for raw in row.cols:
                    if raw is None:
                        continue
                    if looks_like_text(raw) and not looks_like_number(raw):
                        texts.append(decode_text(raw))
                out.append({
                    "blk": bno, "slot": row.slot, "deleted": row.deleted,
                    "cc": row.cc, "obj": row.cols[0] and
                    int(decode_column_value(row.cols[0], 2) or 0),
                    "text": " ".join(t for t in texts if t)[:4000],
                })
        return out


def _txt(raw) -> str:
    if raw is None:
        return ""
    return decode_text(raw)
