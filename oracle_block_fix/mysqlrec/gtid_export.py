"""Export verified temporary tables before gtid_stage closes its session."""
import hashlib
import json
import os
from pathlib import Path
import tempfile

from mysqlrec.gtid_stage import Conflict, stage


def digest(path, copy=None):
    sha = hashlib.sha256()
    with open(path, "rb") as src:
        for chunk in iter(lambda: src.read(1024 * 1024), b""):
            sha.update(chunk)
            if copy is not None:
                copy.write(chunk)
    return sha.hexdigest()


def _dump(cur, table, path):
    cur.execute("SELECT COUNT(*) FROM " + table)
    expected = cur.fetchall()[0][0]
    cur.execute("SELECT * FROM " + table)
    columns = [item[0] for item in cur.description]
    count = 0
    sha = hashlib.sha256()
    with path.open("xb") as out:
        while True:
            rows = cur.fetchmany(1024)
            if not rows:
                break
            for row in rows:
                if len(row) != len(columns):
                    raise Conflict("unexpected column count")
                line = (json.dumps(row, ensure_ascii=False) + "\n").encode("utf8")
                out.write(line)
                sha.update(line)
                count += 1
    if count != expected or digest(path) != sha.hexdigest():
        raise Conflict("snapshot readback failed")
    return dict(file=path.name, columns=columns, rows=count, sha256=sha.hexdigest())


def export_snapshot(path, expected, gtid, connect, run):
    """Publish all affected tables together. run must be a fresh directory."""
    dest = Path(run) / "snapshot"
    with tempfile.TemporaryDirectory(dir=run) as work:
        frozen = Path(work) / "binlog"
        with frozen.open("xb") as out:
            if digest(path, out) != expected:
                raise Conflict("binlog 已变化，请重新预览")
        folder = Path(work) / "tables"
        folder.mkdir(mode=0o700)
        files = {}
        with stage(frozen, gtid, connect) as (db, tables):
            cur = db.cursor()
            try:
                for i, (name, temp) in enumerate(tables.items(), 1):
                    files[name] = _dump(cur, temp, folder / ("table-%04d.jsonl" % i))
            finally:
                cur.close()
        report = dict(gtid=gtid, binlog_sha256=expected, tables=files,
                      rows=sum(item["rows"] for item in files.values()))
        (folder / "manifest.json").write_text(json.dumps(report, indent=2), encoding="utf8")
        frozen.unlink()
        os.rename(folder, dest)
    return dict(report, out=str(dest / "manifest.json"), run_dir=run, applied=0)
