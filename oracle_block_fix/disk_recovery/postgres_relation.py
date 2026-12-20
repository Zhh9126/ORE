"""Conservative PostgreSQL relation-filename and segment mapping."""
import os
import re

_RELATION_RE = re.compile(r"^(?P<relfilenode>[1-9][0-9]*)(?:_(?P<fork>fsm|vm|init))?(?:\.(?P<segment>[1-9][0-9]*))?$")
DEFAULT_BLOCK_SIZE = 8192
DEFAULT_SEGMENT_SIZE = 1 << 30


class RelationNameError(ValueError):
    """Unsupported PostgreSQL relation-file name or geometry."""


def parse_relation_filename(filename, block_size=DEFAULT_BLOCK_SIZE):
    """Parse a basename only; never infer database/catalog identity."""
    if not isinstance(filename, str) or not filename or filename in (".", ".."):
        raise RelationNameError("filename must be a non-empty basename")
    if os.path.basename(filename) != filename or "/" in filename or "\\" in filename:
        raise RelationNameError("path components are not accepted")
    if not isinstance(block_size, int) or block_size <= 0:
        raise RelationNameError("block_size must be a positive integer")
    match = _RELATION_RE.fullmatch(filename)
    if not match:
        raise RelationNameError("unsupported PostgreSQL relation filename")
    segment = int(match.group("segment") or 0)
    return {"filename": filename, "relfilenode": int(match.group("relfilenode")),
            "fork": match.group("fork") or "main", "segment": segment,
            "block_size": block_size,
            "kind": "relation-segment" if segment else "relation-file",
            "identity_scope_required": True}


def build_relation_manifest(filenames, block_size=DEFAULT_BLOCK_SIZE,
                            segment_size=DEFAULT_SEGMENT_SIZE):
    """Map logical segment offsets and report gaps/duplicates; authorize no restore."""
    if not isinstance(block_size, int) or block_size <= 0:
        raise RelationNameError("block_size must be a positive integer")
    if not isinstance(segment_size, int) or segment_size <= 0 or segment_size % block_size:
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
