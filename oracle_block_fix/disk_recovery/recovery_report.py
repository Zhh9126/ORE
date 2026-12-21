"""Unified evidence report for file and database recovery outputs."""
import base64
import datetime
import decimal
import hashlib
import json
import uuid
import json
import os
from pathlib import Path


def _sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _canonical_row_value(value):
    if isinstance(value, (bytes, bytearray, memoryview)):
        return {"$binary_base64": base64.b64encode(bytes(value)).decode("ascii")}
    if isinstance(value, decimal.Decimal):
        return {"$decimal": format(value, "f")}
    if isinstance(value, (datetime.datetime, datetime.date, datetime.time)):
        return {"$datetime": value.isoformat()}
    if isinstance(value, uuid.UUID):
        return {"$uuid": str(value)}
    if isinstance(value, dict):
        if not all(isinstance(key, str) for key in value):
            raise ValueError("canonical row mapping keys must be strings")
        return {key: _canonical_row_value(value[key]) for key in sorted(value)}
    if isinstance(value, (list, tuple)):
        return [_canonical_row_value(item) for item in value]
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    raise ValueError("unsupported canonical row value: %s" % type(value).__name__)


def build_table_manifest(table_name, rows, *, schema, order_by):
    """Stream an ordered table scan into a deterministic data/schema manifest.

    Source and target iterators must use the same explicit ORDER BY key. This
    keeps memory bounded and makes row-order changes visible in the digest.
    """
    if not isinstance(table_name, str) or not table_name:
        raise ValueError("table_name must be non-empty")
    if not isinstance(order_by, str) or not order_by.strip():
        raise ValueError("order_by must describe the stable primary-key ordering")
    schema_bytes = json.dumps(_canonical_row_value(schema), ensure_ascii=False,
                              sort_keys=True, separators=(",", ":"),
                              allow_nan=False).encode("utf-8")
    schema_digest = hashlib.sha256(schema_bytes).hexdigest()
    digest = hashlib.sha256()
    count = 0
    for row in rows:
        canonical = _canonical_row_value(row)
        if not isinstance(canonical, dict):
            raise ValueError("table rows must be mappings")
        encoded = json.dumps(canonical, ensure_ascii=False, sort_keys=True,
                             separators=(",", ":"), allow_nan=False).encode("utf-8")
        digest.update(len(encoded).to_bytes(8, "big"))
        digest.update(encoded)
        count += 1
    return {"table": table_name, "record_count": count,
            "sha256": digest.hexdigest(), "schema_sha256": schema_digest,
            "order_by": order_by, "canonicalization": "ore-json-row-v1"}


def build_database_manifest(tables):
    """Build manifests for named table iterators without materializing rows."""
    if (not isinstance(tables, dict) or not tables or
            any(not isinstance(name, str) or not name for name in tables)):
        raise ValueError("tables must be a non-empty mapping with non-empty string names")
    result = {}
    for name in sorted(tables):
        spec = tables[name]
        if not isinstance(spec, dict) or not {"rows", "schema", "order_by"}.issubset(spec):
            raise ValueError("each table requires rows, schema and order_by")
        result[name] = build_table_manifest(name, spec["rows"],
                                            schema=spec["schema"],
                                            order_by=spec["order_by"])
    return {"format": "ore-database-manifest-v1", "tables": result,
            "tables_total": len(result)}


def _dbapi_row_mapping(description, row):
    names = [item[0] for item in description]
    if isinstance(row, dict):
        return row
    if len(row) != len(names):
        raise ValueError("DB-API row width does not match cursor description")
    return dict(zip(names, row))


def build_dbapi_database_manifest(connection, table_queries, *, fetch_size=1000):
    """Stream ordered rows from a DB-API connection into a table manifest.

    Each table spec supplies schema_sql, data_sql, and a stable order_by
    expression, plus optional schema_params/data_params. The caller must hold
    source and target connections in equivalent consistent-read snapshots;
    this function does not silently change transaction isolation.
    """
    if not isinstance(table_queries, dict) or not table_queries:
        raise ValueError("table_queries must be a non-empty mapping")
    if isinstance(fetch_size, bool) or not isinstance(fetch_size, int) or not 1 <= fetch_size <= 100000:
        raise ValueError("fetch_size must be between 1 and 100000")
    tables = {}
    for name in sorted(table_queries):
        spec = table_queries[name]
        if not isinstance(name, str) or not name or not isinstance(spec, dict):
            raise ValueError("each DB-API table query requires a non-empty name and mapping")
        for key in ("schema_sql", "data_sql", "order_by"):
            if not isinstance(spec.get(key), str) or not spec[key].strip():
                raise ValueError("DB-API table query requires non-empty " + key)
        cursor = connection.cursor()
        try:
            cursor.execute(spec["schema_sql"], spec.get("schema_params", ()))
            schema_description = cursor.description
            if not schema_description:
                raise ValueError("schema_sql must return described columns")
            schema_rows = [_dbapi_row_mapping(schema_description, row)
                           for row in cursor.fetchall()]
            cursor.execute(spec["data_sql"], spec.get("data_params", ()))
            data_description = cursor.description
            if not data_description:
                raise ValueError("data_sql must return described columns")
            def rows():
                while True:
                    batch = cursor.fetchmany(fetch_size)
                    if not batch:
                        break
                    for row in batch:
                        yield _dbapi_row_mapping(data_description, row)
            tables[name] = build_table_manifest(
                name, rows(), schema=schema_rows, order_by=spec["order_by"])
        finally:
            close = getattr(cursor, "close", None)
            if callable(close):
                close()
    return {"format": "ore-database-manifest-v1", "tables": tables,
            "tables_total": len(tables),
            "snapshot_contract": "caller-managed consistent read snapshot",
            "fetch_size": fetch_size}


def compare_database_manifests(source_manifest, target_manifest):
    """Compare two complete database manifests table by table."""
    if not isinstance(source_manifest, dict) or not isinstance(target_manifest, dict):
        raise ValueError("source and target database manifests must be mappings")
    source_tables = source_manifest.get("tables")
    target_tables = target_manifest.get("tables")
    for manifest, tables, label in ((source_manifest, source_tables, "source"),
                                    (target_manifest, target_tables, "target")):
        if (manifest.get("format") != "ore-database-manifest-v1" or
                not isinstance(tables, dict) or
                manifest.get("tables_total") != len(tables)):
            raise ValueError(label + " database manifest is incomplete or malformed")
    comparison = compare_table_manifests(source_tables, target_tables)
    return {"format": "ore-database-validation-v1",
            "passed": bool(comparison["passed"]),
            "tables_total": comparison["tables_total"],
            "tables_passed": comparison["tables_passed"],
            "tables_failed": comparison["tables_failed"],
            "tables": comparison["tables"],
            "source_snapshot_contract": source_manifest.get("snapshot_contract"),
            "target_snapshot_contract": target_manifest.get("snapshot_contract")}


def build_unified_acceptance_report(engine_reports, database_validations):
    """Combine MySQL, PostgreSQL, NTFS and XFS evidence without inferred passes."""
    required_engines = ("mysql", "postgresql", "ntfs", "xfs")
    required_databases = ("mysql", "postgresql")
    if not isinstance(engine_reports, dict) or not isinstance(database_validations, dict):
        raise ValueError("engine_reports and database_validations must be mappings")
    engines = {}
    for name in required_engines:
        report = engine_reports.get(name)
        passed = bool(isinstance(report, dict) and report.get("acceptance_passed") is True)
        engines[name] = {"present": isinstance(report, dict), "passed": passed,
                         "acceptance_level": report.get("acceptance_level") if isinstance(report, dict) else None}
    databases = {}
    for name in required_databases:
        result = database_validations.get(name)
        total = result.get("tables_total", 0) if isinstance(result, dict) else 0
        passed_count = result.get("tables_passed", 0) if isinstance(result, dict) else 0
        failed = result.get("tables_failed", 0) if isinstance(result, dict) else 0
        table_results = result.get("tables", []) if isinstance(result, dict) else []
        passed = bool(isinstance(result, dict) and result.get("passed") is True
                      and isinstance(total, int) and not isinstance(total, bool)
                      and isinstance(passed_count, int) and not isinstance(passed_count, bool)
                      and isinstance(failed, int) and not isinstance(failed, bool)
                      and total > 0 and passed_count == total and failed == 0
                      and isinstance(table_results, list) and len(table_results) == total)
        databases[name] = {"present": isinstance(result, dict), "passed": passed,
                           "tables_total": total, "tables_passed": passed_count,
                           "tables_failed": failed, "table_results": table_results}
    passed = all(item["passed"] for item in engines.values()) and all(
        item["passed"] for item in databases.values())
    return {"format": "ore-unified-acceptance-v1", "required_engines": list(required_engines),
            "engines": engines, "database_validations": databases,
            "acceptance_passed": passed,
            "acceptance_level": "full-end-to-end" if passed else "incomplete-or-failed"}


def write_unified_acceptance_report(path, engine_reports, database_validations):
    """Build and atomically persist the four-engine end-to-end acceptance report."""
    report = build_unified_acceptance_report(engine_reports, database_validations)
    return write_recovery_report(path, report)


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
    try:
        with temporary.open("x", encoding="utf-8") as stream:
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
