"""licensing.rsa_min: pure-stdlib RSA (keygen / sign / verify).

Why hand-rolled: the tool must keep running on air-gapped incident hosts with
**zero third-party packages**, so ``cryptography``/``rsa`` are not available.
RSA verify is only a modular exponentiation with the embedded public key -
perfectly safe to implement in stdlib.  Signing happens on the *vendor* side
(the ``licgen`` command) with the private key file; the private key never
ships inside the product.

Implementation notes
--------------------
* PKCS#1 v1.5 padding with the standard SHA-256 DigestInfo prefix - the
  classic, well-specified encoding, unambiguous to verify.
* Key generation uses Miller-Rabin with random bases.
* 2048-bit keys for production; tests use smaller sizes for speed.
"""
from __future__ import annotations

import hashlib
import secrets
from typing import Tuple

# DigestInfo prefix for SHA-256 (RFC 8017 section 9.2)
_DIGEST_INFO = bytes.fromhex("3031300d060960864801650304020105000420")

_SMALL_PRIMES = [2, 3, 5, 7, 11, 13, 17, 19, 23, 29, 31, 37, 41, 43, 47, 53,
                 59, 61, 67, 71, 73, 79, 83, 89, 97, 101, 103, 107, 109, 113]


def _is_probable_prime(n: int, rounds: int = 32) -> bool:
    if n < 2:
        return False
    for p in _SMALL_PRIMES:
        if n % p == 0:
            return n == p
    d = n - 1
    r = 0
    while d % 2 == 0:
        d //= 2
        r += 1
    for _ in range(rounds):
        a = secrets.randbelow(n - 3) + 2          # 2 <= a <= n-2
        x = pow(a, d, n)
        if x in (1, n - 1):
            continue
        for _ in range(r - 1):
            x = x * x % n
            if x == n - 1:
                break
        else:
            return False
    return True


def _gen_prime(bits: int) -> int:
    while True:
        # top two bits set so p*q keeps the full modulus size; odd
        cand = secrets.randbits(bits) | (1 << (bits - 1)) | (1 << (bits - 2)) | 1
        if _is_probable_prime(cand):
            return cand


def _i2osp(x: int, length: int) -> bytes:
    return x.to_bytes(length, "big")


def _os2ip(b: bytes) -> int:
    return int.from_bytes(b, "big")


def generate_keypair(bits: int = 2048) -> Tuple[dict, dict]:
    """Generate an RSA keypair; returns (public, private) as plain dicts.

    public  = {"n": int, "e": 65537, "bits": bits}
    private = {"n": int, "e": 65537, "d": int, "p": int, "q": int, "bits": bits}
    """
    e = 65537
    while True:
        p = _gen_prime(bits // 2)
        q = _gen_prime(bits - bits // 2)
        if p == q:
            continue
        n = p * q
        phi = (p - 1) * (q - 1)
        if phi % e == 0:
            continue                                 # e | phi: pick again
        d = pow(e, -1, phi)
        if d.bit_length() < bits // 2:
            continue
        pub = {"n": n, "e": e, "bits": bits}
        priv = {"n": n, "e": e, "d": d, "p": p, "q": q, "bits": bits}
        return pub, priv


def _emsa_pkcs1_v15(digest: bytes, em_len: int) -> bytes:
    t = _DIGEST_INFO + digest
    if em_len < len(t) + 11:
        raise ValueError("modulus too small")
    ps = b"\xff" * (em_len - len(t) - 3)
    return b"\x00\x01" + ps + b"\x00" + t


def sign_bytes(private: dict, data: bytes) -> bytes:
    """PKCS#1 v1.5 SHA-256 signature over ``data`` using the private key."""
    k = (private["n"].bit_length() + 7) // 8
    digest = hashlib.sha256(data).digest()
    em = _emsa_pkcs1_v15(digest, k)
    sig = pow(_os2ip(em), private["d"], private["n"])
    return _i2osp(sig, k)


def verify_bytes(public: dict, data: bytes, signature: bytes) -> bool:
    """Verify a PKCS#1 v1.5 SHA-256 signature with the public key."""
    try:
        k = (public["n"].bit_length() + 7) // 8
        if len(signature) != k:
            return False
        em = _i2osp(pow(_os2ip(signature), public["e"], public["n"]), k)
        digest = hashlib.sha256(data).digest()
        return em == _emsa_pkcs1_v15(digest, k)
    except (KeyError, ValueError, OverflowError):
        return False


def export_key(key: dict, private: bool = False) -> str:
    """Export a key dict as a readable PEM-like text block."""
    lines = ["-----BEGIN PHOENIX RSA %s KEY-----" % ("PRIVATE" if private
                                                     else "PUBLIC")]
    body = ",".join("%s=%x" % (k, key[k]) for k in sorted(key))
    raw = body.encode("ascii")
    b64 = base64_encode(raw)
    for i in range(0, len(b64), 64):
        lines.append(b64[i:i + 64])
    lines.append("-----END PHOENIX RSA %s KEY-----"
                 % ("PRIVATE" if private else "PUBLIC"))
    return "\n".join(lines)


def parse_key(text: str) -> dict:
    """Parse the PEM-like text produced by :func:`export_key`."""
    b64 = "".join(l for l in text.splitlines() if not l.startswith("-----"))
    raw = base64_decode(b64)
    key = {}
    for kv in raw.decode("ascii").split(","):
        k, _, v = kv.partition("=")
        key[k.strip()] = int(v, 16)
    return key


def base64_encode(raw: bytes) -> str:
    import base64
    return base64.b64encode(raw).decode("ascii")


def base64_decode(s: str) -> bytes:
    import base64
    return base64.b64decode(s.strip())
