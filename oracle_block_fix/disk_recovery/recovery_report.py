"""Unified evidence report for file and database recovery outputs."""
import hashlib
import json
import os
from pathlib import Path


def _sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def compare_table_manifests(source_tables, target_tables):
    """Compare table-level row counts and canonical SHA-256 data digests."""
    if not isinstance(source_tables, dict) or not isinstance(target_tables, dict):
        raise ValueError("source and target table manifests must be mappings")
    if any(not isinstance(name, str) or not name for name in list(source_tables) + list(target_tables)):
        raise ValueError("table manifest names must be non-empty strings")
    names = sorted(set(source_tables) | set(target_tables))
    tables = []
    for name in names:
        source = source_tables.get(name)
        target = target_tables.get(name)
        reason = ""
        if source is None or target is None:
            reason = "table missing from source or target manifest"
        elif (not isinstance(source, dict) or not isinstance(target, dict) or
              isinstance(source.get("record_count"), bool) or
              not isinstance(source.get("record_count"), int) or
              isinstance(target.get("record_count"), bool) or
              not isinstance(target.get("record_count"), int) or
              source["record_count"] < 0 or target["record_count"] < 0):
            reason = "invalid table record count"
        else:
            source_hash = source.get("sha256")
            target_hash = target.get("sha256")
            valid_source = isinstance(source_hash, str) and len(source_hash) == 64 and all(ch in "0123456789abcdefABCDEF" for ch in source_hash)
            valid_target = isinstance(target_hash, str) and len(target_hash) == 64 and all(ch in "0123456789abcdefABCDEF" for ch in target_hash)
            if not valid_source or not valid_target:
                reason = "missing or invalid table SHA-256 digest"
            elif source["record_count"] != target["record_count"]:
                reason = "table record count mismatch"
            elif source_hash.lower() != target_hash.lower():
                reason = "table SHA-256 mismatch"
            elif bool(source.get("schema_sha256")) != bool(target.get("schema_sha256")):
                reason = "table schema SHA-256 missing from one manifest"
            elif source.get("schema_sha256") and (
                    not isinstance(source["schema_sha256"], str) or
                    len(source["schema_sha256"]) != 64 or
                    any(ch not in "0123456789abcdefABCDEF" for ch in source["schema_sha256"]) or
                    not isinstance(target["schema_sha256"], str) or
                    len(target["schema_sha256"]) != 64 or
                    any(ch not in "0123456789abcdefABCDEF" for ch in target["schema_sha256"])):
                reason = "invalid table schema SHA-256 digest"
            elif source.get("schema_sha256") and source["schema_sha256"].lower() != target["schema_sha256"].lower():
                reason = "table schema SHA-256 mismatch"
        tables.append({"table": name, "passed": not reason, "reason": reason,
                       "source_record_count": source.get("record_count") if isinstance(source, dict) else None,
                       "target_record_count": target.get("record_count") if isinstance(target, dict) else None})
    return {"format": "ore-table-data-validation-v1",
            "passed": bool(tables) and all(item["passed"] for item in tables),
            "tables_total": len(tables),
            "tables_passed": sum(1 for item in tables if item["passed"]),
            "tables_failed": sum(1 for item in tables if not item["passed"]),
            "tables": tables}

def build_recovery_report(engine, source, entries, *, records_seen=None, data_validation=None):
    """Build a deterministic per-output integrity and failure summary."""
    files = []
    errors = []
    warnings = []
    recovered = 0
    for index, item in enumerate(entries):
        record = dict(item)
        output = record.get("output") or ""
        if record.get("recovered") and output:
            try:
                actual_size = os.path.getsize(output)
                digest = _sha256(output)
                expected_size = record.get("size")
                if expected_size is not None and expected_size != actual_size:
                    raise ValueError("recovery output size mismatch")
                expected_digest = record.get("sha256")
                if expected_digest and expected_digest != digest:
                    raise ValueError("recovery output SHA-256 mismatch")
                record.update(size=actual_size, sha256=digest,
                              integrity_verified=True)
                recovered += 1
            except (OSError, ValueError) as exc:
                record.update(recovered=False, output="",
                              integrity_verified=False, error=str(exc))
        elif record.get("recovered"):
            record.update(recovered=False, integrity_verified=False,
                          error=record.get("error") or "recovery output path missing")
        if not record.get("recovered"):
            reason = str(record.get("error") or "not recovered")
            errors.append({"index": index, "reason": reason})
        if record.get('reflink_enabled') and not record.get('refcount_btree_verified'):
            warnings.append({'index': index, 'reason': 'XFS reflink refcount B+Tree was not fully verified'})
        for ref_error in record.get('refcount_errors', []):
            warnings.append({'index': index, 'reason': str(ref_error.get('reason', ref_error))})
        files.append(record)
    outputs_failed = len(files) - recovered
    all_outputs_verified = recovered == sum(1 for item in files if item.get("recovered"))
    file_integrity_passed = outputs_failed == 0 and all_outputs_verified
    data_passed = None if data_validation is None else bool(data_validation.get("passed"))
    return {
        "format": "ore-recovery-acceptance-v1",
        "engine": str(engine),
        "source": str(source),
        "records_seen": records_seen if records_seen is not None else len(entries),
        "outputs_total": len(files),
        "outputs_recovered": recovered,
        "outputs_failed": outputs_failed,
        "all_recovered_outputs_verified": all_outputs_verified,
        "file_integrity_passed": file_integrity_passed,
        "files": files,
        "errors": errors,
        "warnings": warnings,
        "data_validation": data_validation,
        "data_validation_passed": data_passed,
        "acceptance_passed": (False if not file_integrity_passed else
                              None if data_passed is None else data_passed),
        "acceptance_level": ("file-integrity-only" if file_integrity_passed and data_passed is None
                             else "data-and-file" if file_integrity_passed and data_passed
                             else "failed"),
    }


def write_recovery_report(path, report):
    """Atomically persist a JSON acceptance report."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(target.name + ".tmp")
    created = False
    created = False
    try:
        with temporary.open("x", encoding="utf-8") as stream:
            created = True
            created = True
            json.dump(report, stream, ensure_ascii=False, indent=2, sort_keys=True)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, target)
    except Exception:
        if created:
            temporary.unlink(missing_ok=True)
        raise
    return str(target)
