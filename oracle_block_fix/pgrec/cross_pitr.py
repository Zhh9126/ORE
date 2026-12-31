"""Run isolated PostgreSQL 12+ archive replay from a trusted plain base backup.

Use paused_recovery as a context manager. The yielded instance is available
only until context exit. Supply timeline_restore.stage manifest arguments
and the exact end LSN of the desired WAL record, not its start address.
Requires a private work directory, matching binaries and no tablespaces.
"""
from contextlib import contextmanager
import os
from pathlib import Path
import re
import shlex
import subprocess
import json
import tempfile
import shutil
import time

from . import instance_recovery as pg
from .timeline_restore import stage, _history


def _standby_settings(base):
    """Copy only hot-standby capacity minima recorded in the backup control file."""
    tool = shutil.which("pg_controldata")
    if not tool:
        return ""
    result = subprocess.run([tool, str(base)], env=dict(os.environ, LC_ALL="C"),
                            capture_output=True, text=True, timeout=15)
    if result.returncode or result.stderr.strip():
        raise pg.TimelineError("cannot verify backup control settings")
    lines = []
    for key, minimum in (("max_connections", 100), ("max_worker_processes", 8),
                         ("max_wal_senders", 10), ("max_prepared_transactions", 0),
                         ("max_locks_per_transaction", 64)):
        # pg_controldata prints abbreviated control-file field names.
        label = key.replace("transaction", "xact")
        match = re.search(r"^(?:" + label + "|" + key + ")" + r" setting:[ \t]+([0-9]+)[ \t]*$", result.stdout, re.M)
        if match and int(match[1]) > minimum:
            lines.append(f"{key} = {int(match[1])}\n")
    return "".join(lines)


def _backup_start(base):
    label = (base / "backup_label").read_text(encoding="utf-8")
    match = re.search(r"^START WAL LOCATION: ([0-9a-fA-F]{1,8}/[0-9a-fA-F]{1,8}) "
                      r"\(file ([0-9A-F]{24})\)", label, re.M)
    if not match:
        raise pg.TimelineError("missing backup start WAL identity")
    return pg._wal_lsn_value(match[1]), match[2]


def _prepare(base, work, roots, manifest, lsn, port, restore_point=None):
    base, work = Path(base).resolve(strict=True), Path(work).resolve(strict=True)
    if base == work or base in work.parents or work in base.parents:
        raise pg.TimelineError("use a separate work directory")
    if any((base / name).exists() for name in ("standby.signal", "recovery.signal", "postmaster.pid")):
        raise pg.TimelineError("expected offline plain backup")
    if not isinstance(lsn, str) or not re.fullmatch(r"[0-9A-Fa-f]{1,8}/[0-9A-Fa-f]{1,8}", lsn):
        raise pg.TimelineError("invalid record end LSN")
    if restore_point is not None and (not isinstance(restore_point, str)
            or not re.fullmatch(r"[A-Za-z0-9_.-]{1,63}", restore_point)):
        raise pg.TimelineError("invalid restore point")
    stop = pg._wal_lsn_value(lsn)
    start, name = _backup_start(base)
    parent = int(name[:8], 16)
    if manifest["start"] != start or manifest["stop"] != stop or stop <= start:
        raise pg.TimelineError("archive bounds must match backup and target")
    capacity = _standby_settings(base)
    wal = stage(roots, work, **manifest)
    run = wal.parent
    target = run / "data"
    try:
        timeline = manifest["target"]
        ancestry = _history((wal / ("%08X.history" % timeline)).read_bytes(), timeline)
        lower = 0
        for ancestor, upper in ancestry:
            if lower <= start < upper:
                break
            lower = upper
        if ancestor != parent or not lower <= start < upper or not (wal / name).is_file():
            raise pg.TimelineError("backup not on selected ancestry at start LSN")
        if len(os.fsencode(target)) > 85 or any(c in str(target) for c in "%,\n\r"):
            raise pg.TimelineError("unsupported PostgreSQL socket or archive path")
        restore = 'cp ' + shlex.quote(str(wal)) + '/"%f" "%p"'
        pg.prepare_recovery_instance(base, target, restore_command=restore,
                                     target_name=restore_point,
                                     target_lsn=None if restore_point else lsn,
                                     target_timeline=timeline, base_timeline=parent,
                                     timeline_history_dir=wal, port=port)
        # Never inherit archive hooks, external data_directory, or streaming
        # settings. Keep only the recovery settings written by our preparer.
        auto = target / "postgresql.auto.conf"
        config = auto.read_text().rsplit("# ORE isolated recovery configuration\n", 1)[1]
        auto.write_text(config + capacity + "archive_mode = off\nrecovery_target_inclusive = on\n"
                        "unix_socket_permissions = 0700\n", encoding="utf-8")
        (target / "postgresql.conf").write_text("", encoding="utf-8")
        # Only the verified archive may supply replay bytes.
        local = target / "pg_wal"
        if local.exists():
            local.rename(run / "backup_wal")
        (local / "archive_status").mkdir(parents=True, mode=0o700)
        local.chmod(0o700)
        target.chmod(0o700)
        return target
    except BaseException:
        shutil.rmtree(run)
        raise


@contextmanager
def paused_recovery(base, work, roots, manifest, lsn, *, port=55432,
                    pg_ctl="pg_ctl", psql="psql", user=None, timeout=300, restore_point=None,
                    max_restarts=0):
    """Yield an exact, paused native replay or fail without a writable handoff."""
    if type(timeout) is not int or not 1 <= timeout <= 3600:
        raise pg.TimelineError("invalid timeout")
    if type(max_restarts) is not int or not 0 <= max_restarts <= 3:
        raise pg.TimelineError("invalid restart budget")
    for executable in (pg_ctl, psql):
        if not shutil.which(executable):
            raise pg.TimelineError("missing executable: " + executable)
    target = _prepare(base, work, roots, manifest, lsn, port, restore_point)
    with _replay(target, manifest, lsn, port, pg_ctl, psql, user, timeout,
                 restore_point, max_restarts, start=True) as result:
        yield result


@contextmanager
def _replay(target, manifest, lsn, port, pg_ctl, psql, user, timeout,
            restore_point, max_restarts, *, start):
    restarts = 0
    deadline = time.monotonic() + timeout
    try:
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise pg.TimelineError("pause timeout")
            try:
                if start:
                    pg.start_recovery_instance(target, pg_ctl=pg_ctl,
                                               timeout=max(1, int(remaining)))
                    start = False
                status = pg.inspect_recovery_instance(
                    target, port=port, psql=psql, user=user, expected_target_lsn=lsn,
                    timeout=max(1, min(30, int(remaining))))
            except pg.TimelineError:
                # Only restart this invocation's offline recovery copy. Never
                # remove a PID file or restart a promoted or live postmaster.
                if (restarts >= max_restarts or (target/"postmaster.pid").exists()
                        or not (target/"recovery.signal").is_file()
                        or (target/"standby.signal").exists()
                        or subprocess.run([pg_ctl, "-D", str(target), "status"],
                                          capture_output=True, timeout=5).returncode != 3):
                    raise
                restarts += 1
                start = True
                continue
            if not status["in_recovery"]:
                raise pg.TimelineError("unexpected exit from archive recovery")
            if status["replay_pause_state"] == "paused":
                if (not status["read_only_handoff_ready"] or
                        pg._wal_lsn_value(status["replay_lsn"]) != pg._wal_lsn_value(lsn)):
                    raise pg.TimelineError("paused at unexpected LSN")
                yield dict(status, requested_timeline=manifest["target"], port=port,
                           restore_point=restore_point, native_restarts=restarts)
                return
            if time.monotonic() >= deadline:
                raise pg.TimelineError("pause timeout")
            time.sleep(0.25)
    finally:
        if (target / "postmaster.pid").is_file():
            pg.stop_recovery_instance(target, pg_ctl=pg_ctl, timeout=timeout)


def export_at_pause(status, schema, table, output, *, database="postgres",
                    user=None, psql="psql", timeout=300, expected_rows=None):
    """COPY one ordinary table while inside paused_recovery. Output is COPY text."""
    import hashlib
    import subprocess
    import tempfile

    def name(value):
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,62}", value):
            raise ValueError("simple PostgreSQL identifiers required")
        return '"' + value + '"'

    relation = name(schema) + "." + name(table)
    name(database)
    target = status["target_data_directory"]
    port = status["port"]
    lsn = status["replay_lsn"]
    if not status["in_recovery"] or status["replay_pause_state"] != "paused":
        raise pg.TimelineError("not a paused recovery")
    pg._wal_lsn_value(lsn)
    command = [psql, "-Xqw", "-v", "ON_ERROR_STOP=1", "-h", target,
               "-p", str(port), "-d", database]
    if user:
        command.extend(["-U", user])
    command.extend(["-c", "COPY (SELECT * FROM ONLY " + relation +
                    " ORDER BY ctid) TO STDOUT WITH (FORMAT text, ENCODING 'UTF8')"])
    env = {k: v for k, v in os.environ.items() if not k.startswith("PG")}
    env["PGOPTIONS"] = "-c default_transaction_read_only=on -c DateStyle=ISO -c TimeZone=UTC"
    with tempfile.TemporaryDirectory(dir=Path(output).parent) as tmp:
        staged = Path(tmp)/"rows"
        with staged.open("wb") as stream:
            subprocess.run(command, stdout=stream, stderr=subprocess.PIPE, env=env,
                           timeout=timeout, check=True)
        state = pg.inspect_recovery_instance(target, port=port, psql=psql, database=database,
                                             user=user, timeout=timeout, expected_target_lsn=lsn)
        if (not state["in_recovery"] or state["replay_pause_state"] != "paused"
                or state["replay_lsn"] != lsn):
            raise pg.TimelineError("recovery moved during COPY")
        digest = hashlib.sha256()
        count = 0
        with staged.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1 << 20), b""):
                count += chunk.count(b"\n")
                digest.update(chunk)
        if expected_rows is not None and count != expected_rows:
            raise pg.TimelineError("recovered row count mismatch")
        result = dict(rows=count, sha256=digest.hexdigest(), replay_lsn=lsn,
                      requested_timeline=status["requested_timeline"], relation=relation)
        os.link(staged, output)
        return result


def verify_at_pause(status, tables, *, report_path=None, expected_digests=None, **connection):
    """Compare {(schema, table): reference COPY path} at one paused LSN.

    References must use the same UTF8 COPY text format and session settings as
    export_at_pause. Compare complete rows including duplicate multiplicity,
    independent of physical order. Only counts and digests leave the workspace.
    """
    from contextlib import closing
    import hashlib
    import sqlite3
    import tempfile

    if not isinstance(tables, dict) or not tables:
        raise ValueError("at least one reference table required")
    reports = []
    for (schema, table), reference in tables.items():
        with tempfile.TemporaryDirectory() as tmp:
            recovered = Path(tmp)/"recovered"
            report = export_at_pause(status, schema, table, recovered, **connection)
            digest = hashlib.sha256()
            with closing(sqlite3.connect(Path(tmp)/"rows.db")) as db:
                db.execute("CREATE TABLE counts(row BLOB PRIMARY KEY, delta INTEGER) WITHOUT ROWID")
                for path, step in ((Path(reference), 1), (recovered, -1)):
                    with path.open("rb") as stream:
                        for row in stream:
                            if not row.endswith(b"\n"):
                                raise ValueError("incomplete COPY row")
                            if step == 1:
                                digest.update(row)
                            db.execute("INSERT INTO counts VALUES (?, ?) ON CONFLICT(row) "
                                       "DO UPDATE SET delta=delta+excluded.delta", (row, step))
                missing, extra = db.execute(
                    "SELECT coalesce(sum(max(delta,0)),0), coalesce(sum(max(-delta,0)),0) "
                    "FROM counts").fetchone()
            if expected_digests is not None and digest.hexdigest() != expected_digests[str(reference)]:
                raise ValueError("reference changed during verification")
            report.update(reference_sha256=digest.hexdigest(),
                          reference_rows=report["rows"] + missing - extra,
                          missing=missing, extra=extra, matched=report["rows"] - extra,
                          consistent=missing == extra == 0)
            reports.append(report)
    result = dict(consistent=all(r["consistent"] for r in reports),
                  replay_lsn=status["replay_lsn"], tables=reports,
                  controller_attempt=status.get("controller_attempt", 1),
                  timeline=status["requested_timeline"],
                  native_restarts=status.get("native_restarts", 0),
                  database=connection.get("database", "postgres"),
                  restore_point=status.get("restore_point"),
                  totals={key: sum(r[key] for r in reports) for key in
                          ("reference_rows", "rows", "matched", "missing", "extra")})
    if report_path is not None:
        dest = Path(report_path)
        with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
            staged = Path(tmp)/"report"
            with staged.open("x", encoding="utf8") as stream:
                json.dump(result, stream, sort_keys=True, indent=2)
                stream.flush()
                os.fsync(stream.fileno())
            os.link(staged, dest)
    return result
