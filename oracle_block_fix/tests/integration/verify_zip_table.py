"""Compare a stopped, disposable MySQL instance against its SQL export."""
import hashlib, json, sqlite3, sys
from pathlib import Path
from mysqlrec.pagezip_table import discover_export
from mysqlrec.pagezip_sql import emit

root = Path(sys.argv[1])
rows = [dict(id=int(k), v=int(v)) for k,v in
        (line.split() for line in (root/"source.tsv").read_text().splitlines())]
if len(rows) != 900:
    raise RuntimeError("source generation failed")
digest = hashlib.sha256(b"".join((json.dumps(r, separators=(",", ":"))+"\n").encode()
                                  for r in rows)).hexdigest()
reference = root/"source.jsonl"
reference.write_bytes(b"".join((json.dumps(r, separators=(",", ":"))+"\n").encode() for r in rows))
report = discover_export(root/"data/ore/t.ibd", root/"out.db",
                columns="id:int4!,v:int4!", count=len(rows), expected=digest, reference=reference)
if (report["index"], report["space"]) != tuple(map(int, sys.argv[2:4])):
    raise RuntimeError("offline index discovery disagrees with MySQL")
db = sqlite3.connect(root/"out.db")
actual = [json.loads(r[0]) for r in db.execute("SELECT values_json FROM recovered ORDER BY seq")]
db.close()
print(json.dumps(report))
if actual != rows or not report["updates"] or report["leaves"] < 2:
    raise RuntimeError("need exact rows, multiple leaves and nonempty modification log")
# Destroy both links on every leaf of a private copy. Keep the original
# datadir intact, then reimport the result reconstructed by integer ranges.
damaged = bytearray((root/"data/ore/t.ibd").read_bytes())
for offset in range(0, len(damaged), 4096):
    if (damaged[offset+24:offset+26] == b"\x45\xbf" and
            damaged[offset+64:offset+66] == bytes(2) and
            int.from_bytes(damaged[offset+66:offset+74],"big") == report["index"]):
        damaged[offset+8:offset+16] = b"\xff"*8
(root/"broken.ibd").write_bytes(damaged)
fixed = discover_export(root/"broken.ibd", root/"fixed.db",
                        columns="id:int4!,v:int4!", count=len(rows), expected=digest,
                        reference=reference)
if fixed["leaf_order"] != "integer_ranges" or fixed["reference_rows_matched"] != len(rows):
    raise RuntimeError("disconnected leaf reconstruction failed")
emit(root/"fixed.db", root/"batch.sql", table="restored", expected=digest)
print(json.dumps(fixed))
