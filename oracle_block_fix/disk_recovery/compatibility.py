"""Evidence-gated database file-format compatibility decisions.

This module intentionally fails closed: matching extensions or database names
never establish file compatibility. A cross-version/platform rule must bind
complete source and target profiles to vendor and test evidence.
"""
from copy import deepcopy

PROFILE_FIELDS = (
    "engine", "version", "os", "os_release", "architecture", "endian",
    "page_size", "storage_format", "toolchain", "filesystem",
)
REQUIRED_FIELDS = ("engine", "version", "os", "architecture", "endian",
                   "page_size", "storage_format", "toolchain")
ACTIONS = {"direct_file_reuse", "vendor_tool_restore",
           "logical_export_import", "unsupported"}
_NORMALIZED = {"engine", "os", "architecture", "endian", "storage_format",
               "toolchain", "filesystem"}


class CompatibilityError(ValueError):
    """Malformed compatibility profile or evidence rule."""


def normalize_profile(profile):
    if not isinstance(profile, dict):
        raise CompatibilityError("profile must be an object")
    missing = [key for key in REQUIRED_FIELDS
               if key not in profile or profile[key] is None or profile[key] == ""]
    if missing:
        raise CompatibilityError("missing required profile fields: " + ", ".join(missing))
    result = {}
    for key in PROFILE_FIELDS:
        value = profile.get(key)
        if key == "page_size":
            if (not isinstance(value, int) or isinstance(value, bool) or
                    value <= 0 or value > (1 << 30)):
                raise CompatibilityError("page_size must be a positive integer")
            result[key] = value
        elif value is None:
            result[key] = None
        elif not isinstance(value, str) or not value.strip():
            raise CompatibilityError(key + " must be a non-empty string")
        elif key in _NORMALIZED:
            result[key] = value.strip().lower()
        else:
            result[key] = value.strip()
    if result["endian"] not in ("little", "big"):
        raise CompatibilityError("endian must be little or big")
    return result


def _version_relation(source, target, engine):
    if source == target:
        return "exact"
    def parts(value):
        chunks = value.split(".")
        if not chunks or any(not chunk.isdigit() for chunk in chunks):
            return None
        return tuple(int(chunk) for chunk in chunks)
    left, right = parts(source), parts(target)
    if left is None or right is None:
        return "unclassified"
    if engine == "postgresql":
        if any(len(v) != (3 if v[0] < 10 else 2) for v in (left, right)):
            return "unclassified"
        major = lambda v: v[:2] if v[0] < 10 else v[:1]
    elif engine == "mysql":
        if any(len(v) != 3 for v in (left, right)):
            return "unclassified"
        major = lambda v: v[:2]
    else:
        return "unclassified"
    if major(left) == major(right):
        return "same_major_different_minor"
    return "major_changed"


def _profile_differences(source, target):
    return [key for key in PROFILE_FIELDS if source.get(key) != target.get(key)]


def _validate_rule(rule):
    if not isinstance(rule, dict):
        raise CompatibilityError("each compatibility rule must be an object")
    action = rule.get("action")
    if action not in ACTIONS:
        raise CompatibilityError("unsupported compatibility action")
    source = normalize_profile(rule.get("source"))
    target = normalize_profile(rule.get("target"))
    vendor = rule.get("vendor_reference")
    test = rule.get("test_reference")
    if not isinstance(vendor, str) or not vendor.strip():
        raise CompatibilityError("rule requires vendor_reference")
    if action == "direct_file_reuse" and (
            not isinstance(test, str) or not test.strip()):
        raise CompatibilityError("direct file reuse requires test_reference")
    return {"source": source, "target": target, "action": action,
            "vendor_reference": vendor.strip(),
            "test_reference": test.strip() if isinstance(test, str) and test.strip() else None,
            "note": str(rule.get("note") or "")}


def evaluate_compatibility(source, target, rules=()):
    """Return an evidence-bound decision; no rule means direct reuse is denied."""
    src, dst = normalize_profile(source), normalize_profile(target)
    differences = _profile_differences(src, dst)
    candidates = [_validate_rule(rule) for rule in rules]
    matched = [rule for rule in candidates
               if rule["source"] == src and rule["target"] == dst]
    if len(matched) > 1:
        return {
            "decision": "ambiguous_rules", "direct_file_reuse_allowed": False,
            "differences": differences, "matched_rules": len(matched),
            "reason": "multiple exact rules match; resolve the compatibility policy",
        }
    if not matched:
        return {
            "decision": "denied_no_evidence", "action": "unsupported",
            "direct_file_reuse_allowed": False,
            "source": deepcopy(src), "target": deepcopy(dst),
            "differences": differences,
            "version_relation": (_version_relation(src["version"], dst["version"], src["engine"])
                             if src["engine"] == dst["engine"] else "different_engine"),
            "reason": "no exact source/target rule with vendor evidence",
            "safe_alternatives": ["vendor_tool_restore", "logical_export_import"],
        }
    rule = matched[0]
    action = rule["action"]
    if action == "direct_file_reuse":
        blockers = []
        if src["engine"] != dst["engine"]:
            blockers.append("different_engine")
        if any(p[k] is None for p in (src, dst) for k in ("os_release", "filesystem")):
            blockers.append("incomplete_platform_profile")
        if src["engine"] == dst["engine"] == "postgresql" and _version_relation(src["version"], dst["version"], "postgresql") == "major_changed":
            blockers.append("postgresql_major_changed")
        if blockers:
            return {"decision": "denied_unsafe_profile", "action": "unsupported",
                    "direct_file_reuse_allowed": False, "differences": differences,
                    "blockers": blockers, "safe_alternatives": ["vendor_tool_restore", "logical_export_import"]}
    return {
        "decision": "approved_by_explicit_rule" if action != "unsupported" else "denied_by_rule",
        "action": action, "direct_file_reuse_allowed": action == "direct_file_reuse",
        "source": deepcopy(src), "target": deepcopy(dst),
        "differences": differences,
        "version_relation": (_version_relation(src["version"], dst["version"], src["engine"])
                             if src["engine"] == dst["engine"] else "different_engine"),
        "evidence": {"vendor_reference": rule["vendor_reference"],
                     "test_reference": rule["test_reference"]},
        "note": rule["note"],
        "reason": "exact profile pair matched an explicit evidence rule",
    }


def compare_profiles(source, target):
    """Classify version, OS, CPU, endian, page-size and storage differences."""
    src, dst = normalize_profile(source), normalize_profile(target)
    return {
        "version_relation": (_version_relation(src["version"], dst["version"], src["engine"])
                             if src["engine"] == dst["engine"] else "different_engine"),
        "changed_dimensions": _profile_differences(src, dst),
        "same_database_engine": src["engine"] == dst["engine"],
        "same_os": src["os"] == dst["os"] and src["os_release"] == dst["os_release"],
        "same_architecture": src["architecture"] == dst["architecture"],
        "same_endian": src["endian"] == dst["endian"],
        "same_page_size": src["page_size"] == dst["page_size"],
        "same_storage_format": src["storage_format"] == dst["storage_format"],
        "compatibility_proven": False,
        "reason": "profile comparison is descriptive; only explicit evidence rules can approve reuse",
    }
