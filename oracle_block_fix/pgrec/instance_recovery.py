"""PostgreSQL timeline history validation and isolated native WAL replay.

This module delegates WAL redo to the PostgreSQL server itself. It prepares a
separate copy of a physical base backup and never edits the source backup or
promotes a primary/standby. A restored instance can be inspected while paused
at a recovery target and handed to an application as a separate endpoint.
"""
import os
import re
import shutil
import subprocess
from pathlib import Path


_LSN = re.compile(r"^[0-9A-Fa-f]+/[0-9A-Fa-f]+$")
_HISTORY_NAME = re.compile(r"^[0-9A-Fa-f]{8}\.history$")


class TimelineError(ValueError):
    pass


def parse_timeline_history(content, *, target_timeline=None):
    """Parse PostgreSQL .history rows and reject malformed ancestry."""
    if isinstance(content, bytes):
        try:
            content = content.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise TimelineError("timeline history is not UTF-8") from exc
    if not isinstance(content, str):
        raise TimelineError("timeline history must be text or bytes")
    rows = []
    previous_lsn = -1
    previous_parent = 0
    seen = set()
    for line_number, line in enumerate(content.splitlines(), 1):
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        fields = stripped.split(None, 2)
        if len(fields) < 2:
            raise TimelineError("malformed timeline history line %d" % line_number)
        try:
            if not _LSN.fullmatch(fields[1]):
                raise ValueError("invalid LSN notation")
            parent = int(fields[0], 10)
            hi, lo = fields[1].split("/", 1)
            switch_lsn = (int(hi, 16) << 32) | int(lo, 16)
        except (ValueError, TypeError) as exc:
            raise TimelineError("invalid timeline ancestry on line %d" % line_number) from exc
        if target_timeline is not None and parent >= target_timeline:
            raise TimelineError("parent timeline must precede target timeline")
        if parent <= previous_parent or parent in seen:
            raise TimelineError("invalid, out-of-order or repeated parent timeline on line %d" % line_number)
        if switch_lsn < 0:
            raise TimelineError("negative timeline switch LSN")
        if switch_lsn < previous_lsn:
            raise TimelineError("timeline switchpoints are not monotonic")
        seen.add(parent)
        previous_parent = parent
        previous_lsn = switch_lsn
        rows.append({"parent_timeline": parent, "switch_lsn": fields[1],
                     "reason": fields[2] if len(fields) == 3 else ""})
    if not rows:
        raise TimelineError("timeline history has no ancestry entries")
    return {"format": "postgres-timeline-history-v1",
            "target_timeline": target_timeline, "ancestry": rows,
            "parent_timeline": rows[-1]["parent_timeline"],
            "switch_lsn": rows[-1]["switch_lsn"]}


def validate_timeline_history_file(path, *, target_timeline=None):
    name = Path(path).name
    if not _HISTORY_NAME.fullmatch(name):
        raise TimelineError("timeline history filename must be eight hex digits plus .history")
    file_timeline = int(name[:8], 16)
    if file_timeline <= 1 or (target_timeline is not None and file_timeline != target_timeline):
        raise TimelineError("timeline history filename does not match requested target")
    result = parse_timeline_history(Path(path).read_bytes(), target_timeline=file_timeline)
    result["history_file"] = str(path)
    result["target_timeline"] = file_timeline
    return result


def validate_timeline_history_chain(history_dir, *, target_timeline, base_timeline):
    """Validate every .history link between a base and target timeline."""
    if (isinstance(target_timeline, bool) or isinstance(base_timeline, bool) or
            not isinstance(target_timeline, int) or not isinstance(base_timeline, int) or
            base_timeline <= 0 or target_timeline < base_timeline):
        raise TimelineError("invalid base/target timeline range")
    if target_timeline == base_timeline:
        return {"base_timeline": base_timeline, "target_timeline": target_timeline,
                "history_chain": [], "validated": True}
    directory = Path(history_dir)
    current = target_timeline
    chain = []
    while current > base_timeline:
        path = directory / ("%08X.history" % current)
        history = validate_timeline_history_file(path, target_timeline=current)
        chain.append(history)
        parent = history["parent_timeline"]
        if parent < base_timeline:
            raise TimelineError("base timeline is not an ancestor of target timeline")
        if parent > 1:
            parent_path = directory / ("%08X.history" % parent)
            parent_history = validate_timeline_history_file(parent_path, target_timeline=parent)
            if parent_history["ancestry"] != history["ancestry"][:-1]:
                raise TimelineError("timeline history ancestry prefix mismatch")
        current = parent
    if current != base_timeline:
        raise TimelineError("base timeline is not in target ancestry")
    return {"base_timeline": base_timeline, "target_timeline": target_timeline,
            "history_chain": chain, "validated": True}

def _quote_conf(value):
    if not isinstance(value, str) or not value or "\x00" in value or "\n" in value or "\r" in value:
        raise TimelineError("PostgreSQL configuration value must be a non-empty single line")
    return "'" + value.replace("\\", "\\\\").replace("'", "\\'") + "'"


def _postgres_major_version(data_dir):
    version_file = Path(data_dir) / "PG_VERSION"
    if not version_file.is_file():
        raise TimelineError("base backup is missing PG_VERSION")
    version = version_file.read_text(encoding="ascii").strip()
    if not re.fullmatch(r"\d+(?:\.\d+)?", version):
        raise TimelineError("invalid PG_VERSION file")
    return int(version.split(".", 1)[0])


def prepare_recovery_instance(base_backup, target_dir, *, restore_command,
                              target_time=None, target_lsn=None, target_name=None,
                              target_timeline="latest", port=55432,
                              target_action="pause", timeline_history_dir=None,
                              base_timeline=None):
    """Clone a base backup and configure PostgreSQL-native WAL redo.

    Only recovery_target_action=pause or shutdown is accepted; promotion is
    deliberately not part of this file-recovery workflow.
    """
    source = Path(base_backup).resolve()
    target = Path(target_dir).resolve()
    if not (source / "PG_VERSION").is_file() or not (source / "global" / "pg_control").is_file():
        raise TimelineError("source must be a PostgreSQL physical base backup")
    if _postgres_major_version(source) < 12:
        raise TimelineError("recovery.signal requires PostgreSQL 12 or later")
    if source == target or source in target.parents or target in source.parents:
        raise TimelineError("source and target data directories must be separate")
    if target.exists():
        raise TimelineError("recovery target already exists; refusing overwrite")
    if any(path.is_symlink() for path in source.rglob("*")):
        raise TimelineError("base backup contains symlinks; clone tablespaces/pg_wal explicitly before recovery")
    if isinstance(port, bool) or not isinstance(port, int) or not 1024 <= port <= 65535:
        raise TimelineError("recovery port must be between 1024 and 65535")
    if target_action not in ("pause", "shutdown"):
        raise TimelineError("only pause or shutdown recovery target actions are supported")
    if sum(bool(x) for x in (target_time, target_lsn, target_name)) != 1:
        raise TimelineError("exactly one recovery target time, LSN or name is required")
    if target_lsn and not _LSN.fullmatch(target_lsn):
        raise TimelineError("recovery target LSN must use X/Y notation")
    if target_name and not re.fullmatch(r"[A-Za-z0-9_.-]{1,63}", target_name):
        raise TimelineError("invalid recovery target name")
    if target_timeline != "latest" and target_timeline != "current":
        if isinstance(target_timeline, bool) or not str(target_timeline).isdigit() or int(target_timeline) <= 0:
            raise TimelineError("invalid recovery target timeline")
        target_timeline = str(int(target_timeline))
    _quote_conf(restore_command)
    timeline_validation = None
    if timeline_history_dir is not None:
        if not str(target_timeline).isdigit() or base_timeline is None:
            raise TimelineError("numeric target_timeline and base_timeline are required with history directory")
        timeline_validation = validate_timeline_history_chain(
            timeline_history_dir, target_timeline=int(target_timeline),
            base_timeline=base_timeline)
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(source, target, symlinks=True)
    try:
        settings = [
            "restore_command = %s" % _quote_conf(restore_command),
            "recovery_target_timeline = %s" % _quote_conf(str(target_timeline)),
            "recovery_target_action = %s" % _quote_conf(target_action),
            "hot_standby = on",
            "listen_addresses = ''",
            "port = %d" % port,
            "unix_socket_directories = %s" % _quote_conf(str(target)),
        ]
        if target_time:
            settings.append("recovery_target_time = %s" % _quote_conf(target_time))
        if target_lsn:
            settings.append("recovery_target_lsn = %s" % _quote_conf(target_lsn))
        if target_name:
            settings.append("recovery_target_name = %s" % _quote_conf(target_name))
        auto_conf = target / "postgresql.auto.conf"
        with auto_conf.open("a", encoding="utf-8") as stream:
            stream.write("\n# ORE isolated recovery configuration\n")
            stream.write("\n".join(settings) + "\n")
            stream.flush()
            os.fsync(stream.fileno())
        signal = target / "recovery.signal"
        with signal.open("x", encoding="ascii") as stream:
            stream.flush()
            os.fsync(stream.fileno())
    except Exception:
        shutil.rmtree(target, ignore_errors=True)
        raise
    return {"format": "ore-postgres-native-recovery-v1",
            "source_backup": str(source), "target_data_directory": str(target),
            "port": port, "target_timeline": str(target_timeline),
            "target_action": target_action, "replay_engine": "postgresql-native",
            "timeline_validation": timeline_validation,
            "recovery_signal": str(target / "recovery.signal"),
            "promoted": False, "source_modified": False,
            "next_step": "Start this isolated data directory with the matching PostgreSQL major version."}



def _ensure_pg_ctl_matches(target, executable):
    version_file = target / "PG_VERSION"
    if not version_file.is_file():
        raise TimelineError("recovery target is missing PG_VERSION")
    expected = version_file.read_text(encoding="ascii").strip()
    expected_major = int(expected.split(".", 1)[0])
    if expected_major < 12:
        raise TimelineError("native recovery.signal workflow requires PostgreSQL 12 or later")
    completed = subprocess.run([executable, "--version"], capture_output=True,
                               text=True, timeout=30, check=False)
    if completed.returncode != 0:
        raise TimelineError("cannot query pg_ctl version")
    match = re.search(r"PostgreSQL\)\s+(\d+)(?:\.(\d+))?",
                      completed.stdout + " " + completed.stderr)
    if not match:
        raise TimelineError("cannot parse pg_ctl version output")
    actual = match.group(1) + ("." + match.group(2) if match.group(1) == "9" and match.group(2) else "")
    expected_major_text = expected if expected.startswith("9.") else expected.split(".", 1)[0]
    if actual != expected_major_text:
        raise TimelineError("pg_ctl major version does not match the base backup PG_VERSION")


def start_recovery_instance(target_dir, *, pg_ctl="pg_ctl", timeout=300):
    """Start an isolated recovery copy; PostgreSQL performs native WAL redo."""
    target = Path(target_dir).resolve()
    if not (target / "recovery.signal").is_file():
        raise TimelineError("target is not a prepared PostgreSQL recovery instance")
    if isinstance(timeout, bool) or not isinstance(timeout, int) or not 1 <= timeout <= 86400:
        raise TimelineError("startup timeout must be between 1 and 86400 seconds")
    executable = shutil.which(pg_ctl) if os.path.sep not in pg_ctl else pg_ctl
    if not executable or not os.path.isfile(executable):
        raise TimelineError("pg_ctl executable was not found")
    _ensure_pg_ctl_matches(target, executable)
    log = target / "ore-recovery.log"
    command = [executable, "-D", str(target), "-l", str(log),
               "-w", "-t", str(timeout), "start"]
    completed = subprocess.run(command, capture_output=True, text=True,
                               timeout=timeout + 10, check=False)
    if completed.returncode != 0:
        raise TimelineError("PostgreSQL native recovery startup failed: " +
                            (completed.stderr or completed.stdout or "pg_ctl returned non-zero"))
    status = subprocess.run([executable, "-D", str(target), "status"],
                            capture_output=True, text=True, timeout=30, check=False)
    if status.returncode != 0:
        raise TimelineError("pg_ctl start returned success but instance status is not running")
    return {"target_data_directory": str(target), "server_started": True,
            "wal_replay_engine": "postgresql-native", "promoted": False,
            "log_file": str(log), "pg_ctl_output": completed.stdout.strip(),
            "status": status.stdout.strip(),
            "application_handoff": "Use the isolated socket directory and configured port only after checking pg_is_in_recovery() and recovery_target_action."}


def _wal_lsn_value(value):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9A-Fa-f]+/[0-9A-Fa-f]+", value):
        raise TimelineError("invalid PostgreSQL WAL LSN")
    high, low = value.split("/", 1)
    return (int(high, 16) << 32) | int(low, 16)


def inspect_recovery_instance(target_dir, *, port=55432, psql="psql", database="postgres",
                              user=None, timeout=30, expected_target_lsn=None):
    """Query replay state over the isolated Unix socket without changing recovery."""
    target = Path(target_dir).resolve()
    if not (target / "ore-recovery.log").is_file():
        raise TimelineError("target does not look like a started ORE recovery instance")
    if isinstance(port, bool) or not isinstance(port, int) or not 1024 <= port <= 65535:
        raise TimelineError("inspection port must be between 1024 and 65535")
    if isinstance(timeout, bool) or not isinstance(timeout, int) or not 1 <= timeout <= 3600:
        raise TimelineError("inspection timeout must be between 1 and 3600 seconds")
    if expected_target_lsn is not None:
        _wal_lsn_value(expected_target_lsn)
    major_version = _postgres_major_version(target)
    if major_version < 12:
        raise TimelineError("native recovery inspection requires PostgreSQL 12 or later")
    executable = shutil.which(psql) if os.path.sep not in psql else psql
    if not executable or not os.path.isfile(executable):
        raise TimelineError("psql executable was not found")
    if major_version >= 14:
        query = "SELECT pg_is_in_recovery()::text || '|' || COALESCE(pg_last_wal_replay_lsn()::text, '') || '|' || CASE WHEN pg_is_in_recovery() THEN pg_get_wal_replay_pause_state() ELSE 'not in recovery' END"
    else:
        query = "SELECT pg_is_in_recovery()::text || '|' || COALESCE(pg_last_wal_replay_lsn()::text, '') || '|' || pg_is_wal_replay_paused()::text"
    command = [executable, "-X", "-A", "-t", "-F", "|", "-h", str(target),
               "-p", str(port), "-d", database, "-c", query]
    if user:
        command.extend(["-U", user])
    completed = subprocess.run(command, capture_output=True, text=True,
                               timeout=timeout, check=False)
    if completed.returncode != 0:
        raise TimelineError("cannot inspect PostgreSQL recovery instance: " +
                            (completed.stderr or completed.stdout or "psql returned non-zero"))
    lines = [line.strip() for line in completed.stdout.splitlines() if line.strip()]
    if not lines or lines[-1].count("|") != 2:
        raise TimelineError("PostgreSQL recovery status query returned malformed output")
    recovery_state, replay_lsn, pause_value = lines[-1].split("|", 2)
    if recovery_state not in ("t", "f", "true", "false"):
        raise TimelineError("PostgreSQL recovery state is not a boolean")
    in_recovery = recovery_state in ("t", "true")
    if major_version >= 14:
        pause_state = pause_value
        read_only_ready = not in_recovery or pause_state == "paused"
        pause_confirmation = "exact-state"
        warning = ("WAL replay is not paused yet; wait for a stable read-only handoff"
                   if in_recovery and not read_only_ready else "")
    else:
        if pause_value not in ("t", "f", "true", "false"):
            raise TimelineError("PostgreSQL 12/13 replay-pause result is not a boolean")
        replay_paused = pause_value in ("t", "true")
        pause_state = "paused" if replay_paused else "not paused"
        read_only_ready = not in_recovery or replay_paused
        pause_confirmation = "pg_is_wal_replay_paused"
        warning = ("WAL replay is not paused yet; wait for pg_is_wal_replay_paused() to return true"
                   if in_recovery and not replay_paused else "")
    if not in_recovery:
        warning = "instance has exited recovery; verify the intended target before application write handoff"
    target_lsn_reached = None
    if expected_target_lsn is not None:
        target_lsn_reached = bool(replay_lsn) and _wal_lsn_value(replay_lsn) >= _wal_lsn_value(expected_target_lsn)
        if not target_lsn_reached:
            read_only_ready = False
            warning = "replayed WAL LSN has not reached the requested PITR target"
    return {"target_data_directory": str(target), "server_started": True,
            "wal_replay_engine": "postgresql-native",
            "log_file": str(target / "ore-recovery.log"),
            "in_recovery": in_recovery, "replay_lsn": replay_lsn or None,
            "replay_pause_state": pause_state,
            "pause_confirmation": pause_confirmation,
            "expected_target_lsn": expected_target_lsn,
            "target_lsn_reached": target_lsn_reached,
            "read_only_handoff_ready": read_only_ready,
            "write_handoff_ready": not in_recovery, "promoted": False,
            "warning": warning}


def promote_recovery_instance(target_dir, *, port=55432, pg_ctl="pg_ctl",
                              psql="psql", database="postgres", user=None,
                              expected_target_lsn=None, timeout=60):
    """Promote an isolated PITR instance only after its target LSN is verified.

    This is an explicit write/takeover operation. A caller must supply the
    intended target LSN; the instance must still be in recovery and paused at
    or beyond that LSN. Promotion is then confirmed with pg_is_in_recovery().
    """
    if expected_target_lsn is None:
        raise TimelineError("expected_target_lsn is required for recovery takeover")
    if isinstance(timeout, bool) or not isinstance(timeout, int) or not 1 <= timeout <= 86400:
        raise TimelineError("promotion timeout must be between 1 and 86400 seconds")
    before = inspect_recovery_instance(
        target_dir, port=port, psql=psql, database=database, user=user,
        timeout=min(timeout, 3600), expected_target_lsn=expected_target_lsn)
    if not before.get("in_recovery"):
        raise TimelineError("recovery instance has already left recovery; refusing implicit re-promotion")
    if before.get("target_lsn_reached") is not True:
        raise TimelineError("requested PITR target LSN has not been reached")
    pause_state = before.get("replay_pause_state")
    if pause_state not in ("paused", "true", "t"):
        raise TimelineError("WAL replay is not paused at a stable PITR handoff point")
    executable = shutil.which(pg_ctl) if os.path.sep not in pg_ctl else pg_ctl
    if not executable or not os.path.isfile(executable):
        raise TimelineError("pg_ctl executable was not found")
    target = Path(target_dir).resolve()
    _ensure_pg_ctl_matches(target, executable)
    completed = subprocess.run([executable, "-D", str(target), "-w",
                                "-t", str(timeout), "promote"],
                               capture_output=True, text=True,
                               timeout=timeout + 10, check=False)
    if completed.returncode != 0:
        raise TimelineError("PostgreSQL recovery promotion failed: " +
                            (completed.stderr or completed.stdout or "pg_ctl returned non-zero"))
    query = "SELECT pg_is_in_recovery()::text"
    command = [psql, "-X", "-A", "-t", "-h", str(target), "-p", str(port),
               "-d", database, "-c", query]
    if user:
        command.extend(["-U", user])
    verified = subprocess.run(command, capture_output=True, text=True,
                              timeout=timeout, check=False)
    if verified.returncode != 0 or verified.stdout.strip().lower() not in ("f", "false"):
        raise TimelineError("promotion command returned but instance is not confirmed writable")
    return {"target_data_directory": str(target), "promoted": True,
            "target_lsn": expected_target_lsn, "target_lsn_reached": True,
            "in_recovery": False, "output": completed.stdout.strip()}


def stop_recovery_instance(target_dir, *, pg_ctl="pg_ctl", timeout=60):
    """Stop only the explicitly supplied isolated recovery data directory."""
    target = Path(target_dir).resolve()
    if isinstance(timeout, bool) or not isinstance(timeout, int) or not 1 <= timeout <= 86400:
        raise TimelineError("stop timeout must be between 1 and 86400 seconds")
    if not (target / "recovery.signal").exists() and not (target / "ore-recovery.log").exists():
        raise TimelineError("target does not look like an ORE recovery instance")
    executable = shutil.which(pg_ctl) if os.path.sep not in pg_ctl else pg_ctl
    if not executable or not os.path.isfile(executable):
        raise TimelineError("pg_ctl executable was not found")
    _ensure_pg_ctl_matches(target, executable)
    completed = subprocess.run([executable, "-D", str(target), "-m", "fast",
                                "-w", "-t", str(timeout), "stop"],
                               capture_output=True, text=True,
                               timeout=timeout + 10, check=False)
    if completed.returncode != 0:
        raise TimelineError("PostgreSQL recovery instance stop failed: " +
                            (completed.stderr or completed.stdout or "pg_ctl returned non-zero"))
    return {"target_data_directory": str(target), "server_stopped": True,
            "output": completed.stdout.strip()}



def write_instance_recovery_report(path, instance_result, *, source_backup,
                                   data_validation=None):
    """Write PostgreSQL native replay and optional table-level acceptance."""
    if not isinstance(instance_result, dict):
        raise TimelineError("instance recovery result must be a mapping")
    from disk_recovery.recovery_report import build_recovery_report, write_recovery_report
    report = build_recovery_report(
        "postgresql-native-wal-replay", source_backup, [],
        records_seen=instance_result.get("wal_records_replayed"),
        data_validation=data_validation)
    report["records_seen"] = instance_result.get("wal_records_replayed")
    report["records_seen_kind"] = "wal-records-replayed"
    report["acceptance_level"] = (
        "failed" if data_validation is not None and not data_validation.get("passed")
        else "data-and-instance" if data_validation is not None
        else "instance-recovery-only")
    report["instance_recovery"] = {
        "target_data_directory": instance_result.get("target_data_directory"),
        "server_started": bool(instance_result.get("server_started")),
        "server_stopped": bool(instance_result.get("server_stopped")),
        "wal_replay_engine": instance_result.get("wal_replay_engine", "postgresql-native"),
        "promoted": bool(instance_result.get("promoted", False)),
        "in_recovery": instance_result.get("in_recovery"),
        "replay_lsn": instance_result.get("replay_lsn"),
        "replay_pause_state": instance_result.get("replay_pause_state"),
        "pause_confirmation": instance_result.get("pause_confirmation"),
        "expected_target_lsn": instance_result.get("expected_target_lsn"),
        "target_lsn_reached": instance_result.get("target_lsn_reached"),
        "read_only_handoff_ready": instance_result.get("read_only_handoff_ready"),
        "write_handoff_ready": instance_result.get("write_handoff_ready"),
        "log_file": instance_result.get("log_file"),
    }
    write_recovery_report(path, report)
    return report
