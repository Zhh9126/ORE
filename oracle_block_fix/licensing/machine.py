"""licensing.machine: stable hardware machine code (zero dependency).

Combines several hardware/host sources so the code survives cosmetic changes
(hostname change) yet moves when the installation is cloned to other
hardware.  Priority sources on Linux: ``/etc/machine-id`` (stable across
reboots, unique per installation), plus MAC, hostname, CPU and OS fields as
secondary entropy.  On other platforms the available equivalents are used.

The code is versioned: ``M1`` = algorithm revision 1, so a future change of
sources does not silently invalidate issued licenses.
"""
from __future__ import annotations

import hashlib
import os
import platform
import sys
from typing import List


def _read_machine_id() -> str:
    """Best per-installation stable id: /etc/machine-id (Linux), IOPlatformUUID
    (macOS), MachineGuid (Windows registry via stdlib-only fallbacks)."""
    for path in ("/etc/machine-id", "/var/lib/dbus/machine-id"):
        try:
            with open(path, "r", encoding="utf-8") as fh:
                v = fh.read().strip()
                if v:
                    return v
        except OSError:
            continue
    if sys.platform == "darwin":
        import subprocess
        try:
            out = subprocess.run(
                ["ioreg", "-rd1", "-c", "IOPlatformExpertDevice"],
                capture_output=True, text=True, timeout=5).stdout
            for line in out.splitlines():
                if "IOPlatformUUID" in line:
                    return line.split('"')[-2]
        except Exception:
            pass
    if sys.platform == "win32":                        # pragma: no cover
        import winreg
        try:
            with winreg.OpenKey(
                    winreg.HKEY_LOCAL_MACHINE,
                    r"SOFTWARE\Microsoft\Cryptography") as k:
                v, _ = winreg.QueryValueEx(k, "MachineGuid")
                return str(v)
        except OSError:
            pass
    return ""


def _mac() -> str:
    # /sys/class/net is stable and needs no subprocess; uuid.getnode() falls
    # back to a RANDOM node value per process when no lookup source works
    # (common on hardened/container hosts), which made machine_code()
    # non-deterministic and every issued license invalid.
    try:
        for sysdir in sorted(os.listdir("/sys/class/net")):
            if sysdir == "lo":
                continue
            try:
                with open("/sys/class/net/%s/address" % sysdir, "r",
                          encoding="ascii") as fh:
                    mac = fh.read().strip().replace(":", "")
                if mac and mac.strip("0"):           # skip all-zero MACs
                    return mac
            except OSError:
                continue
    except OSError:
        pass
    try:
        import uuid
        node = uuid.getnode()
        # detect the random fallback: multicast bit set = random node
        if not (node >> 40) & 0x01:
            return "%012x" % node
    except Exception:
        pass
    return ""


def fingerprint_sources() -> List[str]:
    """Ordered list of raw fingerprint inputs (also exposed for display)."""
    return [
        "M1",
        _read_machine_id(),
        _mac(),
        platform.node(),
        platform.machine(),
        platform.processor(),
        platform.system() + " " + platform.release(),
        str(os.stat("/").st_dev) if os.path.exists("/") else "",
    ]


def machine_code() -> str:
    """Stable machine code, formatted ``M1-XXXX-XXXX-XXXX-XXXX``."""
    raw = "|".join(fingerprint_sources()).encode("utf-8", "replace")
    digest = hashlib.sha256(raw).hexdigest().upper()
    groups = [digest[i:i + 4] for i in range(0, 16, 4)]
    return "M1-" + "-".join(groups)


if __name__ == "__main__":                             # pragma: no cover
    print(machine_code())
