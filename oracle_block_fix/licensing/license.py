"""licensing.license: license key format - issue (vendor) / verify (product).

Key format (single text line)::

    PHOENIX1.<b64url(payload JSON)>.<b64url(RSA PKCS#1 v1.5 SHA-256 signature)>

payload fields
--------------
* ``ver``      - format version, always 1
* ``product``  - product id this key licenses ("phoenix")
* ``licensee`` - customer name shown in the UI
* ``machine``  - the machine code this key is bound to (hard binding)
* ``expiry``   - "YYYY-MM-DD" (valid until end of that day, local time) or
                 null for a perpetual license
* ``features`` - list of enabled feature flags (reserved for module-level
                 licensing: "oracle", "mysql", "fs", ...)
* ``issued``   - ISO date the key was generated

Verification is fully offline: RSA signature (embedded public key) -> machine
binding -> expiry.  Any failure yields a short reason string; the reason is
deliberately coarse ("signature invalid", "machine mismatch") so error paths
cannot be used as an oracle about which field was tampered with.
"""
from __future__ import annotations

import base64
import binascii
import datetime
import json
import os
from typing import Any, Dict, Optional

from licensing.keys import VENDOR_PUBLIC
from licensing.rsa_min import sign_bytes, verify_bytes

PRODUCT = "phoenix"
PREFIX = "PHOENIX1"

# Default on-disk location of the activated license (env OBF_LICENSE overrides)
DEFAULT_PATH = os.path.expanduser("~/.phoenix/license.key")


class LicenseError(Exception):
    """License verification failure with a display-safe reason."""


# ---------------------------------------------------------------------------
# encoding helpers
# ---------------------------------------------------------------------------
def _b64u(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _b64u_decode(s: str) -> bytes:
    pad = "=" * (-len(s) % 4)
    return base64.urlsafe_b64decode(s + pad)


# ---------------------------------------------------------------------------
# vendor side (needs the private key file)
# ---------------------------------------------------------------------------
def issue(private: dict, product: str, licensee: str, machine: str,
          days: int = 0, expiry: str = "", features: Optional[list] = None
          ) -> str:
    """Generate a license key.  ``days`` (validity from today) or a fixed
    ``expiry`` ("YYYY-MM-DD"); both empty/0 = perpetual."""
    if expiry:
        datetime.date.fromisoformat(expiry)          # validate early
    elif days > 0:
        expiry = (datetime.date.today()
                  + datetime.timedelta(days=days)).isoformat()
    else:
        expiry = None
    payload = {
        "ver": 1,
        "product": product,
        "licensee": licensee,
        "machine": machine,
        "expiry": expiry,
        "features": sorted(set(features or [])),
        "issued": datetime.date.today().isoformat(),
    }
    body = _b64u(json.dumps(payload, sort_keys=True,
                            separators=(",", ":")).encode("utf-8"))
    sig = sign_bytes(private, body.encode("ascii"))
    return "%s.%s.%s" % (PREFIX, body, _b64u(sig))


# ---------------------------------------------------------------------------
# product side (offline verification with the embedded public key)
# ---------------------------------------------------------------------------
def _parse(key_text: str, public: Optional[dict] = None) -> Dict[str, Any]:
    key_text = (key_text or "").strip()
    parts = key_text.replace("\n", "").split(".")
    if len(parts) != 3 or parts[0] != PREFIX:
        raise LicenseError("格式无效：不是 PHOENIX 授权码")
    try:
        payload = json.loads(_b64u_decode(parts[1]).decode("utf-8"))
        sig = _b64u_decode(parts[2])
    except (binascii.Error, UnicodeDecodeError, ValueError):
        raise LicenseError("格式无效：无法解码授权内容")
    if not isinstance(payload, dict):
        raise LicenseError("格式无效：授权内容损坏")
    if not verify_bytes(public or VENDOR_PUBLIC, parts[1].encode("ascii"),
                        sig):
        raise LicenseError("签名无效：授权码被篡改或与本产品不匹配")
    return payload


def verify(key_text: str, machine: str, product: str = PRODUCT,
           public: Optional[dict] = None) -> Dict[str, Any]:
    """Full offline verification.  Returns the payload on success, raises
    :class:`LicenseError` with a coarse reason on any failure.  ``public``
    overrides the embedded vendor key (used by tests / alternate builds)."""
    payload = _parse(key_text, public)
    if payload.get("product") != product:
        raise LicenseError("签名无效：授权码被篡改或与本产品不匹配")
    if payload.get("machine") != machine:
        raise LicenseError("机器码不匹配：该授权码绑定于其他机器")
    expiry = payload.get("expiry")
    if expiry:
        try:
            last_day = datetime.date.fromisoformat(expiry)
        except ValueError:
            raise LicenseError("签名无效：授权码被篡改或与本产品不匹配")
        if datetime.date.today() > last_day:
            raise LicenseError("授权已过期：%s" % expiry)
    return payload


# ---------------------------------------------------------------------------
# persistence
# ---------------------------------------------------------------------------
def license_path() -> str:
    return os.environ.get("OBF_LICENSE", DEFAULT_PATH)


def load_stored() -> Optional[str]:
    try:
        with open(license_path(), "r", encoding="utf-8") as fh:
            return fh.read().strip()
    except OSError:
        return None


def save_stored(key_text: str) -> str:
    path = license_path()
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(key_text.strip() + "\n")
    os.replace(tmp, path)
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
    return path
