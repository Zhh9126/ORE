"""Read-only JBD2 checksum inspection; never grants replay permission."""
import struct
from .jbd2_preflight import inspect_superblock, MAGIC


def crc32c_raw(data, seed=0xffffffff):
    """Linux-style reflected CRC32C, without final XOR."""
    for byte in data:
        seed ^= byte
        for _ in range(8):
            seed = (seed >> 1) ^ (0x82f63b78 if seed & 1 else 0)
    return seed


def inspect_checksum_block(superblock, image_bytes, block, sequence, kind):
    """Check one descriptor, revoke or commit block, not a transaction."""
    profile = inspect_superblock(superblock, image_bytes)
    flags = profile["incompat"]
    if (profile["issues"] or profile["superblock_version"] != 2
            or profile["compat"] or flags & 32
            or flags & 24 not in (8, 16) or superblock[80] != 4):
        raise ValueError("unsupported-checksum-profile")
    uuid = superblock[48:64]
    if uuid == bytes(16):
        raise ValueError("missing-journal-uuid")
    if type(sequence) is not int or not 0 <= sequence < 2**32:
        raise ValueError("invalid-sequence")
    if type(kind) is not int or kind not in (1, 2, 5):
        raise ValueError("unsupported-block-kind")
    if kind == 5 and not flags & 1:
        raise ValueError("revoke-not-enabled")
    if not isinstance(block, bytes) or len(block) != profile["block_size"]:
        raise ValueError("invalid-block-length")
    if struct.unpack_from(">3I", block) != (MAGIC, kind, sequence):
        raise ValueError("block-identity-mismatch")
    offset = 16 if kind == 2 else len(block) - 4
    stored = struct.unpack_from(">I", block, offset)[0]
    seed = crc32c_raw(uuid)
    calculated = crc32c_raw(block[:offset] + bytes(4) + block[offset+4:], seed)
    return {"kind": kind, "sequence": sequence, "stored_checksum": stored,
            "calculated_checksum": calculated, "checksum_matches": stored == calculated,
            "superblock_checksum_verified": False, "replay_authorized": False}
