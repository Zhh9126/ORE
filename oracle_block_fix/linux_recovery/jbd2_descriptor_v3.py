"""Conservative, read-only checksum-v3 descriptor inventory."""
import struct
from .jbd2_checksum_inspection import inspect_checksum_block


def inspect_descriptor_v3(superblock, image_bytes, block, sequence, filesystem_blocks):
    if type(filesystem_blocks) is not int or not 0 < filesystem_blocks <= 2**64:
        raise ValueError("invalid-filesystem-block-count")
    checked = inspect_checksum_block(superblock, image_bytes, block, sequence, 1)
    flags = struct.unpack_from(">I", superblock, 40)[0]
    if not flags & 16:
        raise ValueError("unsupported-tag-profile")
    if not checked["checksum_matches"]:
        raise ValueError("descriptor-checksum-mismatch")
    uuid = superblock[48:64]
    pos, end = 12, len(block) - 4
    tags = []
    while pos + 16 <= end:
        low, tag_flags, high, checksum = struct.unpack_from(">4I", block, pos)
        pos += 16
        if tag_flags & ~15 or tag_flags & 4:
            raise ValueError("unsupported-tag-flags")
        if high and not flags & 2:
            raise ValueError("unexpected-high-block-address")
        address = low | (high << 32)
        if address >= filesystem_blocks:
            raise ValueError("target-block-outside-filesystem")
        if tag_flags & 2:
            if not tags:
                raise ValueError("missing-initial-tag-uuid")
        else:
            if pos + 16 > end:
                raise ValueError("truncated-tag-uuid")
            if block[pos:pos+16] != uuid:
                raise ValueError("tag-uuid-mismatch")
            pos += 16
        tags.append({"target_block": address, "checksum": checksum,
                     "escaped": bool(tag_flags & 1)})
        if tag_flags & 8:
            return {"sequence": sequence, "tags": tags,
                    "descriptor_checksum_verified": True,
                    "data_checksum_verified": False,
                    "replay_authorized": False}
    raise ValueError("missing-last-tag")
