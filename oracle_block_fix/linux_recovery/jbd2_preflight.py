"""Read-only JBD2 journal superblock preflight; never authorizes replay."""
import struct

MAGIC = 0xC03B3998


def inspect_superblock(data, image_bytes):
    """Inspect a complete first journal block and declared image length."""
    if not isinstance(data, bytes) or len(data) < 1024:
        raise ValueError("short or invalid journal superblock")
    if type(image_bytes) is not int or image_bytes < len(data):
        raise ValueError("invalid journal image length")
    magic, kind, sequence, size, count, first, tid, start = struct.unpack_from(">8I", data)
    if magic != MAGIC or kind not in (3, 4):
        raise ValueError("invalid journal superblock identity")
    if size < 1024 or size > 65536 or size & (size - 1) or len(data) != size:
        raise ValueError("invalid journal block geometry")
    if not 1 <= first < count:
        raise ValueError("invalid journal ring geometry")
    if start and not first <= start < count:
        raise ValueError("journal start outside ring")
    compat, incompat, ro = struct.unpack_from(">3I", data, 36) if kind == 4 else (0, 0, 0)
    issues = []
    if count * size > image_bytes:
        issues.append("truncated-journal")
    if compat & ~1 or incompat & ~0x3f or ro:
        issues.append("unknown-feature")
    if incompat & 8 and incompat & 16:
        issues.append("conflicting-checksum-versions")
    return {"block_size": size, "block_count": count, "first": first,
            "start": start, "transaction_sequence": tid, "superblock_version": kind - 2,
            "compat": compat, "incompat": incompat, "ro_compat": ro,
            "issues": issues, "checksum_verified": False, "replay_authorized": False}
