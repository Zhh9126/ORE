"""safety: the "stop the bleeding" workflow for a live rm -rf incident.

Before any recovery is attempted the disk must be frozen so the freed blocks
of the deleted files are not overwritten by the recovery tool's own writes
(logs, temp files) or by background daemons (syslog, cron output, DB
checkpoints).  Three escalating levels:

  1. remount the filesystem read-only        (mount -o remount,ro)
  2. freeze the whole block device read-only (blockdev --setro)
  3. snapshot (LVM / cloud) or dd an image, then work on the copy

These are thin, audited wrappers around the system tools; every one returns
a bool so callers can decide what to do next.  They never write to the
affected disk unless explicitly imaging it to a *separate* destination.
"""
from __future__ import annotations

import os
import shutil
import stat
import subprocess
from typing import Optional


def _run(cmd: list, **kw) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, **kw)


def remount_readonly(mountpoint: str) -> bool:
    """Remount a mount point read-only.  Returns True on success."""
    r = _run(["mount", "-o", "remount,ro", mountpoint])
    return r.returncode == 0


def set_block_readonly(device: str, ro: bool = True) -> bool:
    """Set/clear the block-device read-only flag (blockdev --setro/--setrw).
    Returns True on success."""
    flag = "--setro" if ro else "--setrw"
    r = _run(["blockdev", flag, device])
    return r.returncode == 0


def have_lvm() -> bool:
    """True when the lvm2 tools (lvcreate/vgdisplay) are available."""
    return shutil.which("lvcreate") is not None \
        and shutil.which("vgdisplay") is not None


def create_lvm_snapshot(vg: str, lv: str, size: str, name: str
                        ) -> Optional[str]:
    """Create an LVM snapshot of /dev/<vg>/<lv>.  Returns the snapshot device
    path on success, or None if LVM is unavailable / the command fails.

    size: e.g. '10G'.  The snapshot must be at least large enough to absorb
    writes between creation and when you finish recovery.
    """
    if not have_lvm():
        return None
    snap = "/dev/%s/%s" % (vg, name)
    r = _run(["lvcreate", "-s", "-L", size, "-n", name,
              "/dev/%s/%s" % (vg, lv)])
    if r.returncode != 0:
        return None
    return snap


def make_image(path: str, size: int) -> str:
    """Create a sparse zero-filled file of `size` bytes (no real I/O)."""
    with open(path, "wb") as f:
        f.truncate(size)
    return path


def dd_image(src: str, dst: str, block_size: str = "4M",
             status: bool = False) -> int:
    """Block-copy src -> dst.  Prefers the system `dd` (handles devices,
    conv=noerror,sync).  Falls back to a pure-Python copy for plain files.

    Returns the number of bytes copied.
    """
    # Block devices report st_size == 0, so only trim a plain-file source to
    # its exact size; trimming a device image would zero it out.
    try:
        src_is_reg = stat.S_ISREG(os.stat(src).st_mode)
    except OSError:
        src_is_reg = False

    if shutil.which("dd") and os.path.exists(src):
        cmd = ["dd", "if=%s" % src, "of=%s" % dst, "bs=%s" % block_size]
        cmd += ["conv=noerror"]
        if not status:
            cmd += ["status=none"]
        r = _run(cmd)
        if r.returncode == 0 and os.path.exists(dst):
            # exact-size copy: drop any trailing padding dd may leave
            if src_is_reg:
                try:
                    os.truncate(dst, os.path.getsize(src))
                except OSError:
                    pass
            return os.path.getsize(dst)
    # fallback
    total = 0
    with open(src, "rb") as fin, open(dst, "wb") as fout:
        while True:
            chunk = fin.read(8 * 1024 * 1024)
            if not chunk:
                break
            fout.write(chunk)
            total += len(chunk)
    if src_is_reg:
        try:
            os.truncate(dst, os.path.getsize(src))
        except OSError:
            pass
    return total
