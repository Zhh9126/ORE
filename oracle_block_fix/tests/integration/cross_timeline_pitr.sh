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
    if [[ $? != 0 ]]; then tail -n 15 "$ROOT"/*.log "$ROOT"/work/*/data/*.log 2>/dev/null || true; fi
    for dir in "$ROOT"/work/*/data "$ROOT"/job/*/data "$ROOT/child" "$ROOT/source"; do
        if [[ -f "$dir/postmaster.pid" ]]; then
            pg_ctl -D "$dir" -m fast -w stop || return 1
        fi
    done
    rm -rf -- "$ROOT"
}
trap cleanup EXIT
mkdir "$ROOT/archive" "$ROOT/work"
host=''
sock="$ROOT"
auth=(-A trust)
if [[ ${ORE_TEST_LOOPBACK:-0} == 1 ]]; then
    umask 077
    host=127.0.0.1
    sock=''
    export PGHOST="$host" HOME="$ROOT"
    python3 -c 'import secrets; print(secrets.token_hex(24))' > "$ROOT/password"
    echo "127.0.0.1:*:*:postgres:$(cat "$ROOT/password")" > "$HOME/.pgpass"
    auth=(-A scram-sha-256 --pwfile="$ROOT/password")
    # Use real binaries over authenticated loopback in socket-restricted runners.
    export REAL_CTL="$(command -v pg_ctl)" REAL_SQL="$(command -v psql)"
    mkdir "$ROOT/bin"
    cat > "$ROOT/bin/pg_ctl" <<'CTL'
#!/usr/bin/env bash
for arg in "$@"; do
    if [[ "$arg" == start ]]; then
        exec "$REAL_CTL" "$@" -o "-c listen_addresses=127.0.0.1 -c unix_socket_directories=''"
    fi
done
exec "$REAL_CTL" "$@"
CTL
    cat > "$ROOT/bin/psql" <<'SQL'
#!/usr/bin/env bash
if [[ -f "$ROOT/interrupt" && "$*" == *pg_get_wal_replay_pause_state* ]]; then
    for dir in "$ROOT"/work/*/data; do
        [[ -f "$dir/recovery.signal" && -f "$dir/postmaster.pid" ]] || exit 2
        "$REAL_SQL" -h 127.0.0.1 -p 55432 -U postgres -XAtc 'SELECT pg_last_wal_replay_lsn(), pg_get_wal_replay_pause_state()' > "$ROOT/before" || exit 2
        mv "$ROOT/interrupt" "$ROOT/interrupted"
        "$REAL_CTL" -D "$dir" -m immediate -w stop || exit 2
        exit 1
    done
fi
args=("$@")
for i in "${!args[@]}"; do
    if [[ ${args[i]} == -h ]]; then args[i+1]=127.0.0.1; fi
done
exec "$REAL_SQL" "${args[@]}"
SQL
    chmod 700 "$ROOT/bin/"*
fi
initdb -D "$ROOT/source" -U postgres "${auth[@]}" --no-locale --wal-segsize=1
cat >>"$ROOT/source/postgresql.conf" <<EOF
listen_addresses = '$host'
unix_socket_directories = '$sock'
port = 55436
max_connections = 125
max_prepared_transactions = 4
max_locks_per_transaction = 128
archive_mode = on
archive_command = 'test ! -f $ROOT/archive/%f && cp %p $ROOT/archive/%f'
EOF
sql() { psql -XAt -v ON_ERROR_STOP=1 -c "$1"; }
pg_ctl -D "$ROOT/source" -l "$ROOT/source.log" -w start
sql 'CREATE TABLE sample(id int primary key); INSERT INTO sample VALUES (1)'
pg_basebackup -h "$PGHOST" -p 55436 -U postgres -D "$ROOT/base" -X none -c fast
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
sql "CREATE TABLE bulk AS SELECT i, CASE WHEN i%7<>0 THEN md5(i::text) END AS payload FROM generate_series(1,1000000) i"
sql 'COPY bulk TO STDOUT' > "$ROOT/bulk.copy"
TARGET=$(sql "SELECT pg_create_restore_point('ore_after_two')")
export TARGET
LAST=$(sql "SELECT pg_walfile_name('$TARGET'::pg_lsn)")
export LAST
[[ $LAST == 00000002* ]]
sql 'INSERT INTO sample VALUES (3)'
sql 'SELECT pg_switch_wal()'
pg_ctl -D "$ROOT/child" -m fast -w stop
test -s "$ROOT/archive/$LAST"
export PATH="$ROOT/bin:$PATH"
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
# Interrupt staging at the target segment, then make the already staged
# ancestor unavailable. The retry must revalidate and use its checkpoint.
from pgrec.timeline_restore import stage
spec["resume"] = True
last = archive / os.environ["LAST"]
first = archive / _backup_start(base)[1]
last.rename(root/"held")
try:
    stage([archive], root/"work", **spec)
except ValueError as exc:
    if str(exc) != "no verified copy of " + last.name:
        raise
else:
    raise RuntimeError("missing target WAL accepted")
(root/"held").rename(last)
first.rename(root/"ancestor")
print("ORE_RESUME", first.name, last.name)
if os.getenv("ORE_TEST_CONTROLLER") == "1":
    import json, sys, time
    # Start a separate job with the complete source archive.
    (root/"ancestor").rename(first)
    job = root/"job"
    config = dict(base=str(base), roots=[str(archive)], manifest=spec, lsn=target,
                  user="postgres", restore_point="ore_after_two",
                  tables=[["public","sample",str(root/"source.copy")],
                          ["public","bulk",str(root/"bulk.copy")]])
    (root/"spec.json").write_text(json.dumps(config))
    command = [sys.executable, "-m", "pgrec.pitr_job"]
    proc = subprocess.Popen(command+["run", str(job), str(root/"spec.json")])
    try:
        for _ in range(1200):
            if proc.poll() is not None:
                raise RuntimeError("controller exited before interruption")
            if list(job.glob("*/data/postmaster.pid")):
                check = subprocess.run(["psql","-XAt","-h",str(next(job.glob("*/data"))),
                                        "-p","55432","-c","SELECT pg_last_wal_replay_lsn(), pg_get_wal_replay_pause_state()"],
                                       capture_output=True, text=True)
                if check.stdout.strip().endswith("|not paused"):
                    print("ORE_CONTROLLER_KILL", check.stdout.strip(), flush=True)
                    break
            time.sleep(.05)
        else:
            raise RuntimeError("no active replay")
    finally:
        proc.kill()
        proc.wait()
    subprocess.run(command+["resume", str(job)], check=True)
    report = json.loads((job/"report.json").read_text())
    if report["controller_attempt"] != 2 or report["totals"]["matched"] != 1000002 or report["replay_lsn"] != target:
        raise RuntimeError(report)
    print("ORE_CONTROLLER_OK", target, report["totals"])
    sys.exit(0)
interrupt = os.getenv("ORE_TEST_INTERRUPT") == "1"
if interrupt:
    (root/"interrupt").touch()
with paused_recovery(base, root/"work", [archive], spec, target, user="postgres",
                     max_restarts=1, restore_point="ore_after_two") as result:
    report = export_at_pause(result, "public", "sample", root/"sample.copy",
                             user="postgres", expected_rows=2)
    if (root/"sample.copy").read_bytes() != b"1\n2\n":
        raise RuntimeError("wrong COPY payload")
    if (root/"source.copy").read_bytes() != (root/"sample.copy").read_bytes():
        raise RuntimeError("source and PITR table differ")
    print(report)
    import json
    comparison = verify_at_pause(result, {("public", "sample"): root/"source.copy",
                                          ("public", "bulk"): root/"bulk.copy"},
                                 user="postgres", report_path=root/"report.json")
    if json.loads((root/"report.json").read_text()) != comparison or comparison["totals"]["matched"] != 1000002:
        raise RuntimeError("incorrect report")
    if interrupt:
        before = (root/"before").read_text().strip()
        print("ORE_INTERRUPT", before)
        if result["native_restarts"] != 1 or not before.endswith("|not paused"):
            raise RuntimeError("missing replay interruption")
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
