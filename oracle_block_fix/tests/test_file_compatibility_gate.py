import unittest

from disk_recovery.compatibility import (
    CompatibilityError, compare_profiles, evaluate_compatibility, normalize_profile,
)


def profile(**changes):
    value = {
        "engine": "postgresql", "version": "16.2", "os": "linux",
        "os_release": "ubuntu-22.04", "architecture": "x86_64",
        "endian": "little", "page_size": 8192,
        "storage_format": "heap-v1", "toolchain": "pg_basebackup-16.2",
        "filesystem": "ext4",
    }
    value.update(changes)
    return value


def rule(source, target, action="direct_file_reuse"):
    return {"source": source, "target": target, "action": action,
            "vendor_reference": "vendor-doc:exact-source-target-profile",
            "test_reference": "fixture:test-compat-001"}


class CompatibilityGateTests(unittest.TestCase):
    def test_missing_profile_fails_closed(self):
        with self.assertRaises(CompatibilityError):
            normalize_profile({"engine": "postgresql"})

    def test_invalid_page_size_and_boolean_are_rejected(self):
        for value in (0, -1, True, 1.5):
            with self.subTest(value=value), self.assertRaises(CompatibilityError):
                normalize_profile(profile(page_size=value))

    def test_exact_profile_without_evidence_is_not_auto_approved(self):
        result = evaluate_compatibility(profile(), profile())
        self.assertEqual(result["decision"], "denied_no_evidence")
        self.assertFalse(result["direct_file_reuse_allowed"])

    def test_explicit_exact_evidence_rule_approves_pair(self):
        src, dst = profile(), profile()
        result = evaluate_compatibility(src, dst, [rule(src, dst)])
        self.assertEqual(result["decision"], "approved_by_explicit_rule")
        self.assertTrue(result["direct_file_reuse_allowed"])

    def test_cross_minor_requires_exact_evidence_rule(self):
        src, dst = profile(), profile(version="16.4")
        denied = evaluate_compatibility(src, dst)
        self.assertEqual(denied["version_relation"], "same_major_different_minor")
        self.assertFalse(denied["direct_file_reuse_allowed"])
        self.assertTrue(evaluate_compatibility(src, dst, [rule(src, dst)])["direct_file_reuse_allowed"])

    def test_cross_major_os_arch_endian_and_page_size_are_classified(self):
        src = profile()
        dst = profile(version="17.1", os="windows", os_release="server-2025",
                      architecture="aarch64", endian="big", page_size=16384,
                      storage_format="heap-v2", filesystem="ntfs")
        result = compare_profiles(src, dst)
        self.assertEqual(result["version_relation"], "major_changed")
        for dimension in ("version", "os", "os_release", "architecture",
                          "endian", "page_size", "storage_format", "filesystem"):
            self.assertIn(dimension, result["changed_dimensions"])
        self.assertFalse(result["compatibility_proven"])

    def test_vendor_restore_is_not_direct_file_reuse(self):
        src, dst = profile(), profile(version="17.1")
        result = evaluate_compatibility(src, dst, [rule(src, dst, "vendor_tool_restore")])
        self.assertEqual(result["action"], "vendor_tool_restore")
        self.assertFalse(result["direct_file_reuse_allowed"])

    def test_logical_migration_and_unsupported_rules(self):
        src, dst = profile(), profile(version="17.1")
        self.assertEqual(evaluate_compatibility(
            src, dst, [rule(src, dst, "logical_export_import")])["action"],
            "logical_export_import")
        self.assertEqual(evaluate_compatibility(
            src, dst, [rule(src, dst, "unsupported")])["decision"], "denied_by_rule")

    def test_direct_reuse_requires_vendor_and_test_evidence(self):
        src, dst = profile(), profile()
        bad = rule(src, dst)
        bad.pop("test_reference")
        with self.assertRaises(CompatibilityError):
            evaluate_compatibility(src, dst, [bad])

    def test_duplicate_exact_rules_fail_closed(self):
        src, dst = profile(), profile()
        result = evaluate_compatibility(src, dst, [rule(src, dst), rule(src, dst)])
        self.assertEqual(result["decision"], "ambiguous_rules")
        self.assertFalse(result["direct_file_reuse_allowed"])

    def test_legacy_postgres_major(self):
        self.assertEqual(compare_profiles(profile(version="9.5.3"), profile(version="9.6.1"))["version_relation"], "major_changed")

    def test_mysql_series(self):
        self.assertEqual(compare_profiles(profile(engine="mysql", version="5.6.1"), profile(engine="mysql", version="5.7.1"))["version_relation"], "major_changed")

    def test_unknown_engine(self):
        self.assertEqual(compare_profiles(profile(engine="dm8", version="8.1"), profile(engine="dm8", version="8.2"))["version_relation"], "unclassified")

    def test_invalid_endian(self):
        with self.assertRaises(CompatibilityError):
            normalize_profile(profile(endian="unknown"))

    def test_cross_engine_denied(self):
        src, dst = profile(), profile(engine="mysql")
        self.assertFalse(evaluate_compatibility(src, dst, [rule(src, dst)])["direct_file_reuse_allowed"])

    def test_missing_platform_denied(self):
        for field in ("os_release", "filesystem"):
            src = profile(**{field: None})
            self.assertFalse(evaluate_compatibility(src, src, [rule(src, src)])["direct_file_reuse_allowed"])

    def test_postgres_major_denied(self):
        src, dst = profile(version="9.5.3"), profile(version="9.6.1")
        self.assertFalse(evaluate_compatibility(src, dst, [rule(src, dst)])["direct_file_reuse_allowed"])

    def test_case_normalization_does_not_hide_version_changes(self):
        src = profile(engine="PostgreSQL", os="Linux", architecture="X86_64")
        dst = profile(engine="postgresql", os="linux", architecture="x86_64")
        self.assertEqual(compare_profiles(src, dst)["changed_dimensions"], [])
        dst["version"] = "16.3"
        self.assertEqual(compare_profiles(src, dst)["version_relation"],
                         "same_major_different_minor")


if __name__ == "__main__":
    unittest.main()
