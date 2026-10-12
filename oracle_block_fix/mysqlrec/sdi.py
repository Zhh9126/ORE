"""SDI (Serialized Dictionary Information) recovery for MySQL 8.0+ .ibd files.

MySQL 8.0 stores the data dictionary as JSON inside every tablespace.  Each
``.ibd`` carries at least two SDI objects: one ``Tablespace`` and one ``Table``.
They live on pages of type ``FIL_PAGE_SDI`` (0x45BD); the JSON is zlib
compressed and stored inline in the page body.

Why this matters for recovery
-----------------------------
``myscan`` / ``mycarve`` otherwise need the user to hand-specify the column
layout (``COLS=id:int4!,name:varchar(20),...``).  With SDI we can recover the
schema straight out of the surviving ``.ibd`` and salvage rows with zero manual
input - exactly what the reference ``mysql-page-stream`` tool does via
``recoverSdiPage`` / ``parseSdiJSON`` / ``sdiTable``.

The SDI B-tree itself may be damaged, so we don't walk it: we scan every page,
accept only ``FIL_PAGE_SDI`` pages, and inflate every zlib stream we find.  That
is robust against a corrupted SDI index.

Verified against MySQL 8.0.46 (``dd_version`` 80023).
"""
from __future__ import annotations

import json
import struct
import zlib
from typing import Any, Dict, List, Optional, Tuple

from mysqlrec.innodb import Column, FIL_PAGE_SDI, InnodbScanner

# MySQL DD (data-dictionary) column type ids - from ``dd::enum_column_types``.
# (kind, fixed_size, _).  ``None`` kind means "skip / unknown".
_DD = {
    1: ("decimal", 0),      # DECIMAL (legacy, rare in 8.0 SDI)
    2: ("int", 1),          # TINYINT
    3: ("int", 2),          # SMALLINT
    4: ("int", 4),          # INT
    5: ("float", 4),        # FLOAT
    6: ("double", 8),       # DOUBLE
    7: (None, 0),           # TYPE_NULL (skip)
    8: ("timestamp", 4),    # TIMESTAMP (legacy)
    9: ("int", 8),          # BIGINT
    10: ("int", 3),         # MEDIUMINT / INT24 (DB_TRX_ID is hidden -> skipped)
    11: ("date", 3),        # DATE
    12: ("time", 3),        # TIME (legacy)
    13: ("datetime", 5),    # DATETIME (legacy)
    14: ("year", 1),        # YEAR -> 1 byte
    15: ("date", 3),        # NEWDATE (rare)
    16: ("varchar", 0),     # VARCHAR
    17: ("bit", 0),         # BIT (size holds the bit count)
    18: ("timestamp", 4),   # TIMESTAMP2
    19: ("datetime", 5),    # DATETIME2
    20: ("time", 3),        # TIME2
    21: ("decimal", 0),     # NEWDECIMAL
    22: ("enum", 0),        # ENUM
    23: ("set", 0),         # SET
    24: ("blob", 0),        # TINY_BLOB / TINYTEXT
    25: ("blob", 0),        # MEDIUM_BLOB / MEDIUMTEXT
    26: ("blob", 0),        # LONG_BLOB / LONGTEXT
    27: ("blob", 0),        # BLOB / TEXT
    28: ("varchar", 0),     # VAR_STRING (legacy varchar)
    29: ("char", 0),        # STRING (CHAR)
    30: ("geometry", 0),    # GEOMETRY
    31: ("json", 0),        # JSON
}


def _parse_se_private(data: Any) -> Dict[str, str]:
    """``se_private_data`` may be a dict or a ``k=v;k=v`` string."""
    if isinstance(data, dict):
        return {str(k): str(v) for k, v in data.items()}
    if isinstance(data, str):
        out: Dict[str, str] = {}
        for kv in data.split(";"):
            if "=" in kv:
                k, v = kv.split("=", 1)
                out[k.strip()] = v.strip()
        return out
    return {}


def _elements_from_column_type(ct: str) -> List[str]:
    """Pull ENUM/SET value labels out of a ``column_type`` string
    like ``enum('a','b','c')``."""
    if not ct or "(" not in ct:
        return []
    inner = ct[ct.index("(") + 1:ct.rfind(")") ]
    out: List[str] = []
    cur = ""
    in_quote = False
    for ch in inner:
        if ch == "'":
            in_quote = not in_quote
        elif ch == "," and not in_quote:
            if cur:
                out.append(cur)
            cur = ""
        elif not in_quote and ch == " ":
            continue
        else:
            cur += ch
    if cur:
        out.append(cur)
    return out


def _dd_column_to_column(c: Dict[str, Any]) -> Optional[Column]:
    """Map one SDI ``columns[]`` entry to a salvage :class:`Column`.

    ``hidden`` semantics in the 8.0 data dictionary: 0/absent = visible user
    column, 1 = ordinary (still decoded), 2 (HT) = system column that is
    never stored in the user record.  Only the >=2 / DB_* system entries are
    skipped; 0 and 1 are both real fields to decode.
    """
    hidden = c.get("hidden")
    if hidden is True:
        hidden = 1
    if isinstance(hidden, int) and hidden >= 2:
        return None
    name = c.get("name", "")
    if name.startswith("DB_"):           # DB_TRX_ID / DB_ROLL_PTR / DB_ROW_ID
        return None
    type_id = int(c.get("type") or 0)
    spec = _DD.get(type_id)
    if spec is None or spec[0] is None:
        return None
    kind, size = spec
    # SDI carries is_nullable straight from the data dictionary: false means
    # NOT NULL (e.g. the PRIMARY key).  Negating it here silently corrupts
    # every record that contains NULLs (null-bitmap column set wrong).
    nullable = bool(c.get("is_nullable", True))
    collation_id = int(c.get("collation_id") or 0)
    fsp = int(c.get("datetime_precision") or 0)
    se_priv = _parse_se_private(c.get("se_private_data"))
    version_added = int(se_priv.get("version_added", 0) or 0)
    version_dropped = int(se_priv.get("version_dropped", 0) or 0)
    ct = c.get("column_type") or ""
    # 8.0.46 SDI: column_type is null, the flag lives in is_unsigned
    is_unsigned = bool(c.get("is_unsigned", False)) or "unsigned" in ct.lower()
    enum_values: List[str] = []
    if kind in ("enum", "set"):
        # 8.0 SDI carries the labels in "elements" as base64 names with an
        # index; column_type is null on 8.0.46, so the string parser has
        # nothing to work with there.
        elems = c.get("elements") or []
        if elems:
            import base64
            pairs = []
            for e in elems:
                try:
                    nm = base64.b64decode(e.get("name", "")).decode("utf-8")
                except Exception:
                    nm = str(e.get("name", ""))
                pairs.append((int(e.get("index", 0) or 0), nm))
            enum_values = [nm for _, nm in sorted(pairs)]
        if not enum_values:
            enum_values = _elements_from_column_type(ct)
    if kind == "decimal":
        prec = int(c.get("numeric_precision") or 10)
        scale = int(c.get("numeric_scale") or 0)
        return Column(name, "decimal", 0, nullable, prec, scale,
                      collation_id, fsp, enum_values, is_unsigned, type_id,
                      version_added, version_dropped)
    if kind in ("varchar", "char"):
        blen = int(c.get("char_length") or 255)
        if blen <= 0:
            blen = 255
        # collation 63 = binary: BINARY(n) is a *fixed* byte field (not a
        # padded char), VARBINARY(n) is variable-length raw bytes.  Treating
        # them as charset text put BINARY into the varlen length vector and
        # shifted every following column of the record.
        if collation_id == 63:
            if kind == "char":
                return Column(name, "hex", blen, nullable, 0, 0, 0, 0, [],
                              is_unsigned, type_id, version_added,
                              version_dropped)
            return Column(name, "blob", blen, nullable, 0, 0, 0, 0, [],
                          is_unsigned, type_id, version_added,
                          version_dropped)
        return Column(name, kind, blen, nullable, 0, 0, collation_id, fsp,
                      enum_values, is_unsigned, type_id, version_added,
                      version_dropped)
    if kind == "bit":
        nbits = int(c.get("char_length") or 0)       # BIT(n) -> char_length=n
        return Column(name, "bit", nbits, nullable, 0, 0, 0, 0, enum_values,
                      False, type_id, version_added, version_dropped)
    # blob / int / float / double / date / datetime / timestamp / time /
    # year / enum / set / json / geometry
    return Column(name, kind, size or 4, nullable, 0, 0, collation_id, fsp,
                  enum_values, is_unsigned, type_id, version_added,
                  version_dropped)


def _primary_key_count(table: Dict[str, Any]) -> int:
    """User columns in the PRIMARY key.

    The SDI PRIMARY index ``elements[]`` also carries *hidden* appended
    entries - DB_TRX_ID / DB_ROLL_PTR plus the remaining non-key columns that
    the clustered index must store.  Only the visible key columns form the
    actual record prefix, so only they count (the record decoder uses this
    number to skip the 6+7 bytes of trx_id/roll_ptr after the key).  A table
    without an explicit key yields 0 (implicit DB_ROW_ID).
    """
    for idx in table.get("indexes", []):
        if idx.get("name") == "PRIMARY" or idx.get("type") == 1:
            visible = [e for e in (idx.get("elements") or [])
                       if not e.get("hidden")]
            return len(visible)
    return 0


def _schema_name(table: Dict[str, Any]) -> str:
    """Schema of a Table SDI object.

    8.0 emits the owning schema as ``schema_ref`` (usually a plain string, in
    some layout a ``{name:...}`` dict); older/other dict dumps may use
    ``schema_name`` directly.  Accept all three forms.
    """
    for key in ("schema_name", "schema_ref"):
        s = table.get(key)
        if isinstance(s, str):
            return s
        if isinstance(s, dict):
            s = s.get("name")
            if s:
                return s
    return ""


class SdiError(Exception):
    """Raised when no usable SDI can be recovered."""


class SdiExtractor:
    """Pull table definitions out of a ``.ibd`` (or any page image)."""

    def __init__(self, path: str = "", page_size: int = 16384,
                 data: bytes = b""):
        self.page_size = int(page_size or 16384)
        if data:
            self.data = data
            self.path = "<memory>"
        else:
            self.path = str(path)
            try:
                with open(self.path, "rb") as fh:
                    self.data = fh.read()
            except OSError as e:
                raise SdiError("cannot read %s: %s" % (self.path, e))

    # ----------------------------------------------------------- extraction
    @staticmethod
    def _inflate(pg: bytes) -> Optional[Dict[str, Any]]:
        i = 0
        while True:
            j = pg.find(b"\x78", i)
            if j < 0:
                return None
            if pg[j + 1] in (0x9C, 0x01, 0xDA):
                try:
                    out = zlib.decompress(pg[j:])
                    txt = out.split(b"\x00")[0]
                    obj = json.loads(txt)
                    if obj.get("dd_object_type") == "Table":
                        return obj["dd_object"]
                except Exception:
                    pass
            i = j + 1

    def _iter_sdi_pages(self):
        ps = self.page_size
        n = len(self.data) // ps
        for p in range(n):
            pg = self.data[p * ps:(p + 1) * ps]
            if len(pg) < ps:
                break
            if struct.unpack_from(">H", pg, 24)[0] != FIL_PAGE_SDI:
                continue
            yield pg

    def tables(self) -> List[Dict[str, Any]]:
        """Return the recovered ``dd_object`` table dicts (one per table)."""
        out: List[Dict[str, Any]] = []
        for pg in self._iter_sdi_pages():
            obj = self._inflate(pg)
            if obj is not None:
                out.append(obj)
        return out

    # --------------------------------------------------------------- public
    def first_table(self) -> Dict[str, Any]:
        tabs = self.tables()
        if not tabs:
            raise SdiError("no Table SDI object found in %s" % self.path)
        return tabs[0]

    def columns_for(self, table: Optional[Dict[str, Any]] = None
                    ) -> Tuple[List[Column], int]:
        """Return (user_columns, pk_count) for a table SDI object."""
        if table is None:
            table = self.first_table()
        cols = [_dd_column_to_column(c) for c in table.get("columns", [])]
        cols = [c for c in cols if c is not None]
        return cols, _primary_key_count(table)

    def ddl(self, table: Optional[Dict[str, Any]] = None) -> str:
        if table is None:
            table = self.first_table()
        cols, pk = self.columns_for(table)
        return build_ddl(_schema_name(table), table.get("name", "table"),
                         cols, pk, table.get("engine", "InnoDB"))


def _sql_type(col: Column) -> str:
    if col.kind == "decimal":
        return "DECIMAL(%d,%d)" % (col.precision, col.scale)
    if col.kind == "varchar":
        return "VARCHAR(%d)" % max(1, col.size)
    if col.kind == "char":
        return "CHAR(%d)" % max(1, col.size)
    if col.kind == "blob":
        return "BLOB"
    if col.kind == "int":
        names = {1: "TINYINT", 2: "SMALLINT", 3: "MEDIUMINT",
                 4: "INT", 8: "BIGINT"}
        return names.get(col.size, "INT")
    return col.kind.upper()


def build_ddl(schema: str, table: str, cols: List[Column], pk: int,
              engine: str = "InnoDB") -> str:
    """Emit a best-effort ``CREATE TABLE`` from recovered columns."""
    lines = []
    for c in cols:
        line = "  `%s` %s" % (c.name, _sql_type(c))
        if not c.nullable:
            line += " NOT NULL"
        lines.append(line)
    if pk > 0:
        pk_cols = ", ".join("`%s`" % c.name for c in cols[:pk])
        lines.append("  PRIMARY KEY (%s)" % pk_cols)
    head = "CREATE TABLE `%s`.`%s` (" % (schema, table) if schema else \
           "CREATE TABLE `%s` (" % table
    body = ",\n".join(lines)
    return "%s\n%s\n) ENGINE=%s DEFAULT CHARSET=utf8mb4;" % (
        head, body, engine)
