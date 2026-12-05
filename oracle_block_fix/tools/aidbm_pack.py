"""tools/aidbm_pack.py: build the custom-encoded code payload.

Business modules are compiled to code objects, marshalled, then encoded
with a custom keystream derived from a vendor pass-phrase (per-module
keys: SHA-256 chain of pass-phrase + module name).

Usage:
    python tools/aidbm_pack.py --code "your-phrase" -o build_payload.enc
"""
import argparse
import base64
import glob
import hashlib
import json
import marshal
import os

MODULES = ["core", "pgrec", "dmrec", "mysqlrec", "licensing", "repair",
           "recovery", "web", "cli", "mcp"]


def _keystream(key_material: bytes, length: int, salt: bytes) -> bytes:
    out = bytearray()
    counter = 0
    while len(out) < length:
        out += hashlib.sha256(key_material + salt +
                              counter.to_bytes(4, "big")).digest()
        counter += 1
    return bytes(out[:length])


def _xor(data: bytes, key_material: bytes, salt: bytes) -> bytes:
    ks = _keystream(key_material, len(data), salt)
    return bytes(a ^ b for a, b in zip(data, ks))


def collect_modules():
    mods = []
    for pkg in MODULES:
        # the package itself (pkg/__init__.py IS the module named `pkg`)
        if os.path.exists(os.path.join(pkg, "__init__.py")) and pkg not in mods:
            mods.append(pkg)
        for py in sorted(glob.glob(os.path.join(pkg, "[a-z]*.py"))):
            mod = py[:-3].replace(os.sep, ".")
            if mod not in mods:
                mods.append(mod)
    return mods


def build(code_phrase: str, out_path: str) -> dict:
    key = hashlib.sha256(code_phrase.encode("utf-8")).digest()
    modules = {}
    errors = []
    for mod in collect_modules():
        if mod in MODULES:
            py = os.path.join(mod, "__init__.py")     # package itself
        else:
            py = mod.replace(".", os.sep) + ".py"
        try:
            with open(py, "rb") as fh:
                src = fh.read()
            code = compile(src, py, "exec")
            blob = marshal.dumps(code)
            modules[mod] = base64.b64encode(
                _xor(blob, key, mod.encode())).decode()
        except Exception as e:                          # pragma: no cover
            errors.append((mod, str(e)))
    raw = json.dumps({"ver": 1, "modules": modules},
                     sort_keys=True).encode("utf-8")
    enc = base64.b64encode(_xor(raw, key, b"payload")).decode()
    header = "AIDBM1:" + hashlib.sha256(raw).hexdigest()[:16] + ":"
    with open(out_path, "w") as fh:
        fh.write(header + enc)
    return {"modules": len(modules), "errors": errors, "out": out_path,
            "size": os.path.getsize(out_path)}


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--code", required=True, help="custom encoding phrase")
    ap.add_argument("-o", default="build_payload.enc")
    a = ap.parse_args()
    r = build(a.code, a.o)
    print("modules :", r["modules"])
    print("errors  :", len(r["errors"]))
    for m, e in r["errors"]:
        print("  FAILED", m, e[:120])
    print("payload :", r["out"], "(%d bytes)" % r["size"])
