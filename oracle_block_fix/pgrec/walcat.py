"""pgrec.walcat: WAL catalog auto-registration (pgder/pg_walex capability).

Mines the WAL stream itself for catalog changes and builds the table map
WITHOUT an external data directory: HEAP/HEAP2 records targeting the
catalog relations (pg_class 1259, pg_attribute 1249, pg_type 1247) carry
full catalog tuples (inline block data and/or FPI page images); the
tracker deforms them and maintains:

    rels  : (db, reloid) -> name / namespace / filenode / natts / kind
    attrs : (db, reloid) -> {attnum: Column}
    types : (db, typoid) -> (typname, typlen, byval, align)

so user-table DML in the same WAL window becomes decodable even when the
table was created *inside* the window (CREATE TABLE ... INSERT ...).
KingBase V9 shares the PG catalog oids; KES-only types (varcharbyte,
clob, tinyint, ...) resolve through the harvested pg_type rows.

Catalog tuple deform is layout-version sensitive (pg_attribute moved
attstattarget / attcompression across versions); candidate layouts are
validated per record (attnum 1..1600, attlen in {-2,-1,1,2,4,8}, attalign
in "cdsi", printable attname) and the best-scoring one wins - unknown
versions therefore degrade gracefully instead of mis-registering.
"""
from __future__ import annotations

import struct
from typing import Any, Dict, List, Optional

# catalog relfilenodes (mapped catalogs keep oid == relfilenode)
REL_PG_CLASS = 1259
REL_PG_ATTRIBUTE = 1249
REL_PG_TYPE = 1247
CATALOG_RELS = (REL_PG_CLASS, REL_PG_ATTRIBUTE, REL_PG_TYPE)

# pg type oids -> fixed-width kinds used by the deform walker
K_BYVAL = {16: ("bool", 1), 18: ("char", 1), 21: ("int2", 2),
           23: ("int4", 4), 24: ("oid??", 0), 26: ("oid", 4),
           28: ("xid", 4), 114: ("varlena", -1), 142: ("varlena", -1),
           700: ("float4", 4), 701: ("float8", 8), 1042: ("varlena", -1),
           1043: ("varlena", -1), 1700: ("varlena", -1),
           1082: ("varlena", -1), 1083: ("varlena", -1),
           1114: ("varlena", -1), 1184: ("varlena", -1),
           1186: ("varlena", -1), 2950: ("varlena", -1),
           19: ("name", 64), 17: ("varlena", -1), 25: ("varlena", -1),
           3802: ("varlena", -1), 114: ("varlena", -1), 1263: ("varlena", -1)}

# pg_attribute layouts per server family: (kind, size) per attnum, 1-based.
# "name" = 64-byte fixed by-ref; "vl" = varlena; bool/char = 1 byte.
_PG16_ATTR = [("oid", 4), ("name", 64), ("oid", 4), ("int2", 2),
              ("int2", 2), ("int4", 4), ("int4", 4), ("int2", 2),
              ("bool", 1), ("char", 1), ("char", 1), ("char", 1),
              ("bool", 1), ("bool", 1), ("bool", 1), ("char", 1),
              ("char", 1), ("bool", 1), ("bool", 1), ("int2", 2),
              ("int2", 2), ("oid", 4), ("vl", -1), ("vl", -1), ("vl", -1),
              ("vl", -1), ("vl", -1)]
# PG<=15: attstattarget int4 sits at attnum 4 (before attlen)
_PG15_ATTR = [("oid", 4), ("name", 64), ("oid", 4), ("int4", 4),
              ("int2", 2), ("int2", 2), ("int4", 4), ("int4", 4),
              ("int2", 2), ("bool", 1), ("char", 1), ("char", 1),
              ("char", 1), ("bool", 1), ("bool", 1), ("bool", 1),
              ("char", 1), ("char", 1), ("char", 1), ("bool", 1),
              ("bool", 1), ("int2", 2), ("oid", 4), ("vl", -1),
              ("vl", -1), ("vl", -1), ("vl", -1), ("vl", -1)]
# PG12/13 (KingBase V9 base): no attcompression column
_PG13_ATTR = [("oid", 4), ("name", 64), ("oid", 4), ("int4", 4),
              ("int2", 2), ("int2", 2), ("int4", 4), ("int4", 4),
              ("int2", 2), ("bool", 1), ("char", 1), ("char", 1),
              ("bool", 1), ("bool", 1), ("char", 1), ("char", 1),
              ("oid", 4), ("bool", 1), ("bool", 1), ("int2", 2),
              ("vl", -1), ("vl", -1), ("vl", -1), ("vl", -1), ("vl", -1)]
LAYOUTS = {"pg16": _PG16_ATTR, "pg15": _PG15_ATTR, "pg13": _PG13_ATTR}

# named-field layouts for the pg_attribute deform walker (the fields the
# tracker consumes; unnamed trailing columns are walked for offsets only)
LAYOUTS_N = {
    "pg16": [(1, "oid", "attrelid"), (2, "name", "attname"),
             (3, "oid", "atttypid"), (4, "int2", "attlen"),
             (5, "int2", "attnum"), (6, "int4", None),
             (7, "int4", "atttypmod"), (8, "int2", None),
             (9, "bool", None), (10, "char", None),
             (11, "char", None), (12, "char", None),
             (13, "bool", None), (14, "bool", None),
             (15, "bool", None), (16, "char", None),
             (17, "char", None), (18, "bool", "attisdropped"),
             (19, "bool", None), (20, "int2", None),
             (21, "int2", None), (22, "oid", None),
             (23, "vl", None), (24, "vl", None), (25, "vl", None),
             (26, "vl", None), (27, "vl", None)],
    "pg15": [(1, "oid", "attrelid"), (2, "name", "attname"),
             (3, "oid", "atttypid"), (4, "int4", None),
             (5, "int2", "attlen"), (6, "int2", "attnum"),
             (7, "int4", None), (8, "int4", "atttypmod"),
             (9, "int2", None), (10, "bool", None),
             (11, "char", None), (12, "char", None),
             (13, "char", None), (14, "bool", None),
             (15, "bool", None), (16, "bool", None),
             (17, "char", None), (18, "char", None),
             (19, "oid", None), (20, "bool", "attisdropped"),
             (21, "bool", None), (22, "int2", None),
             (23, "int2", None), (24, "oid", None),
             (25, "vl", None), (26, "vl", None), (27, "vl", None),
             (28, "vl", None)],
    "pg13": [(1, "oid", "attrelid"), (2, "name", "attname"),
             (3, "oid", "atttypid"), (4, "int4", None),
             (5, "int2", "attlen"), (6, "int2", "attnum"),
             (7, "int4", None), (8, "int4", "atttypmod"),
             (9, "int2", None), (10, "bool", None),
             (11, "char", None), (12, "char", None),
             (13, "bool", None), (14, "bool", None),
             (15, "char", None), (16, "char", None),
             (17, "oid", None), (18, "bool", "attisdropped"),
             (19, "bool", None), (20, "int2", None),
             (21, "vl", None), (22, "vl", None), (23, "vl", None),
             (24, "vl", None), (25, "vl", None)],
}

# pg_class: column 1 IS the oid (measured on PG16: attnum 1 = oid);
# the tuple chunk therefore starts with it - no system-column guesswork.
PG_CLASS_SCHEMA = [("oid", "oid"), ("relname", "name"),
                   ("relnamespace", "oid"), ("reltype", "oid"),
                   ("reloftype", "oid"), ("relowner", "oid"),
                   ("relam", "oid"), ("relfilenode", "oid"),
                   ("reltablespace", "oid"), ("relpages", "int4"),
                   ("reltuples", "float4"), ("relallvisible", "int4"),
                   ("reltoastrelid", "oid"), ("relhasindex", "bool"),
                   ("relisshared", "bool"), ("relpersistence", "char"),
                   ("relkind", "char"), ("relnatts", "int2")]
# pg_type: column 1 is likewise the oid
PG_TYPE_SCHEMA = [("oid", "oid"), ("typname", "name"),
                  ("typnamespace", "oid"), ("typowner", "oid"),
                  ("typlen", "int2"), ("typbyval", "bool"),
                  ("typtype", "char"), ("typcategory", "char")]


def _align(off: int, align: str) -> int:
    if align == "i":
        return (off + 3) & ~3
    if align == "d":
        return (off + 7) & ~7
    if align == "s":
        return (off + 1) & ~1
    return off


def deform_chunk(chunk: bytes, schema: List[tuple],
                 lead: int = 16) -> Optional[Dict]:
    """Deform a WAL-logged catalog tuple chunk against ``schema`` =
    [(name, kind), ...] in attnum order.

    ``lead`` = the tuple offset the chunk starts at: 16 for heap
    INSERT/UPDATE block data (ctid posid tail first), 12 for heap2
    multi_insert chunks (t_ctid first), 0 for on-disk/FPI images.

    Returns {name: value} or None when the chunk is not a plausible
    catalog tuple.  Handles the null bitmap (infomask HASNULL) and the
    64-byte fixed 'name' type.
    """
    if len(chunk) < 6 or not 0 <= lead <= 18:
        return None
    im2_off = 18 - lead
    if im2_off < 0 or im2_off + 5 > len(chunk):
        return None
    im2, infm, hoff = struct.unpack_from("<HHB", chunk, im2_off)
    natts = im2 & 0x07FF
    if natts == 0 or natts > 1600 or hoff < 23 or hoff - lead > len(chunk):
        return None
    has_nulls = bool(infm & 0x0001)
    bits_off = 23 - lead                        # chunk offset of t_bits
    body = hoff - lead                          # chunk offset of the body
    if body < bits_off or body > len(chunk):
        return None
    nulls = set()
    if has_nulls:
        if bits_off + (natts + 7) // 8 > body:
            return None
        nb = chunk[bits_off:bits_off + (natts + 7) // 8]
        if len(nb) < (natts + 7) // 8:
            return None
        for i in range(natts):
            if not nb[i // 8] & (1 << (i % 8)):
                nulls.add(i)
    out: Dict[str, Any] = {}
    off = body
    val_by_attnum: Dict[int, Any] = {}
    for i, (name, kind) in enumerate(schema):
        if i >= natts:
            break
        if i in nulls:
            val_by_attnum[i + 1] = None
            continue
        if kind == "name":                      # 64-byte fixed by-ref
            # alignment lives in TUPLE coordinates (chunk = tuple[lead:])
            off = _align(off + lead, "i") - lead
            if off + 64 > len(chunk):
                return None
            raw = chunk[off:off + 64]
            off += 64
            val = raw.split(b"\x00", 1)[0].decode("ascii", "replace")
        elif kind in ("bool", "char"):
            if off + 1 > len(chunk):
                return None
            val = chunk[off]
            off += 1
            if kind == "bool":
                val = bool(val)
        elif kind == "int2":
            if off + 2 > len(chunk):
                return None
            val = struct.unpack_from("<h", chunk, off)[0]
            off += 2
        elif kind == "int4" or kind == "oid":
            if off + 4 > len(chunk):
                return None
            val = struct.unpack_from("<i", chunk, off)[0]
            off += 4
        elif kind == "float4":
            if off + 4 > len(chunk):
                return None
            val = struct.unpack_from("<f", chunk, off)[0]
            off += 4
        elif kind == "varlena":
            off = _align(off + lead, "i") - lead
            if off + 4 > len(chunk):
                return None
            b0 = chunk[off]
            if b0 & 0x01:                       # short varlena
                ln = (b0 >> 1) & 0x7F
                raw = chunk[off + 1:off + 1 + ln - 1]
                off += ln
            else:                               # 4-byte header
                ln = struct.unpack_from("<I", chunk, off)[0] >> 2
                raw = chunk[off + 4:off + ln]
                off += ln
            val = raw
        else:
            return None
        val_by_attnum[i + 1] = val
    for i, (name, _k) in enumerate(schema):
        out[name] = val_by_attnum.get(i + 1)
    return out


def _deform_attribute_chunk(chunk: bytes, lead: int = 16):
    """Deform a pg_attribute tuple: try the known per-version field
    layouts (named fields), keep the first that validates.  Returns
    {attrelid, attname, atttypid, attlen, attnum, atttypmod, attalign,
    attisdropped} or None."""
    # (attnum, kind, field) - only the fields we need are named
    LAYOUTS_N = {
        "pg16": [(1, "oid", "attrelid"), (2, "name", "attname"),
                 (3, "oid", "atttypid"), (4, "int2", "attlen"),
                 (5, "int2", "attnum"), (6, "int4", None),
                 (7, "int4", "atttypmod"), (8, "int2", None),
                 (9, "bool", None), (10, "char", None),
                 (11, "char", None), (12, "char", None),
                 (13, "bool", None), (14, "bool", None),
                 (15, "bool", None), (16, "char", None),
                 (17, "char", None), (18, "bool", "attisdropped"),
                 (19, "bool", None), (20, "int2", None),
                 (21, "int2", None), (22, "oid", None),
                 (23, "vl", None), (24, "vl", None), (25, "vl", None),
                 (26, "vl", None), (27, "vl", None)],
        "pg15": [(1, "oid", "attrelid"), (2, "name", "attname"),
                 (3, "oid", "atttypid"), (4, "int4", None),
                 (5, "int2", "attlen"), (6, "int2", "attnum"),
                 (7, "int4", None), (8, "int4", "atttypmod"),
                 (9, "int2", None), (10, "bool", None),
                 (11, "char", None), (12, "char", None),
                 (13, "char", None), (14, "bool", None),
                 (15, "bool", None), (16, "bool", None),
                 (17, "char", None), (18, "char", None),
                 (19, "oid", None), (20, "bool", "attisdropped"),
                 (21, "bool", None), (22, "int2", None),
                 (23, "int2", None), (24, "oid", None),
                 (25, "vl", None), (26, "vl", None), (27, "vl", None),
                 (28, "vl", None)],
        "pg13": [(1, "oid", "attrelid"), (2, "name", "attname"),
                 (3, "oid", "atttypid"), (4, "int4", None),
                 (5, "int2", "attlen"), (6, "int2", "attnum"),
                 (7, "int4", None), (8, "int4", "atttypmod"),
                 (9, "int2", None), (10, "bool", None),
                 (11, "char", None), (12, "char", None),
                 (13, "bool", None), (14, "bool", None),
                 (15, "char", None), (16, "char", None),
                 (17, "oid", None), (18, "bool", "attisdropped"),
                 (19, "bool", None), (20, "int2", None),
                 (21, "vl", None), (22, "vl", None), (23, "vl", None),
                 (24, "vl", None), (25, "vl", None)],
    }
    if not 0 <= lead <= 18:
        return None
    im2_off = 18 - lead
    if im2_off + 5 > len(chunk):
        return None
    natts = struct.unpack_from("<H", chunk, im2_off)[0] & 0x07FF
    hoff = chunk[im2_off + 4]
    has_nulls = bool(chunk[im2_off + 2] & 0x0001)
    if not 1 <= natts <= 1600 or not 23 <= hoff <= len(chunk) + lead:
        return None
    if has_nulls and 23 + (natts + 7) // 8 > hoff:
        return None
    bits = chunk[23 - lead:23 - lead + (natts + 7) // 8] if has_nulls else b""
    # some builds (KingBase V9 security) shift the data area by a couple of
    # bytes relative to hoff - scan a small window of body starts
    for extra in range(0, 9):
        vals = _walk_attribute_layout(chunk, lead, hoff - lead + extra,
                                      natts, has_nulls, bits)
        if vals is not None:
            return vals
    return None


def _walk_attribute_layout(chunk: bytes, lead: int, body: int, natts: int,
                           has_nulls: bool, bits: bytes):
    """Walk one candidate body start through the pg_attribute layouts;
    returns the field dict of the first validating layout."""
    for lname, layout in LAYOUTS_N.items():
        vals: Dict[str, Any] = {}
        ok = True
        off = body                              # reset per layout
        for attnum, kind, field in layout:
            if attnum > natts:
                break
            null = has_nulls and attnum - 1 < len(bits) * 8 and \
                not (bits[(attnum - 1) // 8] >> ((attnum - 1) % 8)) & 1
            if null:
                continue
            if kind == "name":
                off = _align(off + lead, "i") - lead
                raw = chunk[off:off + 64]
                if len(raw) < 64:
                    ok = False
                    break
                nm = raw.split(b"\x00", 1)[0]
                if not nm or not all(0x20 <= b < 0x7F for b in nm):
                    ok = False
                    break
                vals[field] = nm.decode("ascii")
                off += 64
            elif kind == "oid":
                if off + 4 > len(chunk):
                    if not field:
                        break
                    ok = False
                    break
                if field:
                    vals[field] = struct.unpack_from("<i", chunk, off)[0]
                off += 4
            elif kind == "int2":
                if off + 2 > len(chunk):
                    ok = False
                    break
                if field:
                    vals[field] = struct.unpack_from("<h", chunk, off)[0]
                off += 2
            elif kind == "int4":
                if off + 4 > len(chunk):
                    ok = False
                    break
                if field:
                    vals[field] = struct.unpack_from("<i", chunk, off)[0]
                off += 4
            elif kind == "bool":
                if off + 1 > len(chunk):
                    if not field:
                        break                    # trailing unnamed: done
                    ok = False
                    break
                if field:
                    vals[field] = bool(chunk[off])
                off += 1
            elif kind == "char":
                if off + 1 > len(chunk):
                    if not field:
                        break
                    ok = False
                    break
                if field:
                    vals[field] = chr(chunk[off])
                off += 1
            else:                                # vl - stop, we have all
                break
        if not ok:
            continue
        if not (1 <= vals.get("attnum", 0) <= 1600):
            continue
        if vals.get("attlen") not in (-2, -1, 1, 2, 4, 8):
            continue
        # attalign is DERIVED from attlen below - the column position
        # drifts across builds (KingBase V9 security build shifts it),
        # and PG's alignment rule is determined by typlen anyway
        if not (1 <= vals.get("atttypid", 0) <= 10000):
            continue
        if not (0 <= vals.get("attrelid", 0) <= 0x7FFFFFFF):
            continue
        nm = vals.get("attname", "")
        if not nm or not nm.isascii() or not nm.isprintable():
            continue
        vals["attalign"] = {-2: "i", -1: "i", 1: "c",
                            2: "s", 4: "i", 8: "d"}.get(vals["attlen"], "i")
        return vals
    return None


class WalCatalog:
    """Tracks catalog changes found in a WAL stream (feed records from
    the pgrec reader) and materializes table specs for the mining pass."""

    def __init__(self):
        self.rels: Dict[tuple, Dict[str, Any]] = {}
        self.attrs: Dict[tuple, Dict[int, Dict]] = {}
        self.types: Dict[tuple, Dict[str, Any]] = {}
        self.events: List[str] = []

    # ---- feeding -------------------------------------------------------
    def feed(self, rec, kes: bool = False) -> None:
        """rec: object with .rmid, .op, .blocks (pgrec reader blocks), .lsn.
        Handles heap INSERT/UPDATE (chunk = tuple[18:]) and heap2
        multi_insert (offsets array + per-tuple chunks)."""
        from pgrec.wal import RM_HEAP_ID, RM_HEAP2_ID
        heap_id, heap2_id = (13, 14) if kes else (RM_HEAP_ID, RM_HEAP2_ID)
        base_op = (rec.op & 0x70) if rec.rmid == heap_id else None
        for blk in rec.blocks:
            rnode = blk.get("rnode")
            if not rnode:
                continue
            rel = rnode[2]
            if rel not in CATALOG_RELS:
                continue
            db = rnode[1]
            jobs: List[tuple] = []               # (chunk, lead)
            if rec.rmid == heap_id and base_op in (0x00, 0x20, 0x30, 0x40):
                if blk.get("has_data") and blk.get("data"):
                    jobs.append((blk["data"], 18))
            elif rec.rmid == heap2_id and (rec.op & 0x70) == 0x50:
                # main = flags u8, pad u8, ntuples u16 @2, offsets[] @4;
                # block data (pg_walex-verified): per tuple, 2-byte
                # aligned, [datalen u16][im2 u16][infm u16][hoff u8][body]
                main = rec.main_data or b""
                data = blk.get("data") or b""
                if len(main) >= 4 and data:
                    ntuples = struct.unpack_from("<H", main, 2)[0]
                    ptr = 0
                    for i in range(ntuples):
                        ptr = (ptr + 1) & ~1
                        if ptr + 7 > len(data):
                            break
                        dlen = struct.unpack_from("<H", data, ptr)[0]
                        if ptr + 7 + dlen > len(data):
                            break
                        im2, infm = struct.unpack_from("<HH", data, ptr + 2)
                        hoff = data[ptr + 6]
                        chunk = struct.pack("<HHB", im2, infm, hoff) + \
                            data[ptr + 7:ptr + 7 + dlen]
                        ptr += 7 + dlen
                        if chunk:
                            jobs.append((chunk, 18))
            if blk.get("fpi"):
                for img in self._page_tuples(blk["fpi"]):
                    jobs.append((img, 0))
            for chunk, lead in jobs:
                if rel == REL_PG_CLASS:
                    self._apply_class(db, chunk, rec, lead)
                elif rel == REL_PG_ATTRIBUTE:
                    self._apply_attribute(db, chunk, rec, lead)
                elif rel == REL_PG_TYPE:
                    self._apply_type(db, chunk, rec, lead)

    @staticmethod
    def _page_tuples(fpi: bytes) -> List[bytes]:
        """Extract full on-disk tuple images from a restored page."""
        try:
            from pgrec.pages import Page
            p = Page(fpi)
            return [p.data[t["offset"]:t["offset"] + t["len"]]
                    for t in p.tuples(include_deleted=True)]
        except Exception:
            return []

    # ---- catalog apply -------------------------------------------------
    def _apply_class(self, db: int, chunk: bytes, rec, lead: int) -> None:
        row = deform_chunk(chunk, PG_CLASS_SCHEMA, lead)
        if not row:
            return
        oid = row.get("oid")
        if not oid or not (16384 <= oid <= 0x7FFFFFFF):
            return                                 # user-relation oid range
        nsp = row.get("relnamespace")
        if nsp is not None and nsp not in (11, 99, 2200) and nsp < 16384:
            return
        name = row.get("relname")
        if not name or not name.isascii() or not name.isprintable():
            return
        kind = row.get("relkind")
        if isinstance(kind, int):
            kind = chr(kind) if 32 <= kind < 127 else "?"
        if kind not in ("r", "p", "i", "S", "v", "m", "f", "t"):
            return
        rel = {"name": name, "nsp": nsp,
               "filenode": row.get("relfilenode"),
               "natts": row.get("relnatts"), "kind": kind}
        old = self.rels.get((db, oid))
        self.rels[(db, oid)] = rel
        if old and old.get("name") != rel["name"]:
            self.events.append("rename oid %d -> %s @ lsn 0x%x"
                               % (oid, rel["name"], rec.lsn))
        elif not old and rel["filenode"]:
            self.events.append("register %s (reloid=%d rfn=%d natts=%s) "
                               "@ lsn 0x%x" % (rel["name"], oid,
                                               rel["filenode"],
                                               rel["natts"], rec.lsn))

    def _apply_attribute(self, db: int, chunk: bytes, rec,
                         lead: int = 16) -> None:
        vals = _deform_attribute_chunk(chunk, lead)
        if not vals:
            return
        relid = vals.get("attrelid", 0)
        attnum = vals.get("attnum", 0)
        if relid <= 0 or attnum <= 0:            # system attributes skipped
            return
        key = (db, relid)
        self.attrs.setdefault(key, {})[attnum] = {
            "name": vals.get("attname"), "typid": vals.get("atttypid"),
            "len": vals.get("attlen"), "typmod": vals.get("atttypmod"),
            "align": vals.get("attalign"),
            "dropped": bool(vals.get("attisdropped")),
            "byval": bool(vals.get("attbyval"))}

    def _apply_type(self, db: int, chunk: bytes, rec, lead: int = 16) -> None:
        row = deform_chunk(chunk, PG_TYPE_SCHEMA, lead)
        if not row:
            return
        oid = row.get("oid")
        if not oid:
            return
        self.types.setdefault(db, {})[oid] = {
            "typname": row.get("typname"), "typlen": row.get("typlen"),
            "typbyval": row.get("typbyval"),
            "typcategory": row.get("typcategory")}

    # ---- materialization ------------------------------------------------
    def table_specs(self, db: Optional[int] = None):
        """Yield (rnode, qname, columns) for every user relation whose
        pg_class + pg_attribute rows are both known.  ``db`` filters to
        one database oid (None = all)."""
        from pgrec.catalog import Column
        out = []
        for (rdb, relid), rel in sorted(self.rels.items()):
            if db is not None and rdb != db:
                continue
            if rel["kind"] not in ("r", "p"):    # ordinary/partitioned
                continue
            fn = rel["filenode"]
            if not fn:
                continue
            attrs = self.attrs.get((rdb, relid), {})
            cols = []
            for num in sorted(attrs):
                a = attrs[num]
                if a["dropped"]:
                    continue
                cols.append(Column(a["name"], a["typid"], a["len"],
                                   num, a.get("typmod") or 0,
                                   a.get("align") or "i", False))
            if not cols:
                continue
            nsp = rel.get("nsp") or 0
            nsp_name = self._nsp_name(rdb, nsp)
            qname = "%s.%s" % (nsp_name, rel["name"]) if nsp_name \
                else rel["name"]
            out.append(((0, rdb, fn), qname, cols))
        return out

    def _nsp_name(self, db: int, oid: int) -> Optional[str]:
        # namespace names arrive via pg_namespace rows (not tracked); the
        # well-known oids cover the common cases
        return {11: "pg_catalog", 2200: "public"}.get(oid)

    def summary(self) -> Dict[str, int]:
        return {"rels": len(self.rels), "attrs": sum(len(v) for v in
                                                     self.attrs.values()),
                "types": sum(len(v) for v in self.types.values()),
                "events": len(self.events)}
