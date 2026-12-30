"""Fail-closed contract tests for the SecureFile evidence catalog."""
import hashlib
import unittest

from recovery.outrow_lob import _validate_secure_maps


LOCATOR = "00540001010c0080000100000001000000000001000e489000080100000301abc"
LOCATOR_SHA = hashlib.sha256(LOCATOR.encode("ascii")).hexdigest()
PAYLOAD = b"verified securefile bytes"
PAYLOAD_SHA = hashlib.sha256(PAYLOAD).hexdigest()


def valid_spec():
    return {
        "root": "root",
        "nodes": {"root": {"children": ["leaf"]},
                  "leaf": {"length": len(PAYLOAD), "sha256": PAYLOAD_SHA}},
        "length": len(PAYLOAD),
        "sha256": PAYLOAD_SHA,
    }


class SecureFileManifestContractTests(unittest.TestCase):
    def test_none_means_no_external_catalog(self):
        self.assertEqual(_validate_secure_maps(None), {})

    def test_valid_catalog_is_preserved(self):
        spec = valid_spec()
        self.assertEqual(_validate_secure_maps({LOCATOR_SHA: spec}), {LOCATOR_SHA: spec})

    def test_rejects_non_object_even_when_falsey(self):
        for value in ([], (), "", 0, False):
            with self.subTest(value=value), self.assertRaisesRegex(
                    ValueError, "must be an object"):
                _validate_secure_maps(value)

    def test_bounds_catalog_locator_count(self):
        catalog = {("%064x" % n): {} for n in range(257)}
        with self.assertRaisesRegex(ValueError, "count exceeds limit"):
            _validate_secure_maps(catalog)

    def test_requires_lowercase_locator_digest(self):
        for key in ("A" * 64, "g" * 64, "0" * 63, 7):
            with self.subTest(key=key), self.assertRaisesRegex(
                    ValueError, "lowercase locator SHA-256"):
                _validate_secure_maps({key: {}})

    def test_requires_object_entries_and_known_fields(self):
        with self.assertRaisesRegex(ValueError, "entry must be an object"):
            _validate_secure_maps({LOCATOR_SHA: []})
        with self.assertRaisesRegex(ValueError, "unsupported fields"):
            _validate_secure_maps({LOCATOR_SHA: {"root": "root", "page_size": 8192}})

    def test_bounds_logical_length_and_requires_matching_digest(self):
        for length in (True, 0, -1, 16 * 1024 * 1024 + 1):
            with self.subTest(length=length), self.assertRaisesRegex(
                    ValueError, "logical length"):
                _validate_secure_maps({LOCATOR_SHA: {"length": length, "sha256": PAYLOAD_SHA}})
        with self.assertRaisesRegex(ValueError, "must be supplied together"):
            _validate_secure_maps({LOCATOR_SHA: {"length": 1}})

    def test_requires_lowercase_whole_lob_digest(self):
        for digest in ("A" * 64, "z" * 64, "0" * 63, 123):
            with self.subTest(digest=digest), self.assertRaisesRegex(
                    ValueError, "whole-LOB SHA-256"):
                _validate_secure_maps({LOCATOR_SHA: {"length": 1, "sha256": digest}})

    def test_mining_flags_are_strict_booleans_and_dependency_checked(self):
        for field, value in (("mine_missing", 1), ("mine_repair", "yes")):
            with self.subTest(field=field), self.assertRaisesRegex(
                    ValueError, "flags must be booleans"):
                _validate_secure_maps({LOCATOR_SHA: {field: value}})
        with self.assertRaisesRegex(ValueError, "requires mine_missing"):
            _validate_secure_maps({LOCATOR_SHA: {"mine_repair": True}})

    def test_bounds_index_node_count_and_names(self):
        too_many = {"n%d" % n: {} for n in range(4097)}
        with self.assertRaisesRegex(ValueError, "node limit"):
            _validate_secure_maps({LOCATOR_SHA: {"nodes": too_many}})
        for nodes in ({1: {}}, {"": {}}, {"x" * 129: {}}):
            with self.subTest(nodes=list(nodes)), self.assertRaisesRegex(
                    ValueError, "node names"):
                _validate_secure_maps({LOCATOR_SHA: {"nodes": nodes}})

    def test_root_name_is_bounded(self):
        for root in ("", "r" * 129, 1):
            with self.subTest(root=root), self.assertRaisesRegex(
                    ValueError, "root node name"):
                _validate_secure_maps({LOCATOR_SHA: {"root": root}})

    def test_existing_empty_catalog_entry_remains_forensic_unresolved(self):
        # An empty entry is retained for compatibility: fragments() will
        # reject the incomplete graph and keep physical evidence separately.
        self.assertEqual(_validate_secure_maps({LOCATOR_SHA: {}}), {LOCATOR_SHA: {}})


if __name__ == "__main__":
    unittest.main()
