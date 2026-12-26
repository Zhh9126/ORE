"""Bounded NTFS directory index reconstruction (INDEX_ROOT + INDEX_ALLOCATION)."""
from __future__ import annotations

import struct


class NtfsIndexError(ValueError):
    pass


def _restore_indx_fixups(raw: bytes) -> bytes:
    if len(raw) < 512 or len(raw) > 65536 or len(raw) % 512 or raw[:4] != b"INDX":
        raise NtfsIndexError("invalid INDX record size or signature")
    usa_offset, usa_count = struct.unpack_from("<HH", raw, 4)
    if (usa_count != len(raw) // 512 + 1 or usa_offset < 40 or
            usa_offset % 2 or usa_offset + usa_count * 2 > 510):
        raise NtfsIndexError("invalid INDX update sequence array")
    sequence = raw[usa_offset:usa_offset + 2]
    for index in range(1, usa_count):
        end = index * 512
        if raw[end - 2:end] != sequence:
            raise NtfsIndexError("INDX update sequence mismatch")
    fixed = bytearray(raw)
    for index in range(1, usa_count):
        end = index * 512
        fixed[end - 2:end] = raw[usa_offset + index * 2:usa_offset + index * 2 + 2]
    return bytes(fixed)


def _filename_key(raw: bytes):
    if len(raw) < 66:
        raise NtfsIndexError("truncated FILE_NAME index key")
    name_length, namespace = raw[64], raw[65]
    end = 66 + name_length * 2
    if end > len(raw):
        raise NtfsIndexError("FILE_NAME index key exceeds entry bounds")
    try:
        name = raw[66:end].decode("utf-16-le")
    except UnicodeDecodeError as exc:
        raise NtfsIndexError("invalid UTF-16 directory index name") from exc
    parent = struct.unpack_from("<Q", raw, 0)[0]
    return {
        "name": name, "namespace": namespace,
        "parent_record": parent & ((1 << 48) - 1),
        "parent_sequence": parent >> 48,
        "created_filetime": struct.unpack_from("<Q", raw, 8)[0],
        "modified_filetime": struct.unpack_from("<Q", raw, 16)[0],
        "allocated_size": struct.unpack_from("<Q", raw, 40)[0],
        "real_size": struct.unpack_from("<Q", raw, 48)[0],
        "file_attributes": struct.unpack_from("<I", raw, 56)[0],
    }


def _parse_node(raw: bytes, header_offset: int, *, expected_vcn=None, allow_larger_allocation=False):
    if header_offset < 0 or header_offset + 16 > len(raw):
        raise NtfsIndexError("truncated NTFS index header")
    entries_offset, index_length, allocated_size = struct.unpack_from("<III", raw, header_offset)
    flags = raw[header_offset + 12]
    start = header_offset + entries_offset
    end = header_offset + index_length
    allocation_end = header_offset + allocated_size
    if (entries_offset < 16 or start < header_offset + 16 or
            end < start or end > len(raw) or allocation_end < end or
            (allocation_end > len(raw) and not allow_larger_allocation) or flags & ~1):
        raise NtfsIndexError("invalid NTFS index node bounds or flags")
    entries, children = [], []
    cursor = start
    saw_last = False
    while cursor + 16 <= end:
        file_ref = struct.unpack_from("<Q", raw, cursor)[0]
        entry_length, key_length, entry_flags = struct.unpack_from("<HHH", raw, cursor + 8)
        if entry_flags & ~0x3 or entry_length < 16 or entry_length % 8 or cursor + entry_length > end:
            raise NtfsIndexError("invalid NTFS index entry bounds or flags")
        has_child = bool(entry_flags & 1)
        is_last = bool(entry_flags & 2)
        child_size = 8 if has_child else 0
        if key_length > entry_length - 16 - child_size:
            raise NtfsIndexError("NTFS index key exceeds entry bounds")
        if is_last and key_length:
            raise NtfsIndexError("last NTFS index entry must not contain a key")
        if not is_last:
            key = raw[cursor + 16:cursor + 16 + key_length]
            entry = {"file_record": file_ref & ((1 << 48) - 1),
                     "sequence_number": file_ref >> 48,
                     **_filename_key(key)}
            entries.append(entry)
        if has_child:
            child_vcn = struct.unpack_from("<Q", raw, cursor + entry_length - 8)[0]
            # A normal entry's child is its left subtree; the terminal
            # entry's child is the rightmost subtree after all keys.
            child_position = len(entries) if is_last else len(entries) - 1
            children.append((child_position, child_vcn))
        cursor += entry_length
        if is_last:
            saw_last = True
            break
    if not saw_last:
        raise NtfsIndexError("NTFS index node has no terminal entry")
    if cursor > end:
        raise NtfsIndexError("NTFS index entries exceed node length")
    return entries, children


def reconstruct_directory_index(index_root: bytes, index_allocation: bytes = b"", *,
                                index_record_size: int, cluster_size: int,
                                max_blocks: int = 100000):
    """Walk the directory B+Tree and return sorted FILE_NAME index entries.

    The caller supplies the fully materialized $INDEX_ALLOCATION stream (sparse
    runs are zero-filled by the NTFS nonresident reader). Unsupported/corrupt
    child blocks fail closed instead of returning a partial directory listing.
    """
    if not isinstance(index_record_size, int) or isinstance(index_record_size, bool) or not 512 <= index_record_size <= 65536 or index_record_size % 512:
        raise NtfsIndexError("index_record_size must be a 512-byte multiple from 512 to 65536")
    if (not isinstance(cluster_size, int) or isinstance(cluster_size, bool) or
            cluster_size <= 0 or cluster_size & (cluster_size - 1)):
        raise NtfsIndexError("cluster_size must be a positive power of two")
    if not isinstance(max_blocks, int) or isinstance(max_blocks, bool) or max_blocks <= 0:
        raise NtfsIndexError("max_blocks must be positive")
    if len(index_root) < 32:
        raise NtfsIndexError("truncated INDEX_ROOT value")
    indexed_type, collation, block_size = struct.unpack_from("<III", index_root, 0)
    if indexed_type != 0x30 or block_size != index_record_size:
        raise NtfsIndexError("INDEX_ROOT is not a FILE_NAME index or block size mismatch")
    clusters_per_record = struct.unpack_from("<b", index_root, 12)[0]
    if clusters_per_record > 0:
        if index_record_size != clusters_per_record * cluster_size:
            raise NtfsIndexError("INDEX_ROOT clusters-per-record geometry is inconsistent")
        vcn_unit = cluster_size
    else:
        if (clusters_per_record >= 0 or
                (1 << -clusters_per_record) != index_record_size or
                cluster_size % index_record_size):
            raise NtfsIndexError("INDEX_ROOT sub-cluster index-record geometry is inconsistent")
        vcn_unit = index_record_size
    if index_record_size >= cluster_size and index_record_size % cluster_size:
        raise NtfsIndexError("INDEX_ROOT index-record size is not cluster aligned")
    root_entries, root_children = _parse_node(index_root, 16, allow_larger_allocation=True)
    blocks = {}
    if index_allocation:
        if len(index_allocation) % index_record_size:
            raise NtfsIndexError("INDEX_ALLOCATION stream is not index-record aligned")
        for offset in range(0, len(index_allocation), index_record_size):
            chunk = index_allocation[offset:offset + index_record_size]
            if not any(chunk):
                continue
            fixed = _restore_indx_fixups(chunk)
            vcn = struct.unpack_from("<Q", fixed, 16)[0]
            expected_vcn = offset // vcn_unit
            if vcn != expected_vcn:
                raise NtfsIndexError("INDX VCN does not match INDEX_ALLOCATION stream position")
            if vcn in blocks:
                raise NtfsIndexError("duplicate INDX VCN")
            entries, children = _parse_node(fixed, 24, expected_vcn=vcn)
            blocks[vcn] = (entries, children)
    visited = set()
    output = []

    def walk(entries, children, depth=0):
        if depth > 64:
            raise NtfsIndexError("directory index depth exceeds limit")
        child_map = {position: vcn for position, vcn in children}
        for position in range(len(entries) + 1):
            if position in child_map:
                vcn = child_map[position]
                if vcn in visited:
                    raise NtfsIndexError("cyclic or repeated directory index child VCN")
                if len(visited) >= max_blocks:
                    raise NtfsIndexError("directory index exceeds configured block limit")
                if vcn not in blocks:
                    raise NtfsIndexError("directory index references missing INDX block")
                visited.add(vcn)
                child_entries, child_children = blocks[vcn]
                walk(child_entries, child_children, depth + 1)
            if position < len(entries):
                output.append(entries[position])

    walk(root_entries, root_children)
    return {"entries": output, "entry_count": len(output),
            "index_blocks": len(blocks), "visited_blocks": len(visited),
            "index_block_vcns": sorted(blocks),
            "referenced_block_vcns": sorted(visited),
            "collation_rule": collation, "verified": True}


def apply_index_bitmap(index_result, bitmap_value: bytes, *,
                       index_record_size: int, cluster_size: int):
    """Bind INDEX_ALLOCATION VCNs to the $I30 bitmap allocation bits.

    INDX VCNs are cluster-based when records span clusters and record-based
    when an index record is smaller than a cluster. Missing bits and
    referenced-free blocks fail closed rather than treating stale entries as live.
    """
    if not isinstance(index_result, dict) or not index_result.get("verified"):
        raise NtfsIndexError("verified directory index result is required")
    if not isinstance(bitmap_value, (bytes, bytearray, memoryview)):
        raise NtfsIndexError("INDEX bitmap must be bytes-like")
    if (not isinstance(index_record_size, int) or isinstance(index_record_size, bool)
            or not isinstance(cluster_size, int) or isinstance(cluster_size, bool)
            or cluster_size <= 0 or cluster_size & (cluster_size - 1)
            or index_record_size < 512 or index_record_size & (index_record_size - 1)):
        raise NtfsIndexError("index record and cluster sizes must be powers of two")
    if index_record_size >= cluster_size:
        if index_record_size % cluster_size:
            raise NtfsIndexError("index record size must be cluster aligned")
        clusters_per_record = index_record_size // cluster_size
        bitmap_bit = lambda vcn: vcn // clusters_per_record
        bitmap_geometry = {"vcn_unit": "cluster",
                           "clusters_per_index_record": clusters_per_record}
    else:
        if cluster_size % index_record_size:
            raise NtfsIndexError("sub-cluster index record size must divide cluster size")
        bitmap_bit = lambda vcn: vcn
        bitmap_geometry = {"vcn_unit": "index-record",
                           "clusters_per_index_record": None,
                           "index_records_per_cluster": cluster_size // index_record_size}
    referenced = list(index_result.get("referenced_block_vcns", []))
    allocated = list(index_result.get("index_block_vcns", []))
    referenced_bits = {bitmap_bit(vcn) for vcn in referenced}
    allocated_bits = {bitmap_bit(vcn) for vcn in allocated}
    required_bits = max(referenced_bits | allocated_bits, default=-1) + 1
    if required_bits > len(bitmap_value) * 8:
        raise NtfsIndexError("INDEX bitmap does not cover all allocated index records")
    def is_set(bit):
        return bool(bitmap_value[bit // 8] & (1 << (bit % 8)))
    referenced_free = [vcn for vcn in referenced if not is_set(bitmap_bit(vcn))]
    allocated_clear = [vcn for vcn in allocated if not is_set(bitmap_bit(vcn))]
    if referenced_free or allocated_clear:
        raise NtfsIndexError("INDEX_ALLOCATION contains a block marked free by $I30 bitmap")
    result = dict(index_result)
    result["bitmap"] = {
        "verified": True,
        **bitmap_geometry,
        "referenced_vcns": referenced,
        "allocated_vcns": allocated,
        "referenced_bits": sorted(referenced_bits),
        "allocated_bits": sorted(bit for bit in allocated_bits if is_set(bit)),
        "unreferenced_allocated_bits": [
            bit for bit in range(required_bits)
            if is_set(bit) and bit not in referenced_bits],
    }
    result["bitmap_verified"] = True
    return result
