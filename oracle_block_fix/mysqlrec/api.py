"""Stable Python facade for the MySQL recovery engines.

The facade deliberately delegates to the existing recovery implementations.
It provides a small, versioned integration surface for CLI, service, and
external automation callers without duplicating on-disk parsing logic.
"""
from __future__ import annotations

from typing import Any, Dict, Iterable, Optional, Sequence


API_VERSION = "1"


def recover_pagezip_page(scanner, page_number: int, *,
                         index_is_clustered: bool,
                         logical_page_size: int = 16384,
                         resolve_external: bool = False,
                         max_lob_bytes: int = 64 * 1024 * 1024,
                         trusted_lobs: Optional[Dict[int, dict]] = None) -> Dict[str, Any]:
    """Reconstruct one Page-Zip leaf through the existing read-only scanner."""
    if not isinstance(page_number, int) or isinstance(page_number, bool) or page_number < 0:
        raise ValueError("page_number must be a non-negative integer")
    if not isinstance(index_is_clustered, bool):
        raise ValueError("index_is_clustered must be boolean")
    if not hasattr(scanner, "view_page_zip_records"):
        raise TypeError("scanner must expose view_page_zip_records")
    return scanner.view_page_zip_records(
        page_number, index_is_clustered=index_is_clustered,
        logical_page_size=logical_page_size, resolve_external=resolve_external,
        max_lob_bytes=max_lob_bytes, trusted_lobs=trusted_lobs)


def recover_external_lob(scanner, reference: bytes, page_size: int = 16384, *,
                         max_pages: int = 4096,
                         max_lob_bytes: int = 256 * 1024 * 1024,
                         zip_space: Optional[int] = None,
                         trusted_pages: Optional[Dict[int, dict]] = None) -> Dict[str, Any]:
    """Recover one off-page value and return bytes plus page-level evidence."""
    from mysqlrec.lob import read_lob_checked

    trace = []
    value = read_lob_checked(
        scanner, reference, page_size, max_pages=max_pages,
        max_lob_bytes=max_lob_bytes, zip_space=zip_space,
        trace=trace, trusted=trusted_pages)
    return {"api_version": API_VERSION, "value": value, "length": len(value),
            "sha256": __import__("hashlib").sha256(value).hexdigest(),
            "pages": trace, "source_mutation": False}


def build_binlog_recovery(events: Iterable[Any], *, table: str = "",
                          schema: str = "", columns: Optional[Sequence[str]] = None,
                          since_timestamp: Optional[int] = None) -> Dict[str, Any]:
    """Build transaction-gated inverse SQL from decoded Binlog events."""
    from mysqlrec.binlog_transactions import build_committed_undo

    report = build_committed_undo(
        events, table=table, schema=schema, cols=columns,
        since_timestamp=since_timestamp)
    report["api_version"] = API_VERSION
    return report


def verify_recovery_exports(source_path: str, target_path: str,
                            primary_key: Iterable[str], *,
                            max_samples: int = 100) -> Dict[str, Any]:
    """Compare source and recovered logical row exports."""
    from mysqlrec.verify import verify_jsonl

    report = verify_jsonl(source_path, target_path, primary_key,
                          max_samples=max_samples)
    report["api_version"] = API_VERSION
    return report


__all__ = [
    "API_VERSION", "recover_pagezip_page", "recover_external_lob",
    "build_binlog_recovery", "verify_recovery_exports",
]
