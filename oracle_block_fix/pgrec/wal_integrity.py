"""Read-only validation of little-endian PostgreSQL WAL record bytes."""
import struct


def _table():
    result = []
    for value in range(256):
        for _ in range(8):
            value = (value >> 1) ^ (0x82F63B78 if value & 1 else 0)
        result.append(value)
    return tuple(result)


_TABLE = _table()


def crc32c(*chunks):
    crc = 0xFFFFFFFF
    for chunk in chunks:
        for byte in chunk:
            crc = (crc >> 8) ^ _TABLE[(crc ^ byte) & 255]
    return crc ^ 0xFFFFFFFF


def validate_record(raw, lsn, previous=None):
    """Check length, CRC and prev-link; not a transaction replay validator."""
    if len(raw) < 24 or struct.unpack_from("<I", raw)[0] != len(raw):
        raise ValueError("WAL record length mismatch")
    if crc32c(raw[24:], raw[:20]) != struct.unpack_from("<I", raw, 20)[0]:
        raise ValueError("WAL record CRC32C mismatch")
    prev = struct.unpack_from("<Q", raw, 8)[0]
    if prev >= lsn or (previous is not None and prev != previous):
        raise ValueError("WAL record prev-link mismatch")
