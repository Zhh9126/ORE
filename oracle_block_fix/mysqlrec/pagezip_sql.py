"""Translate a Page-Zip recovery database to an insert-only MySQL batch file."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import tempfile
from contextlib import closing

from mysqlrec.innodb import parse_columns


def identifier(value):
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,63}", value):
        raise ValueError("unsupported SQL identifier")
    return "`" + value + "`"


def literal(column, value):
    if value is None and column.nullable:
        return "NULL"
    if column.kind in ("int", "uint"):
        signed = column.kind == "int" and not column.is_unsigned
        bound = 1 << (8 * column.fixed_size - int(signed))
        if type(value) is int and (-bound if signed else 0) <= value < bound:
            return str(value)
    elif column.kind in ("blob", "hex") or column.charset == "binary":
        if (isinstance(value, dict) and list(value) == ["hex"]
                and isinstance(value["hex"], str) and len(value["hex"]) % 2 == 0
                and re.fullmatch("[0-9a-f]*", value["hex"])):
            return "X'" + value["hex"] + "'"
    elif column.kind in ("char", "varchar") and isinstance(value, str):
        return "CONVERT(X'" + value.encode("utf-8").hex() + "' USING utf8mb4)"
    raise ValueError("unrepresentable column " + column.name)


def emit(source, output, *, table, expected):
    """Require an independent row digest before publishing any statements."""
    target = identifier(table)
    uri = Path(source).resolve().as_uri() + "?mode=ro"
    digest = hashlib.sha256()
    with tempfile.TemporaryDirectory(dir=Path(output).parent) as tmp:
        stage = Path(tmp)/"batch"
        with closing(sqlite3.connect(uri, uri=True)) as db, stage.open("x", encoding="ascii") as stream:
            db.execute("PRAGMA trusted_schema=OFF")
            db.execute("BEGIN")
            (record,) = db.execute("SELECT report FROM evidence LIMIT 2").fetchall()
            report = json.loads(record[0])
            if report.get("binary_encoding") != "hex-object-v1":
                raise ValueError("regenerate with binary-preserving export")
            columns = parse_columns(report["columns"])
            names = [c.name for c in columns]
            if not columns or len(set(n.lower() for n in names)) != len(names):
                raise ValueError("ambiguous field names")
            header = "INSERT INTO " + target + " (" + ",".join(map(identifier, names)) + ") VALUES ("
            stream.write("SET SESSION sql_mode='STRICT_ALL_TABLES';\nSTART TRANSACTION;\n")
            count = 0
            for seq, encoded in db.execute("SELECT seq,values_json FROM recovered ORDER BY seq"):
                values = json.loads(encoded)
                if seq != count + 1 or list(values) != names:
                    raise ValueError("row order or schema mismatch")
                digest.update((encoded + "\n").encode("utf-8"))
                row = ",".join(literal(c, values[c.name]) for c in columns)
                stream.write(header + row + ");\n")
                count += 1
            if count != report["rows"] or digest.hexdigest() != expected or expected != report["sha256"]:
                raise ValueError("row count or digest mismatch")
            stream.write("COMMIT;\n")
        os.link(stage, output)
    return dict(rows=count, sha256=expected, table=table)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source")
    parser.add_argument("output")
    parser.add_argument("--table", required=True)
    parser.add_argument("--expected", required=True)
    print(json.dumps(emit(**vars(parser.parse_args()))))
