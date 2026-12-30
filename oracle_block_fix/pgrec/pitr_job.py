"""Durable POSIX PITR controller. Use a private job directory and trusted inputs.

python -m pgrec.pitr_job run JOB SPEC.json
python -m pgrec.pitr_job resume JOB

SPEC has absolute base, roots, manifest, lsn, optional port/user/restore_point
and tables (list of [schema, table, absolute UTF8 COPY reference path]).
Keep JOB private and unchanged. A successful comparison publishes report.json.
"""
import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import stat
import subprocess
import tempfile

from . import cross_pitr as pit


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for part in iter(lambda: stream.read(1 << 20), b""):
            h.update(part)
    return h.hexdigest()


def publish(job, state):
    with tempfile.NamedTemporaryFile(dir=job, mode="w", delete=False) as stream:
        json.dump(state, stream)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(stream.name, job/"state.json")
    fd = os.open(job, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def inputs(target, tables):
    files = [target/name for name in ("postgresql.auto.conf", "postgresql.conf",
                                      "PG_VERSION", "pg_hba.conf")]
    files.extend(tables.values())
    files.extend((target.parent/"wal").iterdir())
    if any(p.is_symlink() or not p.is_file() for p in files):
        raise ValueError("invalid recovery input")
    return {str(p): digest(p) for p in files}


def execute(job, spec=None):
    if spec is not None:
        job.mkdir(mode=0o700)
    info = job.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o077:
        raise ValueError("private job directory required")
    job = job.resolve()
    with (job/"lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if spec is None:
            state = json.loads((job/"state.json").read_text())
            spec = state["spec"]
            if state["job"] != str(job):
                raise ValueError("job moved")
        tables = {(s, t): Path(p) for s, t, p in spec["tables"]}
        if not tables or len(tables) != len(spec["tables"]) or any(
                not p.is_absolute() for p in tables.values()):
            raise ValueError("unique tables with absolute references required")
        port = spec.get("port", 55432)
        point = spec.get("restore_point")
        user = spec.get("user")
        lsn = spec["lsn"]
        manifest = spec["manifest"]
        if not (job/"state.json").exists():
            target = pit._prepare(spec["base"], job, spec["roots"], manifest, lsn, port, point)
            state = dict(job=str(job), spec=spec, target=str(target),
                         inputs=inputs(target, tables), attempts=0)
        target = Path(state["target"])
        if (target.resolve() != target or target.parent.parent != job or target.name != "data"
                or not (target/"recovery.signal").is_file() or (target/"standby.signal").exists()
                or inputs(target, tables) != state["inputs"]):
            raise ValueError("recovery identity or inputs changed")
        report = job/"report.json"
        if report.exists():
            raise FileExistsError(report)
        code = subprocess.run(["pg_ctl", "-D", str(target), "status"],
                              capture_output=True, timeout=10).returncode
        pid = target/"postmaster.pid"
        if code == 0:
            lines = pid.read_text().splitlines()
            if lines[1] != str(target) or int(lines[3]) != port:
                raise ValueError("unexpected running instance")
        elif code != 3 or pid.exists():
            raise ValueError("ambiguous server state")
        state["attempts"] += 1
        publish(job, state)
        with tempfile.TemporaryDirectory(dir=job) as tmp:
            staged = Path(tmp)/"report"
            with pit._replay(target, manifest, lsn, port, "pg_ctl", "psql", user,
                             600, point, 1, start=code == 3) as status:
                status["controller_attempt"] = state["attempts"]
                result = pit.verify_at_pause(status, tables, user=user, report_path=staged,
                                           expected_digests=state["inputs"])
            os.link(staged, report)
            return result



def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("run", "resume"):
        cmd = commands.add_parser(name)
        cmd.add_argument("job", type=Path)
        if name == "run":
            cmd.add_argument("spec", type=Path)
    args = parser.parse_args()
    result = execute(args.job, json.loads(args.spec.read_text()) if args.command == "run" else None)
    print(json.dumps(result))
    return 0 if result["consistent"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
