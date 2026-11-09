#!/usr/bin/env bash
# Reproducible extreme scene: an ISOLATED MySQL 8.0.46 instance with binlog
# DISABLED (skip-log-bin).  No backup, no binlog, no redo shipped to the
# recovery side - only cold .ibd copies.  The production instance on :3306
# is never touched.
set -euo pipefail
W=/tmp/aidbm_ext_my
MYSQLD=/usr/local/mysql/bin/mysqld
MYSQL=/usr/local/mysql/bin/mysql
ADMIN=/usr/local/mysql/bin/mysqladmin

rm -rf "$W"
mkdir -p "$W/data" "$W/run" "$W/scenes"
cat > "$W/my.cnf" <<EOF
[mysqld]
datadir=$W/data
socket=$W/run/my.sock
pid-file=$W/run/my.pid
log-error=$W/run/my.err
skip-networking
skip-grant-tables
skip-log-bin
innodb_buffer_pool_size=64M
innodb_file_per_table=ON
default_authentication_plugin=mysql_native_password
EOF

if ! $MYSQLD --defaults-file="$W/my.cnf" --initialize-insecure --user=root \
        > "$W/init.log" 2>&1; then
  tail -30 "$W/init.log"; exit 1
fi

start_db() {
  $MYSQLD --defaults-file="$W/my.cnf" --user=root --daemonize
  for i in $(seq 1 40); do
    $MYSQL -S "$W/run/my.sock" -uroot -e "select 1" >/dev/null 2>&1 && return 0
    sleep 1
  done
  echo "mysql did not start"; tail -30 "$W/run/my.err"; exit 1
}
stop_db() {
  $MYSQL -S "$W/run/my.sock" -uroot -e "SET GLOBAL innodb_fast_shutdown=0" \
    >/dev/null 2>&1 || true
  $ADMIN -S "$W/run/my.sock" -uroot shutdown >/dev/null 2>&1 || true
  for i in $(seq 1 30); do
    [ -S "$W/run/my.sock" ] || return 0
    sleep 1
  done
}
M="$MYSQL --default-character-set=utf8mb4 -S $W/run/my.sock -uroot"

start_db
cat > "$W/create.sql" <<'SQL'
CREATE DATABASE x;
CREATE TABLE x.t_ext (
  id INT NOT NULL PRIMARY KEY,
  name VARCHAR(60),
  amt DECIMAL(10,2),
  note VARCHAR(60)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
INSERT INTO x.t_ext (id,name,amt,note)
WITH RECURSIVE s(i) AS (SELECT 1 UNION ALL SELECT i+1 FROM s WHERE i<100)
SELECT i, CONCAT('用户',i), i*1.25, CONCAT('备注-',i) FROM s;
SQL
$M < "$W/create.sql"
$M -N -B -e "SELECT id,name,amt,note FROM x.t_ext ORDER BY id" > "$W/truth_all.tsv"
stop_db
cp "$W/data/x/t_ext.ibd" "$W/scenes/00_base.ibd"

# Scene A: UPDATE 20 + DELETE 10
start_db
cat > "$W/ud.sql" <<'SQL'
UPDATE x.t_ext SET amt=amt+1000, name=CONCAT(name,'_改') WHERE id BETWEEN 1 AND 20;
DELETE FROM x.t_ext WHERE id BETWEEN 31 AND 40;
SQL
$M < "$W/ud.sql"
$M -N -B -e "SELECT id,name,amt,note FROM x.t_ext ORDER BY id" > "$W/truth_live_after_ud.tsv"
stop_db
cp "$W/data/x/t_ext.ibd" "$W/scenes/A_delete_update.ibd"

# Scene B: TRUNCATE (new tablespace, old pages may survive in the file)
start_db
$M -e "TRUNCATE TABLE x.t_ext"
stop_db
cp "$W/data/x/t_ext.ibd" "$W/scenes/B_truncate.ibd"

# Scene C: DROP TABLE (.ibd unlinked - only the pre-image remains)
start_db
$M -e "DROP TABLE x.t_ext"
stop_db
cp -a "$W/data/x/." "$W/scenes/C_drop_dir/"

# truth slices (no Chinese SQL literals needed on this side)
python3 - "$W" <<'PY'
import sys
w = sys.argv[1]
rows = [l.rstrip('\n').split('\t') for l in
        open(w + '/truth_all.tsv', encoding='utf-8') if l.strip()]
def dump(name, pred):
    with open(w + '/' + name, 'w', encoding='utf-8') as f:
        for r in rows:
            if pred(int(r[0])):
                f.write('\t'.join(r) + '\n')
dump('truth_deleted.tsv', lambda i: 31 <= i <= 40)
dump('truth_update_old.tsv', lambda i: 1 <= i <= 20)
PY

echo "scenes:"; ls -lh "$W/scenes"
head -2 "$W/truth_all.tsv"
wc -l "$W"/truth_*.tsv
