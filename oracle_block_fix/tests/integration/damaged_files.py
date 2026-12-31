"""Inject independent tears into private page copies, then run the public CLIs.

Inputs are clean offline captures plus independent SQL truth. No connection to
a database. The caller, not this program, establishes capture provenance.
"""
import argparse
import hashlib
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
from contextlib import closing

ROOT = Path(__file__).resolve().parents[2]
SIZE = 8192


def unique(items):
    obj = {}
    for k,v in items:
        if k in obj:
            raise ValueError("duplicate JSON key")
        obj[k] = v
    return obj


def digest(data):
    return hashlib.sha256(data).hexdigest()


def read_page(stream,n,expected):
    if type(n) is not int or not 0 <= n < 0xffffffff:
        raise ValueError("invalid page address")
    stream.seek(n*SIZE)
    data = stream.read(SIZE)
    if len(data) != SIZE or digest(data) != expected:
        raise ValueError("clean page does not match expected bytes")
    return data


def tear(data,pos,length):
    return data[:pos] + bytes(b ^ 255 for b in data[pos:pos+length]) + data[pos+length:]


def pair(root,index,entry,pages,seam):
    a,b = root/f"{index}.a",root/f"{index}.b"
    wal = isinstance(entry["pages"],list)
    count = 0
    with open(entry["source"],"rb") as src,a.open("xb") as left,b.open("xb") as right:
        for n,expected in pages:
            data = read_page(src,n,expected)
            left.seek(n*SIZE)
            right.seek(n*SIZE)
            left.write(tear(data,seam-5,5))
            # Separate WAL tears cost one bounded reconstruction trial.
            # Heap page copies also exercise an unaligned adjacent seam.
            right.write(tear(data,seam+4 if wal else seam,4))
            count += 1
        if wal and src.seek(0,2) != count*SIZE:
            raise ValueError("unexpected WAL length")
    if not count:
        raise ValueError("no pages to damage")
    entry.update(source=str(a),mirror=str(b))
    return count


def invoke(root,module,spec,*args):
    manifest = root/"broken.json"
    manifest.write_text(json.dumps(spec),encoding="utf-8")
    result = subprocess.run([sys.executable,"-m",module,str(manifest),*args],
                            cwd=ROOT,check=True,capture_output=True,text=True,encoding="utf-8")
    return json.loads(result.stdout,object_pairs_hook=unique)


def mssql(root,spec,reference):
    suffixes = set()
    count = 0
    for index,file in enumerate(spec["files"]):
        suffixes.add(Path(file["source"]).suffix.lower())
        count += pair(root,index,file,((int(k),v) for k,v in file["pages"].items()),103)
    if not {".mdf",".ndf"} <= suffixes:
        raise ValueError("both MDF and NDF captures required")
    out = root/"recovered.sqlite"
    result = invoke(root,"mssql_table",spec,str(reference.resolve()),str(out))
    if result["repaired"] != count or result["pages"] != count or result["mirror_pages"]:
        raise ValueError("not all torn pages were reconstructed")
    with closing(sqlite3.connect(out)) as db:
        actual = db.execute("SELECT count(*) FROM recovered").fetchone()[0]
        if actual != result["rows"] or not actual:
            raise ValueError("published row count mismatch")
    return result


def kes(root,spec,reference):
    count = 0
    for index,segment in enumerate(spec["segments"]):
        count += pair(root,index,segment,enumerate(segment["pages"]),60)
    originals = {}
    for index,item in enumerate(spec["heap_pages"]):
        n = item["block"]
        with open(item["source"],"rb") as src:
            data = read_page(src,n,item["sha256"])
        key = (tuple(item["rnode"]),n)
        if key in originals:
            raise ValueError("duplicate heap address")
        originals[key] = data
        broken = root/f"heap-{index}"
        with broken.open("xb") as f:
            f.seek(n*SIZE)
            f.write(tear(data,12,44))
        item["source"] = str(broken)
    if not originals:
        raise ValueError("no heap page selected")
    result = invoke(root,"pgrec.kes_segments",spec,"--xid",str(spec.get("xid",0)))
    if (len(result["repairs"]) != count or
            any(p["method"] == "copy" for p in result["repairs"])):
        raise ValueError("not all WAL pages were reconstructed")
    for page in result["heap_pages"]:
        key = (tuple(page["rnode"]),page["block"])
        if (not page["repaired"] or not page["wal_lsn"] or
                originals.pop(key,None) != bytes.fromhex(page["recovered_hex"])):
            raise ValueError("restored heap bytes or WAL provenance mismatch")
    if originals:
        raise ValueError("missing restored heap page")
    expected = json.loads(reference.read_text(encoding="utf-8"),object_pairs_hook=unique)
    changes = [{k:op.get(k) for k in ("qname","xid","op","where","values")}
               for op in result["operations"]]
    def canonical(rows):
        return sorted(json.dumps(row,sort_keys=True,allow_nan=False) for row in rows)
    if not isinstance(expected,list) or not changes or canonical(expected) != canonical(changes):
        raise ValueError("transaction changes differ from SQL truth")
    return dict(wal_pages=count,heap_pages=len(result["heap_pages"]),changes=len(changes))


def run(engine,manifest,reference):
    spec = json.loads(manifest.read_text(encoding="utf-8"),object_pairs_hook=unique)
    with tempfile.TemporaryDirectory() as directory:
        result = {"kes":kes,"mssql":mssql}[engine](Path(directory),spec,reference)
    return dict(engine=engine,damage="injected",result=result)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("engine",choices=["mssql","kes"])
    parser.add_argument("manifest",type=Path)
    parser.add_argument("reference",type=Path)
    args = parser.parse_args()
    try:
        print(json.dumps(run(args.engine,args.manifest,args.reference)))
    except subprocess.CalledProcessError as exc:
        parser.error(exc.stderr)
