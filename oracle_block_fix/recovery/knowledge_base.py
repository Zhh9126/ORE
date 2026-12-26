"""recovery.knowledge_base - online-updatable signature & rule knowledge base.

The recovery engine is **offline-first** (zero third-party dependency, works on
an air-gapped incident host).  This module adds the **learning** layer: a
signature/rule pack that can be refreshed over the network when a connection is
available, then cached locally so the updated knowledge is used offline at the
next incident.

Think of it like an antivirus signature database:

* a **builtin baseline** ships with the tool (the 30 signatures in
  ``linux_recovery.carve.SIGNATURES``);
* an optional **knowledge pack** (JSON) can be pulled from a URL - the project
  GitHub raw, a community mirror, or a private corporate URL - and cached under
  ``~/.ore/kb/``;
* at runtime ``load_signatures()`` merges builtin + cached packs (pack entries
  override builtin by name), so newly learnt file types are carved without a
  code change or a redeploy.

Pack format (JSON)::

    {
      "version": 1,
      "source": "ore-community",
      "updated": "2026-09-28",
      "signatures": [
        {"name": "webm", "ext": "webm", "magic": "1A45DFA3",
         "magic_offset": 0, "validator": "ebml", "strength": 0.7}
      ],
      "rules": [
        {"id": "oracle-block-11g-frmt", "desc": "11g frmt 0xA2 = 8K",
         "check": "frmt_in:A2,82,C2"}
      ]
    }

``magic`` / ``footer`` are hex strings; ``validator`` / ``sizer`` name a
builtin callable registered in :data:`VALIDATORS` / :data:`SIZERS` - so a pack
is fully declarative and safe to load (no arbitrary code execution).  Complex
logic still needs a code contribution + release.
"""
from __future__ import annotations

import json
import os
import urllib.request
from typing import Any, Callable, Dict, List, Optional, Tuple

from core.constants import LOG

# ---------------------------------------------------------------------------
# cache location  (~/.ore/kb/  - survives across runs, per-user)
# ---------------------------------------------------------------------------
KB_DIR = os.path.expanduser("~/.ore/kb")
DEFAULT_PACK_URL = ("https://raw.githubusercontent.com/"
                    "VoltAgent/awesome-design-md/main/.ore-kb-pack.json")
# A real pack URL would point at this project's own kb repo; the default above
# is a placeholder so the module is testable without a live endpoint.  Set
# ORE_KB_URL to override.


# ---------------------------------------------------------------------------
# callable registries  (packs reference these by name - no code exec)
# ---------------------------------------------------------------------------
VALIDATORS: Dict[str, Callable[[bytes], bool]] = {}
SIZERS: Dict[str, Callable] = {}
CHECKS: Dict[str, Callable] = {}


def register_validator(name: str):
    def deco(fn):
        VALIDATORS[name] = fn
        return fn
    return deco


def register_sizer(name: str):
    def deco(fn):
        SIZERS[name] = fn
        return fn
    return deco


# ---------------------------------------------------------------------------
# pack I/O
# ---------------------------------------------------------------------------
def _pack_paths() -> List[str]:
    """All cached pack files (newest first by mtime)."""
    if not os.path.isdir(KB_DIR):
        return []
    out = []
    for f in os.listdir(KB_DIR):
        if f.endswith(".json"):
            p = os.path.join(KB_DIR, f)
            out.append((os.path.getmtime(p), p))
    out.sort(reverse=True)
    return [p for _, p in out]


def load_packs() -> List[dict]:
    """Load every cached pack (best-effort; malformed packs are skipped)."""
    packs = []
    for p in _pack_paths():
        try:
            with open(p, "r", encoding="utf-8") as fh:
                obj = json.load(fh)
            if isinstance(obj, dict) and obj.get("version") == 1:
                obj["_path"] = p
                packs.append(obj)
        except Exception as e:
            LOG.warning("kb: skipping malformed pack %s: %s", p, e)
    return packs


def update_from_url(url: str = "", timeout: int = 15) -> str:
    """Fetch a knowledge pack from ``url`` into the local cache.

    Returns the cached path on success.  Uses only ``urllib`` (stdlib) so no
    third-party dependency is added.  The fetched JSON is validated before it
    is written - a pack that fails schema validation is refused, not cached."""
    url = url or os.environ.get("ORE_KB_URL", "") or DEFAULT_PACK_URL
    LOG.info("kb: updating from %s", url)
    req = urllib.request.Request(url, headers={"User-Agent": "ore-kb/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read()
    obj = json.loads(raw.decode("utf-8"))
    if not isinstance(obj, dict) or obj.get("version") != 1:
        raise ValueError("kb: pack failed schema validation (version!=1)")
    if not isinstance(obj.get("signatures", []), list):
        raise ValueError("kb: pack 'signatures' must be a list")
    os.makedirs(KB_DIR, exist_ok=True)
    src = obj.get("source", "remote").replace("/", "_").replace(" ", "_")[:40]
    path = os.path.join(KB_DIR, "pack_%s.json" % src)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, ensure_ascii=False, indent=2)
    LOG.info("kb: cached %d signatures / %d rules -> %s",
             len(obj.get("signatures", [])), len(obj.get("rules", [])), path)
    return path


# ---------------------------------------------------------------------------
# signature merge  (builtin + packs, pack overrides builtin by name)
# ---------------------------------------------------------------------------
def _hex(s: str) -> bytes:
    return bytes.fromhex(s.replace(" ", "").replace("0x", ""))


def pack_signatures(pack: dict) -> List[dict]:
    """Normalise a pack's signature entries (hex strings -> bytes)."""
    out = []
    for s in pack.get("signatures", []):
        if not isinstance(s, dict) or "name" not in s or "magic" not in s:
            continue
        try:
            s = dict(s)
            s["magic_b"] = _hex(s["magic"])
            if s.get("footer"):
                s["footer_b"] = _hex(s["footer"])
            out.append(s)
        except ValueError:
            LOG.warning("kb: bad hex in signature %s", s.get("name"))
    return out


def load_signatures(builtin: Optional[List] = None) -> Tuple[List, List]:
    """Return (signatures, packs_used).

    ``builtin`` is the module-level SIGNATURES list from carve.py.  Pack
    entries that name a builtin signature override it; entries with a new name
    are appended.  Returns a list of :class:`Signature`-like objects ready for
    the carver, plus the pack metadata for ``kb info``."""
    if builtin is None:
        from linux_recovery.carve import SIGNATURES as BUILTIN
        builtin = list(BUILTIN)
    packs = load_packs()
    # Key by (name, magic): a type may legitimately register several builtin
    # signatures under one name (oracle has one per kcbh.frmt / block size), so
    # keying by name alone collapsed them to the last one and broke detection
    # of every other block size.
    by_key: Dict[Any, Any] = {}
    order: List[Any] = []
    for s in builtin:
        key = (s.name, getattr(s, "magic", b""))
        if key not in by_key:
            order.append(key)
        by_key[key] = s
    for pk in packs:
        for s in pack_signatures(pk):
            key = (s["name"], s["magic_b"])
            if key in by_key:
                # override declarative fields on the builtin signature
                base = by_key[key]
                sig = _build_sig(s, base)
                if sig:
                    by_key[key] = sig
            else:
                sig = _build_sig(s)
                if sig:
                    by_key[key] = sig
                    order.append(key)
    return [by_key[k] for k in order], packs


def _build_sig(s: dict, base: Any = None) -> Any:
    """Build a Signature from a pack entry, reusing base's callables when the
    pack does not name a validator/sizer."""
    try:
        from linux_recovery.carve import Signature
    except Exception:
        return None
    magic = s.get("magic_b", b"")
    if not magic:
        return None
    validator = VALIDATORS.get(s.get("validator", "")) if s.get("validator") else \
        (getattr(base, "validator", None) if base else None)
    sizer = SIZERS.get(s.get("sizer", "")) if s.get("sizer") else \
        (getattr(base, "sizer", None) if base else None)
    check = CHECKS.get(s.get("check", "")) if s.get("check") else \
        (getattr(base, "check", None) if base else None)
    return Signature(
        name=s["name"], ext=s.get("ext", s["name"]), magic=magic,
        strength=float(s.get("strength", 0.5)),
        magic_offset=int(s.get("magic_offset", 0)),
        footer=s.get("footer_b"),
        sizer=sizer, validator=validator, check=check,
        footer_last=bool(s.get("footer_last", False)),
        max_size=int(s.get("max_size", 0)) or None,
    )


# ---------------------------------------------------------------------------
# rules (declarative recovery heuristics - extensible without code)
# ---------------------------------------------------------------------------
def load_rules() -> List[dict]:
    """Load declarative recovery rules from cached packs.

    A rule is a named heuristic a recovery module can consult, e.g. an Oracle
    version->frmt mapping or a MySQL page-size hint.  Rules are looked up by
    ``id``; modules that want to use them call :func:`rule_value`."""
    out = []
    for pk in load_packs():
        for r in pk.get("rules", []):
            if isinstance(r, dict) and r.get("id"):
                out.append(r)
    return out


def rule_value(rule_id: str, default: Any = None) -> Any:
    """First match for a rule id across all cached packs."""
    for r in load_rules():
        if r.get("id") == rule_id:
            return r.get("value", r.get("check"))
    return default


# ---------------------------------------------------------------------------
# introspection  (for `kb list` / `kb info`)
# ---------------------------------------------------------------------------
def list_signatures() -> List[dict]:
    sigs, packs = load_signatures()
    return [{
        "name": s.name, "ext": s.ext,
        "magic": s.magic.hex()[:16], "offset": s.magic_offset,
        "strength": s.strength,
        "source": "pack" if any(s.name in {x["name"] for pk in packs
                                           for x in pack_signatures(pk)}
                                for _ in [1]) else "builtin",
    } for s in sigs]


def kb_status() -> dict:
    packs = load_packs()
    sigs, _ = load_signatures()
    return {
        "cache_dir": KB_DIR,
        "packs": [{"path": p.get("_path", ""), "source": p.get("source", ""),
                    "updated": p.get("updated", ""),
                    "signatures": len(p.get("signatures", [])),
                    "rules": len(p.get("rules", []))} for p in packs],
        "total_signatures": len(sigs),
        "total_rules": len(load_rules()),
        "default_url": DEFAULT_PACK_URL,
        "current_url": os.environ.get("ORE_KB_URL", "") or DEFAULT_PACK_URL,
    }


def make_sample_pack(path: str) -> str:
    """Write a sample pack (the builtin signatures as JSON) - useful to seed
    a community contribution or to inspect the format."""
    from linux_recovery.carve import SIGNATURES
    sigs = []
    for s in SIGNATURES:
        sigs.append({
            "name": s.name, "ext": s.ext,
            "magic": s.magic.hex(), "magic_offset": s.magic_offset,
            "footer": s.footer.hex() if s.footer else None,
            "strength": s.strength,
        })
    obj = {"version": 1, "source": "builtin-export", "updated": "2026-09-28",
           "signatures": sigs, "rules": []}
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, ensure_ascii=False, indent=2)
    return path


__all__ = [
    "KB_DIR", "DEFAULT_PACK_URL",
    "VALIDATORS", "SIZERS", "CHECKS",
    "register_validator", "register_sizer",
    "update_from_url", "load_packs", "load_signatures", "load_rules",
    "rule_value", "list_signatures", "kb_status", "make_sample_pack",
]
