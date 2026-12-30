"""Bounded, verified export to a new file in a trusted output directory."""
import hashlib
import os
import re
import tempfile
from pathlib import Path

from .integrity import verify_export


class StreamExportError(ValueError):
    """Invalid source stream or expected manifest."""


def export_stream(path, source, size, expected_sha256, chunk_size=1024 * 1024):
    """Publish only verified bytes; never overwrite an existing destination.

    Requires a trusted output directory and hard-link support. No fallback to
    unsafe overwrite. Source is a binary reader, not a database validator.
    """
    if type(size) is not int or size < 0:
        raise StreamExportError("invalid expected size")
    if type(chunk_size) is not int or not 1 <= chunk_size <= 16 * 1024 * 1024:
        raise StreamExportError("invalid chunk size")
    if not isinstance(expected_sha256, str) or not re.fullmatch(
            r"[0-9a-fA-F]{64}", expected_sha256):
        raise StreamExportError("invalid expected SHA-256")
    expected_sha256 = expected_sha256.lower()
    path = Path(path)
    digest = hashlib.sha256()
    with tempfile.TemporaryDirectory(prefix=".ore-export-", dir=path.parent) as staging:
        temporary = Path(staging) / "payload"
        remaining = size
        with temporary.open("xb") as output:
            while remaining:
                requested = min(remaining, chunk_size)
                chunk = source.read(requested)
                if not isinstance(chunk, bytes) or len(chunk) > requested:
                    raise StreamExportError("invalid source read")
                if not chunk:
                    raise StreamExportError("truncated source")
                if output.write(chunk) != len(chunk):
                    raise OSError("short recovery write")
                digest.update(chunk)
                remaining -= len(chunk)
            tail = source.read(1)
            if not isinstance(tail, bytes) or tail:
                raise StreamExportError("source exceeds expected size or invalid EOF")
            if digest.hexdigest() != expected_sha256:
                raise StreamExportError("source SHA-256 mismatch")
            output.flush()
            os.fsync(output.fileno())
        report = verify_export(temporary, expected_sha256, size)
        os.link(temporary, path)
    return report
