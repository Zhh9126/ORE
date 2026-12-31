#!/usr/bin/env bash
# Disposable socket-only MySQL 8 instance. Never connect to a default server.
set -euo pipefail
for tool in mysqld mysql mysqladmin python3; do
    command -v "$tool" >/dev/null || { echo "missing $tool" >&2; exit 77; }
done
[[ $(id -u) != 0 ]] || { echo "run as non-root" >&2; exit 77; }
export PYTHONPATH="$(cd "$(dirname "$0")/../.." && pwd)"
root=$(mktemp -d /tmp/ore-mysql.XXXXXXXX)
client=(--no-defaults --protocol=SOCKET --socket="$root/mysql.sock" -uroot)
pid=
cleanup() {
    if [[ -n $pid ]] && kill -0 "$pid" 2>/dev/null; then
        kill "$pid"
        wait "$pid" || true
    fi
    rm -rf -- "$root"
}
trap cleanup EXIT
mysqld --no-defaults --initialize-insecure --datadir="$root/data"
start_instance() {
mysqld --no-defaults --datadir="$root/data" --socket="$root/mysql.sock" \
    --skip-networking --mysqlx=OFF --pid-file="$root/pid" --innodb-file-per-table=ON &
pid=$!
for i in {1..60}; do
    if mysqladmin "${client[@]}" ping 2>/dev/null; then break; fi
    sleep 1
done
mysqladmin "${client[@]}" ping
}
start_instance
sql() { mysql "${client[@]}" -BN -e "$1"; }
sql 'SELECT VERSION(); CREATE DATABASE ore;
CREATE TABLE ore.t (id INT PRIMARY KEY, v INT NOT NULL)
ENGINE=InnoDB ROW_FORMAT=COMPRESSED KEY_BLOCK_SIZE=4;
INSERT INTO ore.t WITH RECURSIVE seq(n) AS
(SELECT 1 UNION ALL SELECT n+1 FROM seq WHERE n<900)
SELECT n, n*7 FROM seq;
UPDATE ore.t SET v=-v WHERE id IN (3, 459, 891);'
read -r idx space < <(sql "SELECT INDEX_ID,SPACE FROM information_schema.INNODB_INDEXES
 WHERE NAME='PRIMARY' AND TABLE_ID=(SELECT TABLE_ID FROM information_schema.INNODB_TABLES WHERE NAME='ore/t')")
sql 'SELECT id,v FROM ore.t ORDER BY id' > "$root/source.tsv"
mysqladmin "${client[@]}" shutdown
wait "$pid"
pid=
python3 - "$root" "$idx" "$space" <<'PY'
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
PY

start_instance
sql 'CREATE TABLE ore.restored LIKE ore.t'
mysql "${client[@]}" ore < "$root/batch.sql"
sql 'SELECT id,v FROM ore.restored ORDER BY id' > "$root/restored.tsv"
cmp "$root/source.tsv" "$root/restored.tsv"
mysqladmin "${client[@]}" shutdown
wait "$pid"
pid=
echo "ORE_MYSQL_ZIP_OK 900 rows matched after reimport"
