#!/usr/bin/env bash
# MySQL 5.7 only. Bootstrap executes SQL locally without creating listener sockets.
set -euo pipefail
command -v mysqld >/dev/null || exit 77
[[ $(id -u) != 0 && $(mysqld --no-defaults --version) == *" 5.7."* ]] || exit 77
export PYTHONPATH="$(cd "$(dirname "$0")/../.." && pwd)"
root=$(mktemp -d /tmp/ore57.XXXXXXXX)
trap 'rm -rf -- "$root"' EXIT
mkdir "$root/data"
opts=(--no-defaults --datadir="$root/data" --skip-networking --innodb-use-native-aio=0
      --secure-file-priv="$root" --innodb-file-per-table=1 --socket="$root/db.sock"
      --pid-file="$root/db.pid")
if [[ -n ${MYSQL_BASEDIR:-} ]]; then opts+=(--basedir="$MYSQL_BASEDIR"); fi
if [[ -n ${MYSQL_MESSAGES:-} ]]; then opts+=(--lc-messages-dir="$MYSQL_MESSAGES"); fi
mysqld "${opts[@]}" --initialize-insecure
python3 - "$root" > "$root/generate.sql" <<'PY'
import sys
root = sys.argv[1]
print("CREATE DATABASE ore;")
print("CREATE TABLE ore.t (id INT PRIMARY KEY, v INT NOT NULL) ENGINE=InnoDB ROW_FORMAT=COMPRESSED KEY_BLOCK_SIZE=4;")
for n in range(1,901,50):
    print("INSERT INTO ore.t VALUES "+",".join(f"({i},{7*i})" for i in range(n,n+50))+";")
print("UPDATE ore.t SET v=-v WHERE id IN (3,459,891);")
print(f"SELECT id,v INTO OUTFILE '{root}/source.tsv' FROM ore.t ORDER BY id;")
print(f"SELECT INDEX_ID,SPACE INTO OUTFILE '{root}/key.tsv' FROM information_schema.INNODB_SYS_INDEXES "
      "WHERE NAME='PRIMARY' AND TABLE_ID=(SELECT TABLE_ID FROM information_schema.INNODB_SYS_TABLES WHERE NAME='ore/t');")
PY
mysqld "${opts[@]}" --bootstrap < "$root/generate.sql"
read -r idx space < "$root/key.tsv"
python3 "$(dirname "$0")/verify_zip_table.py" "$root" "$idx" "$space"
{
    echo 'USE ore;'
    echo 'CREATE TABLE ore.restored LIKE ore.t;'
    cat "$root/batch.sql"
    echo "SELECT id,v INTO OUTFILE '$root/restored.tsv' FROM ore.restored ORDER BY id;"
} > "$root/restore.sql"
mysqld "${opts[@]}" --bootstrap < "$root/restore.sql"
cmp "$root/source.tsv" "$root/restored.tsv"
echo "ORE_MYSQL57_ZIP_OK 900 rows matched after reimport"
