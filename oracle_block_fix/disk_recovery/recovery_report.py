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


def build_recovery_report(engine, source, entries, *, records_seen=None):
    """Build a deterministic per-output integrity and failure summary."""
    files = []
    errors = []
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
        files.append(record)
    return {
        "format": "ore-recovery-acceptance-v1",
        "engine": str(engine),
        "source": str(source),
        "records_seen": records_seen if records_seen is not None else len(entries),
        "outputs_total": len(files),
        "outputs_recovered": recovered,
        "outputs_failed": len(files) - recovered,
        "all_recovered_outputs_verified": recovered == sum(
            1 for item in files if item.get("recovered")),
        "files": files,
        "errors": errors,
    }


def write_recovery_report(path, report):
    """Atomically persist a JSON acceptance report."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(target.name + ".tmp")
    try:
        with temporary.open("x", encoding="utf-8") as stream:
            json.dump(report, stream, ensure_ascii=False, indent=2, sort_keys=True)
            stream.write("\\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, target)
    except Exception:
        temporary.unlink(missing_ok=True)
        raise
    return str(target)
