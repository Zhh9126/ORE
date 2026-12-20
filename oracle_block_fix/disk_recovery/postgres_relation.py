"""Conservative PostgreSQL relation-filename, segment and page inspection.

This is forensic discovery only. It does not validate PostgreSQL checksums,
replay WAL, resolve catalog identity, or authorize database restoration.
"""
import os
import re
import struct

_RELATION_RE = re.compile(r"^(?P<relfilenode>[1-9][0-9]*)(?:_(?P<fork>fsm|vm|init))?(?:\.(?P<segment>[1-9][0-9]*))?$")
DEFAULT_BLOCK_SIZE = 8192
DEFAULT_SEGMENT_SIZE = 1 << 30
MIN_BLOCK_SIZE = 1024
MAX_BLOCK_SIZE = 32768
MAX_RELFILE_NUMBER = (1 << 32) - 1
PAGE_HEADER_SIZE = 24


class RelationNameError(ValueError):
    """Unsupported PostgreSQL relation-file name or geometry."""


def _validate_block_size(block_size):
    if (not isinstance(block_size, int) or isinstance(block_size, bool) or
            block_size < MIN_BLOCK_SIZE or block_size > MAX_BLOCK_SIZE or
            block_size & (block_size - 1)):
        raise RelationNameError("block_size must be a power of two from 1KiB to 32KiB")


def parse_relation_filename(filename, block_size=DEFAULT_BLOCK_SIZE):
    """Parse a basename only; never infer database/catalog identity."""
    if not isinstance(filename, str) or not filename or filename in (".", ".."):
        raise RelationNameError("filename must be a non-empty basename")
    if os.path.basename(filename) != filename or "/" in filename or "\\" in filename:
        raise RelationNameError("path components are not accepted")
    _validate_block_size(block_size)
    match = _RELATION_RE.fullmatch(filename)
    if not match:
        raise RelationNameError("unsupported PostgreSQL relation filename")
    relfilenode = int(match.group("relfilenode"))
    segment = int(match.group("segment") or 0)
    if relfilenode > MAX_RELFILE_NUMBER or segment > MAX_RELFILE_NUMBER:
        raise RelationNameError("relfilenode or segment number exceeds PostgreSQL filename range")
    return {"filename": filename, "relfilenode": relfilenode,
            "fork": match.group("fork") or "main", "segment": segment,
            "block_size": block_size,
            "kind": "relation-segment" if segment else "relation-file",
            "identity_scope_required": True}


def _page_header(page, block_size, expected_page_version=None):
    if len(page) != block_size:
        return {"valid": False, "reason": "short-page"}
    if not any(page):
        return {"valid": False, "reason": "zero-filled-page"}
    lsn, checksum, flags, lower, upper, special, size_version, prune_xid = struct.unpack_from(
        "<QHHHHHHI", page, 0)
    encoded_size = size_version & 0xFF00
    version = size_version & 0x00FF
    if encoded_size != block_size:
        return {"valid": False, "reason": "page-size-mismatch",
                "encoded_page_size": encoded_size, "page_version": version}
    if expected_page_version is not None and version != expected_page_version:
        return {"valid": False, "reason": "page-version-mismatch",
                "page_version": version, "expected_page_version": expected_page_version}
    if not (PAGE_HEADER_SIZE <= lower <= upper <= special <= block_size):
        return {"valid": False, "reason": "invalid-page-boundaries",
                "lower": lower, "upper": upper, "special": special}
    return {"valid": True, "lsn": lsn, "lsn_high": lsn >> 32,
            "lsn_low": lsn & 0xFFFFFFFF, "checksum": checksum,
            "flags": flags, "lower": lower, "upper": upper,
            "special": special, "page_version": version, "prune_xid": prune_xid}


def inspect_relation_file(filename, data, block_size=DEFAULT_BLOCK_SIZE,
                          segment_size=DEFAULT_SEGMENT_SIZE,
                          expected_page_version=None):
    """Inspect a single segment's geometry and every page header in memory."""
    item = parse_relation_filename(filename, block_size)
    if not isinstance(data, (bytes, bytearray, memoryview)):
        raise RelationNameError("data must be a bytes-like object")
    if (not isinstance(segment_size, int) or isinstance(segment_size, bool) or
            segment_size <= 0 or segment_size % block_size):
        raise RelationNameError("segment_size must be positive and divisible by block_size")
    length = len(data)
    if length == 0:
        raise RelationNameError("relation segment is empty")
    if length > segment_size:
        raise RelationNameError("relation segment exceeds configured segment_size")
    if length % block_size:
        raise RelationNameError("relation segment length is not block-aligned")
    pages, invalid = [], []
    for index in range(length // block_size):
        start = index * block_size
        result = _page_header(data[start:start + block_size], block_size,
                              expected_page_version)
        pages.append(result)
        if not result["valid"]:
            invalid.append({"page": index, "reason": result["reason"]})
    return {
        "filename": filename, "relfilenode": item["relfilenode"],
        "fork": item["fork"], "segment": item["segment"],
        "bytes": length, "page_count": len(pages),
        "valid_page_count": len(pages) - len(invalid),
        "invalid_pages": invalid, "page_headers": pages,
        "geometry_valid": True, "page_headers_valid": not invalid,
        "checksum_verified": False, "restore_authorized": False,
        "limitations": [
            "Page-header structure is not a PostgreSQL page checksum verification.",
            "Database/tablespace/catalog identity and WAL consistency remain unverified.",
            "A valid page header does not prove that the page belongs to this relation.",
        ],
    }


def build_relation_manifest(filenames, block_size=DEFAULT_BLOCK_SIZE,
                            segment_size=DEFAULT_SEGMENT_SIZE):
    """Map logical segment offsets and report gaps/duplicates; authorize no restore."""
    _validate_block_size(block_size)
    if (not isinstance(segment_size, int) or isinstance(segment_size, bool) or
            segment_size <= 0 or segment_size % block_size):
        raise RelationNameError("segment_size must be positive and divisible by block_size")
    groups, rejected = {}, []
    for filename in filenames:
        try:
            item = parse_relation_filename(filename, block_size)
        except RelationNameError as exc:
            rejected.append({"filename": str(filename), "reason": str(exc)})
            continue
        key = (item["relfilenode"], item["fork"])
        group = groups.setdefault(key, {"relfilenode": item["relfilenode"],
                                        "fork": item["fork"], "segments": {}})
        number = item["segment"]
        if number in group["segments"]:
            group["segments"][number]["duplicate"] = True
            continue
        group["segments"][number] = {"filename": filename, "segment": number,
                                     "logical_offset": number * segment_size,
                                     "duplicate": False}
    result = []
    for key in sorted(groups):
        group = groups[key]
        numbers = sorted(group["segments"])
        missing = sorted(set(range(numbers[-1] + 1)) - set(numbers)) if numbers else []
        rows = [group["segments"][number] for number in numbers]
        contiguous = bool(numbers) and numbers[0] == 0 and not missing
        result.append({
            "relfilenode": group["relfilenode"], "fork": group["fork"],
            "segments": rows, "missing_segments": missing,
            "contiguous_from_zero": contiguous,
            "restore_eligible": contiguous and not any(row["duplicate"] for row in rows),
            "identity_scope_required": True,
            "warning": "Filename mapping is not proof of relation identity or page/WAL consistency."})
    return {"format": "postgresql-relation-file-manifest-v1", "block_size": block_size,
            "segment_size": segment_size, "groups": result, "rejected": rejected,
            "restore_authorized": False,
            "limitations": [
                "Resolve database, tablespace and catalog identity before recovery.",
                "Validate PostgreSQL major version, block size and relation page headers.",
                "Require a consistent base backup and applicable WAL for database recovery.",
                "FSM/VM/INIT forks are classified separately; this does not replay or repair them.",
                "Contiguous filenames do not prove that segment contents are valid."]}
