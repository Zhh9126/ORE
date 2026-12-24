"""Assemble an isolated WAL directory from a verified archive manifest."""
import argparse
import json
import os
import shutil
import tempfile
from pathlib import Path

from .wal_archive import check_copy, inspect_archive


def _copy(source, target, size, digest):
    with source.open("rb") as src, target.open("xb") as dst:
        remaining = size
        while remaining:
            chunk = src.read(min(remaining, 1048576))
            if not chunk:
                raise ValueError("short_source")
            dst.write(chunk)
            remaining -= len(chunk)
        if src.read(1):
            raise ValueError("long_source")
        dst.flush()
        os.fsync(dst.fileno())
    status = check_copy(target, size, digest.lower())
    if status != "match":
        raise ValueError("staged_" + status)


def stage_archive(roots, spec, parent, *, max_bytes):
    """Return a published path only after every copied segment verifies."""
    if type(max_bytes) is not int or max_bytes <= 0:
        raise ValueError("invalid_byte_limit")
    parent = Path(parent).resolve(strict=True)
    roots = [Path(root).resolve() for root in roots]
    if not parent.is_dir() or any(root == parent or root in parent.parents for root in roots):
        raise ValueError("require_separate_output_parent")
    audit, reader = inspect_archive(roots, **spec)
    result = dict(staged=False, audit=audit)
    if reader is None:
        result["error"] = "archive_not_verified"
        return result
    del reader
    total = audit["stop"] - audit["start"]
    result["required_bytes"] = total
    if total > max_bytes or total > shutil.disk_usage(parent).free:
        result["error"] = "byte_limit" if total > max_bytes else "insufficient_space"
        return result
    # Reserve a private container exclusively. Only the final rename exposes wal/.
    container = Path(tempfile.mkdtemp(prefix="ore-", dir=str(parent)))
    pending = container / ".pending"
    final = container / "wal"
    try:
        pending.mkdir(mode=0o700)
        for segment in audit["segments"]:
            name = segment["name"]
            _copy(Path(segment["selected"]), pending / name,
                  spec["segment_size"], spec["hashes"][name])
        pending.rename(final)
    except BaseException as exc:
        shutil.rmtree(container)
        if not isinstance(exc, (OSError, ValueError)):
            raise
        result["error"] = str(exc)
        return result
    result.update(staged=True, directory=str(final), files=len(audit["segments"]))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("roots", nargs="+")
    parser.add_argument("--parent", required=True)
    parser.add_argument("--max-bytes", type=int, required=True)
    args = parser.parse_args()
    try:
        spec = json.loads(args.manifest.read_text(encoding="utf-8"))
        result = stage_archive(args.roots, spec, args.parent, max_bytes=args.max_bytes)
    except (OSError, ValueError, TypeError) as exc:
        result = dict(staged=False, error=str(exc))
    print(json.dumps(result))
    return 0 if result["staged"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
