"""Read-only XFS v5 allocation-group reference-count B+tree validation."""
import struct


AGF_MAGIC = 0x58414746
REFCOUNT_MAGIC = b"R3FC"
NULL_AGBLOCK = 0xFFFFFFFF
REFCOUNT_CRC_OFFSET = 52
REFCOUNT_HEADER_SIZE = 56
AGF_UUID_OFFSET = 64
AGF_RMAP_ROOT_OFFSET = 24
AGF_RMAP_LEVEL_OFFSET = 32
AGF_REFCOUNT_ROOT_OFFSET = 88
AGF_REFCOUNT_LEVEL_OFFSET = 92
AGF_CRC_OFFSET = 216
AGF_MIN_SIZE = 224
COW_START_FLAG = 1 << 31


class RefcountError(ValueError):
    """Malformed or inconsistent XFS allocation-group refcount metadata."""


def parse_agf(raw, *, agno, expected_uuid, sector_size, expected_length=None):
    """Validate v5 AGF identity/checksum and return refcount root geometry."""
    from linux_recovery.xfs_undelete import verify_xfs_crc32c
    if len(raw) < AGF_MIN_SIZE or struct.unpack_from(">I", raw, 0)[0] != AGF_MAGIC:
        raise RefcountError("invalid XFS AGF magic or truncated header")
    version = struct.unpack_from(">I", raw, 4)[0]
    seqno, length = struct.unpack_from(">II", raw, 8)
    if (version != 1 or seqno != agno or length <= 0 or
            (expected_length is not None and length != expected_length)):
        raise RefcountError("XFS AGF version, sequence or length mismatch")
    if bytes(raw[AGF_UUID_OFFSET:AGF_UUID_OFFSET + 16]) != expected_uuid:
        raise RefcountError("XFS AGF UUID mismatch")
    if sector_size < AGF_CRC_OFFSET + 4 or len(raw) < sector_size:
        raise RefcountError("XFS AGF checksum sector is truncated")
    if not verify_xfs_crc32c(bytes(raw[:sector_size]), AGF_CRC_OFFSET):
        raise RefcountError("XFS AGF CRC32C mismatch")
    root = struct.unpack_from(">I", raw, AGF_REFCOUNT_ROOT_OFFSET)[0]
    levels = struct.unpack_from(">I", raw, AGF_REFCOUNT_LEVEL_OFFSET)[0]
    if (root == NULL_AGBLOCK) != (levels == 0):
        raise RefcountError("XFS AGF refcount root/level pair is inconsistent")
    rmap_root = struct.unpack_from(">I", raw, AGF_RMAP_ROOT_OFFSET)[0]
    rmap_levels = struct.unpack_from(">H", raw, AGF_RMAP_LEVEL_OFFSET)[0]
    if rmap_levels > 64 or (rmap_levels and rmap_root in (0, NULL_AGBLOCK)):
        raise RefcountError("XFS AGF rmap root/level pair is inconsistent")
    return {"agno": agno, "length": length, "root": root, "levels": levels,
            "rmap_root": rmap_root, "rmap_levels": rmap_levels}


def walk_refcount_tree(read_ag_block, *, root, levels, agno, ag_length,
                       block_size, expected_uuid, agblklog=0, max_blocks=100000):
    """Walk one short-format R3FC tree, validating CRC, owner, keys and siblings."""
    if root == NULL_AGBLOCK and levels == 0:
        return []
    if not (0 <= root < ag_length and 1 <= levels <= 64):
        raise RefcountError("invalid XFS refcount root pointer or level count")
    seen = set()
    siblings = {}
    records = []
    visited = 0

    def walk(pointer, expected_level):
        nonlocal visited
        if pointer == NULL_AGBLOCK or pointer >= ag_length or pointer in seen:
            raise RefcountError("null, out-of-range or cyclic XFS refcount pointer")
        seen.add(pointer)
        visited += 1
        if visited > max_blocks:
            raise RefcountError("XFS refcount tree exceeds configured block limit")
        block = read_ag_block(agno, pointer)
        if len(block) != block_size or block[:4] != REFCOUNT_MAGIC:
            raise RefcountError("invalid or truncated XFS R3FC block")
        from linux_recovery.xfs_undelete import verify_xfs_crc32c
        if not verify_xfs_crc32c(block, REFCOUNT_CRC_OFFSET):
            raise RefcountError("XFS refcount B+Tree CRC32C mismatch")
        level, count = struct.unpack_from(">HH", block, 4)
        left, right = struct.unpack_from(">II", block, 8)
        recorded_block = struct.unpack_from(">Q", block, 16)[0]
        recorded_uuid = bytes(block[32:48])
        owner = struct.unpack_from(">I", block, 48)[0]
        if (level != expected_level or recorded_block != ((agno << agblklog) | pointer) or
                recorded_uuid != expected_uuid or owner != agno):
            raise RefcountError("XFS refcount block level, address, UUID or owner mismatch")
        if count == 0:
            raise RefcountError("empty XFS refcount B+Tree node")
        siblings.setdefault(level, []).append((pointer, left, right, 0))
        if level == 0:
            capacity = (block_size - REFCOUNT_HEADER_SIZE) // 12
            if count > capacity:
                raise RefcountError("XFS refcount leaf record count exceeds capacity")
            local = []
            previous_key = -1
            previous_end = {False: -1, True: -1}
            for index in range(count):
                start, length, refs = struct.unpack_from(
                    ">III", block, REFCOUNT_HEADER_SIZE + index * 12)
                cow = bool(start & COW_START_FLAG)
                agbno = start & (COW_START_FLAG - 1)
                if (length == 0 or start <= previous_key or agbno < previous_end[cow] or
                        agbno + length > ag_length or refs < (1 if cow else 2) or
                        (cow and refs != 1)):
                    raise RefcountError("invalid, overlapping or out-of-range XFS refcount record")
                previous_key = start
                previous_end[cow] = agbno + length
                local.append({"agno": agno, "startblock": agbno,
                              "raw_startblock": start, "blockcount": length,
                              "refcount": refs, "cow_staging": cow})
            if local:
                siblings[level][-1] = (pointer, left, right, local[0]["raw_startblock"])
            records.extend(local)
            return local
        capacity = (block_size - REFCOUNT_HEADER_SIZE) // 8
        if count > capacity:
            raise RefcountError("XFS refcount internal key count exceeds capacity")
        keys = [struct.unpack_from(">I", block,
                                  REFCOUNT_HEADER_SIZE + index * 4)[0]
                for index in range(count)]
        if any(keys[i] >= keys[i + 1] for i in range(len(keys) - 1)):
            raise RefcountError("XFS refcount internal keys are not strictly increasing")
        ptr_base = REFCOUNT_HEADER_SIZE + capacity * 4
        subtree = []
        for index, key in enumerate(keys):
            child = struct.unpack_from(">I", block, ptr_base + index * 4)[0]
            child_records = walk(child, level - 1)
            if not child_records or child_records[0]["raw_startblock"] != key:
                raise RefcountError("XFS refcount separator key does not match child")
            subtree.extend(child_records)
        if subtree:
            siblings[level][-1] = (pointer, left, right, subtree[0]["raw_startblock"])
        return subtree

    walk(root, levels - 1)
    for cow in (False, True):
        ordered = sorted((item for item in records if item['cow_staging'] is cow),
                         key=lambda item: item['startblock'])
        previous_end = -1
        for item in ordered:
            if item['startblock'] < previous_end:
                raise RefcountError('XFS refcount records overlap across B+Tree leaves')
            previous_end = item['startblock'] + item['blockcount']
    for level, nodes in siblings.items():
        nodes.sort(key=lambda item: item[3])
        for index, (pointer, left, right, _) in enumerate(nodes):
            expected_left = nodes[index - 1][0] if index else NULL_AGBLOCK
            expected_right = nodes[index + 1][0] if index + 1 < len(nodes) else NULL_AGBLOCK
            if left != expected_left or right != expected_right:
                raise RefcountError("XFS refcount sibling chain is inconsistent")
    return records
