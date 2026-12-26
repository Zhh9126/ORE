"""Read-only evidence discovery for database file-recovery planning.

The probe inventories a caller-selected local evidence directory. It never
connects to a database, reads credentials, changes files, executes SQL, or
starts recovery. Positive flags mean that a recognizable artifact was found
and passed the available structural checks; they do not prove log continuity,
retention coverage, or recoverability.
"""
from __future__ import annotations

import hashlib
import os
import re
from typing import Any, Dict, Iterable, List, Optional, Tuple

MAX_FILES_DEFAULT = 5000
MAX_FILE_BYTES_DEFAULT = 2 * 1024 * 1024 * 1024
READ_CHUNK = 1024 * 1024
PG_WAL_MAGICS = {0xD087, 0xD106, 0xD10D, 0xD110, 0xD113, 0xD116, 0xD118, 0xD101}


def _safe_file(path: str, root: str) -> bool:
    try:
        if os.path.islink(path) or not os.path.isfile(path):
            return False
        return os.path.commonpath((os.path.realpath(root),
                                   os.path.realpath(path))) == os.path.realpath(root)
    except (OSError, ValueError):
        return False


def _sha256(path: str, limit: int) -> Optional[str]:
    digest = hashlib.sha256()
    read = 0
    with open(path, "rb") as fh:
        while True:
            chunk = fh.read(min(READ_CHUNK, limit - read))
            if not chunk:
                break
            digest.update(chunk)
            read += len(chunk)
            if read >= limit:
                break
    return digest.hexdigest() if read == os.path.getsize(path) else None


def _walk(root: str, max_files: int) -> Tuple[List[str], List[str]]:
    paths: List[str] = []
    warnings: List[str] = []
    for current, dirs, names in os.walk(root, followlinks=False):
        dirs[:] = sorted(d for d in dirs
                         if not os.path.islink(os.path.join(current, d)))
        for name in sorted(names):
            path = os.path.join(current, name)
            if not _safe_file(path, root):
                continue
            paths.append(path)
            if len(paths) >= max_files:
                warnings.append("file scan limit reached (%d)" % max_files)
                return paths, warnings
    return paths, warnings


def _mysql_binlog(path: str) -> Dict[str, Any]:
    from mysqlrec.binlog import (
        BinlogReader, XID_EVENT, GTID_LOG_EVENT, ANONYMOUS_GTID_LOG_EVENT,
        QUERY_EVENT,
    )
    from mysqlrec.pitr import classify

    report: Dict[str, Any] = {
        "path": path, "valid": False, "events": 0, "transactions": 0,
        "gtid_events": 0, "row_events": 0, "delete_rows": 0,
        "update_rows": 0, "insert_rows": 0, "destructive_ddl": [],
        "decode_errors": 0, "server_version": "", "file_size": 0,
    }
    reader = BinlogReader(path).open()
    try:
        report["file_size"] = reader.file_size
        report["server_version"] = reader.server_version
        last_end = 4
        for event in reader.events():
            report["events"] += 1
            last_end = event.end_pos
            if event.type_code in (GTID_LOG_EVENT, ANONYMOUS_GTID_LOG_EVENT):
                report["gtid_events"] += 1
            if event.type_code == XID_EVENT:
                report["transactions"] += 1
            if event.is_row_event():
                report["row_events"] += len(event.rows)
                key = event.kind + "_rows"
                report[key] = report.get(key, 0) + len(event.rows)
            if getattr(event, "decode_error", None):
                report["decode_errors"] += 1
            if event.type_code == QUERY_EVENT and event.statement:
                stmt = event.statement.strip()
                upper = stmt.upper()
                if upper in ("COMMIT", "COMMIT WORK"):
                    report["transactions"] += 1
                info = classify(stmt, event.schema)
                if info:
                    report["destructive_ddl"].append({
                        "action": info["action"], "object": info["object"],
                        "schema": info["schema"], "table": info["table"],
                        "position": event.start_pos,
                    })
        report["valid"] = report["events"] > 0 and report["decode_errors"] == 0
        report["last_event_end"] = last_end
        report["trailing_bytes"] = max(0, reader.file_size - last_end)
        if report["trailing_bytes"] >= reader.header_len:
            report["valid"] = False
            report["warning"] = "unparsed bytes remain after final complete event"
    finally:
        reader.close()
    return report


def _postgres_wal(path: str) -> Dict[str, Any]:
    import struct
    result = {"path": path, "valid": False, "size": os.path.getsize(path),
              "magic": None, "timeline": None, "page_address": None,
              "warnings": []}
    with open(path, "rb") as fh:
        header = fh.read(40)
    if len(header) < 24:
        result["warnings"].append("WAL segment is shorter than a page header")
        return result
    magic, info, timeline = struct.unpack_from("<HHI", header, 0)
    page_address = struct.unpack_from("<Q", header, 8)[0]
    result.update(magic="0x%04x" % magic, timeline=timeline,
                  page_address=page_address)
    name = os.path.basename(path)
    result["valid"] = magic in PG_WAL_MAGICS and timeline > 0
    if len(name) == 24 and re.fullmatch(r"[0-9A-Fa-f]{24}", name):
        result["filename_timeline"] = int(name[:8], 16)
        if result["filename_timeline"] != timeline:
            result["valid"] = False
            result["warnings"].append("filename timeline differs from page header")
    else:
        result["warnings"].append("filename is not a standard 24-hex WAL segment")
    return result


def _dm_rlog(path: str) -> Dict[str, Any]:
    from dmrec.rlog import analyze
    report = analyze(path)
    header = report.get("header") or {}
    return {
        "path": path, "valid": bool(header.get("db_magic")),
        "packages": report.get("packages", 0),
        "first_seq": report.get("first_seq"), "last_seq": report.get("last_seq"),
        "last_lsn": report.get("last_lsn"), "diagnostics": report.get("diag", []),
        "repair_suggestion": report.get("repair"),
        "source_mutation": False,
    }


def probe_evidence(engine: str, root: str, *, max_files: int = MAX_FILES_DEFAULT,
                   max_file_bytes: int = MAX_FILE_BYTES_DEFAULT) -> Dict[str, Any]:
    """Discover local evidence for one engine without accepting manual flags."""
    from recovery.scenario_planner import normalize_engine

    canonical = normalize_engine(engine)
    if not isinstance(root, str) or not root.strip():
        raise ValueError("evidence root is required")
    root = os.path.realpath(os.path.abspath(root))
    if not os.path.isdir(root) or os.path.islink(root):
        raise ValueError("evidence root must be an existing non-symlink directory")
    if type(max_files) is not int or not 1 <= max_files <= 50000:
        raise ValueError("max_files must be between 1 and 50000")
    if type(max_file_bytes) is not int or not 4096 <= max_file_bytes <= 16 * 1024**3:
        raise ValueError("max_file_bytes must be between 4096 and 16 GiB")

    paths, warnings = _walk(root, max_files)
    artifacts: List[Dict[str, Any]] = []
    findings: List[Dict[str, Any]] = []
    evidence = {
        "online": False, "undo": False, "binlog": False, "wal": False,
        "redo": False, "backup": False, "snapshot": False,
        "datafile": False, "dictionary": False, "catalog": False,
        "recyclebin": False,
    }
    skipped_large = 0

    for path in paths:
        try:
            size = os.path.getsize(path)
            if size > max_file_bytes:
                skipped_large += 1
                continue
            with open(path, "rb") as fh:
                prefix = fh.read(64)
            name = os.path.basename(path).lower()
            artifact = None
            if canonical == "mysql" and prefix[:4] == bytes((0xFE, 0x62, 0x69, 0x6E)):
                report = _mysql_binlog(path)
                findings.append({"kind": "mysql_binlog", **report})
                if report["valid"]:
                    evidence["binlog"] = True
                artifact = {"kind": "mysql_binlog", "path": os.path.relpath(path, root),
                            "size": size, "sha256": _sha256(path, max_file_bytes),
                            "valid": report["valid"]}
            elif canonical in ("postgresql", "kingbase", "opengauss") and size >= 8192:
                report = _postgres_wal(path)
                if report["magic"] is not None:
                    findings.append({"kind": "wal_segment", **report})
                    if report["valid"]:
                        evidence["wal"] = True
                    artifact = {"kind": "wal_segment",
                                "path": os.path.relpath(path, root),
                                "size": size, "valid": report["valid"]}
            elif canonical == "dameng" and prefix[:6] == b"DMRLOG":
                report = _dm_rlog(path)
                findings.append({"kind": "dm_rlog", **report})
                if report["valid"] and report["packages"]:
                    evidence["redo"] = True
                artifact = {"kind": "dm_rlog", "path": os.path.relpath(path, root),
                            "size": size, "valid": report["valid"]}
            elif canonical == "oracle":
                if name.endswith(".dbf") or name in ("system01.dbf", "sysaux01.dbf"):
                    evidence["datafile"] = True
                    if "undo" in name:
                        evidence["undo"] = True
                    artifact = {"kind": "oracle_datafile", "path": os.path.relpath(path, root), "size": size}
                elif "arch" in name or name.endswith((".arc", ".archivelog")):
                    evidence["redo"] = True
                    artifact = {"kind": "oracle_archivelog_candidate", "path": os.path.relpath(path, root), "size": size}
                elif "control" in name or name.endswith(".ctl"):
                    artifact = {"kind": "oracle_controlfile_candidate", "path": os.path.relpath(path, root), "size": size}
                elif "backup" in name or name.endswith((".bkp", ".bak")):
                    evidence["backup"] = True
                    artifact = {"kind": "oracle_backup_candidate", "path": os.path.relpath(path, root), "size": size}
                elif "undo" in name:
                    evidence["undo"] = True
                    artifact = {"kind": "oracle_undo_candidate", "path": os.path.relpath(path, root), "size": size}
            elif canonical == "mysql":
                if name.endswith(".ibd") or name.endswith(".ibdata"):
                    evidence["datafile"] = True
                    artifact = {"kind": "mysql_tablespace", "path": os.path.relpath(path, root), "size": size}
                elif name.endswith((".sql", ".dump")):
                    evidence["backup"] = True
                    artifact = {"kind": "mysql_backup_candidate", "path": os.path.relpath(path, root), "size": size}
            elif canonical in ("postgresql", "kingbase", "opengauss"):
                if name.startswith(("base", "global")) and name.endswith((".backup", ".tar")):
                    evidence["backup"] = True
                    artifact = {"kind": "pg_backup_candidate", "path": os.path.relpath(path, root), "size": size}
                elif name.endswith(".dat") or name.endswith((".rel", ".heap")):
                    evidence["datafile"] = True
                    artifact = {"kind": "heap_datafile_candidate", "path": os.path.relpath(path, root), "size": size}
            elif canonical == "dameng":
                if name.endswith((".dbf", ".bak")):
                    evidence["datafile" if name.endswith(".dbf") else "backup"] = True
                    artifact = {"kind": "dm_datafile" if name.endswith(".dbf") else "dm_backup_candidate",
                                "path": os.path.relpath(path, root), "size": size}
            if artifact:
                artifacts.append(artifact)
        except (OSError, ValueError, RuntimeError) as exc:
            findings.append({"path": os.path.relpath(path, root),
                             "error": str(exc)[:300]})
    if skipped_large:
        warnings.append("%d files skipped by max_file_bytes" % skipped_large)

    # A directory scan cannot prove live DB connectivity, undo retention,
    # catalog visibility, recycle-bin state, or backup-chain completeness.
    limitations = [
        "Filesystem evidence only: no database login or SQL probe was attempted.",
        "A detected WAL/REDO/binlog file does not prove continuity or target-time coverage.",
        "Oracle online/UNDO/recycle-bin, PostgreSQL catalogs, and MySQL dictionary metadata require a separately authorized live read-only probe.",
        "Artifact names are candidates, not proof that a backup is restorable.",
    ]
    return {
        "format": "ore-evidence-inventory-v1",
        "engine": canonical,
        "root": root,
        "files_scanned": len(paths),
        "artifacts": artifacts,
        "findings": findings,
        "evidence": evidence,
        "warnings": warnings,
        "limitations": limitations,
        "source_mutation": False,
        "database_connection_attempted": False,
        "recovery_started": False,
    }
