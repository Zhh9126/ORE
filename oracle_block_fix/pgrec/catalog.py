"""pgrec.catalog: data dictionary from a PostgreSQL data directory.

Parses pg_database (global), then per-database pg_namespace / pg_class /
pg_attribute with *runtime layout probing* - offsets differ between PG<=11
(tuples carry a 4-byte OID system column), PG12-13 and PG14+ (where
attstattarget shrank to int2).  Catalog relfilenodes come from
pg_filenode.map (RELMAP_MAGIC 0x59303130) where present.

Layout references (column offsets computed from pg_class.h / pg_attribute.h
column order + NameData 64B):
  pg_class  PG12+: relname@0  ns@64  filenode@84  toast@96  kind@103 natts@104
  pg_class  PG<=11: relname@4  ns@68  filenode@88  toast@100 kind@107 natts@108
  pg_attr   PG12-13: name@64 typid@68 len@76 num@78 mod@84 align@89 drop@92
  pg_attr   PG14+  : name@64 typid@68 len@74 num@76 mod@82 align@87 drop@90
  pg_attr   PG<=11 : name@68 typid@72 len@76 num@78 mod@84 align@89 drop@92
"""
from __future__ import annotations

import os
import struct
from typing import Any, Dict, List, Optional

from pgrec.pages import iter_pages
from pgrec.types import TYPE_NAMES

RELMAP_MAGIC = 0x59303130
OID_PG_DATABASE = 1262
OID_PG_NAMESPACE = 2615
OID_PG_CLASS = 1259
OID_PG_ATTRIBUTE = 1249

_NAME_LEN = 64


def _name(raw: bytes) -> str:
    return raw.split(b"\x00")[0].decode("utf-8", "replace")


def _valid_name(raw: bytes) -> bool:
    z = raw.find(b"\x00")
    if z <= 0 or z >= _NAME_LEN:
        return False
    try:
        return raw[:z].decode("utf-8").isprintable()
    except UnicodeDecodeError:
        return False


def read_filenode_map(path: str) -> Dict[int, int]:
    out: Dict[int, int] = {}
    try:
        with open(path, "rb") as fh:
            data = fh.read(8 + 8 * 10000)
    except OSError:
        return out
    if len(data) < 8:
        return out
    magic, cnt = struct.unpack_from("<I I", data, 0)
    # KingBase V9 uses its own map magic (0x00592717) with an otherwise
    # identical (oid, filenode) pair layout - accept both.
    if magic != RELMAP_MAGIC and magic != 0x00592717:
        return out
    if cnt > 10000 or 8 + cnt * 8 > len(data):
        return out
    for i in range(cnt):
        oid, fn = struct.unpack_from("<I I", data, 8 + i * 8)
        if not oid or not fn or (oid in out and out[oid] != fn):
            return {}
        out[oid] = fn
    return out


def catalog_file(pgdata: str, dboid: int, cat_oid: int) -> Optional[str]:
    """Locate a catalog heap file: relfilenode map first, then heuristics."""
    d = os.path.join(pgdata, "global") if dboid == 0 else \
        os.path.join(pgdata, "base", str(dboid))
    # Both filenames can be present in an offline copy. Try each map
    # for this catalog OID before falling back to the numeric filename.
    for name in ("pg_filenode.map", "sys_filenode.map"):
        node = read_filenode_map(os.path.join(d, name)).get(cat_oid)
        if node is not None:
            p = os.path.join(d, str(node))
            if os.path.isfile(p):
                return p
    p = os.path.join(d, str(cat_oid))
    if os.path.isfile(p):
        return p
    return None


def load_tuples(path: str, include_deleted: bool = False) -> List:
    """Tuples of a (possibly segmented) heap file.

    ``include_deleted=True`` is needed after DROP TABLE: the pg_class row and
    all pg_attribute rows of the dropped table are dead tuples, but their
    bytes survive until VACUUM reuses the catalog page.  Without them a
    no-WAL / no-backup recovery has no column layout to decode against.
    """
    out = []
    segs = [path]
    i = 1
    while os.path.exists("%s.%d" % (path, i)):
        segs.append("%s.%d" % (path, i))
        i += 1
    for seg in segs:
        try:
            with open(seg, "rb") as fh:
                data = fh.read()
        except OSError:
            continue
        for _pn, pg in iter_pages(data):
            for item in pg.tuples(include_deleted=include_deleted):
                tup = item["tuple"]
                # Every catalog parser needs at least the leading oid.
                if 23 <= tup.hoff <= len(tup.raw) - 4:
                    out.append(tup)
    return out


class Column:
    __slots__ = ("name", "typid", "typlen", "attnum", "typmod", "align",
                 "dropped", "notnull")

    def __init__(self, name: str, typid: int, typlen: int, attnum: int,
                 typmod: int = 0, align: str = "i", dropped: bool = False,
                 notnull: bool = False):
        self.name = name
        self.typid = typid
        self.typlen = typlen
        self.attnum = attnum
        self.typmod = typmod
        self.align = align
        self.dropped = dropped
        self.notnull = notnull

    def sql_type(self) -> str:
        base = TYPE_NAMES.get(self.typid, "bytea")
        if self.typid == 1043 and self.typmod > 4:
            base = "varchar(%d)" % (self.typmod - 4)
        elif self.typid == 1042 and self.typmod > 4:
            base = "bpchar(%d)" % (self.typmod - 4)
        elif self.typid == 1700 and self.typmod > 4:
            num = self.typmod - 4
            base = "numeric(%d,%d)" % (num >> 16, num & 0xFFFF)
        elif self.typid in (1114, 1184) and self.typmod >= 0:
            base = "%s(%d)" % (base, self.typmod) if self.typmod else base
        if self.notnull:
            base += " NOT NULL"
        return base


class Table:
    def __init__(self, oid: int, name: str, schema: str, relfilenode: int,
                 toast_oid: int = 0, natts: int = 0, relkind: str = "r"):
        self.oid = oid
        self.name = name
        self.schema = schema
        self.relfilenode = relfilenode
        self.toast_oid = toast_oid
        self.natts = natts
        self.relkind = relkind
        self.columns: List[Column] = []

    @property
    def qname(self) -> str:
        return "%s.%s" % (self.schema, self.name)

    def file(self, pgdata: str, dboid: int) -> Optional[str]:
        if self.relfilenode == 0:
            self.relfilenode = self.oid          # mapped / new-style tables
        p = os.path.join(pgdata, "base", str(dboid), str(self.relfilenode))
        return p if os.path.exists(p) else None


def toast_file(catalog: "Catalog", pgdata: str, dboid: int,
               table: Table) -> Optional[str]:
    """Heap file of a table's TOAST relation (its own relfilenode)."""
    t = catalog.tables.get(table.toast_oid)
    if not t:
        return None
    p = os.path.join(pgdata, "base", str(dboid), str(t.relfilenode))
    return p if os.path.exists(p) else None


class Catalog:
    """Parsed data dictionary of one database."""

    def __init__(self, pgdata: str, dboid: int, datname: str = "",
                 encoding: int = 6):
        self.pgdata = pgdata
        self.dboid = dboid
        self.datname = datname
        self.encoding = encoding
        self.tables: Dict[int, Table] = {}
        self.namespaces: Dict[int, str] = {99: "pg_toast", 11: "pg_catalog",
                                           2200: "public"}

    # ------------------------------------------------------------- bootstrap
    @staticmethod
    def list_databases(pgdata: str) -> List[Dict[str, Any]]:
        """[{oid, name}] from global/pg_database.  In every supported version
        the tuple body starts with the 4-byte oid column, then datname."""
        f = catalog_file(pgdata, 0, OID_PG_DATABASE)
        if not f:
            return []
        out = []
        for tup in load_tuples(f):
            h = tup.hoff
            blob = tup.raw[h + 4:h + 4 + _NAME_LEN]
            if _valid_name(blob):
                oid = struct.unpack_from("<I", tup.raw, h)[0]
                out.append({"oid": oid, "name": _name(blob)})
        return out

    def bootstrap(self, include_deleted: bool = False) -> None:
        self._load_namespaces()
        self._load_classes(include_deleted)
        self._load_attributes(include_deleted)

    # ----------------------------------------------------------- namespaces
    def _load_namespaces(self) -> None:
        f = catalog_file(self.pgdata, self.dboid, OID_PG_NAMESPACE)
        if not f:
            return
        for tup in load_tuples(f):
            h = tup.hoff
            # pg_namespace body: oid@h (catalog tables keep the implicit oid
            # column as the first data column in every supported version),
            # nspname@h+4 (NameData 64B), nspowner@h+68
            if h + 68 > len(tup.raw):
                continue
            oid = struct.unpack_from("<I", tup.raw, h)[0]
            blob = tup.raw[h + 4:h + 4 + _NAME_LEN]
            if _valid_name(blob) and oid > 0:
                self.namespaces[oid] = _name(blob)

    # -------------------------------------------------------------- classes
    def _load_classes(self, include_deleted: bool = False) -> None:
        f = catalog_file(self.pgdata, self.dboid, OID_PG_CLASS)
        if not f:
            return
        for tup in load_tuples(f, include_deleted):
            t = self._parse_pg_class(tup)
            if t is not None:
                self.tables[t.oid] = t

    def _parse_pg_class(self, tup) -> Optional[Table]:
        h = tup.hoff
        # oid@h, relname@h+4, relnamespace@h+68, relfilenode@h+88 are stable
        # across versions (verified against real PG16 on-disk tuples).  The
        # relkind byte position drifted between builds (PDU.py even misread
        # relpersistence 'p' as relkind here), so we probe: relkind must be a
        # known kind char followed by a plausible relnatts int16.
        if h + 120 > len(tup.raw):
            return None
        blob = tup.raw[h + 4:h + 4 + _NAME_LEN]
        if not _valid_name(blob):
            return None
        oid = struct.unpack_from("<I", tup.raw, h)[0]
        relns = struct.unpack_from("<I", tup.raw, h + 68)[0]
        relfilenode = struct.unpack_from("<I", tup.raw, h + 88)[0]
        toast = struct.unpack_from("<I", tup.raw, h + 108)[0]
        kind_off = None
        natts = 0
        for k in range(h + 104, min(h + 140, len(tup.raw) - 3)):
            c = tup.raw[k:k + 1]
            if c in (b"r", b"p", b"t", b"S", b"v", b"m", b"f", b"c", b"d",
                     b"i", b"x"):
                natts = struct.unpack_from("<H", tup.raw, k + 1)[0]
                if 1 <= natts <= 100:
                    kind_off = k
                    break
        if kind_off is None or relfilenode == 0:
            return None
        kind = tup.raw[kind_off:kind_off + 1].decode()
        if kind not in ("r", "p", "t"):                   # +toast tables
            return None
        return Table(oid, _name(blob),
                     self.namespaces.get(relns, "public"),
                     relfilenode, toast, natts, kind)

    # ----------------------------------------------------------- attributes
    def _load_attributes(self, include_deleted: bool = False) -> None:
        f = catalog_file(self.pgdata, self.dboid, OID_PG_ATTRIBUTE)
        if not f:
            return
        votes: Dict[str, int] = {}
        parsed: List[tuple] = []
        for tup in load_tuples(f, include_deleted):
            got = self._parse_pg_attribute(tup)
            if not got:
                continue
            layout, relid, col = got
            votes[layout] = votes.get(layout, 0) + 1
            parsed.append((layout, relid, col))
        if not votes:
            return
        best = max(votes, key=votes.get)
        # include_deleted=True also returns every historical version of an
        # attribute row (ALTER TABLE, DROP): keep one column per attnum so
        # the layout stays usable and never duplicates values.
        per_rel: Dict[int, Dict[int, Column]] = {}
        for layout, relid, col in parsed:
            if layout != best:
                continue
            per_rel.setdefault(relid, {})[col.attnum] = col
        for relid, cmap in per_rel.items():
            tab = self.tables.get(relid)
            if not tab:
                continue
            tab.columns = [c for _n, c in sorted(cmap.items())
                           if not c.dropped]

    def _parse_pg_attribute(self, tup) -> Optional[tuple]:
        h = tup.hoff
        attrelid = struct.unpack_from("<I", tup.raw, h)[0]
        # (name_off, typid_off, len_off, num_off, mod_off, align_off,
        #  notnull_off)
        # pg16 byte-verified on disk (PG16 moved attstattarget behind
        # attnum, so the bool block sits at 86..):
        #   mod@80 byval@86 align@87 storage@88 identity@89 NOTNULL@90
        # (a NOT NULL column reads 0x01 at 90, a nullable one 0x00 -
        # live-PG16 diff of "id int4 NOT NULL" vs "name varchar(20)").
        # pg12-13/14-15 follow the generated->attnotnull order one byte
        # after identity.  attisdropped is not stored on disk since PG11
        # (dropped columns carry a negative attnum instead).
        cands = {
            "pg16+": (h + 4, h + 68, h + 72, h + 74, h + 80, h + 87, h + 90),
            "pg12-13": (h + 4, h + 68, h + 76, h + 78, h + 84, h + 89, h + 93),
            "pg14-15": (h + 4, h + 68, h + 74, h + 76, h + 82, h + 87, h + 91),
        }
        # KingBase 专属 oid（blob/clob/varcharbyte/tinyint 等，oid 实测自
        # 真实 V9R3 实例）必须放行——否则 KES 表的 pg_attribute 行会被
        # 逐列整批拒绝，KES 表永远解析不出结构（借鉴 PGDER 的衍生库
        # 专属类型表 + 布局核验兼容路径）
        from pgrec.types import KES_TYPE_NAMES
        known_types = set(TYPE_NAMES) | set(KES_TYPE_NAMES) | {
            18, 19, 21, 23, 20, 25, 26, 700, 701, 1042, 1043, 1082, 1083,
            1114, 1184, 1186, 1266, 1700, 2950, 3802, 869, 829, 17, 114,
            2202, 2203, 2204, 2205, 2206, 1000, 1001, 1005, 1007, 1009,
            1014, 1015, 1016, 1021, 1022, 1028, 1040, 1041, 1182, 1183,
            1185, 1187, 1231, 1270, 1560, 1561, 1562, 2951}
        for layout, (name_off, typid_off, len_off, num_off, mod_off,
                     align_off, notnull_off) in cands.items():
            if notnull_off + 1 > len(tup.raw):
                continue
            blob = tup.raw[name_off:name_off + _NAME_LEN]
            if not _valid_name(blob):
                continue
            atttypid = struct.unpack_from("<I", tup.raw, typid_off)[0]
            if atttypid not in known_types:
                continue
            attlen, attnum = struct.unpack_from("<h h", tup.raw, len_off)
            # Since PG11 a dropped column is stored with a NEGATIVE attnum
            # (the attisdropped bool is no longer kept on disk).  Probing a
            # "drop byte" landed on the alignment character for several
            # on-disk layouts (byte-wise verified on real PG14.12:
            # byval@92 align@93 storage@94 identity@95) and marked every
            # column dropped, leaving Catalog.bootstrap() with zero-column
            # tables - the dictionary path never recovered anything.
            if attnum <= 0 or attnum > 200 or \
                    attlen not in (-2, -1, 1, 2, 4, 8, 12, 16):
                continue
            typmod = struct.unpack_from("<i", tup.raw, mod_off)[0]
            align_b = tup.raw[align_off:align_off + 1]
            align = align_b.decode("ascii", "replace")
            if align not in ("c", "s", "i", "d"):
                align = {1: "c", 2: "s", 4: "i", 8: "d"}.get(
                    abs(attlen) if attlen else 4, "i")
            dropped = False   # attnum<=0 rows (dropped/system) were skipped
            notnull = bool(tup.raw[notnull_off] & 0x01)
            return layout, attrelid, Column(
                _name(blob), atttypid, attlen, attnum, typmod, align,
                dropped, notnull)
        return None


def recover_table_layout(pgdata: str, dboid: int, name: str):
    """Find a table's column layout offline, even after DROP TABLE.

    Returns ``(Table, dropped)``; ``dropped=True`` means the definition was
    rebuilt from *dead* pg_class/pg_attribute tuples because the table no
    longer exists in the live dictionary.  No instance, WAL, backup or
    flashback is involved - only the residual catalog pages on disk.
    """
    wanted = (name or "").strip().lower()
    if not wanted:
        return None, False
    for with_dead in (False, True):
        cat = Catalog(pgdata, dboid)
        cat.bootstrap(include_deleted=with_dead)
        for t in cat.tables.values():
            if not t.columns:
                continue
            if wanted in (t.name.lower(), t.qname.lower()):
                return t, with_dead
    return None, False
