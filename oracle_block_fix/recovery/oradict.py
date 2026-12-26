"""OracleDict: offline data dictionary read from a standalone SYSTEM
tablespace datafile (no DBMS, no logs, no connection).

Byte-calibrated on Oracle 11.2.0.4 (Linux x86-64); signatures are validated
rather than trusted, so 12c/19c layouts degrade gracefully.

Row sources are located by data object id (ktbbh.sid):

  obj$    (OBJ#, DATAOBJ#, OWNER#, NAME, NAMESPACE, SUBNAME, TYPE#, ...)
          -> obj# -> (dataobj#, owner#, name)          [signature scan]
  tab$    (OBJ#, DATAOBJ#, TS#, FILE#, BLOCK#, ..., ROWCNT @10, ...)
          -> segment location + row-count statistics   [sid targeted]
  col$    (OBJ#, NAME, INTCOL#, SEGCOL#, TYPE#, ...)
          -> column names per table                    [sid targeted]
  user$   (USER#, NAME, TYPE#, PASSWORD, DATATS#, ...)
          -> owner# -> owner NAME                      [sid targeted]
  ts$     (TS#, NAME, OWNER#, ONLINE$, ...)
          -> ts# -> tablespace NAME                    [sid targeted]
  file$   (FILE#, NAME, TS#, ...)
          -> file# -> (file NAME, ts#)                 [sid targeted]
  props$  (NAME, VALUE$, COMMENT$)
          -> NLS_CHARACTERSET (database charset)       [sid targeted]

The join tables (user$/ts$/file$/props$/tab$/col$) are resolved through the
obj$ scan itself; canonical 11g data object ids (OBJ$=18, TAB$=2, USER$=10,
TS$=6, FILE$=17, PROPS$=98) serve as fallback anchors.
"""
from __future__ import annotations

import re
import struct
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from core import constants as C
from core.blockio import BlockIO
from core.rowdata import (TableDataBlock, decode_column_value, decode_text,
                          looks_like_number)

# System schemas whose objects are filtered from user-table listings.
SYSTEM_SCHEMAS = {
    "SYS", "SYSTEM", "SYSMAN", "OUTLN", "XDB", "APPQOSSYS", "OLAPSYS",
    "ORDDATA", "ORDSYS", "ORDPLUGINS", "MDSYS", "MDDATA", "CTXSYS",
    "EXFSYS", "DBSNMP", "WMSYS", "LBACSYS", "DVSYS", "DVOWNER",
    "AUDSYS", "OJVMSYS", "GSMADMIN_INTERNAL", "GSMCATUSER", "GSMUSER",
    "ANONYMOUS", "XS$NULL", "DIP", "APEX_040000", "APEX_040200",
    "APEX_050000", "FLOWS_FILES", "OLAP", "OWBSYS", "OWBSYS_AUDIT",
    "SI_INFORMTN_SCHEMA", "SPATIAL_WFS_ADMIN_USR", "SPATIAL_CSW_ADMIN_USR",
    "REMOTE_SCHEDULER_AGENT",
}

IDENT_RE = re.compile(r"[A-Za-z0-9_$#=]{1,128}\Z")   # '=': BIN$...$0 names


def _is_nameish(raw) -> bool:
    """Printable identifier text.  Object names may legally contain spaces
    and slashes (kernel objects like 'PL/SQL BINARY...'), so this is looser
    than IDENT_RE; callers combine it with numeric-column constraints."""
    if raw is None or not (1 <= len(raw) <= 128):
        return False
    return all(0x20 <= b != 0x7F for b in raw)

# canonical 11g data object ids (fallback anchors when the obj$ scan cannot
# resolve a join table, e.g. obj$ rows truncated by damage)
ANCHOR_DATAOBJ = {
    "OBJ$": 18, "TAB$": 2, "COL$": 21, "USER$": 10,
    "TS$": 6, "FILE$": 17, "PROPS$": 98,
}


def _txt(raw) -> str:
    if raw is None:
        return ""
    return decode_text(raw).strip()


def _num(raw, default: int = 0) -> int:
    try:
        return int(decode_column_value(raw, 2) or default)
    except (ValueError, OverflowError):
        return default


def _is_num(raw) -> bool:
    return raw is not None and looks_like_number(raw)


def _is_ident(raw) -> bool:
    """Oracle identifier: 1..128 chars of [A-Za-z0-9_$#]."""
    if raw is None or not (1 <= len(raw) <= 128):
        return False
    try:
        return bool(IDENT_RE.match(raw.decode("ascii")))
    except UnicodeDecodeError:
        return False


class OracleDict:
    """Offline dictionary over one SYSTEM datafile."""

    def __init__(self, path: str, block_size: int = 0):
        self.path = str(path)
        self.io = BlockIO(self.path, block_size=block_size)
        self.io.open()
        self.charset = ""
        self.props: Dict[str, str] = {}
        self.users: Dict[int, str] = {}               # user# -> NAME
        self.tablespaces: Dict[int, str] = {}         # ts# -> NAME
        self.files: Dict[int, Tuple[str, int]] = {}   # file# -> (NAME, ts#)
        self.objs: List[Dict[str, object]] = []       # obj$ rows
        self.tabs: Dict[int, Dict[str, object]] = {}  # obj# -> tab$ row
        self.cols: Dict[int, List[Tuple[int, str]]] = {}
        self.stats: Dict[str, int] = {}

    def close(self) -> None:
        try:
            self.io.close()
        except Exception:
            pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
        return False

    # ------------------------------------------------------------- scanning
    def load(self, include_deleted: bool = False) -> None:
        self.objs = []
        self.tabs = {}
        self.cols = {}
        self.users = {}
        self.tablespaces = {}
        self.files = {}
        self.props = {}
        self.charset = ""
        self.stats = dict.fromkeys(
            ("blocks", "obj_rows", "tab_rows", "col_rows", "user_rows",
             "ts_rows", "file_rows", "props_rows"), 0)
        self._scan_obj(include_deleted)
        targets = self._resolve_join_targets()
        self._scan_joins(targets, include_deleted)
        self._loaded = True

    def _collect_raw(self, sids, include_deleted: bool):
        """Logical rows of the segments whose ktbbh sid is in `sids`.

        Migrated / chained rows are reassembled: every piece that is not the
        last one carries a 6-byte nrid pointer, and a migrated head piece
        holds only the first columns - without reassembly most hot rows of
        obj$ (updated by every DDL) decode incomplete and get rejected.
        Clustered segments get their leading cluster-key columns prepended
        from the key rows of the same block.
        """
        from core.rowdata import (ROW_FLAG_HEAD, ROW_FLAG_FIRST,
                                  ROW_FLAG_LAST, ROW_FLAG_CONT_PREV)
        by_addr = {}          # (rdba, dir-slot) -> [(odb, row), ...]
        heads = []
        n = self.io.num_blocks()
        for bno in range(2, n):
            raw = self.io.read_raw(bno)
            if len(raw) < 28:
                continue
            sid = struct.unpack_from(self.io.endian + "I", raw, 24)[0]
            if sid not in sids:
                continue
            odb = self._parse(bno)
            if odb is None:
                continue
            for row in odb.rows:
                if row.is_key:
                    continue
                key = (odb.rdba & 0x3FFFFF, row.slot)
                by_addr.setdefault(key, []).append((odb, row))
                if row.fb & (ROW_FLAG_HEAD | ROW_FLAG_FIRST):
                    heads.append((odb, row))
        consumed = set()      # (rdba, offset) - physical, collision-free

        def _mark(odb_i, r_i):
            consumed.add((odb_i.rdba & 0x3FFFFF, r_i.offset))

        def _taken(odb_i, r_i):
            return (odb_i.rdba & 0x3FFFFF, r_i.offset) in consumed

        out = []
        for odb, row in heads:
            if _taken(odb, row):
                continue
            _mark(odb, row)
            chain = [(odb, row)]
            nxt = row.nrid
            guard = 0
            while nxt and guard < 4096:
                guard += 1
                t = None
                # cluster blocks number row directories per kdbt table, so
                # several rows can share one (block, slot).  Two target kinds
                # exist: a migrated-row stub (cc == 0) points at a *head*
                # piece, a >block-size chain points at a *continuation*
                # piece (no head bit).  Prefer accordingly.
                want_head = chain[-1][1].cc == 0

                def _pick(cands, head_flag):
                    for cand in cands:
                        if _taken(*cand):
                            continue
                        is_head = bool(cand[1].fb & (ROW_FLAG_HEAD
                                                     | ROW_FLAG_FIRST))
                        if is_head == head_flag:
                            return cand
                    return None

                t = _pick(by_addr.get(nxt, ()), want_head)
                if t is None:
                    odb2 = self._parse(nxt[0])
                    if odb2 is not None:
                        for r2 in odb2.rows:
                            if r2.slot == nxt[1] and not _taken(odb2, r2):
                                t = (odb2, r2)
                                by_addr.setdefault(nxt, []).append(t)
                                break
                if t is None:
                    break
                odb2, r2 = t
                _mark(odb2, r2)
                chain.append(t)
                if r2.fb & ROW_FLAG_LAST:
                    break
                nxt = r2.nrid
            head_odb, head_row = chain[0]
            if head_row.deleted and not include_deleted:
                continue
            cols: List[Optional[bytes]] = []
            for odb_i, r_i in chain:
                if r_i.fb & (ROW_FLAG_HEAD | ROW_FLAG_FIRST):
                    cc = list(odb_i.full_cols(r_i))
                else:
                    cc = list(r_i.cols)
                if (r_i.fb & ROW_FLAG_CONT_PREV) and cols and cc:
                    frag = cc.pop(0)
                    prev = cols[-1]
                    if prev is None:
                        cols[-1] = frag
                    elif frag is not None:
                        cols[-1] = prev + frag
                cols.extend(cc)
            out.append((head_odb, head_row, cols))
        return out

    # -- pass A: obj$ (anchored on its data object id, signature-validated) --
    def _scan_obj(self, include_deleted: bool) -> None:
        n = self.io.num_blocks()
        self.stats["blocks"] = n
        anchor = ANCHOR_DATAOBJ["OBJ$"]
        rows = self._collect_raw({anchor}, include_deleted)
        valid = [r for r in rows if self._is_obj_row(r[2])]
        if len(valid) < 100:
            # anchor does not hold OBJ$ (version drift): fall back to a
            # signature scan over every distinct segment
            sids = set(ANCHOR_DATAOBJ.values())
            seen = set()
            for bno in range(2, n):
                raw = self.io.read_raw(bno)
                if len(raw) < 28:
                    continue
                sid = struct.unpack_from(self.io.endian + "I", raw, 24)[0]
                if sid >= 2:
                    seen.add(sid)
            rows = self._collect_raw(seen, include_deleted)
            valid = [r for r in rows if self._is_obj_row(r[2])]
        for odb, row, c in valid:
            obj = _num(c[0])
            dataobj = _num(c[1]) if c[1] is not None else obj
            self.objs.append({
                "obj": obj, "dataobj": dataobj or obj,
                "owner": _num(c[2]), "name": _txt(c[3]),
                "subname": _txt(c[5]) if c[5] is not None else "",
                "type": _num(c[6]),
                "deleted": bool(row.deleted), "blk": odb.block_no,
                "slot": row.slot,
            })
            self.stats["obj_rows"] += 1

    @staticmethod
    def _is_obj_row(c) -> bool:
        """OBJ# num, DATAOBJ# num|NULL, OWNER# num, NAME printable,
        NAMESPACE num, SUBNAME printable|NULL, TYPE# num."""
        if len(c) < 7:
            return False
        return (_is_num(c[0]) and _is_num(c[2]) and _is_num(c[4])
                and _is_num(c[6]) and _is_nameish(c[3])
                and (c[5] is None or _is_nameish(c[5])))

    def _resolve_join_targets(self) -> Dict[str, List[int]]:
        """NAME -> candidate dataobj# list (obj$ scan first, anchors next)."""
        targets: Dict[str, List[int]] = {}
        for name in ("TAB$", "COL$", "USER$", "TS$", "FILE$", "PROPS$"):
            cands = [int(o["dataobj"]) for o in self.objs
                     if o["name"] == name and not o["deleted"]]
            if not cands and name in ANCHOR_DATAOBJ:
                cands = [ANCHOR_DATAOBJ[name]]
            targets[name] = cands
        return targets

    # -- pass B: sid-targeted scan for the join tables -----------------------
    def _scan_joins(self, targets: Dict[str, List[int]],
                    include_deleted: bool) -> None:
        # several dict tables can share one data object id (11g: TAB$ and
        # COL$ both live in dataobj 2), so map sid -> list of names
        name_by_sid: Dict[int, List[str]] = {}
        for name, cands in targets.items():
            for d in cands:
                name_by_sid.setdefault(d, []).append(name)
        if not name_by_sid:
            return
        collected: Dict[str, List[List[Optional[bytes]]]] = {
            name: [] for name in targets}
        for odb, row, cols in self._collect_raw(set(name_by_sid),
                                                include_deleted):
            for name in name_by_sid.get(odb.sid, ()):
                collected[name].append(cols)
        self._join_tabs(collected["TAB$"])
        self._join_cols(collected["COL$"])
        self._join_users(collected["USER$"])
        self._join_tss(collected["TS$"])
        self._join_files(collected["FILE$"])
        self._join_props(collected["PROPS$"])

    def _join_tabs(self, rows) -> None:
        # TAB$ (11.2.0.4, cluster key OBJ# prepended): OBJ#, DATAOBJ#,
        # TS#, FILE#, BLOCK#, BOBJ#, TAB#, COLS, CLUCOLS, PCTFREE$,
        # PCTUSED$, INITRANS, MAXTRANS, FLAGS, AUDIT$, ROWCNT (=15)
        objs_dataobj = {int(o["obj"]): int(o["dataobj"]) for o in self.objs}
        for c in rows:
            if len(c) < 4 or not _is_num(c[0]) or not _is_num(c[1]):
                continue
            if not (_is_num(c[2]) and _is_num(c[3])):
                continue
            obj = _num(c[0])
            dataobj = _num(c[1]) or obj
            # reject same-shaped rows of other C_OBJ# tables (IND$ and
            # friends): a real TAB$ row repeats the obj$ DATAOBJ#
            if obj in objs_dataobj and dataobj != objs_dataobj[obj]:
                continue
            if obj in self.tabs:
                continue
            rowcnt = 0
            if len(c) > 15 and c[15] is not None and _is_num(c[15]):
                rowcnt = _num(c[15])
            self.tabs[obj] = {"obj": obj, "dataobj": dataobj,
                              "ts": _num(c[2]), "file": _num(c[3]),
                              "rowcnt": rowcnt}
            self.stats["tab_rows"] += 1

    def _join_cols(self, rows) -> None:
        # COL$ (11.2.0.4, key prepended): OBJ#, COL#, SEGCOL#,
        # SEGCOLLENGTH, OFFSET, NAME(=5), TYPE#(=6), ..., INTCOL#(=14)
        seen = set()
        for c in rows:
            if len(c) < 7 or not _is_num(c[0]) or not _is_nameish(c[5]):
                continue
            if not (_is_num(c[1]) and _is_num(c[6])):
                continue
            obj = _num(c[0])
            order = _num(c[14]) if len(c) > 14 and _is_num(c[14]) \
                else _num(c[1])
            name = _txt(c[5])
            # a mis-assembled chain produces binary garbage here; real
            # column names always decode cleanly
            if "\ufffd" in name:
                continue
            if (obj, order) in seen:
                continue
            seen.add((obj, order))
            self.cols.setdefault(obj, []).append((order, name))
            self.stats["col_rows"] += 1

    def _join_users(self, rows) -> None:
        for c in rows:
            if len(c) >= 2 and _is_num(c[0]) and _is_nameish(c[1]):
                self.users.setdefault(_num(c[0]), _txt(c[1]))
                self.stats["user_rows"] += 1

    def _join_tss(self, rows) -> None:
        for c in rows:
            if len(c) >= 2 and _is_num(c[0]) and _is_nameish(c[1]):
                self.tablespaces.setdefault(_num(c[0]), _txt(c[1]))
                self.stats["ts_rows"] += 1

    def _join_files(self, rows) -> None:
        for c in rows:
            if len(c) >= 3 and _is_num(c[0]) and c[1] is not None:
                ts_no = _num(c[2]) if c[2] is not None else 0
                self.files.setdefault(_num(c[0]), (_txt(c[1]), ts_no))
                self.stats["file_rows"] += 1

    def _join_props(self, rows) -> None:
        for c in rows:
            if len(c) >= 2 and c[0] is not None and c[1] is not None:
                name = _txt(c[0]).upper()
                if name.startswith("NLS_"):
                    self.props.setdefault(name, _txt(c[1]))
                    self.stats["props_rows"] += 1
        self.charset = self.props.get("NLS_CHARACTERSET", "")

    # ------------------------------------------------------------- internals
    def _parse(self, block_no: int) -> Optional[TableDataBlock]:
        if block_no < 0 or block_no >= self.io.num_blocks():
            return None
        odb = TableDataBlock(self.io.read_raw(block_no),
                             self.io.block_size, self.io.endian)
        return odb if odb.valid else None

    # ------------------------------------------------------------- views
    def _owner_name(self, owner_no: int) -> str:
        return self.users.get(owner_no, "")

    def is_system_owner(self, owner_no: int) -> bool:
        name = self._owner_name(owner_no)
        return bool(name) and name.upper() in SYSTEM_SCHEMAS

    def table_list(self, include_system: bool = False,
                   include_recyclebin: bool = False
                   ) -> List[Dict[str, object]]:
        """Joined user tables: obj$ x tab$ (+ owner/ts/file names)."""
        out: List[Dict[str, object]] = []
        seen = set()
        for o in self.objs:
            obj = int(o["obj"])
            if o.get("subname") or obj in seen:
                continue          # partitions/subobjects and duplicate rows
            seen.add(obj)
            tab = self.tabs.get(obj)
            if tab is not None:
                pass              # proven table (TAB$ row joined)
            elif self.tabs and int(o.get("type", 0)) != 2:
                continue          # TAB$ joined but this obj has no row
            elif self.tabs and int(o.get("type", 0)) == 2 and tab is None:
                continue          # typed table without TAB$ row (e.g. dropped)
            name = str(o["name"] or "")
            recycle = name.upper().startswith("BIN$")
            owner_no = int(o["owner"])
            if not include_system and self.is_system_owner(owner_no):
                continue
            if recycle and not include_recyclebin:
                continue
            ts_no = int((tab or {}).get("ts", 0) or 0)
            out.append({
                "obj": obj,
                "dataobj": int((tab or {}).get("dataobj",
                                               o["dataobj"]) or obj),
                "name": name,
                "owner#": owner_no,
                "owner": self._owner_name(owner_no)
                or ("(owner#=%d)" % owner_no),
                "rowcnt": int((tab or {}).get("rowcnt", 0) or 0),
                "ts#": ts_no,
                "ts": self.tablespaces.get(ts_no, ""),
                "file#": int((tab or {}).get("file", 0) or 0),
                "file": self.files.get(
                    int((tab or {}).get("file", 0) or 0), ("", 0))[0],
                "recyclebin": recycle,
                "deleted": bool(o["deleted"]),
            })
        out.sort(key=lambda r: (str(r["owner"]), str(r["name"])))
        return out

    def find_table(self, name: str) -> Tuple[Dict[str, object], List[str]]:
        """NAME / OWNER.NAME (case-insensitive) -> (table record, columns)."""
        target = name.upper()
        short = target.split(".")[-1]
        want_owner = target.split(".")[0] if "." in target else ""
        matches = []
        for r in self.table_list(include_system=True,
                                 include_recyclebin=True):
            if str(r["name"]).upper() == short and \
                    (not want_owner or str(r["owner"]).upper() == want_owner):
                matches.append(r)
        if not matches:
            raise C.ObfIOError("Error: table not found in offline dictionary: "
                               "%s" % name)
        if len(matches) > 1:
            raise C.ObfIOError(
                "Error: ambiguous table name %s (matches: %s); "
                "use OWNER.NAME" % (name, ", ".join(
                    "%s.%s" % (m["owner"], m["name"]) for m in matches)))
        rec = matches[0]
        colnames = [n for _, n in sorted(self.cols.get(int(rec["obj"]), []))]
        return rec, colnames

    def info(self) -> Dict[str, object]:
        users = self.table_list(include_system=True,
                                include_recyclebin=True)
        return {
            "charset": self.charset,
            "props": dict(self.props),
            "users_total": len(self.users),
            "user_schemas": sorted(
                {n for n in self.users.values()
                 if n and n.upper() not in SYSTEM_SCHEMAS}),
            "tablespaces": len(self.tablespaces),
            "files": len(self.files),
            "tables_total": len(users),
            "recyclebin_total": sum(1 for r in users if r["recyclebin"]),
            "stats": dict(self.stats),
        }
