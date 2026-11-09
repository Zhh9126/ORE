#!/usr/bin/env bash
# Reproducible extreme-scene generator (PostgreSQL 16.9 @ ora171).
# Every exported scene is a *complete* PGDATA skeleton (base/ + global/ +
# PG_VERSION) with pg_wal and archives DELIBERATELY EXCLUDED: no WAL, no
# backup, no flashback, no running instance is needed at recovery time.
set -euo pipefail
W=/tmp/aidbm_ext_pg
PGDATA=/data/postgresql
P="psql -p 5432 -d aidbm_ext"
A="psql -p 5432 -d postgres"

rm -rf "$W"
mkdir -p "$W/orphan"

snapshot() {
  local D=$1
  mkdir -p "$D/base/$DBOID" "$D/global"
  cp -a "$PGDATA/base/$DBOID/." "$D/base/$DBOID/"
  cp -a "$PGDATA/global/." "$D/global/"
  cp "$PGDATA/PG_VERSION" "$D/PG_VERSION"
  printf 'pg_wal/ and archive/ intentionally NOT exported\n' > "$D/NO_WAL.txt"
}

$A -q -c "DROP DATABASE IF EXISTS aidbm_ext"
$A -q -c "CREATE DATABASE aidbm_ext"
DBOID=$($A -Atc "select oid from pg_database where datname='aidbm_ext'")
echo "$DBOID" > "$W/dboid.txt"

$P -q -c "CREATE TABLE t_ext (id integer NOT NULL, name text, amt numeric(10,2), note varchar(60), created timestamp)"
$P -q -c "INSERT INTO t_ext SELECT i, '用户'||i, (i*1.25)::numeric(10,2), '备注-'||i, timestamp '2026-01-01' + i * interval '1 hour' FROM generate_series(1,120) i"
$P -q -c "INSERT INTO t_ext VALUES (999, repeat('超长中文ABC',300), 999.99, '短备注', timestamp '2026-02-01')"
$P -q -c "CHECKPOINT"
RN=$($P -Atc "select pg_relation_filenode('t_ext'::regclass)")
echo "$RN" > "$W/rnode.txt"

$P -Atc "COPY (SELECT id,name,amt,note,to_char(created,'YYYY-MM-DD HH24:MI:SS') FROM t_ext ORDER BY id) TO STDOUT WITH CSV" > "$W/truth_all.csv"
$P -Atc "COPY (SELECT i,'用户'||i,(i*1.25)::numeric(10,2),'备注-'||i,to_char(timestamp '2026-01-01' + i * interval '1 hour','YYYY-MM-DD HH24:MI:SS') FROM generate_series(31,40) i) TO STDOUT WITH CSV" > "$W/truth_deleted.csv"
$P -Atc "COPY (SELECT i,'用户'||i,(i*1.25)::numeric(10,2),'备注-'||i,to_char(timestamp '2026-01-01' + i * interval '1 hour','YYYY-MM-DD HH24:MI:SS') FROM generate_series(1,20) i) TO STDOUT WITH CSV" > "$W/truth_update_old.csv"
cp "$PGDATA/base/$DBOID/$RN" "$W/orphan/$RN"

# Scene A: UPDATE 20 rows (HOT chain -> LP_DEAD old versions) + DELETE 10 rows.
$P -q -c "UPDATE t_ext SET amt=amt+1000, name=name||'_改' WHERE id BETWEEN 1 AND 20"
$P -q -c "DELETE FROM t_ext WHERE id BETWEEN 31 AND 40"
$P -q -c "CHECKPOINT"
$P -Atc "COPY (SELECT id,name,amt,note,to_char(created,'YYYY-MM-DD HH24:MI:SS') FROM t_ext ORDER BY id) TO STDOUT WITH CSV" > "$W/truth_live_after_ud.csv"
cp "$PGDATA/base/$DBOID/$RN" "$W/orphan/${RN}_after_ud"
snapshot "$W/scenes/A_delete_update"

# Scene B: TRUNCATE (old relfilenode unlinked), no archive, no WAL exported.
$P -q -c "TRUNCATE t_ext"
$P -q -c "CHECKPOINT"
RN2=$($P -Atc "select pg_relation_filenode('t_ext'::regclass)")
echo "$RN2" > "$W/rnode_after_truncate.txt"
snapshot "$W/scenes/B_truncate"

# Scene C: DROP TABLE (catalog rows become dead tuples too).
$P -q -c "DROP TABLE t_ext"
$P -q -c "CHECKPOINT"
snapshot "$W/scenes/C_drop"

# Scene D: byte-level corruption of the cold heap (header + middle wiped).
snapshot "$W/scenes/D_badpage"
cp "$W/orphan/${RN}_after_ud" "$W/scenes/D_badpage/base/$DBOID/$RN"
python3 - "$W/scenes/D_badpage/base/$DBOID/$RN" <<'PY'
import sys
p = sys.argv[1]
b = bytearray(open(p, 'rb').read())
b[0:24] = b'\x00' * 24             # page-0 header destroyed
b[3000:5000] = b'\x00' * 2000      # middle of page 0 wiped (physically lost)
open(p, 'wb').write(bytes(b))
PY

# Scene E: orphan heap embedded in unrelated bytes at a 4096-byte offset
# (simulates unlinked blocks surviving on disk, no filename / relfilenode).
python3 - "$W/orphan/${RN}_after_ud" "$W/scenes/E_raw_residual.img" <<'PY'
import sys, os
src, dst = sys.argv[1], sys.argv[2]
data = open(src, 'rb').read()
with open(dst, 'wb') as f:
    f.write(os.urandom(4096))
    f.write(data)
    f.write(os.urandom(8192))
PY

echo "DBOID=$DBOID RNODE=$RN RNODE_AFTER_TRUNCATE=$RN2"
wc -l "$W"/truth_*.csv
find "$W/scenes" -type f | wc -l
