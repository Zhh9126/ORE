"""Recover selected uncompressed MDF/NDF heap pages and match a SQL JSONL export.

The caller supplies the allocation list, physical columns and trusted pre-damage
page hashes for one table at one offline snapshot. Never infer transaction state.
"""
import argparse
import hashlib
from itertools import product
import json
import os
from pathlib import Path
import re
import sqlite3
import struct
import tempfile
from contextlib import ExitStack, closing

from core.torn_page import recover_page
from mssql_forward import decode_forwarded, _repair_pointer, _pointer_offset
from mssql_heap import HEADER, _slot_offsets, u16, PAGE, layout, inspect_page, _read_page, _unique_manifest_keys
from mssql_iam import map_iam_chain, owner_for_page, discover_iam


def _rid_candidates(data):
    if len(data) != PAGE or data[:2] != b"\x01\x01" or data[3]:
        return
    try:
        offsets,end = _slot_offsets(data)
    except ValueError:
        return
    for slot,pos in enumerate(offsets):
        if HEADER <= pos <= end-9:
            if data[pos] == 4:
                yield slot,True
            elif data[pos:pos+2] in (b"\x32\0",b"\x72\0"):
                yield slot,False


class _PeerSearch:
    """Physical slots are untrusted hints even if both RID values were lost."""

    def __init__(self,files):
        self.files = files
        self.index = None
        self.trials = 65536

    def _scan(self):
        hints = {True:set(),False:set()}
        self.reverse = {}
        for file in self.files:
            fid = file["file_id"]
            if type(fid) is not int or not 1 <= fid <= 32767:
                raise ValueError("invalid forwarding file")
            for path in (file["source"],file.get("mirror")):
                if not path:
                    continue
                with open(path,"rb") as stream:
                    for key in file["pages"]:
                        if not re.fullmatch("[1-9][0-9]{0,9}",key) or int(key)>=0xffffffff:
                            raise ValueError("invalid forwarding page")
                        n = int(key)
                        stream.seek(n*PAGE)
                        data = stream.read(PAGE)
                        for slot,stub in _rid_candidates(data):
                            hints[stub].add((fid,n,slot))
                            if len(hints[stub]) > 65536:
                                raise ValueError("forwarding candidate limit exceeded")
                            start = _pointer_offset(data,slot,stub)
                            if start is not None:
                                pn,pf,ps = struct.unpack_from("<IHH",data,start)
                                self.reverse.setdefault((pf,pn,ps,not stub),set()).add((fid,n,slot))
        self.index = hints

    def _multi(self,data,number,fid,digest,slots):
        # Unambiguous reverse references first. When both directions are
        # lost, enumerate only small sets of physically possible endpoints.
        fixes = []
        count = 1
        for slot,stub in slots:
            pos = _pointer_offset(data,slot,stub)
            if pos is None:
                continue
            pn,pf,ps = struct.unpack_from("<IHH",data,pos)
            current = (pf,pn,ps)
            reverse = self.reverse.get((fid,number,slot,stub))
            if reverse and len(reverse)==1:
                candidates = reverse
            elif current not in self.index[not stub]:
                candidates = self.index[not stub]
            else:
                continue
            if not candidates or current in candidates:
                continue
            count *= len(candidates)
            if count > min(16384,self.trials):
                return
            fixes.append((slot,pos,sorted(candidates)))
        if len(fixes)<2:
            return
        for peers in product(*(f[2] for f in fixes)):
            self.trials -= 1
            if len(set(peers)) != len(peers):
                continue
            buf = bytearray(data)
            for (_,pos,_),(pf,pn,ps) in zip(fixes,peers):
                struct.pack_into("<IHH",buf,pos,pn,pf,ps)
            if hashlib.sha256(buf).hexdigest() == digest:
                return bytes(buf),dict(method="multiple_rids",repairs=[
                    dict(slot=slot,offset=pos,peer=peer,original_pointer=data[pos:pos+8].hex())
                    for (slot,pos,_),peer in zip(fixes,peers)])

    def repair(self,copies,number,fid,digest):
        for index,data in enumerate(copies):
            slots = list(_rid_candidates(data))
            if not slots:
                continue
            if self.index is None:
                self._scan()
            identity = struct.pack("<IH",number,fid)
            candidate = data[:32]+identity+data[38:]
            if len(slots)>1:
                result = self._multi(candidate,number,fid,digest,slots)
                if result:
                    fixed,detail = result
                    detail.update(copy=index,identity_repaired=data[32:38]!=identity)
                    return fixed,detail
            for slot,stub in slots:
                for peer in sorted(self.index[not stub]):
                    if self.trials <= 0:
                        raise ValueError("forwarding reconstruction budget exhausted")
                    self.trials -= 1
                    result = _repair_pointer(candidate,slot,peer,digest,stub)
                    if result:
                        fixed,detail = result
                        detail.update(slot=slot,peer=peer,copy=index,
                                      identity_repaired=data[32:38]!=identity)
                        return fixed,detail
        raise ValueError("no digest-confirmed forwarding page")


def _page(sources, number, expected, fid, fields, budget, peers):
    try:
        data, index, detail = _read_page(sources,number,expected,[],fid,fields)
        if index == 1:
            detail = dict(method="copy",copy=index)
    except ValueError:
        halves = []
        for stream,_,_ in sources:
            stream.seek(number*PAGE)
            halves.append(stream.read(PAGE))
        if len(halves) == 2:
            try:
                data, detail = recover_page(*halves,expected,budget=budget)
            except ValueError:
                data, detail = peers.repair(halves,number,fid,expected)
        else:
            data, detail = peers.repair(halves,number,fid,expected)
    if hashlib.sha256(data).hexdigest() != expected:
        raise ValueError("page readback mismatch")
    page = inspect_page(data,number,fid,fields)
    parts = []
    if page["warnings"]:
        raise ValueError(f"incomplete heap page {fid}:{number}")
    if page["rejected"]:
        offsets,end = _slot_offsets(data)
        end = u16(data,30) or end
        ordered = sorted(offsets)
        if (len(set(ordered)) != len(ordered) or ordered[0] < HEADER or ordered[-1] >= end):
            raise ValueError("invalid forwarding slot directory")
        limits = dict(zip(ordered,ordered[1:]+[end]))
        for item in page["rejected"]:
            off = item["offset"]
            raw = data[off:limits[off]]
            if raw[0] == 4 and len(raw) >= 9:
                parts.append((item["slot"],1,raw[:9]))
            elif raw[:2] in (bytes([50,0]),bytes([114,0])):
                parts.append((item["slot"],0,raw))
            else:
                raise ValueError(f"incomplete heap page {fid}:{number}")
    return page["rows"],detail,parts,data


def _join_forwarded(db,fields,encode):
    # Stage only the verified slot spans. Both directions must agree, and
    # every target must be consumed exactly once, regardless of file order.
    count = 0
    for fid,page,slot,stub in db.execute(
            "SELECT file_id,page,slot,raw FROM parts WHERE stub=1"):
        origin = (fid,page,slot)
        dest_page,dest_fid,dest_slot = struct.unpack_from("<IHH",stub,1)
        target = (dest_fid,dest_page,dest_slot)
        match = db.execute("SELECT raw FROM parts WHERE file_id=? AND page=? AND slot=? AND stub=0",
                           target).fetchone()
        if match is None:
            raise ValueError("missing forwarding target")
        decoded = decode_forwarded(match[0],origin,fields)
        if decoded["warnings"]:
            raise ValueError("incomplete forwarded row")
        db.execute("INSERT INTO forward_links VALUES(?,?,?,?,?,?,?)",(*origin,*target,stub.hex()))
        db.execute("INSERT INTO recovered VALUES(?,?,?,?,?)",
                   (*origin,encode(decoded["values"]),decoded["record_hex"]))
        count += 1
    if count != db.execute("SELECT count(*) FROM parts WHERE stub=0").fetchone()[0]:
        raise ValueError("orphan forwarded row")
    db.execute("DROP TABLE parts")
    return count


def recover(spec, reference, output, *, keep_repaired_pages=False):
    fields = layout(spec["layout"])
    files = spec["files"]
    if not fields or not isinstance(files,list) or not 1 <= len(files) <= 32767:
        raise ValueError("expected files and physical table layout")
    report = dict(rows=0,pages=0,files=0,repaired=0,mirror_pages=0)
    budget = [65536]
    peers = _PeerSearch(files)
    ids = set()
    iam_reports = spec.get("iam_reports")
    if "raw_iam_unit" in spec:
        if iam_reports is not None:
            raise ValueError("choose raw IAM or DBCC reports")
        iam_maps = [discover_iam(files, spec["raw_iam_unit"],
                                 infer_links=spec.get("infer_iam_links",False),
                                 infer_slots=spec.get("infer_iam_slots",False),
                                 chain_evidence=spec.get("iam_chain_evidence"),
                                 catalog_root=spec.get("iam_root"),catalog_tail=spec.get("iam_tail"))]
        report["iam_reversed_slots"] = iam_maps[0]["reversed_slots"]
        report["raw_iam_chain"] = iam_maps[0]["iam_pages"]
        report["iam_link_repairs"] = iam_maps[0]["repairs"]
        report["iam_slot_layouts"] = iam_maps[0]["layouts"]
    elif iam_reports is not None:
        if not isinstance(iam_reports, list) or not 1 <= len(iam_reports) <= 128:
            raise ValueError("invalid IAM allocation-unit report list")
        iam_maps, unit_ids = [], set()
        for item in iam_reports:
            if not isinstance(item, dict):
                raise ValueError("invalid IAM allocation-unit report")
            unit = item.get("allocation_unit_id")
            if type(unit) is not int or unit in unit_ids:
                raise ValueError("duplicate or invalid IAM allocation-unit identity")
            unit_ids.add(unit)
            iam_maps.append(map_iam_chain(item.get("reports"),
                allocation_unit_id=unit, object_id=item.get("object_id"),
                index_id=item.get("index_id")))
    if iam_reports is not None or "raw_iam_unit" in spec:
        verified = 0
        for file in files:
            fid, pages = file.get("file_id"), file.get("pages")
            if type(fid) is not int or not isinstance(pages, dict):
                raise ValueError("invalid file map for IAM ownership")
            for key in pages:
                if not re.fullmatch("[1-9][0-9]{0,9}", key) or int(key) >= 0xffffffff:
                    raise ValueError("invalid page number in IAM ownership manifest")
                owners = {owner for mapping in iam_maps
                          if (owner := owner_for_page(mapping, fid, int(key))) is not None}
                if len(owners) != 1:
                    raise ValueError("page has missing or conflicting IAM allocation ownership")
                verified += 1
        report["iam_verified_pages"] = verified
        report["iam_allocation_units"] = len(iam_maps)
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
                CREATE TEMP TABLE parts(file_id INTEGER,page INTEGER,slot INTEGER,stub INTEGER,
                    raw BLOB NOT NULL,PRIMARY KEY(file_id,page,slot));
                CREATE TABLE forward_links(file_id INTEGER,page INTEGER,slot INTEGER,
                    target_file INTEGER,target_page INTEGER,target_slot INTEGER,stub_hex TEXT NOT NULL,
                    PRIMARY KEY(file_id,page,slot),UNIQUE(target_file,target_page,target_slot));
                CREATE TABLE baseline(value TEXT PRIMARY KEY,n INTEGER NOT NULL);
            """)
            if keep_repaired_pages:
                db.execute("""CREATE TABLE repaired_pages(file_id INTEGER,page INTEGER,
                    image BLOB NOT NULL CHECK(length(image)=8192),PRIMARY KEY(file_id,page))""")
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
                        rows,detail,parts,data = _page(sources,n,digest,fid,fields,budget,peers)
                        db.execute("INSERT INTO pages VALUES(?,?,?,?)",(fid,n,digest,json.dumps(detail)))
                        db.executemany("INSERT INTO parts VALUES(?,?,?,?,?)",
                                       ((fid,n,*part) for part in parts))
                        report["pages"] += 1
                        if detail and keep_repaired_pages:
                            db.execute("INSERT INTO repaired_pages VALUES(?,?,?)",(fid,n,data))
                        if detail:
                            if detail["method"] == "copy":
                                report["mirror_pages"] += 1
                            else:
                                report["repaired"] += 1
                        for row in rows:
                            db.execute("INSERT INTO recovered VALUES(?,?,?,?,?)",
                                       (fid,n,row["slot"],encode(row["values"]),row["raw"]))
                            report["rows"] += 1
            report["forwarded"] = _join_forwarded(db,fields,encode)
            report["rows"] += report["forwarded"]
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
    parser.add_argument("--keep-repaired-pages",action="store_true",
                        help="include raw repaired pages, potentially containing deleted data, in SQLite")
    args = parser.parse_args()
    try:
        spec = json.loads(args.manifest.read_text(encoding="utf-8"),
                          object_pairs_hook=_unique_manifest_keys)
        print(json.dumps(recover(spec,args.reference,args.output,keep_repaired_pages=args.keep_repaired_pages)))
    except (ValueError,KeyError,OSError,TypeError,sqlite3.Error) as exc:
        parser.error(str(exc))
