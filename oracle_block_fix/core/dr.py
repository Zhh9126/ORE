"""Evidence-based disaster-recovery drill evaluation.

This module evaluates recorded drill evidence; it does not execute failover,
restore databases, or claim that a database engine supports a recovery path.
A drill passes only when its measured RPO/RTO and explicit integrity,
application, backup-chain, and (when required) fencing checks pass.
"""
from __future__ import annotations

import math
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

_TEXT_FIELDS = (
    "scenario", "database", "source_version", "target_version",
    "toolchain", "recovery_method",
)
_TIME_FIELDS = (
    "failure_at", "last_durable_commit_at", "service_restored_at",
)
_CHECK_FIELDS = (
    "backup_chain_verified", "data_integrity_verified",
    "application_verified",
)


def _utc_timestamp(value: Any, field: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("%s must be an ISO-8601 timestamp" % field)
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise ValueError("%s is not a valid ISO-8601 timestamp" % field)
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("%s must include a UTC offset" % field)
    return parsed.astimezone(timezone.utc)


def _nonnegative_seconds(value: Any, field: str) -> float:
    if isinstance(value, bool):
        raise ValueError("%s must be a non-negative number" % field)
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise ValueError("%s must be a non-negative number" % field)
    if not math.isfinite(number) or number < 0:
        raise ValueError("%s must be a finite non-negative number" % field)
    return number


def evaluate_dr_drill(record: Dict[str, Any]) -> Dict[str, Any]:
    """Evaluate one DR drill record and return measured metrics + violations.

    Required timestamps:
      * failure_at: when the outage/disaster began;
      * last_durable_commit_at: latest commit known durable at recovery;
      * service_restored_at: when the recovered service passed its application
        readiness check.

    All timestamps must be timezone-aware ISO-8601 strings. RPO is measured
    as failure_at - last_durable_commit_at; RTO is service_restored_at -
    failure_at. Missing or unverifiable evidence fails closed.
    """
    if not isinstance(record, dict):
        raise TypeError("record must be a mapping")

    violations: List[str] = []
    for field in _TEXT_FIELDS:
        value = record.get(field)
        if not isinstance(value, str) or not value.strip():
            violations.append("missing_required_field:%s" % field)

    times: Dict[str, Optional[datetime]] = {}
    for field in _TIME_FIELDS:
        try:
            times[field] = _utc_timestamp(record.get(field), field)
        except ValueError as exc:
            times[field] = None
            violations.append("invalid_timestamp:%s" % field)

    target_rpo = None
    target_rto = None
    try:
        target_rpo = _nonnegative_seconds(
            record.get("target_rpo_seconds"), "target_rpo_seconds")
    except ValueError:
        violations.append("invalid_target:target_rpo_seconds")
    try:
        target_rto = _nonnegative_seconds(
            record.get("target_rto_seconds"), "target_rto_seconds")
    except ValueError:
        violations.append("invalid_target:target_rto_seconds")

    for field in _CHECK_FIELDS:
        if record.get(field) is not True:
            violations.append("verification_not_passed:%s" % field)

    evidence = record.get("evidence")
    if not isinstance(evidence, list) or not evidence:
        violations.append("missing_evidence_references")
        evidence_count = 0
    else:
        evidence_count = 0
        for item in evidence:
            if (isinstance(item, dict)
                    and isinstance(item.get("kind"), str)
                    and item["kind"].strip()
                    and isinstance(item.get("reference"), str)
                    and item["reference"].strip()):
                evidence_count += 1
        if evidence_count != len(evidence):
            violations.append("invalid_evidence_reference")

    scenario_key = str(record.get("scenario") or "").strip().lower()
    fencing_scenarios = {"site_loss", "primary_site_loss", "region_loss",
                         "availability_zone_loss", "network_partition",
                         "split_brain", "primary_node_loss"}
    requires_fencing = record.get("requires_fencing")
    if requires_fencing is None:
        requires_fencing = scenario_key in fencing_scenarios
    elif not isinstance(requires_fencing, bool):
        violations.append("invalid_flag:requires_fencing")
        requires_fencing = False
    if requires_fencing and record.get("fencing_verified") is not True:
        violations.append("verification_not_passed:fencing_verified")

    failure_at = times["failure_at"]
    last_commit = times["last_durable_commit_at"]
    restored_at = times["service_restored_at"]
    actual_rpo = None
    actual_rto = None
    if failure_at and last_commit:
        actual_rpo = (failure_at - last_commit).total_seconds()
        if actual_rpo < 0:
            violations.append("last_durable_commit_after_failure")
            actual_rpo = None
    if failure_at and restored_at:
        actual_rto = (restored_at - failure_at).total_seconds()
        if actual_rto < 0:
            violations.append("service_restored_before_failure")
            actual_rto = None

    if actual_rpo is not None and target_rpo is not None:
        if actual_rpo > target_rpo:
            violations.append("rpo_target_exceeded")
    if actual_rto is not None and target_rto is not None:
        if actual_rto > target_rto:
            violations.append("rto_target_exceeded")

    return {
        "passed": not violations,
        "status": "PASS" if not violations else "FAIL",
        "database": record.get("database", ""),
        "scenario": record.get("scenario", ""),
        "metrics": {
            "actual_rpo_seconds": (round(actual_rpo, 3)
                                   if actual_rpo is not None else None),
            "target_rpo_seconds": target_rpo,
            "actual_rto_seconds": (round(actual_rto, 3)
                                   if actual_rto is not None else None),
            "target_rto_seconds": target_rto,
        },
        "evidence_count": evidence_count,
        "violations": violations,
    }
