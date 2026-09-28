"""aidbm_entry.py: thin launcher for the AIDBM offline bundle.

Decodes the custom-encoded payload (build_payload.enc) using the embedded
pass-phrase, registers every business module into sys.modules, then hands
control to cli.commands exactly like the source distribution does.
"""
import base64
import hashlib
import json
import marshal
import os
import sys
import types

_PHRASE = "AIDBM-offline-2026-xK9mP2"            # vendor pass-phrase


def _keystream(key_material: bytes, length: int, salt: bytes) -> bytes:
    out = bytearray()
    counter = 0
    while len(out) < length:
        out += hashlib.sha256(key_material + salt +
                              counter.to_bytes(4, "big")).digest()
        counter += 1
    return bytes(out[:length])


def _unxor(data: bytes, key_material: bytes, salt: bytes) -> bytes:
    ks = _keystream(key_material, len(data), salt)
    return bytes(a ^ b for a, b in zip(data, ks))


def _load_payload() -> dict:
    here = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    path = os.path.join(here, "build_payload.enc")
    with open(path, "r") as fh:
        text = fh.read().strip()
    magic, digest16, enc = text.split(":", 2)
    if magic != "AIDBM1":
        raise RuntimeError("payload corrupt (bad header)")
    key = hashlib.sha256(_PHRASE.encode()).digest()
    raw = _unxor(base64.b64decode(enc), key, b"payload")
    if hashlib.sha256(raw).hexdigest()[:16] != digest16:
        raise RuntimeError("payload integrity check failed (wrong phrase?)")
    return json.loads(raw.decode("utf-8"))


def _install_modules(payload: dict) -> None:
    """Two-pass bootstrap (standard frozen-module technique):
    pass 1 registers every module shell in sys.modules so that any
    `import cli.handlers` issued during pass 2 hits the *blob* instance,
    never a real .py file (which would create a second copy of the class
    hierarchy and break argparse/identity checks)."""
    key = hashlib.sha256(_PHRASE.encode()).digest()
    mods = {}
    # create shells parents-first, and setattr each child on its parent so
    # that `from core import constants` resolves through getattr instead of
    # triggering a filesystem lookup (which would execute the real files)
    for mod_name in sorted(payload["modules"], key=lambda n: n.count(".")):
        parent, _, attr = mod_name.rpartition(".")
        mod = types.ModuleType(mod_name)
        mod.__file__ = "<aidbm>/" + mod_name.replace(".", "/") + ".py"
        if parent:
            mod.__package__ = parent
        else:
            mod.__package__ = mod_name
            mod.__path__ = ["<aidbm>/" + mod_name]
        sys.modules[mod_name] = mod
        mods[mod_name] = (mod, base64.b64decode(payload["modules"][mod_name]))
        if parent:
            parent_mod = sys.modules.get(parent)
            if parent_mod is not None and not hasattr(parent_mod, attr):
                setattr(parent_mod, attr, mod)
    # submodules first (alphabetical from the packer); package __init__
    # modules last (they only re-export, and need children populated).
    # Iterative retry: a module whose top-level `from core.x import Y` runs
    # before its dependency is filled gets deferred to the next round.
    submods = [n for n in payload["modules"] if "." in n]
    inits = [n for n in payload["modules"] if "." not in n]
    queue = submods + inits
    decoded = {n: marshal.loads(_unxor(mods[n][1], key,
                                       n.encode())) for n in queue}
    max_rounds = 8
    for _round in range(max_rounds):
        deferred = []
        progressed = False
        for mod_name in queue:
            mod, _ = mods[mod_name]
            try:
                exec(decoded[mod_name], mod.__dict__)
                progressed = True
            except ImportError as e:
                deferred.append((mod_name, str(e)[:80]))
        queue = [n for n, _ in deferred]
        if not queue:
            break
        if not progressed:
            for n, err in deferred:
                print("[aidbm] cannot init %s: %s" % (n, err),
                      file=sys.stderr)
            break


def main() -> int:
    payload = _load_payload()
    _install_modules(payload)
    sys.argv[0] = "aidbm"
    import oracle_block_fix
    return oracle_block_fix.main(sys.argv[1:])


if __name__ == "__main__":
    sys.exit(main())
