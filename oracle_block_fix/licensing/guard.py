"""licensing.guard: startup enforcement shared by CLI and web.

The console refuses to serve anything beyond license management until a
valid, machine-bound, unexpired license is present.  The check runs on every
``status()`` call (cheap: one modular exponentiation) so an expired license
stops working **without reinstalling** - the product simply falls back to the
activation screen on next start / request.

Anti-tamper stance (honest): this is Python, source-level obfuscation is
outside stdlib reach; the design goals are (a) verification logic lives in
one small auditable module called from the enforced gateway, (b) coarse error
reasons, (c) the license file is RSA-signed so it cannot be minted or edited,
only issued by the vendor key holder.
"""
from __future__ import annotations

import threading
from typing import Any, Dict, Optional

from licensing import license as lic
from licensing.machine import machine_code

_lock = threading.Lock()
_cached: Optional[Dict[str, Any]] = None


def status(force: bool = False) -> Dict[str, Any]:
    """Current licensing status (thread-safe, cached per process)."""
    global _cached
    with _lock:
        if _cached is not None and not force:
            return _cached
        code = machine_code()
        info: Dict[str, Any] = {
            "machine_code": code,
            "licensed": False,
            "licensee": "",
            "expiry": "",
            "features": [],
            "product": lic.PRODUCT,
            "path": lic.license_path(),
            "reason": "未激活：尚未提供授权码",
        }
        key_text = lic.load_stored()
        if key_text:
            try:
                payload = lic.verify(key_text, code)
                info.update({
                    "licensed": True,
                    "licensee": payload.get("licensee", ""),
                    "expiry": payload.get("expiry") or "",
                    "features": payload.get("features", []),
                    "reason": "",
                })
            except lic.LicenseError as e:
                info["reason"] = str(e)
        _cached = info
        return info


def reset_cache() -> None:
    """Drop the cached status (after activation / license file change)."""
    global _cached
    with _lock:
        _cached = None


def activate(key_text: str) -> Dict[str, Any]:
    """Validate and persist a license key.  Raises LicenseError on failure."""
    payload = lic.verify((key_text or "").strip(), machine_code())
    path = lic.save_stored(key_text.strip())
    reset_cache()
    out = status(force=True)
    out["saved_to"] = path
    out["_issued"] = payload.get("issued", "")
    return out


def deactivate() -> None:
    """Remove the stored license (returns the product to unlicensed state)."""
    import os
    try:
        os.remove(lic.license_path())
    except OSError:
        pass
    reset_cache()
