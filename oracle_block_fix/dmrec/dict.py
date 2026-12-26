"""dmrec.dict: DM8 dictionary reader (offline, no running instance).

Reads a DM *system* data file (SYSTEM.DBF) and rebuilds the table
catalogue - table names, column names, types, lengths and scales - purely
from the on-disk bytes, so an offline recovery can decode user tables
without the database being startable and without hand-written ``--cols``.

Layout calibration (DM8 V8 build 03134284368, 32K pages, live instance
cross-checked against ``SYSOBJECTS`` / ``SYSCOLUMNS``):

``SYSOBJECTS`` row (clustered row, variable part last)::

    off 0..3   cluster key          (0x00 0x00 0x0c <low byte of obj id>)
    off 4..5   OBJID                (u16 LE)
    off 6..7   row kind marker      (0x0003)
    ...
    var part   0x80|len NAME, 0x80|len TYPE$, 0x80|len SUBTYPE$, ...

``SYSCOLUMNS`` row::

    off 0..3   cluster key          (0x00 0x00 0x0c <low byte of obj id>)
    off 4..5   row kind marker      (0x0003)
    off 6..7   COLID                (u16 LE)
    off 8..11  LENGTH$              (u32 LE)
    off 12..15 SCALE                (u32 LE)
    off 16     column-var marker    (0x59)
    var part   0x80|len NAME, 0x80|len TYPE$, ...

The cluster key groups the column rows of one table, which is how the
column set of a table is recovered without a catalogue join.  The table
*name* is taken from ``SYSOBJECTS``; the two sides are matched by the
low byte of the object id and, as a fallback, by the catalogue order.
"""
from __future__ import annotations

import collections
import struct
from typing import Dict, List, Optional, Tuple

from .pages import parse_page

# DM type names as stored in SYSCOLUMNS.TYPE$
TYPE_WORDS = frozenset((
    "INT", "INTEGER", "SMALLINT", "BIGINT", "TINYINT", "BYTE",
    "DECIMAL", "NUMERIC", "NUMBER", "DEC", "FLOAT", "DOUBLE", "REAL",
    "VARCHAR", "VARCHAR2", "CHAR", "CHARACTER", "TEXT", "CLOB", "BLOB",
    "DATE", "TIME", "TIMESTAMP", "DATETIME", "BIT", "BINARY", "VARBINARY",
    "BOOLEAN", "IMAGE", "LONGVARBINARY", "INTERVAL",
))

# DM type name -> dmrec column-spec type used by the row decoder
#
# DM stores the fixed-width columns of a row first and the variable
# length ones after them, so the spec has to follow that order (see
# spec_columns).  DECIMAL/NUMBER are *variable* in DM (0x80|len prefix
# with a compressed digit body), which the decoder's "numeric" branch
# understands.
SPEC_TYPE = {
    "INT": "int4", "INTEGER": "int4", "SMALLINT": "int2", "TINYINT": "int2",
    "BYTE": "byte", "BIGINT": "int8",
    "FLOAT": "float8", "DOUBLE": "float8", "REAL": "float4",
    "DECIMAL": "numeric", "NUMERIC": "numeric", "NUMBER": "numeric",
    "DEC": "numeric",
    "VARCHAR": "varchar", "VARCHAR2": "varchar", "CHAR": "char",
    "CHARACTER": "char", "TEXT": "text", "CLOB": "text", "BLOB": "text",
    "VARBINARY": "raw", "BINARY": "raw", "BIT": "raw",
    "LONGVARBINARY": "raw", "IMAGE": "raw",
    "DATE": "char", "TIME": "char", "TIMESTAMP": "char",
    "DATETIME": "char", "BOOLEAN": "int4", "INTERVAL": "char",
}


def _var_strings(buf: bytes, start: int = 0) -> List[Tuple[int, str]]:
    """Extract the ``0x80|len``-prefixed printable strings of a row.

    DM stores every variable-length column inline with a one byte
    ``0x80 | length`` prefix (length < 0x80).  Only printable payloads
    are accepted so that binary columns cannot masquerade as names.
    """
    out: List[Tuple[int, str]] = []
    i = max(0, start)
    n = len(buf)
    while i < n - 1:
        b = buf[i]
        if b & 0x80:
            ln = b & 0x7F
            if 0 < ln <= 64 and i + 1 + ln <= n:
                payload = buf[i + 1:i + 1 + ln]
                if all(32 <= c < 127 for c in payload):
                    out.append((i, payload.decode("ascii")))
                    i += 1 + ln
                    continue
        i += 1
    return out


def _row_marker(buf: bytes) -> int:
    """Locate the ``03 00`` row-kind marker; returns its offset or -1.

    DM catalogue rows carry a two byte marker (``03 00``) next to the
    row fields.  The fields around it are big-endian, but their distance
    from the marker differs per catalogue (the object id sits *before*
    the marker, the column fields *after* it), and the cluster key in
    front shifts from row to row - so the marker, not a fixed offset, is
    the anchor.
    """
    for p in range(4, min(len(buf), 64) - 1):
        if buf[p] == 0x03 and buf[p + 1] == 0x00:
            return p
    return -1


def _u16(buf: bytes, off: int) -> int:
    """Big-endian u16 (DM catalogue fields are big-endian).

    A damaged / truncated SYSTEM.DBF row must be skipped, never crash the
    whole offline dictionary rebuild (measured on a real 74 MB SYSTEM.DBF).
    """
    if off < 0 or off + 2 > len(buf):
        return 0
    return struct.unpack_from(">H", buf, off)[0]


def _u32(buf: bytes, off: int) -> int:
    """Big-endian u32 (DM catalogue fields are big-endian)."""
    if off < 0 or off + 4 > len(buf):
        return 0
    return struct.unpack_from(">I", buf, off)[0]


class DmDictionary:
    """Catalogue recovered from a DM system data file."""

    def __init__(self) -> None:
        self.objects: List[Dict] = []                    # catalogue objects
        self.tables: List[Dict] = []                    # user tables
        self.columns: List[Dict] = []                   # column clusters
        self.warnings: List[str] = []

    # ------------------------------------------------------------------
    def table_names(self) -> List[str]:
        return [t["name"] for t in self.tables]

    def find_table(self, name: str) -> Optional[Dict]:
        low = name.lower()
        for t in self.tables:
            if t["name"].lower() == low:
                return t
        for t in self.tables:
            if low in t["name"].lower():
                return t
        return None

    def to_json(self) -> Dict:
        return {"objects": len(self.objects),
                "tables": [{"name": t["name"], "id": t.get("id"),
                            "columns": [c["name"] for c in t.get("cols", [])],
                            "confidence": t.get("confidence", ""),
                            "suspect": table_layout_suspect(t)}
                           for t in self.tables],
                "warnings": list(self.warnings)}


def table_layout_suspect(table: Dict) -> Optional[str]:
    """Flag a catalogue record whose column cluster looks like joined noise.

    The dictionary is recovered heuristically from raw bytes: neighbouring
    cluster chains can be merged into one table, producing dozens of columns
    with repeated names.  Such a layout is NOT safe to decode against, so it
    is surfaced explicitly instead of being presented as a reliable schema.
    This does not change the attribution algorithm - only its confidence
    label - so a good table is never silently dropped.
    """
    cols = table.get("cols") or []
    names = [str(c.get("name", "")) for c in cols]
    if len(cols) > 32:
        return "too-many-columns(%d)" % len(cols)
    if len(names) != len(set(names)):
        return "duplicate-column-names"
    return None


def _collect_rows(data: bytes, ps: int):
    """Yield (page_no, storage_id, row_body) for every row of every page."""
    protected = ps in (16384, 32768)
    for i in range(len(data) // ps):
        pg = parse_page(data, i * ps, ps, protected)
        if pg is None or not pg.is_data_page:
            continue
        for r in pg.rows:
            yield i, pg.storage_id, r["body"]


def load_dictionary(path: str) -> DmDictionary:
    """Parse a DM system data file into a :class:`DmDictionary`."""
    with open(path, "rb") as fh:
        data = fh.read()
    from .carve import probe_page_size
    ps = probe_page_size(data)
    if ps is None:
        raise ValueError("not a DM data file: %s" % path)

    dic = DmDictionary()
    obj_rows: List[Tuple[int, List[str]]] = []
    col_clusters: "collections.OrderedDict[str, List[dict]]" = \
        collections.OrderedDict()

    for _page, _seg, body in _collect_rows(data, ps):
        vs = _var_strings(body)
        if len(vs) < 2:
            continue
        names = [s for _, s in vs]
        key = body[:4]
        mark = _row_marker(body)

        # --- SYSOBJECTS row: NAME, TYPE$ ('SCHOBJ'/'TABOBJ'), SUBTYPE$
        #     only the FIRST group of a row carries its object id (the
        #     remaining groups are neighbouring keys of the cluster chain)
        if (len(vs) >= 3 and names[1] in ("SCHOBJ", "TABOBJ", "INDOBJ",
                                          "PROCOBJ", "TYPEOBJ", "COLOBJ",
                                          "RECFOBJ")):
            objid = _u16(body, mark - 2) if mark >= 6 else _u16(body, 4)
            if objid:
                dic.objects.append({
                    "id": objid, "name": names[0], "type": names[1],
                    "subtype": names[2] if len(names) > 2 else "",
                    "cluster": key.hex()})
            continue

        # --- SYSCOLUMNS row: NAME, TYPE$ (a type word)
        if names[1].split("(")[0].upper() in TYPE_WORDS:
            if mark < 0 or mark + 10 > len(body):
                continue          # truncated row: not dictionary evidence
            colid = _u16(body, mark + 2)
            length = _u16(body, mark + 4)
            scale = _u16(body, mark + 8)
            if colid > 4096 or length > 65535 or scale > 4096:
                continue                      # not a catalogue row
            # the variable part starts after the fixed area; re-scan from
            # there so that a binary fixed column cannot be mistaken for
            # the column name
            vs2 = _var_strings(body, mark + 10)
            if len(vs2) < 2:
                continue
            cl = col_clusters.setdefault(key.hex(), [])
            cl.append({"colid": colid, "name": vs2[0][1],
                       "type": vs2[1][1].upper(), "length": length,
                       "scale": scale, "cluster": key.hex()})
            continue

    dic.columns = list(col_clusters.values())

    # --- attach column clusters to catalogue objects -------------------
    #
    # The cluster key of a column row carries the low byte of the owning
    # object id, which matches the catalogue id for user tables; the
    # catalogue order is used as the fallback for the remaining ones.
    # Several catalogue rows can share the low byte, so the candidates
    # are scored instead of taken blindly.
    by_low: Dict[int, List[Dict]] = collections.defaultdict(list)
    for rec in dic.objects:
        by_low[rec["id"] & 0xFF].append(rec)
    for rec in dic.objects:
        rec["cols"] = []

    ordered_objs = sorted(dic.objects, key=lambda o: o["id"])
    used_clusters = set()

    for cl in dic.columns:
        key = cl[0]["cluster"]
        lo = int(key[6:8], 16)          # low byte of the cluster key
        ncols = len(cl)
        cands = [o for o in by_low.get(lo, []) if not o.get("cols")]
        if cands:
            # user tables (subtype UTAB) win over system objects that
            # share the low id byte; then the exact id match, then the
            # column count
            def score(o):
                utab = 0 if o.get("subtype") == "UTAB" else 1
                exact = 0 if (o["id"] & 0xFFFF) == lo else 1
                nmatch = 0 if len(o.get("cols") or []) == ncols else 1
                return (utab, exact, nmatch, o["id"], o["name"])
            cands.sort(key=score)
            owner = cands[0]
            owner["cols"] = sorted(cl, key=lambda c: c["colid"])
            owner["confidence"] = "cluster-id"
            used_clusters.add(key)
        else:
            dic.warnings.append("column cluster %s unmatched to an object"
                                % key)

    # fallback: pair the still orphan clusters with the catalogue order
    orphans = [c for c in dic.columns if c[0]["cluster"] not in used_clusters]
    if orphans:
        free = [o for o in ordered_objs
                if o.get("type") == "SCHOBJ" and not o.get("cols")]
        for cl, owner in zip(orphans, free):
            owner["cols"] = sorted(cl, key=lambda c: c["colid"])
            owner["confidence"] = "catalogue-order"
            used_clusters.add(cl[0]["cluster"])

    for o in ordered_objs:
        if o.get("type") == "SCHOBJ" and o.get("cols"):
            dic.tables.append(o)
    suspect = [o["name"] for o in dic.tables if table_layout_suspect(o)]
    if suspect:
        dic.warnings.append(
            "%d/%d table layout(s) look like joined heuristic noise "
            "(SUSPECT); do not import rows decoded from them without "
            "verification: %s"
            % (len(suspect), len(dic.tables), ", ".join(suspect[:8])))
    return dic


def spec_columns(table: Dict) -> List[Dict]:
    """Build a dmrec column spec list from a dictionary table record.

    The spec follows the physical DM row layout: fixed-width columns
    first (in catalogue order), then the variable-width ones.  The
    decoder relies on that order, otherwise a fixed column is read at
    the place of a variable one.
    """
    fixed: List[Dict] = []
    var: List[Dict] = []
    for c in table.get("cols", []):
        tname = c["type"].split("(")[0].upper()
        spec = {"name": c["name"], "type": SPEC_TYPE.get(tname, "varchar")}
        if spec["type"] == "char" and c.get("length"):
            spec["size"] = c["length"]
        if spec["type"] in ("numeric",):
            spec["numeric"] = True
        if spec["type"] in ("float8", "float4", "int8", "int4", "int2"):
            spec["numeric"] = True
        if spec["type"] in ("char", "int4", "int2", "int8", "float4",
                            "float8", "byte"):
            fixed.append(spec)
        else:
            var.append(spec)
    return fixed + var
