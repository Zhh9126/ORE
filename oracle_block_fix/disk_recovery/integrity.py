"""Source-payload SHA-256 plus independent export readback."""
import hashlib
import os
from pathlib import Path


def file_sha256(path):
    digest = hashlib.sha256()
    with open(path, 'rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def verify_export(path, expected, size):
    actual = file_sha256(path)
    if os.path.getsize(path) != size or actual != expected:
        raise ValueError('recovery output size or SHA-256 mismatch')
    return {'expected_sha256': expected, 'sha256': actual, 'integrity_verified': True}


def write_verified(path, data):
    path = Path(path)
    created = False
    try:
        with path.open('xb') as stream:
            created = True
            if stream.write(data) != len(data):
                raise OSError('short recovery write')
            stream.flush()
            os.fsync(stream.fileno())
        return verify_export(path, hashlib.sha256(data).hexdigest(), len(data))
    except Exception:
        if created:
            path.unlink(missing_ok=True)
        raise
