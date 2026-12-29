"""Read-only validation of little-endian PostgreSQL WAL record bytes."""
import struct

MAX_WAL_RECORD_SIZE = 1 << 30
_U64_MAX = (1 << 64) - 1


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
        view = memoryview(chunk).cast("B")
        for byte in view:
            crc = (crc >> 8) ^ _TABLE[(crc ^ byte) & 255]
    return crc ^ 0xFFFFFFFF


def _record_lsn(value, name, *, allow_zero):
    if type(value) is not int or not 0 <= value <= _U64_MAX:
        raise ValueError(f"invalid WAL {name}")
    if value == 0 and allow_zero:
        return value
    if value == 0 or value & 7:
        raise ValueError(f"unaligned WAL {name}")
    return value


def validate_record(raw, lsn, previous=None):
    """Check a single record's bounds, CRC and physical prev-link.

    This is deliberately not a transaction replay validator.  The input is
    treated as untrusted bytes from a damaged WAL image and is never modified.
    """
    lsn = _record_lsn(lsn, "record LSN", allow_zero=False)
    if previous is not None:
        previous = _record_lsn(previous, "expected prev-link", allow_zero=True)
    if not isinstance(raw, (bytes, bytearray, memoryview)):
        raise ValueError("WAL record must be bytes-like")
    raw = memoryview(raw).cast("B")
    if len(raw) < 24:
        raise ValueError("WAL record length mismatch")
    if len(raw) > MAX_WAL_RECORD_SIZE:
        raise ValueError("WAL record exceeds maximum size")
    total_len = struct.unpack_from("<I", raw)[0]
    if total_len != len(raw) or total_len < 24:
        raise ValueError("WAL record length mismatch")
    prev = struct.unpack_from("<Q", raw, 8)[0]
    if prev and (prev & 7 or prev >= lsn):
        raise ValueError("WAL record prev-link mismatch")
    if previous is not None and prev != previous:
        raise ValueError("WAL record prev-link mismatch")
    expected_crc = struct.unpack_from("<I", raw, 20)[0]
    if crc32c(raw[24:], raw[:20]) != expected_crc:
        raise ValueError("WAL record CRC32C mismatch")
