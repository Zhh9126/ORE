"""Order-independent, bounded-memory verification of MySQL recovery exports.

Input format: UTF-8 JSON Lines, one row object per line. Binary values should
be represented as a stable JSON object such as {"$binary_base64": "..."}.
The verifier compares the complete row object, not only primary-key values.
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import json
import math
import os
import sqlite3
import struct
import tempfile
from contextlib import ExitStack
from decimal import Decimal, InvalidOperation
from typing import Any, Dict, Iterable, Optional, Tuple


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON object key: %s" % key)
        result[key] = value
    return result


def _reject_constant(value):
    raise ValueError("non-finite JSON number is not valid recovery evidence: %s" % value)


def _json(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def _decimal_token(value):
    sign, digits, exponent = value.as_tuple()
    coefficient = "".join(map(str, digits))
    trimmed = coefficient.rstrip("0")
    sign_text = "-" if sign else ""
    if not trimmed:
        return sign_text + "0.0"
    exponent += len(coefficient) - len(trimmed)
    return f"{sign_text}{trimmed}e{exponent}"


def _canonical_object(value):
    return "{" + ",".join(_json(key) + ":" + _canonical(value[key])
                          for key in sorted(value)) + "}"


def _canonical(value: Any) -> str:
    if isinstance(value, dict):
        if "$binary_base64" in value:
            if set(value) != {"$binary_base64"} or not isinstance(value["$binary_base64"], str):
                raise ValueError("binary JSON value must contain only a string $binary_base64 field")
            try:
                raw = base64.b64decode(value["$binary_base64"], validate=True)
            except (binascii.Error, ValueError) as exc:
                raise ValueError("invalid Base64 binary value") from exc
            # The input encoding reserves this key for a string. A valid
            # input object therefore cannot impersonate this internal token.
            return _json({"$binary_base64": [len(raw), hashlib.sha256(raw).hexdigest()]})
        return _canonical_object(value)
    if isinstance(value, list):
        return "[" + ",".join(map(_canonical, value)) + "]"
    if isinstance(value, Decimal):
        return _decimal_token(value)
    return _json(value)


def _sample_decimal(token):
    exact = Decimal(token)
    approx = float(exact)
    if math.isfinite(approx) and Decimal(str(approx)) == exact:
        return approx
    return {"$decimal": str(exact)}


def _sample_key(key_json):
    values = json.loads(key_json, parse_float=_sample_decimal)
    return [{"__ore_binary__": value["$binary_base64"]}
            if isinstance(value, dict) and "$binary_base64" in value else value
            for value in values]


def _load_row(line: str, path: str, line_no: int) -> Dict[str, Any]:
    try:
        row = json.loads(line, object_pairs_hook=_unique_object,
                         parse_constant=_reject_constant, parse_float=Decimal)
    except (ValueError, TypeError, InvalidOperation) as exc:
        raise ValueError("%s:%d: invalid JSON row: %s" %
                         (path, line_no, exc)) from exc
    if not isinstance(row, dict) or not row:
        raise ValueError("%s:%d: each JSONL row must be a non-empty object" %
                         (path, line_no))
    if any(not isinstance(key, str) for key in row):
        raise ValueError("%s:%d: column names must be strings" % (path, line_no))
    return row


def _insert_rows(connection, table: str, source, primary_key: Tuple[str, ...],
                 expected_columns: Optional[Tuple[str, ...]]):
    count = 0
    columns = expected_columns
    path = source.name
    statement = "INSERT INTO %s (pk, digest) VALUES (?, ?)" % table
    try:
        for line_no, line in enumerate(source, 1):
            if not line.strip():
                continue
            row = _load_row(line, path, line_no)
            row_columns = tuple(sorted(row))
            if columns is None:
                columns = row_columns
            elif row_columns != columns:
                raise ValueError("%s:%d: row schema differs from the table schema" %
                                 (path, line_no))
            key_values = []
            for key in primary_key:
                if key not in row:
                    raise ValueError("%s:%d: primary-key column %s is missing" %
                                     (path, line_no, key))
                if row[key] is None:
                    raise ValueError("%s:%d: primary-key column %s is NULL" %
                                     (path, line_no, key))
                if isinstance(row[key], list) or (
                        isinstance(row[key], dict)
                        and set(row[key]) != {"$binary_base64"}):
                    raise ValueError("%s:%d: primary-key column %s must be scalar" %
                                     (path, line_no, key))
                key_values.append(row[key])
            key_json = _canonical(key_values)
            row_json = _canonical_object(row)
            digest = hashlib.sha256(row_json.encode("utf-8")).hexdigest()
            try:
                connection.execute(statement, (key_json, digest))
            except sqlite3.IntegrityError as exc:
                raise ValueError("%s:%d: duplicate primary key %s" %
                                 (path, line_no, key_json)) from exc
            count += 1
    except OSError as exc:
        raise ValueError("cannot read recovery export %s: %s" % (path, exc)) from exc
    return count, columns


def _open_export(stack, path):
    try:
        return stack.enter_context(open(path, "r", encoding="utf-8-sig", newline=""))
    except OSError as exc:
        raise ValueError("cannot read recovery export %s: %s" % (path, exc)) from exc


def _table_digest(connection, table: str) -> str:
    digest = hashlib.sha256()
    query = "SELECT pk, digest FROM %s ORDER BY pk" % table
    for key, row_digest in connection.execute(query):
        key_bytes = key.encode("utf-8")
        row_bytes = bytes.fromhex(row_digest)
        digest.update(struct.pack(">Q", len(key_bytes)))
        digest.update(key_bytes)
        digest.update(row_bytes)
    return digest.hexdigest()


def verify_jsonl(source_path: str, target_path: str, primary_key: Iterable[str],
                 *, max_samples: int = 100) -> Dict[str, Any]:
    """Compare two JSONL row exports independent of row order.

    SQLite staging bounds memory use and detects duplicate primary keys. The
    result includes per-side row counts, deterministic table digests, and a
    bounded sample of missing, extra, or changed rows. Compare digests only
    within the same digest version. Column sets can be verified when both
    exports contain rows.
    """
    keys = tuple(primary_key)
    if not keys or any(not isinstance(k, str) or not k for k in keys):
        raise ValueError("at least one non-empty primary-key column is required")
    if len(set(keys)) != len(keys):
        raise ValueError("primary-key columns must be unique")
    if (not isinstance(max_samples, int) or isinstance(max_samples, bool)
            or not 0 <= max_samples <= 1000):
        raise ValueError("max_samples must be an integer from 0 to 1000")

    with ExitStack() as stack:
        source = _open_export(stack, source_path)
        target = _open_export(stack, target_path)
        if os.path.samestat(os.fstat(source.fileno()), os.fstat(target.fileno())):
            raise ValueError("source and target exports must be different files")
        tmp = stack.enter_context(tempfile.TemporaryDirectory(prefix="ore-mysql-verify-"))
        db = sqlite3.connect(os.path.join(tmp, "verify.sqlite3"))
        try:
            db.execute("CREATE TABLE source (pk TEXT PRIMARY KEY, digest TEXT NOT NULL)")
            db.execute("CREATE TABLE target (pk TEXT PRIMARY KEY, digest TEXT NOT NULL)")
            source_count, source_columns = _insert_rows(
                db, "source", source, keys, None)
            target_count, target_columns = _insert_rows(
                db, "target", target, keys, source_columns)
            columns = source_columns or target_columns or ()
            db.commit()

            missing = db.execute(
                "SELECT s.pk FROM source s LEFT JOIN target t ON t.pk=s.pk "
                "WHERE t.pk IS NULL ORDER BY s.pk")
            extra = db.execute(
                "SELECT t.pk FROM target t LEFT JOIN source s ON s.pk=t.pk "
                "WHERE s.pk IS NULL ORDER BY t.pk")
            changed = db.execute(
                "SELECT s.pk FROM source s JOIN target t ON t.pk=s.pk "
                "WHERE s.digest != t.digest ORDER BY s.pk")

            samples = []
            missing_count = extra_count = changed_count = 0
            for kind, cursor in (("missing_in_target", missing),
                                 ("extra_in_target", extra),
                                 ("row_mismatch", changed)):
                for (key_json,) in cursor:
                    if kind == "missing_in_target":
                        missing_count += 1
                    elif kind == "extra_in_target":
                        extra_count += 1
                    else:
                        changed_count += 1
                    if len(samples) < max_samples:
                        samples.append({"type": kind, "primary_key": _sample_key(key_json)})

            source_digest = _table_digest(db, "source")
            target_digest = _table_digest(db, "target")
            equal = (missing_count == 0 and extra_count == 0 and changed_count == 0
                     and source_count == target_count)
            return {
                "format": "ore-mysql-recovery-verification-v1",
                "digest_version": 2,
                "equal": equal,
                "primary_key": list(keys),
                "columns": list(columns),
                "column_sets_verified": bool(source_count and target_count),
                "source": {"rows": source_count, "sha256": source_digest},
                "target": {"rows": target_count, "sha256": target_digest},
                "missing_in_target": missing_count,
                "extra_in_target": extra_count,
                "row_mismatch": changed_count,
                "sample_limit": max_samples,
                "mismatches": samples,
                "source_mutation": False,
                "method": "canonical-row-sha256 plus exact primary-key set comparison",
            }
        finally:
            db.close()


__all__ = ["verify_jsonl"]
