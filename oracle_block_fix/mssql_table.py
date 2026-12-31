"""Recover selected uncompressed MDF/NDF heap pages and match a SQL JSONL export.

The caller supplies the allocation list, physical columns and trusted pre-damage
page hashes for one table at one offline snapshot. Never infer transaction state.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import tempfile
from contextlib import ExitStack, closing

from core.torn_page import recover_page
from mssql_heap import PAGE, layout, inspect_page, _read_page, _unique_manifest_keys


def _page(sources, number, expected, fid, fields, budget):
    try:
        data, index, detail = _read_page(sources,number,expected,[],fid,fields)
        if index == 1:
            detail = dict(method="copy",copy=index)
    except ValueError:
        if len(sources) != 2:
            raise
        halves = []
        for stream,_,_ in sources:
            stream.seek(number*PAGE)
            halves.append(stream.read(PAGE))
        data, detail = recover_page(*halves,expected,budget=budget)
    if hashlib.sha256(data).hexdigest() != expected:
        raise ValueError("page readback mismatch")
    page = inspect_page(data,number,fid,fields)
    if page["incomplete"]:
        raise ValueError(f"incomplete heap page {fid}:{number}")
    return page["rows"],detail


def recover(spec, reference, output):
    fields = layout(spec["layout"])
    files = spec["files"]
    if not fields or not isinstance(files,list) or not 1 <= len(files) <= 32767:
        raise ValueError("expected files and physical table layout")
    report = dict(rows=0,pages=0,files=0,repaired=0,mirror_pages=0)
    budget = [65536]
    ids = set()
    def encode(values):
        if not isinstance(values,list) or len(values) != len(fields):
            raise ValueError("invalid SQL reference row")
        return json.dumps(values,sort_keys=True,ensure_ascii=False,allow_nan=False,
                          separators=(",",":"))
    with tempfile.TemporaryDirectory(dir=Path(output).parent) as directory:
        stage = Path(directory)/"rows.sqlite"
        with closing(sqlite3.connect(stage)) as db:
            db.executescript("""
                CREATE TABLE recovered(file_id INTEGER,page INTEGER,slot INTEGER,
                    values_json TEXT NOT NULL,raw_hex TEXT NOT NULL,PRIMARY KEY(file_id,page,slot));
                CREATE TABLE pages(file_id INTEGER,page INTEGER,sha256 TEXT NOT NULL,
                    repair_json TEXT,PRIMARY KEY(file_id,page));
                CREATE TABLE baseline(value TEXT PRIMARY KEY,n INTEGER NOT NULL);
            """)
            with open(reference,encoding="utf-8") as src:
                for line in src:
                    value = encode(json.loads(line,object_pairs_hook=_unique_manifest_keys))
                    db.execute("INSERT INTO baseline VALUES (?,1) ON CONFLICT(value) DO UPDATE SET n=n+1",
                               (value,))
            for file in files:
                fid, pages = file["file_id"],file["pages"]
                if (type(fid) is not int or not 1 <= fid <= 32767 or fid in ids
                        or not isinstance(pages,dict) or not pages):
                    raise ValueError("invalid file or page map")
                ids.add(fid)
                report["files"] += 1
                with ExitStack() as stack:
                    paths = [file["source"]]
                    if file.get("mirror"):
                        paths.append(file["mirror"])
                    sources = [(stack.enter_context(open(p,"rb")),0,None) for p in paths]
                    for key,digest in pages.items():
                        if (not re.fullmatch("[1-9][0-9]{0,9}",key) or int(key) >= 0xffffffff
                                or not re.fullmatch("[0-9a-f]{64}",digest)):
                            raise ValueError("invalid page number or SHA-256")
                        n = int(key)
                        rows,detail = _page(sources,n,digest,fid,fields,budget)
                        db.execute("INSERT INTO pages VALUES(?,?,?,?)",(fid,n,digest,json.dumps(detail)))
                        report["pages"] += 1
                        if detail:
                            if detail["method"] == "copy":
                                report["mirror_pages"] += 1
                            else:
                                report["repaired"] += 1
                        for row in rows:
                            db.execute("INSERT INTO recovered VALUES(?,?,?,?,?)",
                                       (fid,n,row["slot"],encode(row["values"]),row["raw"]))
                            report["rows"] += 1
            db.commit()
            for value, count in db.execute("SELECT values_json,count(*) FROM recovered GROUP BY values_json"):
                if db.execute("DELETE FROM baseline WHERE value=? AND n=?",(value,count)).rowcount != 1:
                    raise ValueError("unexpected row or duplicate multiplicity mismatch")
            if not report["rows"] or db.execute("SELECT 1 FROM baseline LIMIT 1").fetchone():
                raise ValueError("missing reference rows or empty recovery")
            db.execute("DROP TABLE baseline")
            db.execute("CREATE TABLE evidence(report TEXT)")
            db.execute("INSERT INTO evidence VALUES(?)",(json.dumps(report),))
            db.commit()
            if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
                raise ValueError("recovery file integrity check failed")
        os.link(stage,output)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest",type=Path)
    parser.add_argument("reference")
    parser.add_argument("output")
    args = parser.parse_args()
    try:
        spec = json.loads(args.manifest.read_text(encoding="utf-8"),
                          object_pairs_hook=_unique_manifest_keys)
        print(json.dumps(recover(spec,args.reference,args.output)))
    except (ValueError,KeyError,OSError,TypeError,sqlite3.Error) as exc:
        parser.error(str(exc))
