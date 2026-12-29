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
import shutil
import time

from . import instance_recovery as pg
from .timeline_restore import stage, _history


def _backup_start(base):
    label = (base / "backup_label").read_text(encoding="utf-8")
    match = re.search(r"^START WAL LOCATION: ([0-9a-fA-F]{1,8}/[0-9a-fA-F]{1,8}) "
                      r"\(file ([0-9A-F]{24})\)", label, re.M)
    if not match:
        raise pg.TimelineError("missing backup start WAL identity")
    return pg._wal_lsn_value(match[1]), match[2]


def _prepare(base, work, roots, manifest, lsn, port):
    base, work = Path(base).resolve(strict=True), Path(work).resolve(strict=True)
    if base == work or base in work.parents or work in base.parents:
        raise pg.TimelineError("use a separate work directory")
    if any((base / name).exists() for name in ("standby.signal", "recovery.signal", "postmaster.pid")):
        raise pg.TimelineError("expected offline plain backup")
    if not isinstance(lsn, str) or not re.fullmatch(r"[0-9A-Fa-f]{1,8}/[0-9A-Fa-f]{1,8}", lsn):
        raise pg.TimelineError("invalid record end LSN")
    stop = pg._wal_lsn_value(lsn)
    start, name = _backup_start(base)
    parent = int(name[:8], 16)
    if manifest["start"] != start or manifest["stop"] != stop or stop <= start:
        raise pg.TimelineError("archive bounds must match backup and target")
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
        pg.prepare_recovery_instance(base, target, restore_command=restore, target_lsn=lsn,
                                     target_timeline=timeline, base_timeline=parent,
                                     timeline_history_dir=wal, port=port)
        # Never inherit archive hooks, external data_directory, or streaming
        # settings. Keep only the recovery settings written by our preparer.
        auto = target / "postgresql.auto.conf"
        config = auto.read_text().rsplit("# ORE isolated recovery configuration\n", 1)[1]
        auto.write_text(config + "archive_mode = off\nrecovery_target_inclusive = on\n"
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
                    pg_ctl="pg_ctl", psql="psql", user=None, timeout=300):
    """Yield an exact, paused native replay or fail without a writable handoff."""
    if type(timeout) is not int or not 1 <= timeout <= 3600:
        raise pg.TimelineError("invalid timeout")
    for executable in (pg_ctl, psql):
        if not shutil.which(executable):
            raise pg.TimelineError("missing executable: " + executable)
    target = _prepare(base, work, roots, manifest, lsn, port)
    started = False
    try:
        pg.start_recovery_instance(target, pg_ctl=pg_ctl, timeout=timeout)
        started = True
        deadline = time.monotonic() + timeout
        while True:
            status = pg.inspect_recovery_instance(target, port=port, psql=psql,
                                                  user=user, expected_target_lsn=lsn,
                                                  timeout=min(30, timeout))
            if not status["in_recovery"]:
                raise pg.TimelineError("unexpected exit from archive recovery")
            if status["replay_pause_state"] == "paused":
                if (not status["read_only_handoff_ready"] or
                        pg._wal_lsn_value(status["replay_lsn"]) != pg._wal_lsn_value(lsn)):
                    raise pg.TimelineError("paused at unexpected LSN")
                yield dict(status, requested_timeline=manifest["target"], port=port)
                return
            if time.monotonic() >= deadline:
                raise pg.TimelineError("pause timeout")
            time.sleep(0.25)
    finally:
        if started or (target / "postmaster.pid").is_file():
            pg.stop_recovery_instance(target, pg_ctl=pg_ctl, timeout=timeout)
