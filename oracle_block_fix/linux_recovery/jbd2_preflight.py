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


def inspect_revoke_block(data, superblock, filesystem_blocks, expected_sequence):
    """Inventory revoke entries only; never apply them to a replay plan."""
    if superblock["issues"] or superblock["superblock_version"] != 2:
        raise ValueError("unsupported journal superblock")
    flags = superblock["incompat"]
    if not flags & 1:
        raise ValueError("revoke feature not enabled")
    if type(filesystem_blocks) is not int or not 0 < filesystem_blocks <= 2**64:
        raise ValueError("invalid filesystem block count")
    if type(expected_sequence) is not int or not 0 <= expected_sequence < 2**32:
        raise ValueError("invalid expected sequence")
    if not isinstance(data, bytes) or len(data) != superblock["block_size"]:
        raise ValueError("short or invalid revoke block")
    magic, kind, sequence, used = struct.unpack_from(">4I", data)
    if magic != MAGIC or kind != 5:
        raise ValueError("invalid revoke block identity")
    if sequence != expected_sequence:
        raise ValueError("revoke sequence mismatch")
    width = 8 if flags & 2 else 4
    tail = 4 if flags & 24 else 0
    if not 16 <= used <= len(data) - tail or (used - 16) % width:
        raise ValueError("invalid revoke entry boundaries")
    entries = [item[0] for item in struct.iter_unpack(
        ">Q" if width == 8 else ">I", data[16:used])]
    if any(block >= filesystem_blocks for block in entries):
        raise ValueError("revoked block outside filesystem")
    return {"sequence": sequence, "entry_width": width, "used_bytes": used,
            "revoked_blocks": entries, "duplicate_count": len(entries) - len(set(entries)),
            "stored_checksum": struct.unpack_from(">I", data, len(data)-4)[0] if tail else None,
            "checksum_verified": False, "replay_authorized": False}
