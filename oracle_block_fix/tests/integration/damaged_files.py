"""Verify supplied damaged captures or inject independent tears into private copies.

Inputs are clean offline captures plus independent SQL truth. No connection to
a database. The caller, not this program, establishes capture provenance.
"""
import argparse
import hashlib
import json
from pathlib import Path
import sqlite3
import struct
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
    changes = compare_changes(result,reference)
    return dict(wal_pages=count,heap_pages=len(result["heap_pages"]),changes=len(changes))


def verify_transactions(result, truth):
    """Replay complete row images against independent per-commit SQL snapshots."""
    from collections import Counter
    def encode(row):
        if not isinstance(row,dict) or not row:
            raise ValueError("expected complete SQL row")
        return json.dumps(row, sort_keys=True, allow_nan=False)

    def snapshot(tables):
        if not isinstance(tables,dict) or not tables or any(
                not isinstance(rows,list) for rows in tables.values()):
            raise ValueError("invalid SQL snapshot")
        return {name: Counter(map(encode, rows)) for name,rows in tables.items()}

    state = snapshot(truth["before"])
    meta = result["transactions"]
    owners = {int(k):v for k,v in meta["commit_owners"].items()}
    commits = {int(k):v for k,v in meta["commit_lsns"].items()}
    changes, audit = [], []
    previous = -1
    operations = result["operations"]
    toast = Counter()
    for op in result.get("toast_operations", []):
        xid = op["xid"]
        if owners.get(op["source_xid"]) != xid or not 0 <= op["lsn"] < commits.get(xid,-1):
            raise ValueError("uncommitted TOAST evidence")
        toast[xid] += 1
    for tx in truth["transactions"]:
        xid = tx["xid"]
        if (type(xid) is not int or commits.get(xid,-1) <= previous
                or not isinstance(tx["changes"], list) or not tx["changes"]):
            raise ValueError("invalid SQL commit order")
        previous = commits[xid]
        last = -1
        for row in tx["changes"]:
            if len(changes) >= len(operations):
                raise ValueError("missing WAL change")
            op = operations[len(changes)]
            actual = {k:op.get(k) for k in ("qname","xid","op","where","values")}
            if (op["xid"] != xid or owners.get(op["source_xid"]) != xid
                    or not last <= op["lsn"] < previous or encode(actual) != encode(row)):
                raise ValueError(f"transaction {xid} differs from SQL truth")
            last = op["lsn"]
            table = state.get(op["qname"])
            if table is None or op["op"] not in ("INSERT","UPDATE","DELETE"):
                raise ValueError("unknown table or incomplete change")
            if op["op"] != "INSERT":
                old = encode(op["where"] if op["op"] == "UPDATE" else op["values"])
                if not table[old]:
                    raise ValueError(f"missing preimage for transaction {xid}")
                table[old] -= 1
                if not table[old]:
                    del table[old]
            if op["op"] != "DELETE":
                table[encode(op["values"])] += 1
            changes.append(actual)
        if snapshot(tx["after"]) != state:
            raise ValueError(f"SQL snapshot mismatch after transaction {xid}")
        audit.append(dict(xid=xid,commit_lsn=previous,changes=len(tx["changes"]),
                          toast_changes=toast[xid],rows=sum(sum(t.values()) for t in state.values())))
    if not audit or len(changes) != len(operations):
        raise ValueError("incomplete SQL transaction coverage")
    return changes, audit


def compare_changes(result,reference):
    expected = json.loads(reference.read_text(encoding="utf-8"),object_pairs_hook=unique)
    changes = [{k:op.get(k) for k in ("qname","xid","op","where","values")}
               for op in result["operations"]]
    def canonical(rows):
        return [json.dumps(row,sort_keys=True,allow_nan=False) for row in rows]
    if not isinstance(expected,list) or not changes or canonical(expected) != canonical(changes):
        raise ValueError("transaction changes differ from SQL truth")
    return changes


def received(root,engine,spec,reference):
    # Never inject damage or pass a clean reference page to the recovery process.
    # Keep input paths absolute because the child runs from the package root.
    if engine=="mssql":
        files = spec["files"]
        if not {".mdf",".ndf"} <= {Path(f["source"]).suffix.lower() for f in files}:
            raise ValueError("both MDF and NDF captures required")
        expected = {}
        for file in files:
            for k in ("source","mirror"):
                if file.get(k):
                    file[k] = str(Path(file[k]).resolve())
            with open(file["source"],"rb") as src:
                for number,sha in file["pages"].items():
                    n = int(number)
                    if not 0 < n < 0xffffffff:
                        raise ValueError("invalid heap address")
                    src.seek(n*SIZE)
                    expected[file["file_id"],n] = (sha,digest(src.read(SIZE)) != sha)
        damaged = sum(bad for sha,bad in expected.values())
        if not damaged:
            raise ValueError("no damaged SQL Server pages")
        out = root/"recovered.sqlite"
        result = invoke(root,"mssql_table",spec,str(reference.resolve()),str(out),"--keep-repaired-pages")
        with closing(sqlite3.connect(out)) as db:
            images = 0
            for fid,n,image in db.execute("SELECT file_id,page,image FROM repaired_pages"):
                sha,bad = expected[fid,n]
                if not bad or len(image)!=SIZE or digest(image)!=sha:
                    raise ValueError("reconstructed SQL Server bytes differ from trusted page")
                images += 1
            if images!=damaged:
                raise ValueError("incomplete repaired page images")
            for fid,n,sha,repair in db.execute("SELECT file_id,page,sha256,repair_json FROM pages"):
                original,bad = expected.pop((fid,n))
                if sha != original or bool(json.loads(repair)) != bad:
                    raise ValueError("page identity or repair mismatch")
            if expected or result["repaired"]+result["mirror_pages"] != damaged:
                raise ValueError("missing SQL Server page evidence")
            # Independently compare the reopened artifact, preserving duplicate rows.
            db.execute("CREATE TEMP TABLE counts(value TEXT PRIMARY KEY,n INTEGER)")
            with reference.open(encoding="utf-8") as stream:
                for line in stream:
                    value = json.dumps(json.loads(line,object_pairs_hook=unique),ensure_ascii=False,
                                       separators=(",",":"),sort_keys=True,allow_nan=False)
                    db.execute("INSERT INTO counts VALUES(?,1) ON CONFLICT(value) DO UPDATE SET n=n+1",
                               (value,))
            matched = 0
            for value,n in db.execute("SELECT values_json,count(*) FROM recovered GROUP BY values_json"):
                if db.execute("DELETE FROM counts WHERE value=? AND n=?",(value,n)).rowcount != 1:
                    raise ValueError("reopened output differs from SQL export")
                matched += n
            if db.execute("SELECT 1 FROM counts LIMIT 1").fetchone() or matched!=result["rows"]:
                raise ValueError("incomplete reopened output")
            distinct = db.execute("SELECT count(DISTINCT values_json) FROM recovered").fetchone()[0]
            linked = 0
            for row in db.execute("""SELECT f.file_id,f.page,f.slot,f.target_file,f.target_page,
                    f.target_slot,f.stub_hex,r.raw_hex FROM forward_links f
                    JOIN recovered r USING(file_id,page,slot)
                    JOIN pages p ON p.file_id=f.target_file AND p.page=f.target_page"""):
                fid,n,slot,tf,tp,ts,stub_hex,raw_hex = row
                raw = bytes.fromhex(raw_hex)
                if not raw or raw[0] not in (0x32,0x72):
                    raise ValueError("invalid forwarded row")
                end = len(raw)-(14 if raw[0]&0x40 else 0)
                if (bytes.fromhex(stub_hex) != struct.pack("<BIHH",4,tp,tf,ts)
                        or end<10 or raw[end-8:end]!=struct.pack("<IHH",n,fid,slot)):
                    raise ValueError("forwarding RID mismatch on readback")
                linked += 1
            if linked != result["forwarded"]:
                raise ValueError("unmatched forwarding provenance")
        return dict(result,damaged_pages=damaged,verified_images=images,matched_rows=matched,
                    duplicate_rows=matched-distinct,verified_forwarded=linked)

    toast = spec.get("toast_pages",[])
    for item in spec["segments"]+spec["heap_pages"]+spec["tables"]+toast+spec.get("fpi_sources",[]):
        for k in ("source","mirror","toast_path"):
            if item.get(k):
                item[k] = str(Path(item[k]).resolve())
    expected = {}
    for item in spec["heap_pages"]+toast:
        block = item["block"]
        if type(block) is not int or not 0 <= block < 0xffffffff:
            raise ValueError("invalid heap address")
        with open(item["source"],"rb") as src:
            src.seek(block*SIZE)
            source = digest(src.read(SIZE))
        node = tuple(item["rnode"])
        if node[0]==0:
            node = (1663,*node[1:])
        if (node,block) in expected:
            raise ValueError("duplicate physical page")
        expected[node,block] = source,item["sha256"]
    damaged = sum(src != sha for src,sha in expected.values())
    if not damaged:
        raise ValueError("no damaged KES heap pages")
    result = invoke(root,"pgrec.kes_segments",spec,"--xid",str(spec.get("xid",0)))
    truth = json.loads(reference.read_text(encoding="utf-8"),object_pairs_hook=unique)
    extra = {}
    if isinstance(truth,dict):
        changes, extra["verified_transactions"] = verify_transactions(result,truth)
    else:
        changes = compare_changes(result,reference)
    accepted = {(op["lsn"],op["source_xid"],op["xid"],tuple(op["rnode"]))
                for op in result["operations"]+result.get("toast_operations",[])}
    for page in result["heap_pages"]+result.get("toast_pages",[]):
        node = tuple(page["rnode"])
        address = node if node[0] else (1663,*node[1:])
        source,sha = expected.pop((address,page["block"]))
        raw = bytes.fromhex(page["recovered_hex"])
        if (len(raw)!=SIZE or digest(raw)!=sha or page["sha256"]!=sha
                or page["source_sha256"]!=source or page["repaired"]!=(sha!=source)):
            raise ValueError("heap readback mismatch")
        if page["repaired"]:
            detail = page["repair"]
            proof = [(page["wal_lsn"],page["source_xid"],page["xid"],node)]
            for row in detail.get("records",[])+detail.get("directory",[]):
                proof.append((row["lsn"],row["source_xid"],row["xid"],node))
            if not set(proof) <= accepted:
                raise ValueError("unmatched repair transaction")
    if expected:
        raise ValueError("missing KES heap pages")
    if toast:
        extra.update(toast_pages=len(result["toast_pages"]),
                     toast_repaired=sum(p["repaired"] for p in result["toast_pages"]))
    return dict(**extra,damaged_pages=damaged,heap_pages=len(result["heap_pages"]),
                wal_repairs=len(result["repairs"]),matched_changes=len(changes))


def run(engine,manifest,reference,*,as_received=False):
    spec = json.loads(manifest.read_text(encoding="utf-8"),object_pairs_hook=unique)
    with tempfile.TemporaryDirectory() as directory:
        if as_received:
            return dict(engine=engine,damage="as_received",
                        result=received(Path(directory),engine,spec,reference))
        result = {"kes":kes,"mssql":mssql}[engine](Path(directory),spec,reference)
    return dict(engine=engine,damage="injected",result=result)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("engine",choices=["mssql","kes"])
    parser.add_argument("manifest",type=Path)
    parser.add_argument("reference",type=Path)
    parser.add_argument("--as-received",action="store_true")
    args = parser.parse_args()
    try:
        print(json.dumps(run(args.engine,args.manifest,args.reference,as_received=args.as_received)))
    except subprocess.CalledProcessError as exc:
        parser.error(exc.stderr)
