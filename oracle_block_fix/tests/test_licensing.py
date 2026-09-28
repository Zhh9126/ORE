"""End-to-end tests for the licensing subsystem.

Covers: machine-code stability/format, pure-RSA sign/verify round trip,
license issue/verify, tamper / wrong-machine / expired rejection, and the
guard's activate -> status -> deactivate lifecycle (isolated license path).
"""
from __future__ import annotations

import json
import os
import shutil
import tempfile
import unittest

from licensing import license as lic
from licensing import rsa_min
from licensing.guard import activate, deactivate, reset_cache, status
from licensing.machine import machine_code


class MachineCodeTest(unittest.TestCase):
    def test_format_and_stability(self):
        code = machine_code()
        self.assertTrue(code.startswith("M1-"))
        parts = code.split("-")
        self.assertEqual(5, len(parts))
        for g in parts[1:]:
            self.assertEqual(4, len(g))
            int(g, 16)                       # hex groups
        self.assertEqual(code, machine_code())   # stable within a process


class RsaMinTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pub, cls.priv = rsa_min.generate_keypair(1024)

    def test_sign_verify_roundtrip(self):
        data = b"phoenix license payload"
        sig = rsa_min.sign_bytes(self.priv, data)
        self.assertTrue(rsa_min.verify_bytes(self.pub, data, sig))

    def test_tampered_data_rejected(self):
        sig = rsa_min.sign_bytes(self.priv, b"original data")
        self.assertFalse(rsa_min.verify_bytes(self.pub, b"tampered data", sig))

    def test_tampered_signature_rejected(self):
        data = b"payload"
        raw = bytearray(rsa_min.sign_bytes(self.priv, data))
        raw[-1] ^= 0xFF
        self.assertFalse(rsa_min.verify_bytes(self.pub, data, bytes(raw)))

    def test_foreign_key_rejected(self):
        pub2, _priv2 = rsa_min.generate_keypair(1024)
        sig = rsa_min.sign_bytes(self.priv, b"payload")
        self.assertFalse(rsa_min.verify_bytes(pub2, b"payload", sig))


class LicenseTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pub, cls.priv = rsa_min.generate_keypair(1024)
        cls.machine = machine_code()

    def test_issue_verify_roundtrip(self):
        key = lic.issue(self.priv, lic.PRODUCT, "客户A", self.machine,
                        days=30, features=["oracle", "mysql"])
        payload = lic.verify(key, self.machine, public=self.pub)
        self.assertEqual("客户A", payload["licensee"])
        self.assertEqual(["mysql", "oracle"], payload["features"])
        self.assertTrue(payload["expiry"])

    def test_perpetual_license(self):
        key = lic.issue(self.priv, lic.PRODUCT, "永久客户", self.machine)
        self.assertIsNone(lic.verify(key, self.machine,
                                     public=self.pub)["expiry"])

    def test_tampered_payload_rejected(self):
        key = lic.issue(self.priv, lic.PRODUCT, "好客户", self.machine, days=30)
        prefix, body, sig = key.split(".")
        payload = json.loads(lic._b64u_decode(body).decode("utf-8"))
        payload["licensee"] = "改名的客户"
        evil = "%s.%s.%s" % (prefix,
                             lic._b64u(json.dumps(
                                 payload, sort_keys=True,
                                 separators=(",", ":")).encode("utf-8")),
                             sig)
        with self.assertRaises(lic.LicenseError):
            lic.verify(evil, self.machine)

    def test_wrong_machine_rejected(self):
        key = lic.issue(self.priv, lic.PRODUCT, "客户B", "M1-0000-0000-0000-0001")
        with self.assertRaises(lic.LicenseError) as cm:
            lic.verify(key, self.machine, public=self.pub)
        self.assertIn("机器码", str(cm.exception))

    def test_expired_rejected(self):
        key = lic.issue(self.priv, lic.PRODUCT, "客户C", self.machine,
                        expiry="2020-01-01")
        with self.assertRaises(lic.LicenseError) as cm:
            lic.verify(key, self.machine, public=self.pub)
        self.assertIn("过期", str(cm.exception))

    def test_wrong_product_rejected(self):
        key = lic.issue(self.priv, "other-product", "客户D", self.machine)
        with self.assertRaises(lic.LicenseError):
            lic.verify(key, self.machine, public=self.pub)

    def test_garbage_rejected(self):
        for bad in ("", "hello", "PHOENIX1.xxx", "PHOENIX1.aaa.bbb"):
            with self.assertRaises(lic.LicenseError):
                lic.verify(bad, self.machine)


class GuardTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="obf_lic_")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.old_path = os.environ.get("OBF_LICENSE")
        os.environ["OBF_LICENSE"] = os.path.join(self.tmp, "license.key")
        self.addCleanup(self._restore_env)
        self.addCleanup(deactivate)
        self.pub, self.priv = rsa_min.generate_keypair(1024)
        # guard.activate() verifies against the embedded vendor key; swap the
        # module-level reference to our test keypair for the test duration.
        self.old_vendor = lic.VENDOR_PUBLIC
        lic.VENDOR_PUBLIC = self.pub
        self.addCleanup(setattr, lic, "VENDOR_PUBLIC", self.old_vendor)

    def _restore_env(self):
        if self.old_path is None:
            os.environ.pop("OBF_LICENSE", None)
        else:
            os.environ["OBF_LICENSE"] = self.old_path

    def test_lifecycle(self):
        self.assertFalse(status(force=True)["licensed"])
        machine = status()["machine_code"]
        key = lic.issue(self.priv, lic.PRODUCT, "守护测试", machine, days=365)
        out = activate(key)
        self.assertTrue(out["licensed"])
        self.assertEqual("守护测试", out["licensee"])
        self.assertTrue(os.path.exists(os.environ["OBF_LICENSE"]))
        # persisted state survives cache reset
        reset_cache()
        self.assertTrue(status()["licensed"])
        deactivate()
        self.assertFalse(status(force=True)["licensed"])

    def test_wrong_key_not_stored(self):
        key = lic.issue(self.priv, lic.PRODUCT, "X",
                        "M1-1111-2222-3333-4444", days=1)
        with self.assertRaises(lic.LicenseError):
            activate(key)
        self.assertFalse(status(force=True)["licensed"])


if __name__ == "__main__":                             # pragma: no cover
    unittest.main()
