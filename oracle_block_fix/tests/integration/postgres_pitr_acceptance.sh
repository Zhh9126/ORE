#!/usr/bin/env bash
set -euo pipefail
PGDATA=/var/lib/postgresql/data
BASE=/tmp/ore-pitr-base
TARGET=/tmp/ore-pitr-target
ARCHIVE=/tmp/ore-wal-archive
mkdir -p "$ARCHIVE"
rm -rf "$BASE" "$TARGET"
mkdir -p "$BASE"
chmod 700 "$BASE"

psql -X -v ON_ERROR_STOP=1 -h /var/run/postgresql -U postgres -d postgres <<'SQL'
CREATE TABLE IF NOT EXISTS ore_pitr_acceptance(id integer PRIMARY KEY, note text NOT NULL);
TRUNCATE ore_pitr_acceptance;
INSERT INTO ore_pitr_acceptance VALUES (1, 'before-target');
CHECKPOINT;
SQL

pg_basebackup -h 127.0.0.1 -U postgres -D "$BASE" -Fp -Xs -P
TARGET_LSN=$(psql -X -A -t -h /var/run/postgresql -U postgres -d postgres -c "SELECT pg_create_restore_point('ore_pitr_acceptance_target')::text")
TARGET_WAL_FILE=$(psql -X -A -t -h /var/run/postgresql -U postgres -d postgres -c "SELECT pg_walfile_name('$TARGET_LSN'::pg_lsn)")
test -n "$TARGET_LSN"
test -n "$TARGET_WAL_FILE"
psql -X -v ON_ERROR_STOP=1 -h /var/run/postgresql -U postgres -d postgres <<'SQL'
INSERT INTO ore_pitr_acceptance VALUES (2, 'after-target-must-not-appear');
SELECT pg_switch_wal();
SQL

for attempt in $(seq 1 60); do
  archived=$(psql -X -A -t -h /var/run/postgresql -U postgres -d postgres -c "SELECT archived_count FROM pg_stat_archiver")
  if [ -f "$ARCHIVE/$TARGET_WAL_FILE" ]; then
    break
  fi
  sleep 1
done
test -f "$ARCHIVE/$TARGET_WAL_FILE"

cp -a "$BASE" "$TARGET"
touch "$TARGET/recovery.signal"
cat >> "$TARGET/postgresql.auto.conf" <<EOF
restore_command = 'cp $ARCHIVE/%f %p'
recovery_target_name = 'ore_pitr_acceptance_target'
recovery_target_action = 'pause'
recovery_target_timeline = 'latest'
port = 55433
unix_socket_directories = '$TARGET'
listen_addresses = ''
EOF
chmod 700 "$TARGET"
pg_ctl -D "$PGDATA" -m fast -w stop

export PYTHONPATH=/tmp/ore-src
python3 - <<PY
from pgrec.instance_recovery import (
    start_recovery_instance, inspect_recovery_instance,
    promote_recovery_instance, stop_recovery_instance,
)
target = "$TARGET"
target_lsn = "$TARGET_LSN"
started = start_recovery_instance(target, timeout=180)
assert started["server_started"], started
status = inspect_recovery_instance(
    target, port=55433, expected_target_lsn=target_lsn, timeout=60)
assert status["in_recovery"], status
assert status["target_lsn_reached"] is True, status
assert status["read_only_handoff_ready"] is True, status
promoted = promote_recovery_instance(
    target, port=55433, expected_target_lsn=target_lsn, timeout=120)
assert promoted["promoted"] and not promoted["in_recovery"], promoted
check = __import__("subprocess").check_output(
    ["psql", "-X", "-A", "-t", "-h", target, "-p", "55433",
     "-U", "postgres", "-d", "postgres", "-c",
     "SELECT count(*) FROM ore_pitr_acceptance"], text=True).strip()
assert check == "1", "PITR target data mismatch: " + check
stopped = stop_recovery_instance(target, timeout=60)
assert stopped["server_stopped"], stopped
print("ORE_PG_PITR_ACCEPTANCE_OK target_lsn=" + target_lsn)
PY
