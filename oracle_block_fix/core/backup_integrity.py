"""Read-only verification of an offline backup artifact against a trusted manifest.

This checks bytes, not database consistency or permission to restore.
The caller must keep the backup immutable throughout verification and use.
"""
import hashlib
import hmac
import os
import re
import stat


class BackupIntegrityError(ValueError):
    """Artifact cannot be verified."""


def verify_backup(path, expected_size, expected_sha256):
    """Return the verified SHA-256; reject missing, changed or damaged files."""
    if type(expected_size) is not int or expected_size < 0:
        raise BackupIntegrityError("invalid expected size")
    if not isinstance(expected_sha256, str) or not re.fullmatch(
            r"[0-9a-fA-F]{64}", expected_sha256):
        raise BackupIntegrityError("invalid SHA-256")
    digest = hashlib.sha256()
    count = 0
    try:
        initial = os.lstat(path)
        if not stat.S_ISREG(initial.st_mode):
            raise BackupIntegrityError("not a regular backup file")
        flags = os.O_RDONLY | getattr(os, "O_BINARY", 0)
        flags |= getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
        fd = os.open(path, flags)
        with os.fdopen(fd, "rb") as stream:
            before = os.fstat(stream.fileno())
            def identity(s):
                return (s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns,
                        s.st_ctime_ns)
            if (not stat.S_ISREG(before.st_mode)
                    or identity(initial) != identity(before)
                    or before.st_size != expected_size):
                raise BackupIntegrityError("backup identity or size mismatch")
            while count < expected_size:
                chunk = stream.read(min(1024 * 1024, expected_size - count))
                if not chunk:
                    raise BackupIntegrityError("truncated backup")
                digest.update(chunk)
                count += len(chunk)
            if stream.read(1):
                raise BackupIntegrityError("backup grew during verification")
            if (identity(before) != identity(os.fstat(stream.fileno()))
                    or identity(before) != identity(os.lstat(path))):
                raise BackupIntegrityError("backup changed during verification")
    except OSError as exc:
        raise BackupIntegrityError("backup read failed") from exc
    actual = digest.hexdigest()
    if not hmac.compare_digest(actual, expected_sha256.lower()):
        raise BackupIntegrityError("backup checksum mismatch")
    return actual
