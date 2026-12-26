#!/usr/bin/env bash
# Reproducible extreme scene: KingBaseES V9R3C011 @ ora171.
# Every exported scene is a complete PGDATA skeleton WITHOUT sys_wal/:
# no WAL, no archive, no backup, no running instance at recovery time.
# SQL with Chinese literals is fed with -f (ksql -c mangles multi-byte
# constants on this build); truth CSVs are sliced locally from the initial
# export so no Chinese literal ever travels through a shell argument.
set -euo pipefail
W=/tmp/aidbm_ext_kes
PGDATA=/opt/Kingbase/ES/V9/data
# never store a test-machine credential in the repository
: "${AIDBM_TEST_PGPASSWORD:?set AIDBM_TEST_PGPASSWORD to the KES test password}"
export PGPASSWORD="$AIDBM_TEST_PGPASSWORD"
KSQL="/opt/Kingbase/ES/V9/Server/bin/ksql -h 127.0.0.1 -p 54321 -U system -d test"
K2="/opt/Kingbase/ES/V9/Server/bin/ksql -h 127.0.0.1 -p 54321 -U system -d aidbm_ext_k"

rm -rf "$W"
mkdir -p "$W/orphan"
ls "$PGDATA/base" | sort > "$W/before.lst"
$KSQL -q -c "DROP DATABASE IF EXISTS aidbm_ext_k" 2>/dev/null || true
$KSQL -q -c "CREATE DATABASE aidbm_ext_k"
ls "$PGDATA/base" | sort > "$W/after.lst"
DBOID=$(comm -13 "$W/before.lst" "$W/after.lst" | head -1)
echo "$DBOID" > "$W/dboid.txt"

snapshot() {
  local D=$1
  mkdir -p "$D/base/$DBOID" "$D/global"
  cp -a "$PGDATA/base/$DBOID/." "$D/base/$DBOID/"
  cp -a "$PGDATA/global/." "$D/global/"
  printf 'sys_wal/ and archive/ intentionally NOT exported\n' > "$D/NO_WAL.txt"
}

cat > "$W/create.sql" <<'SQL'
CREATE TABLE t_ext (id integer NOT NULL, name text, amt numeric(10,2), note varchar(60));
INSERT INTO t_ext
  SELECT i, concat('用户'::text, i::text), (i*1.25)::numeric(10,2),
         concat('备注-'::varchar(60), i::text)
  FROM generate_series(1,100) i;
CHECKPOINT;
SQL
$K2 -q -f "$W/create.sql"

RN=$($K2 -Atc "select pg_relation_filenode('t_ext'::regclass)")
echo "$RN" > "$W/rnode.txt"
$K2 -Atc "COPY (SELECT id,name,amt,note FROM t_ext ORDER BY id) TO STDOUT WITH CSV" > "$W/truth_all.csv"
python3 - "$W/truth_all.csv" "$W" <<'PY'
import csv, sys
src, w = sys.argv[1], sys.argv[2]
rows = list(csv.reader(open(src, newline='', encoding='utf-8')))
def dump(name, pred):
    with open(w + '/' + name, 'w', newline='', encoding='utf-8') as f:
        csv.writer(f).writerows(r for r in rows if pred(int(r[0])))
dump('truth_deleted.csv', lambda i: 31 <= i <= 40)
dump('truth_update_old.csv', lambda i: 1 <= i <= 20)
PY
cp "$PGDATA/base/$DBOID/$RN" "$W/orphan/$RN"

# Scene A: UPDATE 20 + DELETE 10, checkpointed, still online.
cat > "$W/ud.sql" <<'SQL'
UPDATE t_ext SET amt=amt+1000, name=concat(name,'_改') WHERE id BETWEEN 1 AND 20;
DELETE FROM t_ext WHERE id BETWEEN 31 AND 40;
CHECKPOINT;
SQL
$K2 -q -f "$W/ud.sql"
$K2 -Atc "COPY (SELECT id,name,amt,note FROM t_ext ORDER BY id) TO STDOUT WITH CSV" > "$W/truth_live_after_ud.csv"
cp "$PGDATA/base/$DBOID/$RN" "$W/orphan/${RN}_after_ud"
snapshot "$W/scenes/A_delete_update"

# Scene B: TRUNCATE (new relfilenode, old one unlinked)
$K2 -q -c "TRUNCATE t_ext"
$K2 -q -c "CHECKPOINT"
RN2=$($K2 -Atc "select pg_relation_filenode('t_ext'::regclass)")
echo "$RN2" > "$W/rnode_after_truncate.txt"
snapshot "$W/scenes/B_truncate"

# Scene C: DROP TABLE (catalog rows become dead tuples)
$K2 -q -c "DROP TABLE t_ext"
$K2 -q -c "CHECKPOINT"
snapshot "$W/scenes/C_drop"

# Scene E: orphan heap embedded in unrelated bytes at a 4K offset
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
head -2 "$W/truth_all.csv"
wc -l "$W"/truth_*.csv
