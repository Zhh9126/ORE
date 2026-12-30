#!/usr/bin/env bash
# Run as a non-root PostgreSQL 12+ user with matching server binaries on PATH.
set -euo pipefail
for tool in postgres initdb pg_ctl pg_basebackup psql python3; do
    command -v "$tool" >/dev/null || { echo "missing $tool" >&2; exit 77; }
done
if [[ $(id -u) == 0 ]]; then echo 'run as non-root' >&2; exit 77; fi
export PYTHONPATH="$(cd "$(dirname "$0")/../.." && pwd)"
ROOT=$(mktemp -d /tmp/orepg.XXXXXXXX)
export ROOT PGHOST="$ROOT" PGPORT=55436 PGUSER=postgres PGDATABASE=postgres
unset PGSERVICE PGHOSTADDR PGOPTIONS
cleanup() {
    for dir in "$ROOT"/work/*/data "$ROOT/child" "$ROOT/source"; do
        if [[ -f "$dir/postmaster.pid" ]]; then
            pg_ctl -D "$dir" -m fast -w stop || return 1
        fi
    done
    rm -rf -- "$ROOT"
}
trap cleanup EXIT
mkdir "$ROOT/archive" "$ROOT/work"
initdb -D "$ROOT/source" -U postgres -A trust --no-locale --wal-segsize=1
cat >>"$ROOT/source/postgresql.conf" <<EOF
listen_addresses = ''
unix_socket_directories = '$ROOT'
port = 55436
archive_mode = on
archive_command = 'test ! -f $ROOT/archive/%f && cp %p $ROOT/archive/%f'
EOF
sql() { psql -XAt -v ON_ERROR_STOP=1 -c "$1"; }
pg_ctl -D "$ROOT/source" -l "$ROOT/source.log" -w start
sql 'CREATE TABLE sample(id int primary key); INSERT INTO sample VALUES (1)'
pg_basebackup -h "$ROOT" -p 55436 -U postgres -D "$ROOT/base" -X none -c fast
pg_ctl -D "$ROOT/source" -m fast -w stop
# End-of-archive recovery in an independent disposable copy creates TLI 2.
cp -R "$ROOT/base" "$ROOT/child"
echo "restore_command = 'cp $ROOT/archive/%f %p'" >>"$ROOT/child/postgresql.auto.conf"
touch "$ROOT/child/recovery.signal"
pg_ctl -D "$ROOT/child" -l "$ROOT/child.log" -w start
for i in {1..60}; do
    [[ $(sql 'SELECT pg_is_in_recovery()') == f ]] && break
    sleep 1
done
sql 'BEGIN; INSERT INTO sample VALUES (99); ROLLBACK;'
sql 'BEGIN; INSERT INTO sample VALUES (2); COMMIT;'
sql 'SELECT id FROM sample ORDER BY id' > "$ROOT/source.copy"
TARGET=$(sql "SELECT pg_create_restore_point('ore_after_two')")
export TARGET
LAST=$(sql "SELECT pg_walfile_name('$TARGET'::pg_lsn)")
[[ $LAST == 00000002* ]]
sql 'INSERT INTO sample VALUES (3)'
sql 'SELECT pg_switch_wal()'
pg_ctl -D "$ROOT/child" -m fast -w stop
test -s "$ROOT/archive/$LAST"
python3 - <<'PY'
import hashlib
import os
import subprocess
from pathlib import Path
from pgrec.cross_pitr import paused_recovery, _backup_start, export_at_pause, verify_at_pause
from pgrec.instance_recovery import _wal_lsn_value

root = Path(os.environ["ROOT"])
base, archive = root/"base", root/"archive"
target = os.environ["TARGET"]
spec = dict(target=2, start=_backup_start(base)[0], stop=_wal_lsn_value(target),
            segment_size=1<<20, hashes={p.name:hashlib.sha256(p.read_bytes()).hexdigest()
                                       for p in archive.iterdir() if p.is_file()})
with paused_recovery(base, root/"work", [archive], spec, target, user="postgres",
                     restore_point="ore_after_two") as result:
    report = export_at_pause(result, "public", "sample", root/"sample.copy",
                             user="postgres", expected_rows=2)
    if (root/"sample.copy").read_bytes() != b"1\n2\n":
        raise RuntimeError("wrong COPY payload")
    if (root/"source.copy").read_bytes() != (root/"sample.copy").read_bytes():
        raise RuntimeError("source and PITR table differ")
    print(report)
    comparison = verify_at_pause(result, {("public", "sample"): root/"source.copy"}, user="postgres")
    if not comparison["consistent"]:
        raise RuntimeError(comparison)
    print(comparison)
    rows = subprocess.check_output(["psql", "-XAt", "-h", result["target_data_directory"],
                                   "-p", str(result["port"]), "-c",
                                   "SELECT id FROM sample ORDER BY id"], text=True)
    if rows.splitlines() != ["1", "2"]:
        raise RuntimeError("unexpected recovered rows: " + rows)
print("ORE_CROSS_TIMELINE_OK", target)
PY
