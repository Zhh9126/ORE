"""Replay decoded PostgreSQL heap changes into private, disposable tables.

Use stage_segments(paths, tables, baseline, keys, connect, end_lsn=...) with
ordered complete segments and a fresh psycopg tuple connection (autocommit
off), or sqlite3.connect(':memory:') for offline inspection. Baseline maps
each TableSpec rnode to explicit tuples in column order immediately before
the supplied transactions. Keys map rnodes to primary-key column names.
Use only a known complete transaction window and stable schema. This is
selected-table logical reconstruction, not physical PITR or DDL replay.
"""
import sqlite3
import uuid
from contextlib import contextmanager

from pgrec.redo import incomplete_redo_xids
from pgrec.wal import WalReader
from pgrec.wal_transactions import collect_committed_ops


class ReplayConflict(ValueError):
    pass


_TYPES = {20: "BIGINT", 21: "SMALLINT", 23: "INTEGER", 25: "TEXT", 1043: "TEXT"}


def _check(columns, values):
    if len(columns) != len(values):
        raise ReplayConflict("incomplete tuple")
    for col, value in zip(columns, values):
        if value is None and not col.notnull:
            continue
        if col.typid in (25, 1043):
            if type(value) is not str or "\x00" in value:
                raise ReplayConflict("invalid text")
        else:
            bits = {20: 64, 21: 16, 23: 32}[col.typid]
            limit = 1 << (bits - 1)
            if type(value) is not int or not -limit <= value < limit:
                raise ReplayConflict("invalid integer")


def _create(cur, spec, key, rows, bind):
    names = spec.col_names
    if (not names or len(names) != len(set(names)) or not isinstance(key, (tuple, list))
            or not key or len(set(key)) != len(key) or not set(key) <= set(names)
            or any(c.dropped or c.typid not in _TYPES or c.attnum != i
                   for i, c in enumerate(spec.columns, 1))):
        raise ReplayConflict("unsupported layout or missing key")
    # Never interpolate catalog names or values into executable SQL.
    table = "ore_" + uuid.uuid4().hex
    cols = ["c%d" % i for i in range(len(names))]
    definitions = [name + " " + _TYPES[c.typid] +
                   (" NOT NULL" if c.notnull or c.name in key else "")
                   for name, c in zip(cols, spec.columns)]
    definitions.append("PRIMARY KEY (" + ",".join(cols[names.index(k)] for k in key) + ")")
    cur.execute("CREATE TEMP TABLE " + table + " (" + ",".join(definitions) + ")")
    insert = "INSERT INTO " + table + " VALUES (" + ",".join([bind]*len(names)) + ")"
    for row in rows:
        _check(spec.columns, row)
        cur.execute(insert, tuple(row))
    return table, cols, insert


def _apply(cur, layout, spec, op, bind):
    table, cols, insert = layout
    kind = op["op"]

    def image(data):
        if not data or set(data) != set(spec.col_names):
            raise ReplayConflict("full row required")
        values = tuple(data[name] for name in spec.col_names)
        _check(spec.columns, values)
        return values

    values = image(op["values"])
    if kind == "INSERT":
        sql, args = insert, values
    elif kind in ("UPDATE", "DELETE"):
        old = image(op["where"]) if kind == "UPDATE" else values
        where = " AND ".join(c + " IS NOT DISTINCT FROM " + bind for c in cols)
        if kind == "DELETE":
            sql, args = "DELETE FROM " + table + " WHERE " + where, old
        else:
            sets = ",".join(c + "=" + bind for c in cols)
            sql, args = "UPDATE " + table + " SET " + sets + " WHERE " + where, values + old
    else:
        raise ReplayConflict("unsupported operation")
    cur.execute(sql + " RETURNING *", args)
    if cur.fetchall() != [values]:
        raise ReplayConflict("row mismatch xid=%s lsn=%s" % (op["xid"], op["lsn"]))


@contextmanager
def stage_records(records, tables, baseline, keys, connect, *, end_lsn=0):
    """Yield (connection, rnode-to-temp-name, report); rollback on exit."""
    records = list(records)
    if (type(end_lsn) is not int or end_lsn < 0 or not tables
            or set(tables) != set(baseline) or set(keys) != set(tables)
            or any(spec.rnode != node for node, spec in tables.items())):
        raise ReplayConflict("invalid range or baseline")
    if any(a.lsn >= b.lsn or a.end_lsn > b.lsn for a, b in zip(records, records[1:])):
        raise ReplayConflict("unordered or overlapping WAL")
    ops, report = collect_committed_ops(records, tables, end_lsn=end_lsn)
    if report["malformed_xact_lsns"] or report["conflicting_xids"] or incomplete_redo_xids(ops):
        raise ReplayConflict("unsafe transaction evidence")
    for rec in records:
        if end_lsn and rec.end_lsn > end_lsn:
            continue
        code = rec.info & 0x70
        if ((rec.rmid == 10 and code in (0, 0x10, 0x20, 0x40, 0x70))
                or (rec.rmid == 9 and code == 0x50)):
            block = next((b for b in rec.blocks if b.get("id") == 0), None)
            if not block or not block.get("rnode"):
                raise ReplayConflict("missing heap relation identity")
            node = block["rnode"]
            if code == 0x70 and (node in tables or
                                 (node[0] == 1663 and (0, *node[1:]) in tables)):
                raise ReplayConflict("in-place updates cannot be staged")
    db = connect()
    try:
        local = isinstance(db, sqlite3.Connection)
        if not local and db.autocommit:
            raise ReplayConflict("transactional connection required")
        cur = db.cursor()
        try:
            if local:
                cur.execute("BEGIN")
            bind = "?" if local else "%s"
            layouts = {node: _create(cur, spec, keys[node], baseline[node], bind)
                       for node, spec in tables.items()}
            for op in ops:
                node = op["rnode"]
                _apply(cur, layouts[node], tables[node], op, bind)
            report["applied_xids"] = list(dict.fromkeys(o["xid"] for o in ops))
            report["verified_operations"] = len(ops)
            report["backend"] = "sqlite" if local else "postgresql"
        finally:
            cur.close()
        yield db, {n: v[0] for n, v in layouts.items()}, report
    finally:
        try:
            db.rollback()
        finally:
            db.close()


def stage_segments(paths, tables, baseline, keys, connect, *, end_lsn=0, manifest=None):
    """Optionally bind segment hashes, timeline and system ID via WalReader.parse_manifest."""
    reader = WalReader("")
    if manifest is None:
        reader.parse_segments(paths, verify_records=True, verify_filenames=True)
    else:
        reader.parse_manifest(paths, **manifest)
    if reader.kes or reader.warnings or not reader.records:
        raise ReplayConflict("expected complete PostgreSQL WAL evidence")
    if end_lsn and not reader.records[0].lsn <= end_lsn <= reader.records[-1].end_lsn:
        raise ReplayConflict("target outside verified WAL")
    return stage_records(reader.records, tables, baseline, keys, connect, end_lsn=end_lsn)
