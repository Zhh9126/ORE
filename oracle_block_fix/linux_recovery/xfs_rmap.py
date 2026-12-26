"""Read-only XFS v5 reverse-mapping (RMAPBT) B+Tree validation."""
import struct


RMAP_MAGIC = b"RMB3"
RMAP_HEADER_SIZE = 56
RMAP_CRC_OFFSET = 52
NULL_AGBLOCK = 0xFFFFFFFF
RMAP_FLAG_MASK = 0x7 << 61
RMAP_OFFSET_MASK = (1 << 54) - 1
RMAP_RESERVED_MASK = ((1 << 61) - 1) ^ RMAP_OFFSET_MASK
RMAP_OWNER_COW = (1 << 64) - 9


class RmapError(ValueError):
    """Malformed XFS reverse-mapping metadata."""


def _key_tuple(startblock, owner, offset):
    return startblock, owner, offset


def walk_rmap_tree(read_ag_block, *, root, levels, agno, ag_length,
                   block_size, expected_uuid, agblklog=0, max_blocks=100000):
    """Validate an AG reverse-map tree and return physical-owner records."""
    if root == NULL_AGBLOCK and levels == 0:
        return []
    if not (0 <= root < ag_length and 1 <= levels <= 64):
        raise RmapError("invalid XFS rmap root pointer or level count")
    if block_size < RMAP_HEADER_SIZE + 24 or block_size & (block_size - 1):
        raise RmapError("invalid XFS rmap block size")
    seen = set()
    siblings = {}
    records = []
    visited = 0

    def walk(pointer, expected_level):
        nonlocal visited
        if pointer == NULL_AGBLOCK or pointer >= ag_length or pointer in seen:
            raise RmapError("null, out-of-range or cyclic XFS rmap pointer")
        seen.add(pointer)
        visited += 1
        if visited > max_blocks:
            raise RmapError("XFS rmap tree exceeds configured block limit")
        block = read_ag_block(agno, pointer)
        if len(block) != block_size or block[:4] != RMAP_MAGIC:
            raise RmapError("invalid or truncated XFS RMA3 block")
        from linux_recovery.xfs_undelete import verify_xfs_crc32c
        if not verify_xfs_crc32c(block, RMAP_CRC_OFFSET):
            raise RmapError("XFS rmap B+Tree CRC32C mismatch")
        level, count = struct.unpack_from(">HH", block, 4)
        left, right = struct.unpack_from(">II", block, 8)
        recorded_block = struct.unpack_from(">Q", block, 16)[0]
        recorded_uuid = bytes(block[32:48])
        owner_ag = struct.unpack_from(">I", block, 48)[0]
        if (level != expected_level or recorded_block != ((agno << agblklog) | pointer)
                or recorded_uuid != expected_uuid or owner_ag != agno):
            raise RmapError("XFS rmap block level, address, UUID or AG owner mismatch")
        if count == 0:
            raise RmapError("empty XFS rmap B+Tree node")
        siblings.setdefault(level, []).append((pointer, left, right, None))
        if level == 0:
            capacity = (block_size - RMAP_HEADER_SIZE) // 24
            if count > capacity:
                raise RmapError("XFS rmap leaf record count exceeds capacity")
            local = []
            previous_key = None
            for index in range(count):
                start, length, inode_owner, offset = struct.unpack_from(
                    ">IIQQ", block, RMAP_HEADER_SIZE + index * 24)
                flags = offset & RMAP_FLAG_MASK
                logical_offset = offset & RMAP_OFFSET_MASK
                key = _key_tuple(start, inode_owner, offset)
                if (length == 0 or start + length > ag_length or
                        offset & RMAP_RESERVED_MASK or
                        (previous_key is not None and key <= previous_key)):
                    raise RmapError("invalid, unordered or out-of-range XFS rmap record")
                previous_key = key
                local.append({"agno": agno, "startblock": start,
                              "blockcount": length, "owner": inode_owner,
                              "logical_offset": logical_offset,
                              "flags": flags, "cow_owner": inode_owner == RMAP_OWNER_COW})
            if local:
                siblings[level][-1] = (pointer, left, right,
                                       _key_tuple(local[0]["startblock"],
                                                  local[0]["owner"],
                                                  local[0]["logical_offset"] |
                                                  local[0]["flags"]))
            records.extend(local)
            return local
        capacity = (block_size - RMAP_HEADER_SIZE) // 44
        if count > capacity:
            raise RmapError("XFS rmap internal key count exceeds capacity")
        low_keys, high_keys = [], []
        for index in range(count):
            start, inode_owner, offset = struct.unpack_from(
                ">IQQ", block, RMAP_HEADER_SIZE + index * 20)
            low_keys.append(_key_tuple(start, inode_owner, offset))
            high_offset = RMAP_HEADER_SIZE + capacity * 20 + index * 20
            high_start, high_owner, high_value = struct.unpack_from(">IQQ", block, high_offset)
            high_keys.append(_key_tuple(high_start, high_owner, high_value))
        if (any(low_keys[index] >= low_keys[index + 1] for index in range(len(low_keys) - 1)) or
                any(low_keys[index] > high_keys[index] for index in range(count))):
            raise RmapError("XFS rmap low/high separator keys are invalid")
        pointer_base = RMAP_HEADER_SIZE + capacity * 40
        subtree = []
        for index, low_key in enumerate(low_keys):
            child = struct.unpack_from(">I", block, pointer_base + index * 4)[0]
            child_records = walk(child, level - 1)
            if not child_records:
                raise RmapError("XFS rmap separator points to empty child")
            first = child_records[0]
            last = child_records[-1]
            first_key = _key_tuple(first["startblock"], first["owner"],
                                   first["logical_offset"] | first["flags"])
            last_key = _key_tuple(last["startblock"], last["owner"],
                                  last["logical_offset"] | last["flags"])
            if first_key != low_key or last_key > high_keys[index]:
                raise RmapError("XFS rmap low/high separator keys do not bound child")
            subtree.extend(child_records)
        if subtree:
            first = subtree[0]
            siblings[level][-1] = (pointer, left, right,
                                   _key_tuple(first["startblock"], first["owner"],
                                              first["logical_offset"] | first["flags"]))
        return subtree

    walk(root, levels - 1)
    for level, chain in siblings.items():
        for index, (pointer, left, right, _) in enumerate(chain):
            expected_left = chain[index - 1][0] if index else NULL_AGBLOCK
            expected_right = chain[index + 1][0] if index + 1 < len(chain) else NULL_AGBLOCK
            if left != expected_left or right != expected_right:
                raise RmapError("XFS rmap B+Tree sibling links are inconsistent")
    return records
