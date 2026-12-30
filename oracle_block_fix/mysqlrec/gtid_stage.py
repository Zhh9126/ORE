"""Replay one GTID in private MySQL temporary tables, never into source tables.

stage(path, gtid, connect) owns a fresh dedicated MySQL DB-API connection
(factory, %s placeholders, tuple cursor, utf8mb4). Use an isolated post-commit
snapshot with no concurrent DDL. Requires SELECT and CREATE TEMPORARY TABLES.
Consume the yielded connection and source-to-temp mapping within the context.
The connection closes on exit. Only signed integer and utf8mb4 VARCHAR
columns with FULL metadata and integer primary keys are supported.
"""
import re
import uuid
from contextlib import contextmanager

from mysqlrec import binlog as b
from mysqlrec.gtid_undo import extract


class Conflict(ValueError):
    pass


_TYPES = {"tinyint": b.TYPE_TINY, "smallint": b.TYPE_SHORT,
          "mediumint": b.TYPE_INT24, "int": b.TYPE_LONG,
          "bigint": b.TYPE_LONGLONG, "varchar": b.TYPE_VARCHAR}


def _layout(cur, row):
    match = re.fullmatch(r"`([A-Za-z0-9_]+)`[.]`([A-Za-z0-9_]+)`", row["table"])
    if not match:
        raise Conflict("unsupported table identifier")
    cur.execute("SELECT c.COLUMN_NAME,c.DATA_TYPE,c.COLUMN_TYPE,c.COLUMN_KEY,"
                "c.CHARACTER_SET_NAME,c.EXTRA,t.ENGINE FROM information_schema.COLUMNS c "
                "JOIN information_schema.TABLES t USING (TABLE_SCHEMA,TABLE_NAME) "
                "WHERE c.TABLE_SCHEMA=%s AND c.TABLE_NAME=%s ORDER BY c.ORDINAL_POSITION",
                match.groups())
    fields = cur.fetchall()
    keys = []
    if not fields or [f[0] for f in fields] != row["columns"]:
        raise Conflict("missing FULL metadata or different column order")
    for i, (_, kind, declaration, key, charset, extra, engine) in enumerate(fields):
        if (engine != "InnoDB" or kind not in _TYPES or extra or
                "unsigned" in declaration.lower() or
                (kind == "varchar" and charset != "utf8mb4") or
                row["types"][i] != _TYPES[kind]):
            raise Conflict("unsupported or mismatched schema")
        if key == "PRI":
            if kind == "varchar":
                raise Conflict("non-integer key")
            keys.append(i)
    if not keys:
        raise Conflict("primary key required")
    return keys


def _apply(cur, temp, keys, row):
    old, new = row["expected"], row["replacement"]
    columns = ["`" + name.replace("`", "``") + "`" for name in row["columns"]]
    if any("%" in name for name in columns):
        raise Conflict("unsupported column identifier")
    where = " AND ".join(columns[i] + "=%s" for i in keys)

    def lookup(image):
        pk = tuple(image[i] for i in keys)
        if any(type(v) is not int for v in pk):
            raise Conflict("invalid primary key")
        cur.execute("SELECT * FROM " + temp + " WHERE " + where, pk)
        result = cur.fetchall()
        if len(result) > 1:
            raise Conflict("ambiguous key")
        return list(result[0]) if result else None

    for image in (old, new):
        if image is not None and (len(image) != len(columns) or any(
                v is not None and type(v) is not (str if t == b.TYPE_VARCHAR else int)
                for v, t in zip(image, row["types"]))):
            raise Conflict("unsupported row value")
    if old is not None:
        if lookup(old) != old:
            raise Conflict("post-image differs at %s" % row["position"])
        cur.execute("DELETE FROM " + temp + " WHERE " + where, tuple(old[i] for i in keys))
        if cur.rowcount != 1 or lookup(old) is not None:
            raise Conflict("delete verification failed")
    if new is not None:
        if lookup(new) is not None:
            raise Conflict("replacement key occupied")
        cur.execute("INSERT INTO " + temp + " VALUES (" +
                    ",".join(["%s"] * len(columns)) + ")", tuple(new))
        if lookup(new) != new:
            raise Conflict("replacement verification failed")


@contextmanager
def stage(path, gtid, connect):
    plan = extract(path, gtid)
    if not plan["crc32_enabled"]:
        raise Conflict("CRC32 required for staging")
    db = connect()
    try:
        cur = db.cursor()
        tables, layouts = {}, {}
        try:
            cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
            cur.execute("START TRANSACTION WITH CONSISTENT SNAPSHOT")
            for row in plan["undo"]:
                source = row["table"]
                if source not in tables:
                    keys = _layout(cur, row)
                    layouts[source] = (keys, row["columns"], row["types"])
                    temp = tables[source] = "`ore_" + uuid.uuid4().hex + "`"
                    cur.execute("CREATE TEMPORARY TABLE " + temp + " LIKE " + source)
                    cur.execute("INSERT INTO " + temp + " SELECT * FROM " + source)
                keys, names, types = layouts[source]
                if (names, types) != (row["columns"], row["types"]):
                    raise Conflict("schema changed within transaction")
                _apply(cur, tables[source], keys, row)
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            cur.close()
        yield db, tables
    finally:
        db.close()
