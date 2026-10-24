"""mysqlrec.recover - FGMDU-style orchestration for MySQL/Percona/MariaDB salvage.

This is the high-level layer that turns the low-level page engine in
``mysqlrec.innodb`` into the four commands the reference tool (fgedu mysql dul /
FGMDU) exposes:

    unload    extract live rows from a .ibd / ibdata1 / .MYD into SQL (or DMP)
    scan      page-by-page structural report (damage assessment)
    desc      show the recovered table schema (DDL)
    recover   disaster recovery: deleted records, corrupt pages, raw scan

Design principles (mirrors the reference tool)
--------------------------------------------
* Bypass the instance.  The source file is opened **read-only**; we never start
  mysqld and never modify the source.  Works on a copy / dd image / carved page.
* Progressive recovery - we try the easy path first, then escalate:
      normal unload  ->  include deleted records  ->  corrupt-page heuristic
      ->  raw scan without a data dictionary.
* Version / OS aware.  ``MysqlVersion`` encodes the quirks of
  MySQL 5.6 / 5.7 / 8.0 / 8.4 / 9.x and MariaDB / Percona, plus the OS
  differences (Linux RHEL 5-10, Windows).  Python itself is byte-compatible on
  both platforms, so no separate build is required.
* Detailed progress.  ``unload``/``recover`` emit one line per table with the
  page size, row count and (for recovery) per-confidence tallies.

Verified against MySQL 8.0.46 (the engine in ``innodb.py`` was byte-checked
against that build).  5.6 / 5.7 paths are implemented from the published on-disk
formats and will be re-validated once you point the tool at a real 5.6/5.7 host.
"""
from __future__ import annotations

import os
import struct
from typing import Any, Dict, List, Optional, Sequence, Tuple

from core.constants import LOG
from mysqlrec.innodb import (
    Column, InnodbScanner, InnoDBError, FIL_PAGE_INDEX, FIL_PAGE_SDI,
    page_report, parse_columns,
)
from mysqlrec.sdi import SdiError, SdiExtractor
from mysqlrec.lob import read_lob
from mysqlrec import rowfmt
from mysqlrec.decoders import decode_json, decode_geometry
from mysqlrec.flashback import sql_literal as _fb_sql_literal, escape as _fb_escape
from mysqlrec.pagereader import (walk_leaf_chain, find_root_from_inode,
                                 find_leaf_from_root)


# ---------------------------------------------------------------------------
# version / OS capability matrix
# ---------------------------------------------------------------------------
class MysqlVersion:
    """Encode the recovery-relevant differences between server versions.

    The InnoDB *physical* layout (FIL page, COMPACT/DYNAMIC record header) is
    stable from 5.6 onward, so the engine works everywhere.  What changes is
    the *data dictionary* carrier and a handful of encoding details:

      * 5.5           : DATETIME is 8 bytes (we target >= 5.6, so 5 bytes)
      * 5.6 / 5.7     : dictionary lives in the ``mysql`` tablespace + ``.frm``;
                        COMPACT/REDUNDANT row formats common
      * 8.0+          : SDI JSON embedded in every tablespace; no ``.frm``;
                        "instant" ADD COLUMN leaves a per-record flag
      * MariaDB        : same on-disk InnoDB format, SDI exposed via
                        ``mariadb-install-db`` / ``mysqlfrm`` equivalents
      * Percona        : binary-compatible with upstream of the same version
    """

    #: known server families we recognise from a version tuple
    FAMILY_MYSQL = "mysql"
    FAMILY_MARIADB = "mariadb"
    FAMILY_PERCONA = "percona"

    def __init__(self, major: int = 8, minor: int = 0, family: str = FAMILY_MYSQL,
                 patch: int = 0):
        self.major = major
        self.minor = minor
        self.patch = patch
        self.family = family

    @property
    def version(self):
        """(major, minor, patch) tuple - used for exact feature gating."""
        return (self.major, self.minor, self.patch)

    # ---- construction helpers -------------------------------------------
    @classmethod
    def parse(cls, text: str) -> "MysqlVersion":
        """Parse ``8.0.46`` / ``5.7.44`` / ``10.6.12-mariadb`` style strings."""
        text = (text or "").strip().lower()
        family = cls.FAMILY_MYSQL
        if "mariadb" in text:
            family = cls.FAMILY_MARIADB
        elif "percona" in text:
            family = cls.FAMILY_PERCONA
        digits = "".join(ch if ch.isdigit() else " " for ch in text).split()
        nums = [int(d) for d in digits[:3]] if digits else [8, 0]
        nums = (nums + [0, 0])[:3]
        return cls(nums[0], nums[1], family, nums[2])

    # ---- capability flags -----------------------------------------------
    @property
    def has_sdi(self) -> bool:
        """SDI JSON is embedded in tablespaces from 8.0 onward (and MariaDB 10.6+)."""
        if self.family == self.FAMILY_MARIADB:
            return (self.major, self.minor) >= (10, 6)
        return self.major >= 8

    @property
    def has_frm(self) -> bool:
        """``.frm`` files exist on 5.6 / 5.7 (removed in 8.0)."""
        return self.major <= 5 or (self.major == 5 and self.minor >= 6)

    @property
    def supports_instant(self) -> bool:
        """Instant ADD COLUMN (record carries a flag) from 8.0.12 / 10.3.2."""
        if self.family == self.FAMILY_MARIADB:
            return self.version >= (10, 3, 2)
        return self.version >= (8, 0, 12)

    @property
    def datetime_bytes(self) -> int:
        """DATETIME packed size: 5 bytes from 5.6, 8 bytes on <= 5.5."""
        return 5 if (self.major, self.minor) >= (5, 6) else 8

    def __repr__(self) -> str:                     # pragma: no cover
        return "MySQL %d.%d (%s)" % (self.major, self.minor, self.family)


# ---------------------------------------------------------------------------
# page-size auto detection
# ---------------------------------------------------------------------------
def detect_page_size(data: bytes) -> int:
    """Find the page size by checking which candidate makes page 0 a valid
    ``FSP_HDR`` (type 0x0008) with a matching checksum.  Falls back to 16384.

    Auto-detection matters because the page size is not stored in a fixed
    superblock field the way it is for ext4; it is implied by ``s`` in the FSP
    header.  Trying every legal size is cheap and removes a whole class of
    "my file is 32K pages but you assumed 16K" failures.
    """
    for ps in (16384, 4096, 8192, 32768, 65536):
        if len(data) < ps:
            continue
        # a real tablespace is an exact multiple of its page size - this
        # rejects a 16K view of a COMPRESSED (KEY_BLOCK_SIZE) file whose
        # physical pages are 8K (the stale FSP_HDR header bytes still parse
        # at 16K, but the file length betrays the true size)
        if len(data) % ps:
            continue
        pg = data[:ps]
        rep = page_report(pg, ps)
        if rep["type"] == 0x0008 and rep["ok"]:      # FSP_HDR + good checksum
            return ps
    # not strictly a FSP_HDR (e.g. a single carved page) - still try 16K
    return 16384


# ---------------------------------------------------------------------------
# dictionary resolution
# ---------------------------------------------------------------------------
def resolve_columns(path: str, page_size: int,
                    columns: Optional[Sequence[Column]] = None,
                    pk: int = 1, db_name: str = "", table_name: str = "",
                    dict_dir: str = "", sdi_dir: str = "",
                    cols_spec: str = "") -> Tuple[List[Column], int, str, str]:
    """Decide the column layout used to decode records.

    Precedence (highest first):
      1. explicit ``columns`` (already-built Column list) + ``pk``
      2. ``cols_spec``  (``name:type(size)!`` mini-DDL, see ``parse_columns``)
      3. SDI embedded in the file (MySQL 8.0+ / MariaDB 10.6+)
      4. ``.frm`` next to the file or under ``dict_dir`` (5.6 / 5.7)
      5. a ``<table>.sql`` DDL under ``dict_dir``
    """
    if columns:
        return list(columns), pk, db_name, table_name
    if cols_spec:
        return parse_columns(cols_spec), pk, db_name, table_name
    # SDI (8.0+) - zero-manual-input recovery, the headline feature
    try:
        sd = SdiExtractor(path, page_size=page_size)
        cols, pk = sd.columns_for()
        tab = sd.first_table()
        sname = db_name
        for key in ("schema_name", "schema_ref"):
            s = tab.get(key)
            if isinstance(s, str) and s:
                sname = s
                break
            if isinstance(s, dict) and s.get("name"):
                sname = s["name"]
                break
        tname = tab.get("name") or table_name
        return cols, pk, sname, tname
    except (SdiError, InnoDBError) as e:
        LOG.info("SDI unavailable for %s: %s -> trying .frm", path, e)
    except Exception as e:                # unexpected SDI parse failure
        LOG.warning("SDI parse error for %s: %s", path, e)
    # .frm / .sql under dict_dir (5.6 / 5.7)
    from mysqlrec.frm import parse_frm
    candidate = None
    if table_name:
        candidate = os.path.join(dict_dir or os.path.dirname(path),
                                 table_name + ".frm")
    else:
        base = os.path.splitext(os.path.basename(path))[0]
        candidate = os.path.join(dict_dir or os.path.dirname(path),
                                 base + ".frm")
    if candidate and os.path.exists(candidate):
        try:
            return parse_frm(candidate)
        except Exception as e:                  # pragma: no cover
            LOG.warning("frm parse failed for %s: %s", candidate, e)
    raise InnoDBError(
        "no column layout: pass --cols or supply SDI/.frm/.sql for %s" % path)


# ---------------------------------------------------------------------------
# SQL output
# ---------------------------------------------------------------------------
def _sql_literal(col: Column, val: Any) -> str:
    """Render a value as a SQL literal.

    Bytes that decode cleanly as UTF-8 are emitted as a plain string literal
    (readable for text BLOBs / TEXT); binary bytes fall back to flashback's
    binary-safe ``_binary '...'`` form.  All other types delegate to flashback
    so the on-page and binlog paths share one escaping rule (standard SQL ''
    for single quotes) - previously they escaped differently, which could
    yield invalid SQL on NO_BACKSLASH_ESCAPES sessions."""
    if isinstance(val, (bytes, bytearray)):
        try:
            val.decode("utf-8")
            return "'%s'" % _fb_escape(bytes(val).decode("utf-8"))
        except UnicodeDecodeError:
            return _fb_sql_literal(val)
    return _fb_sql_literal(val)


def _split_rows(rows, cols: Sequence[Column], pk: int, out_path: str,
                rows_per_txn: int, include_deleted: bool,
                db: str = "", table: str = ""):
    """Split recovered rows: live vs deleted, deduped by the PK prefix.

    Raw pages keep *stale* delete-marked copies of rows that a page split
    moved elsewhere (observed: 200 deleted rows -> 286 delete-marked
    records).  Feeding those back produces primary-key clashes and inflate
    counts (MY-O1).  Here: dedupe by the first ``max(1, pk)`` column values
    (a live copy always wins), drop deleted rows that also exist live, and
    store the remaining deleted rows in a SEPARATE file ``<out>.deleted.sql``
    instead of commenting them inside the replayable script (M6).
    """
    def key_of(r):
        return tuple(repr(r.get(c.name)) for c in cols[:max(1, pk)])

    live = [r for r in rows if not r.get("_deleted")]
    dead = [r for r in rows if r.get("_deleted")]
    seen_l, live_d = set(), []
    for r in live:
        k = key_of(r)
        if k in seen_l:
            continue
        seen_l.add(k)
        live_d.append(r)
    seen_d, dead_d = set(), []
    for r in dead:
        k = key_of(r)
        if k in seen_d or k in seen_l:
            continue
        seen_d.add(k)
        dead_d.append(r)
    stale = len(rows) - len(live_d) - len(dead_d)   # dropped duplicates
    dead_out = ""
    if include_deleted and dead_d:
        dead_out = out_path + ".deleted.sql"
        # deleted rows must be rendered as REAL inserts - rows_to_sql
        # comments every _deleted row out (that produced an empty script)
        dead_render = []
        for r in dead_d:
            r2 = dict(r)
            r2["_deleted"] = False
            dead_render.append(r2)
        with open(dead_out, "w", encoding="utf-8") as fh:
            fh.write("-- recovered DELETED rows for %s.%s\n"
                     "-- stale page-split copies already dropped; "
                     "%d row(s)\n"
                     "-- INSERT IGNORE: replaying this file twice is safe\n"
                     % (db or "db", table or "table", len(dead_render)))
            fh.write(rows_to_sql(dead_render, cols, db, table, rows_per_txn))
    return live_d, len(dead_d), stale, dead_out


def rows_to_sql(rows: Sequence[Dict[str, Any]], cols: Sequence[Column],
                db: str, table: str, rows_per_txn: int = 1000,
                charset: str = "utf8mb4") -> str:
    """Render recovered rows as a ``CREATE``-less INSERT script.

    Each row is one VALUES tuple so malformed rows never break the whole
    statement.  Deleted rows (``_deleted`` set) are commented out but kept so
    the operator can decide whether to re-insert them.

    ``INSERT IGNORE`` (M6): replaying the script against a table that already
    holds some of these rows (a previous recovery pass, a partial restore) must
    not abort on duplicate primary keys - the run stays idempotent.
    """
    col_names = ", ".join("`%s`" % c.name for c in cols)
    head = ("-- recovered from %s.%s (%d columns)\n"
            "SET autocommit=0;\nSTART TRANSACTION;\n" % (db or "db", table, len(cols)))
    out = [head]
    buf: List[str] = []
    txn = 0

    def flush():
        nonlocal txn
        if buf:
            out.append("INSERT IGNORE INTO `%s`.`%s` (%s) VALUES\n" % (db, table, col_names)
                       + ",\n".join(buf) + ";\n")
            buf.clear()
            txn += 1
            if txn % rows_per_txn == 0:
                out.append("COMMIT;\nSTART TRANSACTION;\n")

    for r in rows:
        vals = ", ".join(_sql_literal(c, r.get(c.name)) for c in cols)
        line = "(%s)" % vals
        if r.get("_deleted"):
            line = "-- [DELETED] " + line
        buf.append(line)
        if len(buf) >= rows_per_txn:
            flush()
    flush()
    out.append("COMMIT;\n")
    return "".join(out)


# ---------------------------------------------------------------------------
# corrupt-page heuristic recovery
# ---------------------------------------------------------------------------
def _heuristic_records(pg: bytes, page_size: int,
                       leaf_only: bool = True) -> List[Dict[str, Any]]:
    """Last-resort record walk when the normal chain cannot be trusted.

    Strategy: locate the ``infimum`` / ``supremum`` system records by their
    fixed byte signature, derive heap_top from the page header, then walk the
    next-record pointers from the infimum.  This recovers rows from pages whose
    FIL header is partially damaged but whose body is intact - the common case
    after a torn write or a clobbered page header.
    """
    out: List[Dict[str, Any]] = []
    if len(pg) < page_size:
        return out
    # page header: heap_top at offset 0x10 (2 bytes, big-endian, + FIL header 38)
    heap_top_off = 38 + struct.unpack_from(">H", pg, 38 + 16)[0]
    if heap_top_off <= 99 or heap_top_off > page_size:
        heap_top_off = page_size - 8        # conservative fallback
    # find infimum record: signature "infimum\0" (8 bytes)
    idx = pg.find(b"infimum", 94, 120)
    if idx < 0:
        return out
    off = idx + 8                      # first byte after the infimum string
    seen = set()
    while 99 <= off < heap_top_off:
        if off in seen:
            break
        seen.add(off)
        field = int.from_bytes(pg[off - 5:off - 2], "big")
        nxt = int.from_bytes(pg[off - 2:off], "big", signed=True)
        status = field & 0x7
        if status == 0:                 # ordinary user record
            out.append({"origin": off,
                        "heap_no": (field >> 3) & 0x1FFF,
                        "deleted": bool((field >> 20) & 0x2)})
        if nxt == 0:
            break
        off += nxt
    return out


def _dmp_default(o):
    """JSON fallback for raw column values (BLOB/TEXT stay bytes on-page)."""
    if isinstance(o, (bytes, bytearray)):
        return "0x" + bytes(o).hex()
    return str(o)


# ---------------------------------------------------------------------------
# the orchestrator
# ---------------------------------------------------------------------------
class MysqlRecovery:
    """Run ``unload`` / ``scan`` / ``desc`` / ``recover`` on a tablespace image."""

    def __init__(self, path: str, page_size: int = 0,
                 version: Optional[MysqlVersion] = None):
        self.path = str(path)
        with open(self.path, "rb") as fh:
            self.data = fh.read()
        self.page_size = page_size or detect_page_size(self.data)
        self.version = version or MysqlVersion()
        self.scanner = InnodbScanner(self.path, self.page_size)

    # ------------------------------------------------------------- scan
    def scan(self, verbose: bool = False) -> Dict[str, Any]:
        """Structural page report (damage assessment)."""
        rep = self.scanner.check()
        rep["version"] = repr(self.version)
        pages = self.scanner.index_pages()
        rep["index_pages"] = len(pages)
        if verbose:
            rep["index_pages_sample"] = pages[:200]
        return rep

    # ------------------------------------------------------------- desc
    def desc(self) -> str:
        """Recovered DDL string (from SDI when available)."""
        try:
            return SdiExtractor(self.path, page_size=self.page_size).ddl()
        except Exception as e:                    # pragma: no cover
            raise InnoDBError("cannot describe %s: %s" % (self.path, e))

    # ------------------------------------------------------------ unload
    def unload(self, out: str, *, fmt: str = "sql",
               columns: Optional[Sequence[Column]] = None, pk: int = 1,
               db_name: str = "", table_name: str = "",
               dict_dir: str = "", sdi_dir: str = "",
               cols_spec: str = "", rows_per_txn: int = 1000,
               include_deleted: bool = False,
               skip_corrupt: bool = True,
               target_index_id: Optional[int] = None) -> Dict[str, Any]:
        """Extract live (+ optionally deleted) rows into ``out``.

        Returns a summary dict with the row count, output path and tallies.
        """
        cols, pk, db_name, table_name = resolve_columns(
            self.path, self.page_size, columns, pk, db_name, table_name,
            dict_dir, sdi_dir, cols_spec)
        rows = self._collect(cols, pk, include_deleted, skip_corrupt,
                             target_index_id)
        live_rows, deleted, stale, dead_out = _split_rows(
            rows, cols, pk, out, rows_per_txn, include_deleted,
            db=db_name, table=table_name)
        os.makedirs(os.path.dirname(out) or ".", exist_ok=True)
        if fmt == "sql":
            with open(out, "w", encoding="utf-8") as fh:
                fh.write(rows_to_sql(live_rows, cols, db_name, table_name,
                                     rows_per_txn))
        else:       # dmp / raw: one JSON-ish line per row, human friendly
            import json
            with open(out, "w", encoding="utf-8") as fh:
                for r in live_rows:
                    fh.write(json.dumps(r, ensure_ascii=False,
                                        default=_dmp_default) + "\n")
        live = len(live_rows)
        LOG.info("unload %s.%s: %d rows (%d live, %d deleted, %d stale "
                 "dropped) -> %s", db_name, table_name, len(rows), live,
                 deleted, stale, out)
        return {"rows": len(rows), "live": live, "deleted": deleted,
                "stale_dropped": stale, "deleted_out": dead_out,
                "columns": len(cols), "pk": pk, "out": out,
                "db": db_name, "table": table_name}

    # ----------------------------------------------------------- recover
    def recover(self, out: str, *, columns: Optional[Sequence[Column]] = None,
                pk: int = 1, db_name: str = "", table_name: str = "",
                dict_dir: str = "", sdi_dir: str = "", cols_spec: str = "",
                rows_per_txn: int = 1000,
                recover_deleted: bool = True,
                recover_corrupt: bool = True,
                blob_recovery: bool = True,
                target_index_id: Optional[int] = None,
                **_ignored) -> Dict[str, Any]:
        """Disaster recovery.  Defaults: deleted records + corrupt-page
        heuristics on (safe-first, like the reference tool)."""
        cols, pk, db_name, table_name = resolve_columns(
            self.path, self.page_size, columns, pk, db_name, table_name,
            dict_dir, sdi_dir, cols_spec)
        all_rows = self._collect(cols, pk,
                                 include_deleted=recover_deleted,
                                 skip_corrupt=not recover_corrupt,
                                 target_index_id=target_index_id,
                                 corrupt_heuristic=recover_corrupt,
                                 blob_recovery=blob_recovery)
        live_rows, n_del, n_stale, dead_out = _split_rows(
            all_rows, cols, pk, out, rows_per_txn, recover_deleted,
            db=db_name, table=table_name)
        os.makedirs(os.path.dirname(out) or ".", exist_ok=True)
        with open(out, "w", encoding="utf-8") as fh:
            fh.write(rows_to_sql(live_rows, cols, db_name, table_name,
                                 rows_per_txn))
        # the summary counts EVERY salvaged record (live + deleted): the
        # replayable script only carries live rows, deleted ones go to the
        # <out>.deleted.sql sidecar (M6/MY-O1)
        conf = {100: 0, 50: 0, 30: 0}
        for r in all_rows:
            conf[r.get("_confidence", 100)] = conf.get(r.get("_confidence", 100), 0) + 1
        LOG.info("recover %s.%s: %d rows (%d live, %d deleted, %d stale "
                 "dropped; conf 100/50/30 = %d/%d/%d) -> %s",
                 db_name, table_name, len(all_rows), len(live_rows), n_del,
                 n_stale, conf[100], conf[50], conf[30], out)
        return {"rows": len(all_rows), "live": len(live_rows),
                "deleted": n_del, "stale_dropped": n_stale,
                "deleted_out": dead_out, "confidence": conf, "out": out,
                "db": db_name, "table": table_name}

    # ------------------------------------------------------------- engine
    def _collect(self, cols, pk, include_deleted, skip_corrupt,
                 target_index_id=None, corrupt_heuristic=False,
                 blob_recovery=False) -> List[Dict[str, Any]]:
        rows: List[Dict[str, Any]] = []
        # Fast path: walk the clustered-index leaf chain (FIL_PAGE_NEXT) from
        # the B-tree root, the way InnoDB itself scans.  Reads only live data
        # pages, in order, and skips secondary-index / non-leaf pages for free.
        # Falls back to a linear index-page scan when the inode/root cannot be
        # located (a single carved page, a damaged page 2, ...).
        pages = None
        try:
            root = find_root_from_inode(self.scanner)
            if root is not None:
                leaf = find_leaf_from_root(self.scanner, root)
                chain = list(walk_leaf_chain(self.scanner, leaf))
                # sanity: the chain must be leaf index pages of the clustered
                # index, otherwise fall back to a full linear scan
                if chain and all(page_report(self.scanner.page(p),
                                             self.page_size)["level"] == 0
                                 for p in chain[:3]):
                    pages = chain
        except Exception:
            pages = None
        if not pages:
            pages = self.scanner.index_pages()
        reps = [(pn, page_report(self.scanner.page(pn), self.page_size))
                for pn in pages]
        # In a file-per-table .ibd the *clustered* index (the PRIMARY key) is the
        # index with the lowest index_id and is the only one whose leaf records
        # decode into full rows with our column spec.  Decoding a secondary-index
        # leaf with the table schema would produce garbage, so we restrict to it.
        if target_index_id is None:
            ok_ids = [r["index_id"] for _pn, r in reps if r["ok"] and r["index_id"] > 0]
            target_index_id = min(ok_ids) if ok_ids else None

        for pn, rep in reps:
            if rep["level"] != 0:          # non-leaf B-tree node, no user rows
                continue
            if target_index_id is not None and rep.get("index_id") != target_index_id:
                # explicit target, or (auto mode) healthy page that is a
                # secondary index -> skip.  Corrupt pages are still attempted.
                if rep["ok"]:
                    continue
            page_ok = rep["ok"]
            if not page_ok and skip_corrupt and not corrupt_heuristic:
                LOG.warning("recover: page %d checksum failed, skipped", pn)
                continue
            pg = self.scanner.page(pn)
            if page_ok:
                recs = self.scanner.records(pn)
            elif corrupt_heuristic:
                # distilled from ibd2sql bad-pages strategy:
                #   fast (page directory) -> try (brute byte scan) -> free
                # the page directory survives torn writes that break the
                # record chain, recovering rows the old single-strategy walk
                # could not.
                recs = rowfmt.read_records_fast(pg, self.page_size) or \
                    rowfmt.read_records_try(pg, self.page_size)
                recs = recs or _heuristic_records(pg, self.page_size)
            else:
                continue
            if include_deleted:
                # pull purged (unlinked) rows off the free list too
                recs = recs + rowfmt.deleted_from_free(pg, self.page_size)
            for rec in recs:
                if rec["deleted"] and not include_deleted:
                    continue
                parsed = self.scanner.parse_record(pn, rec["origin"], cols, pk)
                if parsed is None:
                    continue
                parsed["_page"] = pn
                parsed["_deleted"] = rec["deleted"]
                parsed["_confidence"] = 30 if not page_ok else (
                    50 if rec["deleted"] else 100)
                if blob_recovery:
                    self._patch_blobs(pn, parsed, cols)
                rows.append(parsed)
        return rows

    def _patch_blobs(self, page_no: int, row: Dict[str, Any],
                     cols: Sequence[Column]) -> None:
        """Pull off-page BLOB / TEXT / JSON / GEOMETRY columns.

        Delegates to :mod:`mysqlrec.lob`, which understands the three 8.0+
        on-disk LOB shapes (legacy chain / FIRST_BLOB index / ZBLOB compressed)
        and the correct 20-byte reference layout, instead of the old single
        legacy-chain walk that misread the reference fields."""
        for c in cols:
            if c.kind not in ("blob", "json", "geometry"):
                continue
            val = row.get(c.name)
            if isinstance(val, bytes) and len(val) >= 20:
                try:
                    data = read_lob(self.scanner, val[:20], self.page_size)
                    if data is None:
                        continue
                    if c.kind == "json":
                        row[c.name] = decode_json(data)
                    elif c.kind == "geometry":
                        row[c.name] = decode_geometry(data)
                    else:
                        row[c.name] = data
                except Exception as e:
                    LOG.warning("blob recovery failed for %s on page %d: %s",
                                c.name, page_no, e)


# ---------------------------------------------------------------------------
# module-level convenience wrappers (used by CLI + tests)
# ---------------------------------------------------------------------------
def unload(path: str, out: str, **kw) -> Dict[str, Any]:
    return MysqlRecovery(path).unload(out, **kw)


def recover(path: str, out: str, **kw) -> Dict[str, Any]:
    return MysqlRecovery(path).recover(out, **kw)


def scan(path: str, page_size: int = 0, version: Optional[MysqlVersion] = None
         ) -> Dict[str, Any]:
    return MysqlRecovery(path, page_size, version).scan()


def desc(path: str, page_size: int = 0) -> str:
    return MysqlRecovery(path, page_size).desc()


__all__ = [
    "MysqlVersion", "detect_page_size", "resolve_columns", "rows_to_sql",
    "MysqlRecovery", "unload", "recover", "scan", "desc",
    "FIL_PAGE_INDEX", "FIL_PAGE_SDI",
]
