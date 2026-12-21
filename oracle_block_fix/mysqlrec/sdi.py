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

import base64
import hashlib
import json
import os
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


def _dd_column_to_column_raw(c: Dict[str, Any]) -> Optional[Column]:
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



def _dd_column_to_column(c: Dict[str, Any]) -> Optional[Column]:
    """Same as :func:`_dd_column_to_column_raw` plus the declared type text.

    8.0.46+/9.x SDI keeps the *declared* type in ``column_type_utf8``
    ("varchar(100)", "text", "datetime(3)") while ``char_length`` holds the
    BYTE length (400 for VARCHAR(100) utf8mb4).  Keeping the declared text
    makes the recovered DDL exact (MY-O3) instead of guessed.
    """
    col = _dd_column_to_column_raw(c)
    if col is not None:
        ct = (c.get("column_type_utf8") or c.get("column_type") or "").strip()
        if ct:
            try:
                col.decl_type = ct
            except AttributeError:
                pass
    return col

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
                 data: Optional[bytes] = None):
        self.page_size = int(page_size or 16384)
        if data is not None:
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

    def inspect_layout(self) -> Dict[str, Any]:
        """Inventory physical InnoDB page layout without modifying source bytes.

        This is a structural preflight, not a complete MySQL version detector
        or proof that SDI/rows are recoverable.
        """
        supported_sizes = (4096, 8192, 16384, 32768, 65536)
        if self.page_size not in supported_sizes:
            raise SdiError("unsupported InnoDB page size: %d" % self.page_size)
        if not isinstance(self.data, (bytes, bytearray, memoryview)):
            raise SdiError("tablespace image must be bytes-like")
        total = len(self.data)
        if total == 0:
            raise SdiError("empty tablespace image")
        complete_pages, trailing_bytes = divmod(total, self.page_size)
        page_types: Dict[str, int] = {}
        sdi_pages: List[int] = []
        page_number_mismatches: List[Dict[str, int]] = []
        space_ids: Dict[int, int] = {}
        malformed_headers: List[int] = []
        for physical_page in range(complete_pages):
            start = physical_page * self.page_size
            page = self.data[start:start + self.page_size]
            if len(page) != self.page_size or len(page) < 38:
                malformed_headers.append(physical_page)
                continue
            page_no = struct.unpack_from(">I", page, 4)[0]
            page_type = struct.unpack_from(">H", page, 24)[0]
            space_id = struct.unpack_from(">I", page, 34)[0]
            page_types["0x%04X" % page_type] = page_types.get("0x%04X" % page_type, 0) + 1
            space_ids[space_id] = space_ids.get(space_id, 0) + 1
            if page_no != physical_page:
                page_number_mismatches.append({
                    "physical_page": physical_page, "header_page_number": page_no})
            if page_type == FIL_PAGE_SDI:
                sdi_pages.append(physical_page)
        return {
            "format": "mysql-innodb-tablespace-layout-v1",
            "page_size": self.page_size,
            "file_size_bytes": total,
            "complete_pages": complete_pages,
            "trailing_bytes": trailing_bytes,
            "page_type_counts": page_types,
            "sdi_page_numbers": sdi_pages,
            "space_id_counts": {str(k): v for k, v in sorted(space_ids.items())},
            "page_number_mismatches": page_number_mismatches,
            "malformed_page_headers": malformed_headers,
            "truncated_tail": trailing_bytes != 0,
            "multiple_space_ids": len(space_ids) > 1,
            "export_authorized": False,
            "limitations": [
                "FIL_PAGE_SDI is a MySQL 8.0+ feature; its presence does not identify an exact server release.",
                "No checksum, B-tree, SDI object, redo/undo or transaction-consistency validation is performed.",
                "Compressed/encrypted tablespaces and page-size-specific feature constraints require separate validation.",
                "A clean layout inventory does not prove that the database can start or that rows are recoverable.",
            ],
        }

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

    def row_format_for(self, table: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """Return the SDI logical row format and safe physical decode mode."""
        if table is None:
            table = self.first_table()
        from mysqlrec.rowfmt import describe_row_format
        value = table.get("row_format")
        if value is None:
            value = table.get("row_format_name")
        if value is None:
            value = table.get("row_type")
        return describe_row_format(bytes(self.data[:self.page_size]), value)

    def external_lob_columns_for(self, table: Optional[Dict[str, Any]] = None) -> List[str]:
        """Return SDI-declared large-object columns eligible for reference probing.

        The row scanner verifies the referenced page identity/type before
        following a 20-byte value; inline values in the same columns are kept.
        """
        if table is None:
            table = self.first_table()
        cols, _ = self.columns_for(table)
        return [column.name for column in cols
                if column.kind in ("blob", "json", "geometry")]

    def iter_rows(self, table: Optional[Dict[str, Any]] = None, *,
                  include_deleted: bool = False, limit: int = 0,
                  skip_corrupt: bool = True,
                  max_lob_pages: int = 4096,
                  max_lob_bytes: int = 256 * 1024 * 1024):
        """Decode rows using SDI schema and automatically probe external LOB pages."""
        if table is None:
            table = self.first_table()
        row_format = self.row_format_for(table)
        if not row_format['ordinary_page_decode_supported']:
            raise SdiError(row_format['reason'])
        cols, pk_count = self.columns_for(table)
        if not cols:
            raise SdiError("SDI table has no supported user columns")
        scanner = InnodbScanner.from_bytes(self.data, page_size=self.page_size)
        external_columns = self.external_lob_columns_for(table)
        return scanner.iter_rows(
            cols, pk_count=pk_count, include_deleted=include_deleted,
            limit=limit, skip_corrupt=skip_corrupt,
            external_columns=external_columns or None,
            max_lob_pages=max_lob_pages, max_lob_bytes=max_lob_bytes)

    def export_rows(self, target: str, table: Optional[Dict[str, Any]] = None, *,
                    include_deleted: bool = False, limit: int = 0,
                    skip_corrupt: bool = True,
                    max_lob_pages: int = 4096,
                    max_lob_bytes: int = 256 * 1024 * 1024,
                    report_path: Optional[str] = None) -> Dict[str, Any]:
        """Stream SDI-decoded rows to JSONL with readback SHA-256 acceptance."""
        path = os.fspath(target)
        digest = hashlib.sha256()
        count = 0
        size = 0

        def json_default(value):
            if isinstance(value, (bytes, bytearray, memoryview)):
                return {"$binary_base64": base64.b64encode(bytes(value)).decode("ascii")}
            raise TypeError("unsupported recovered row value: %s" % type(value).__name__)

        created = False
        try:
            os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
            with open(path, "xb") as stream:
                created = True
                for row in self.iter_rows(
                        table, include_deleted=include_deleted, limit=limit,
                        skip_corrupt=skip_corrupt, max_lob_pages=max_lob_pages,
                        max_lob_bytes=max_lob_bytes):
                    line = (json.dumps(row, ensure_ascii=False,
                                       default=json_default, separators=(",", ":")) + "\n").encode("utf-8")
                    if stream.write(line) != len(line):
                        raise OSError("short MySQL row export write")
                    digest.update(line)
                    size += len(line)
                    count += 1
                stream.flush()
                os.fsync(stream.fileno())
            from disk_recovery.integrity import verify_export
            integrity = verify_export(path, digest.hexdigest(), size)
            result = {"recovered": True, "output": path, "size": size,
                      "record_count": count, "row_format": self.row_format_for(table)['row_format'],
                      **integrity}
            if report_path:
                from disk_recovery.recovery_report import build_recovery_report, write_recovery_report
                report = build_recovery_report(
                    "mysql-innodb-sdi", self.path, [result], records_seen=count)
                write_recovery_report(report_path, report)
            return result
        except Exception as exc:
            if created:
                try:
                    os.unlink(path)
                except OSError:
                    pass
            if isinstance(exc, SdiError):
                raise
            raise SdiError("MySQL SDI row export failed: %s" % exc) from exc

    def ddl(self, table: Optional[Dict[str, Any]] = None) -> str:
        if table is None:
            table = self.first_table()
        cols, pk = self.columns_for(table)
        return build_ddl(_schema_name(table), table.get("name", "table"), cols, pk, table.get("engine", "InnoDB"), mb=_mb_maxlen(table))


# max bytes per char for the table charset (SDI "charset" is a
# collation id).  DD VARCHAR/CHAR lengths are BYTES, so
# VARCHAR(100) utf8mb4 printed VARCHAR(400) (MY-O3).
_MB = {1: 4, 26: 2, 28: 2, 36: 2, 44: 2, 46: 2, 47: 2, 56: 2,
       60: 2, 40: 3, 45: 4, 224: 4, 255: 4}


def _mb_maxlen(table: Dict[str, Any]) -> int:
    cid = (table.get("charset") or table.get("charset_collation")
           or table.get("collation_id") or 0)
    try:
        cid = int(cid)
    except (TypeError, ValueError):
        cid = 0
    mb = _MB.get(cid, 0)
    if mb:
        return mb
    if 200 <= cid < 300:               # modern utf8mb4 collations
        return 4
    return 0


def _sql_type(col: Column, mb: int = 0) -> str:
    decl = (getattr(col, "decl_type", "") or "").strip()
    if decl:
        # the SDI already knows the declared type - trust it
        up = decl.upper()
        if up.startswith("VARCHAR(") or up.startswith("CHAR(") or \
                up.startswith("DECIMAL(") or up.startswith("NUMERIC(") or \
                up.startswith("DATETIME(") or up.startswith("TIMESTAMP(") or \
                up.startswith("TIME(") or up in ("TEXT", "TINYTEXT",
                                                  "MEDIUMTEXT", "LONGTEXT",
                                                  "BLOB", "TINYBLOB",
                                                  "MEDIUMBLOB", "LONGBLOB",
                                                  "JSON", "DATE"):
            return up
    if col.kind == "decimal":
        return "DECIMAL(%d,%d)" % (col.precision, col.scale)
    if col.kind == "varchar":
        size = col.size
        if mb > 1 and size >= mb and size % mb == 0:
            size //= mb
        return "VARCHAR(%d)" % max(1, size)
    if col.kind == "char":
        size = col.size
        if mb > 1 and size >= mb and size % mb == 0:
            size //= mb
        return "CHAR(%d)" % max(1, size)
    if col.kind == "blob":
        # a TEXT column keeps a real charset collation; BLOB is binary
        if getattr(col, "collation_id", 0) not in (0, 63):
            return "TEXT"
        return "BLOB"
    if col.kind == "int":
        names = {1: "TINYINT", 2: "SMALLINT", 3: "MEDIUMINT",
                 4: "INT", 8: "BIGINT"}
        return names.get(col.size, "INT")
    if col.kind in ("datetime", "timestamp") and col.fsp:
        return "%s(%d)" % (col.kind.upper(), col.fsp)
    return col.kind.upper()


def build_ddl(schema: str, table: str, cols: List[Column], pk: int,
              engine: str = "InnoDB", mb: int = 0) -> str:
    """Emit a best-effort ``CREATE TABLE`` from recovered columns."""
    lines = []
    for c in cols:
        line = "  `%s` %s" % (c.name, _sql_type(c, mb))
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
