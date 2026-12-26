"""mysqlrec.metarecover - metadata-guided recovery of DROPPED tables.

Distilled from ibd2sql v2.x ``scan_drop_table.py`` (the ``--scan-device``
path).  ibd2sql recovers a dropped table by reading the deleted data-dictionary
rows out of ``mysql.ibd`` (8.0) / ``ibdata1`` (5.7) and then matching surviving
index pages by index_id - that is how it can put the *table name* back on the
recovered SQL.

For MySQL 8.0 there is a more direct source: every ``.ibd`` embeds its own SDI
(page type 0x45BD) holding the full table definition **including the clustered
index id** (``dd_object.indexes[].se_private_data = "id=154;root=4;..."``).
After a ``DROP TABLE`` the ``.ibd`` is unlinked, but its pages - SDI pages
included - usually survive on the disk / image until overwritten.  So the
metadata link is:

    1. scan the image for FIL_PAGE_SDI pages        -> table definitions
    2. parse ``indexes[].se_private_data``          -> {index_id: TableMeta}
    3. group surviving FIL_PAGE_INDEX leaf pages    -> by index_id
    4. for every PRIMARY index that has a definition, salvage rows with the
       SDI column layout and emit ``<schema>.<table>.sql``

That closes the gap with ibd2sql: drop/truncate recovery now outputs rows
**with the table name and column names**, instead of an anonymous pile of
pages that the operator has to label by hand.

Honest limits
-------------
* The image must still contain the table's SDI pages (dropped-file scenario).
  A TRUNCATE rebuilds the tablespace with a *new* index_id and fresh SDI, so
  old pages will land in the "unknown index_id" bucket unless an older image
  is available - reported honestly rather than guessed.
* 5.7 ``ibdata1`` SYS_TABLES recovery is a TODO (ibd2sql has it; here it needs
  the 5.7 row-format engine on system tables).
"""
from __future__ import annotations

import os
import re
from typing import Any, Dict, List, Optional, Tuple

from core.constants import LOG
from mysqlrec.innodb import (Column, InnodbScanner, InnoDBError,
                             FIL_PAGE_INDEX, page_report)
from mysqlrec.sdi import SdiError, SdiExtractor, build_ddl
from mysqlrec.recover import rows_to_sql


# ---------------------------------------------------------------------------
# se_private_data parsing (ibd2sql str2dict)
# ---------------------------------------------------------------------------
def _se_dict(s: Any) -> Dict[str, str]:
    """``"id=154;root=4;space_id=2"`` -> ``{"id": "154", ...}``."""
    out: Dict[str, str] = {}
    if isinstance(s, dict):
        return {str(k): str(v) for k, v in s.items()}
    for kv in str(s or "").split(";"):
        if "=" in kv:
            k, v = kv.split("=", 1)
            out[k.strip()] = v.strip()
    return out


class TableMeta:
    """One table recovered from SDI: name + clustered index id + columns."""

    __slots__ = ("schema", "name", "index_id", "root", "cols", "pk", "ddl")

    def __init__(self, schema: str, name: str, index_id: int, root: int,
                 cols: List[Column], pk: int, ddl: str):
        self.schema = schema
        self.name = name
        self.index_id = index_id
        self.root = root
        self.cols = cols
        self.pk = pk
        self.ddl = ddl

    @property
    def qualified(self) -> str:
        return "%s.%s" % (self.schema, self.name) if self.schema else self.name

    def __repr__(self) -> str:                                # pragma: no cover
        return "<TableMeta %s idx=%d cols=%d>" % (self.qualified,
                                                  self.index_id, len(self.cols))


# ---------------------------------------------------------------------------
# step 1+2: SDI -> {index_id: TableMeta}
# ---------------------------------------------------------------------------
def build_index_map(path: str, page_size: int = 16384) -> Dict[int, TableMeta]:
    """Scan an image for SDI pages and build the index_id -> table map.

    Only the *clustered* (PRIMARY) index is mapped: secondary-index pages
    carry just the indexed columns, so their rows would decode as garbage
    with the table's layout."""
    try:
        sd = SdiExtractor(path, page_size=page_size)
        tables = sd.tables()
    except (SdiError, InnoDBError) as e:
        LOG.warning("metarecover: no SDI in %s: %s", path, e)
        return {}
    out: Dict[int, TableMeta] = {}
    for t in tables:
        schema = ""
        sref = t.get("schema_ref") or t.get("schema_name")
        schema = sref if isinstance(sref, str) else (sref or {}).get("name", "") \
            if isinstance(sref, dict) else ""
        name = t.get("name", "")
        for idx in t.get("indexes", []):
            se = _se_dict(idx.get("se_private_data"))
            if "id" not in se:
                continue
            is_primary = (idx.get("name") == "PRIMARY" or idx.get("type") == 1)
            if not is_primary:
                continue                      # secondary: skip (garbage rows)
            try:
                index_id = int(se["id"])
                root = int(se.get("root", 0))
            except ValueError:
                continue
            try:
                cols, pk = sd.columns_for(t)
            except Exception as e:               # pragma: no cover
                LOG.warning("metarecover: columns_for %s failed: %s", name, e)
                continue
            ddl = build_ddl(schema, name, cols, pk)
            out[index_id] = TableMeta(schema, name, index_id, root, cols,
                                      pk, ddl)
    return out


# ---------------------------------------------------------------------------
# step 3: surviving leaf pages grouped by index_id
# ---------------------------------------------------------------------------
def group_index_pages(sc: InnodbScanner) -> Dict[int, List[int]]:
    """{index_id: [leaf page numbers]} for every healthy level-0 INDEX page."""
    groups: Dict[int, List[int]] = {}
    for pn in sc.index_pages():
        rep = page_report(sc.page(pn), sc.page_size)
        if not rep["ok"] or rep["level"] != 0 or rep.get("index_id", -1) <= 0:
            continue
        groups.setdefault(rep["index_id"], []).append(pn)
    return groups


# ---------------------------------------------------------------------------
# step 4: salvage rows for every mapped PRIMARY index
# ---------------------------------------------------------------------------
def recover_dropped(path: str, outdir: str, page_size: int = 16384,
                    include_deleted: bool = True,
                    known_ids: Optional[List[int]] = None
                    ) -> Dict[str, Any]:
    """Metadata-guided salvage of a dropped table's surviving pages.

    Returns a summary: one ``<schema>.<table>.sql`` per mapped PRIMARY index
    (rows + DDL), plus a report of unmatched index_ids (pages whose table
    definition is no longer recoverable from SDI)."""
    os.makedirs(outdir, exist_ok=True)
    sc = InnodbScanner(path, page_size)
    index_map = build_index_map(path, page_size)
    groups = group_index_pages(sc)
    if known_ids:
        groups = {k: v for k, v in groups.items() if k in set(known_ids)}
    recovered: List[Dict[str, Any]] = []
    unknown: List[Dict[str, Any]] = []
    seen_tables: set = set()
    for index_id, pages in sorted(groups.items()):
        meta = index_map.get(index_id)
        if meta is None or meta.qualified in seen_tables:
            unknown.append({"index_id": index_id, "pages": pages,
                            "reason": "no SDI definition (or duplicate)"})
            continue
        seen_tables.add(meta.qualified)
        rows: List[Dict[str, Any]] = []
        for pn in pages:
            for rec in sc.records(pn):
                if rec["deleted"] and not include_deleted:
                    continue
                parsed = sc.parse_record(pn, rec["origin"], meta.cols, meta.pk)
                if parsed is None:
                    continue
                parsed["_page"] = pn
                parsed["_deleted"] = rec["deleted"]
                rows.append(parsed)
        fname = "%s.%s.sql" % (meta.schema or "_", meta.name)
        out_path = os.path.join(outdir, fname)
        with open(out_path, "w", encoding="utf-8") as fh:
            fh.write("-- %s (index_id=%d, %d column(s))\n" %
                     (meta.qualified, index_id, len(meta.cols)))
            fh.write(meta.ddl + "\n\n")
            fh.write(rows_to_sql(rows, meta.cols, meta.schema, meta.name))
        live = sum(1 for r in rows if not r.get("_deleted"))
        recovered.append({"table": meta.qualified, "index_id": index_id,
                          "rows": len(rows), "live": live,
                          "deleted": len(rows) - live, "out": out_path,
                          "ddl": True})
        LOG.info("metarecover: %s -> %d row(s) (%d deleted) [%s]",
                 meta.qualified, len(rows), len(rows) - live, out_path)
    return {"recovered": recovered, "unknown": unknown,
            "index_map_size": len(index_map), "outdir": outdir}


__all__ = ["TableMeta", "build_index_map", "group_index_pages",
           "recover_dropped"]
