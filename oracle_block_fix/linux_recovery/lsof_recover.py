"""lsof_recover: recover files that were deleted (rm -rf) but are still held
open by a running process - the cheapest, highest-success recovery path.

When a process keeps a file descriptor open and the file is unlinked, the
inode and its blocks are NOT freed until the process closes the fd.  The
bytes are still reachable through /proc/<pid>/fd/<fd>.  This module lists and
copies those "deleted" files out.

Uses `lsof -F pfn` (one key/value per line) so we don't depend on the column
layout, which varies between lsof versions (the TID column is sometimes
present, sometimes not).
"""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path
from typing import Dict, List, Optional


def list_deleted() -> List[Dict[str, object]]:
    """Return deleted-but-open files as dicts:
    {pid, fd, name (original path), deleted (bool), size, inode}.
    """
    try:
        out = subprocess.run(["lsof", "-F", "pfn"],
                             capture_output=True, text=True, check=False)
    except FileNotFoundError:
        return []
    raw = out.stdout
    records: List[Dict[str, object]] = []
    pid = None
    fd = name = None
    deleted = False

    def flush():
        nonlocal fd, name, deleted
        if pid is not None and fd is not None and name is not None and deleted:
            records.append(_finalize(pid, fd, name))
        fd = None
        name = None
        deleted = False

    for line in raw.splitlines():
        if not line:
            continue
        tag = line[0]
        val = line[1:]
        if tag == "p":
            flush()                       # end of previous process
            pid = int(val)
        elif tag == "f":
            flush()                       # end of previous fd
            fd = val
        elif tag == "n":
            name = val
            if name.endswith(" (deleted)"):
                deleted = True
                name = name[:-10]
    flush()                              # flush the last fd/process
    return records


def _finalize(pid, fd, name) -> Dict[str, object]:
    size = 0
    inode = 0
    if pid is not None and fd is not None:
        proc = "/proc/%s/fd/%s" % (pid, fd)
        try:
            st = os.stat(proc)
            size = st.st_size
            inode = st.st_ino
        except OSError:
            pass
    return {"pid": pid, "fd": fd, "name": name,
            "deleted": True, "size": size, "inode": inode}


def recover_fd(pid: int, fd, dest: str) -> str:
    """Copy /proc/<pid>/fd/<fd> to dest.  Returns dest on success."""
    src = "/proc/%s/fd/%s" % (pid, fd)
    Path(dest).parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, dest)
    return dest


def recover_all(outdir: str,
                predicate=None) -> List[Dict[str, object]]:
    """Recover every deleted-but-open file into outdir.

    `predicate(rec) -> bool` may filter which records to recover.  Each file
    is saved as `<pid>_<fd>_<sanitized-name>`.
    """
    out = Path(outdir)
    out.mkdir(parents=True, exist_ok=True)
    done: List[Dict[str, object]] = []
    for rec in list_deleted():
        if predicate and not predicate(rec):
            continue
        name = str(rec["name"]).replace("/", "_") or "unknown"
        dest = out / ("%s_%s_%s" % (rec["pid"], rec["fd"], name))
        try:
            recover_fd(rec["pid"], rec["fd"], str(dest))
            rec["output"] = str(dest)
            rec["recovered"] = True
        except Exception as e:  # noqa: BLE001
            rec["recovered"] = False
            rec["error"] = str(e)
        done.append(rec)
    return done


class LsofRecovery:
    """Thin object wrapper around the module functions."""

    def list(self) -> List[Dict[str, object]]:
        return list_deleted()

    def recover(self, pid: int, fd, dest: str) -> str:
        return recover_fd(pid, fd, dest)

    def recover_all(self, outdir: str, predicate=None) -> List[Dict[str, object]]:
        return recover_all(outdir, predicate)
