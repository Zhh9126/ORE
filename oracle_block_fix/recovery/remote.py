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
from typing import Optional, Tuple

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


__all__ = [
    "remote_freeze", "pull_image", "remote_stat", "remote_list_deleted_open",
    "recover_remote_open_fd",
]
