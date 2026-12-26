"""recovery.remote - SSH-based remote evidence acquisition.

For a recovery target on a remote host (the common incident scenario: the
database server is across the network and you must not log in and start
writing to it), this module provides the three operations the orchestrator
needs:

* ``remote_freeze``  - freeze the remote disk read-only (remount ro or
  blockdev --setro) so no further writes overwrite the deleted data.
* ``pull_image``     - stream a ``dd`` image from the remote host to a local
  file over SSH, so all physical recovery runs locally on a frozen copy.
* ``remote_stat``    - stat a remote path (size/type) without copying.

Everything goes through the system ``ssh`` binary (subprocess) - no Python
SSH library, so the air-gapped incident host with only the OS ssh client
keeps working.  Output is **never** written back to the remote source.
"""
from __future__ import annotations

import os
import shlex
import subprocess
from typing import Any, Dict, List, Optional, Tuple

from core.constants import LOG


def _ssh_base(t) -> list:
    """Build the ssh argument prefix for a RemoteTarget."""
    args = ["ssh", "-p", str(t.port or 22), "-o", "ConnectTimeout=10",
            "-o", "StrictHostKeyChecking=no", "-o", "ServerAliveInterval=30"]
    if getattr(t, "key", "") and os.path.exists(t.key):
        args += ["-i", t.key]
    args.append("%s@%s" % (t.user or "root", t.host))
    return args


def remote_freeze(t, path: str = "") -> bool:
    """Best-effort freeze of the remote source.

    Tries (in order) remount of the containing mount read-only, then
    ``blockdev --setro`` on the underlying device.  Either succeeding is
    enough - the goal is just to stop writes while we pull the image."""
    base = _ssh_base(t)
    target = "%s@%s" % (t.user or "root", t.host)
    cmds = []
    if path:
        mnt = _remote_mountpoint(t, path)
        if mnt:
            cmds.append("mount -o remount,ro %s 2>/dev/null" % shlex.quote(mnt))
        dev = _remote_device_for(t, path)
        if dev:
            cmds.append("blockdev --setro %s 2>/dev/null" % shlex.quote(dev))
    if not cmds:
        cmds.append("blockdev --setro /dev/sda 2>/dev/null")  # last resort hint
    cmd = " ; ".join(cmds)
    try:
        r = subprocess.run(base + [cmd], capture_output=True, timeout=20)
        ok = r.returncode == 0
        LOG.info("remote_freeze %s: %s (%s)", target, "ok" if ok else "best-effort",
                 r.stderr.decode("utf-8", "replace").strip()[:120])
        return ok
    except (subprocess.TimeoutExpired, FileNotFoundError) as e:
        LOG.warning("remote_freeze failed: %s", e)
        return False


def _remote_mountpoint(t, path: str) -> str:
    """Find the mount point containing ``path`` on the remote host."""
    try:
        r = subprocess.run(_ssh_base(t) +
                           ["df %s --output=target | tail -1" % shlex.quote(path)],
                           capture_output=True, timeout=15)
        if r.returncode == 0:
            return r.stdout.decode().strip()
    except Exception:
        pass
    return ""


def _remote_device_for(t, path: str) -> str:
    """Find the block device backing ``path`` on the remote host."""
    try:
        r = subprocess.run(_ssh_base(t) +
                           ["df %s --output=source | tail -1" % shlex.quote(path)],
                           capture_output=True, timeout=15)
        if r.returncode == 0:
            return r.stdout.decode().strip()
    except Exception:
        pass
    return ""


def pull_image(t, remote_path: str, local_path: str,
               block_size: str = "4M", progress: bool = True) -> str:
    """Stream ``dd if=remote_path`` over SSH into ``local_path``.

    Uses ``dd`` on the remote side and pipes stdout to the local file - no
    temp file on the remote disk.  ``local_path`` must be on a DIFFERENT
    disk than the remote source (the caller's responsibility)."""
    base = _ssh_base(t)
    dd = "dd if=%s bs=%s 2>/dev/null" % (shlex.quote(remote_path), block_size)
    LOG.info("pull_image: ssh %s@%s 'dd %s' -> %s", t.user, t.host, remote_path, local_path)
    os.makedirs(os.path.dirname(local_path) or ".", exist_ok=True)
    # stream: ssh ... 'dd ...' > local_path   (dd writes to stdout, no remote temp)
    with open(local_path, "wb") as fh:
        try:
            r = subprocess.run(base + [dd], stdout=fh, stderr=subprocess.PIPE,
                               timeout=3600)
            if r.returncode != 0:
                LOG.warning("pull_image ssh returned %d: %s", r.returncode,
                            r.stderr.decode("utf-8", "replace").strip()[:200])
        except subprocess.TimeoutExpired:
            LOG.warning("pull_image timed out (partial image at %s)", local_path)
    sz = os.path.getsize(local_path) if os.path.exists(local_path) else 0
    LOG.info("pull_image done: %s (%d bytes)", local_path, sz)
    return local_path


def remote_stat(t, remote_path: str) -> Tuple[bool, int, str]:
    """Return (exists, size, file_type_hint) for a remote path."""
    base = _ssh_base(t)
    try:
        r = subprocess.run(base + ["stat -c '%%s %%F' %s" % shlex.quote(remote_path)],
                           capture_output=True, timeout=15)
        if r.returncode == 0:
            parts = r.stdout.decode().strip().split(None, 1)
            sz = int(parts[0]) if parts else 0
            ftype = parts[1] if len(parts) > 1 else ""
            return True, sz, ftype
    except Exception:
        pass
    return False, 0, ""


def remote_list_deleted_open(t) -> list:
    """List files deleted-but-still-open by processes on the remote host
    (``lsof +L1``) - the highest-fidelity recovery target before the fd closes."""
    base = _ssh_base(t)
    try:
        r = subprocess.run(base + ["lsof -n +L1 -F pfn 2>/dev/null"],
                           capture_output=True, timeout=20)
        if r.returncode in (0, 1):
            return _parse_lsof(r.stdout.decode("utf-8", "replace"))
    except Exception:
        pass
    return []


def _parse_lsof(text: str) -> list:
    """Parse ``lsof -F pfn`` output into [{pid, fd, name}]."""
    out = []
    cur = {}
    for line in text.splitlines():
        if not line:
            continue
        tag, val = line[0], line[1:]
        if tag == "p":
            if cur:
                out.append(cur)
            cur = {"pid": int(val) if val.isdigit() else 0}
        elif tag == "f" and cur:
            cur["fd"] = val
        elif tag == "n" and cur:
            cur["name"] = val
            if "deleted" in val.lower() or "(deleted)" in val:
                cur["deleted"] = True
    if cur:
        out.append(cur)
    return [r for r in out if r.get("deleted")]


def recover_remote_open_fd(t, pid: int, fd: str, local_path: str) -> str:
    """Copy a remote deleted-but-open file from /proc/<pid>/fd/<fd> to local.

    This is the 100%-complete recovery path: the kernel still holds every
    byte of the file in the fd, so the copy is byte-identical to the
    pre-deletion file (no torn pages, no overwritten blocks)."""
    src = "/proc/%s/fd/%s" % (pid, fd)
    return pull_image(t, src, local_path, block_size="1M")


# ---------------------------------------------------------------------
# remote mining (pgder-parity): pull a PostgreSQL data directory / WAL
# over SSH and analyse it locally with the offline engines.
# ---------------------------------------------------------------------
def remote_run(t, cmd: str, timeout: int = 30) -> Tuple[int, str, str]:
    """Run one command on the remote host; return (rc, stdout, stderr)."""
    try:
        r = subprocess.run(_ssh_base(t) + [cmd], capture_output=True,
                           timeout=timeout)
        return (r.returncode,
                r.stdout.decode("utf-8", "replace"),
                r.stderr.decode("utf-8", "replace"))
    except subprocess.TimeoutExpired as e:
        out = e.stdout.decode("utf-8", "replace") if e.stdout else ""
        return 124, out, "timeout after %ds" % timeout
    except FileNotFoundError as e:
        return 127, "", str(e)


def remote_list_dir(t, path: str) -> list:
    """[{name, size, dir}] for one directory level on the remote host."""
    rc, out, err = remote_run(
        t, "find %s -maxdepth 1 -mindepth 1 -printf '%%y\\t%%s\\t%%f\\n'"
           % shlex.quote(path), timeout=20)
    out_items = []
    for line in out.splitlines():
        parts = line.split("\t", 2)
        if len(parts) != 3:
            continue
        ftype, size, name = parts
        out_items.append({"name": name,
                          "size": int(size) if size.isdigit() else 0,
                          "dir": ftype == "d"})
    return out_items


def remote_pull_file(t, remote_path: str, local_path: str,
                     max_bytes: int = 0) -> Dict:
    """Pull one remote file via dd over SSH with a size guard.

    Returns {"ok": bool, "size": int, "path": str} plus "skipped"/"error"
    when the guard or a stat check stops the pull."""
    exists, size, ftype = remote_stat(t, remote_path)
    if not exists:
        return {"ok": False, "error": "remote file not found: %s"
                                     % remote_path}
    if "directory" in ftype.lower():
        return {"ok": False, "error": "remote path is a directory: %s"
                                      % remote_path}
    if max_bytes and size > max_bytes:
        return {"ok": False, "skipped": True, "size": size,
                "error": "%s is %d MB (> limit %d MB) - raise MAXMB to pull"
                         % (remote_path, size >> 20, max_bytes >> 20)}
    os.makedirs(os.path.dirname(local_path) or ".", exist_ok=True)
    pull_image(t, remote_path, local_path)
    got = os.path.getsize(local_path) if os.path.exists(local_path) else 0
    res = {"ok": got == size and got > 0, "size": got, "path": local_path}
    if got != size:
        res["error"] = ("size mismatch: remote %d, local %d (partial pull?)"
                        % (size, got))
    return res


def stage_cache_dir(host: str, remote_path: str) -> str:
    """Stable local staging dir per (host, remote path) so a browse step and
    a later mining step reuse the already-pulled files."""
    import hashlib
    key = hashlib.md5(("%s|%s" % (host, remote_path))
                      .encode("utf-8", "replace")).hexdigest()[:12]
    d = os.path.join(os.path.expanduser("~"), ".obf_remote", key)
    os.makedirs(d, exist_ok=True)
    return d


def _pull_catalog_dir(t, pgdata: str, dboid: int, local_pgdata: str,
                      cat_oids, max_bytes: int, notes: list) -> None:
    """Mirror one catalog directory (global/ or base/<oid>/): the filenode
    map plus the catalog heap files the offline bootstrap needs."""
    from pgrec.catalog import read_filenode_map
    rdir = os.path.join(pgdata, "global" if dboid == 0
                        else os.path.join("base", str(dboid)))
    ldir = os.path.join(local_pgdata, os.path.relpath(rdir, pgdata))
    os.makedirs(ldir, exist_ok=True)
    mapname = "pg_filenode.map"
    res = remote_pull_file(t, os.path.join(rdir, mapname),
                           os.path.join(ldir, mapname), max_bytes)
    if not res.get("ok"):
        alt = "sys_filenode.map"          # KingBase V9 naming
        res = remote_pull_file(t, os.path.join(rdir, alt),
                               os.path.join(ldir, alt), max_bytes)
        mapname = alt
    if not res.get("ok"):
        notes.append("%s: map pull failed (%s)" % (rdir, res.get("error")))
        return
    mapping = read_filenode_map(os.path.join(ldir, mapname))
    for oid in cat_oids:
        rfn = mapping.get(oid) or oid     # mapped first, OID heuristic second
        src = os.path.join(rdir, str(rfn))
        dst = os.path.join(ldir, str(rfn))
        if os.path.exists(dst):
            continue                      # staged by an earlier step
        res = remote_pull_file(t, src, dst, max_bytes)
        if not res.get("ok") and not res.get("skipped"):
            # OID-as-filenode fallback for mapless clusters
            res = remote_pull_file(t, os.path.join(rdir, str(oid)),
                                   os.path.join(ldir, str(oid)), max_bytes)
        if res.get("ok"):
            notes.append("pulled %s (%d KB)"
                         % (src, res["size"] // 1024))
        elif res.get("skipped"):
            notes.append("SKIPPED %s" % res["error"])


def stage_remote_pg_catalog(t, pgdata: str, max_bytes: int = 0) -> Tuple[str, list]:
    """Mirror the files the offline catalog bootstrap needs from a remote
    PGDATA over SSH: global/ (database list) plus per-database catalog
    relations.  Returns (local_pgdata, notes).  Files already staged by an
    earlier step are reused as-is."""
    from pgrec.catalog import (OID_PG_DATABASE, OID_PG_NAMESPACE,
                               OID_PG_CLASS, OID_PG_ATTRIBUTE)
    cap = max_bytes or (256 << 20)
    local = stage_cache_dir(t.host, pgdata)
    notes = ["staging %s@%s:%s -> %s" % (t.user, t.host, pgdata, local)]
    _pull_catalog_dir(t, pgdata, 0, local, (OID_PG_DATABASE,), cap, notes)
    for entry in remote_list_dir(t, os.path.join(pgdata, "base")):
        if entry["dir"] and entry["name"].isdigit():
            _pull_catalog_dir(t, pgdata, int(entry["name"]), local,
                              (OID_PG_NAMESPACE, OID_PG_CLASS,
                               OID_PG_ATTRIBUTE), cap, notes)
    return local, notes


def stage_remote_table_files(t, pgdata: str, dboid: int,
                             relfilenodes, local_pgdata: str = "",
                             max_bytes: int = 0) -> Tuple[str, list]:
    """Pull a table's heap file (plus its N-segment siblings) and optionally
    its TOAST heap into the local pgdata mirror for in-place mining."""
    cap = max_bytes or (2 << 30)
    local = local_pgdata or stage_cache_dir(t.host, pgdata)
    ldir = os.path.join(local, "base", str(dboid))
    os.makedirs(ldir, exist_ok=True)
    notes = []
    for rfn in relfilenodes:
        if not rfn:
            continue
        i = 0
        while True:
            name = str(rfn) if not i else "%s.%d" % (rfn, i)
            src = os.path.join(pgdata, "base", str(dboid), name)
            dst = os.path.join(ldir, name)
            if os.path.exists(dst):
                notes.append("reused %s" % name)
            else:
                res = remote_pull_file(t, src, dst, cap)
                if res.get("ok"):
                    notes.append("pulled %s (%d KB)"
                                 % (name, res["size"] // 1024))
                elif res.get("skipped"):
                    notes.append("SKIPPED %s" % res["error"])
                    break
                else:
                    break                     # no more segments
            i += 1
            if i > 10000:
                break
    return local, notes


def stage_remote_wal(t, pgdata: str, local_dir: str = "",
                     segments=None, max_bytes: int = 0) -> Tuple[str, list]:
    """Pull WAL segment files (pg_wal/ or sys_wal/) for local pgwal parsing.

    ``segments`` optionally filters by name prefix (e.g. "0000000100000000").
    Returns (local_dir, notes)."""
    import re
    cap = max_bytes or (256 << 20)
    local = local_dir or stage_cache_dir(t.host, pgdata + "/wal")
    notes = []
    for sub in ("pg_wal", "sys_wal"):
        entries = remote_list_dir(t, os.path.join(pgdata, sub))
        if not entries:
            continue
        os.makedirs(local, exist_ok=True)
        for e in entries:
            if e["dir"] or not re.match(r"^[0-9A-Fa-f]{24}$", e["name"]):
                continue
            if segments and not any(e["name"].startswith(s)
                                    for s in segments):
                continue
            dst = os.path.join(local, e["name"])
            if os.path.exists(dst):
                notes.append("reused %s" % e["name"])
                continue
            res = remote_pull_file(t, os.path.join(pgdata, sub, e["name"]),
                                   dst, cap)
            if res.get("ok"):
                notes.append("pulled %s (%d KB)"
                             % (e["name"], res["size"] // 1024))
            elif res.get("skipped"):
                notes.append("SKIPPED %s" % res["error"])
        if notes:
            notes.insert(0, "wal source: %s/%s" % (pgdata, sub))
            break
    return local, notes


__all__ = [
    "remote_freeze", "pull_image", "remote_stat", "remote_list_deleted_open",
    "recover_remote_open_fd", "remote_run", "remote_list_dir",
    "remote_pull_file", "stage_cache_dir", "stage_remote_pg_catalog",
    "stage_remote_table_files", "stage_remote_wal",
]
