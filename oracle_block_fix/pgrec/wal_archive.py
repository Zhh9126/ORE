"""Read-only PostgreSQL WAL archive selection and verification."""
import argparse
import hashlib
import json
import re
import stat
from pathlib import Path

from .wal import WalReader, WalError


def lsn(value):
    if type(value) is int and 0 <= value < 2**64:
        return value
    if isinstance(value, str) and re.fullmatch(r"[\da-fA-F]{1,8}/[\da-fA-F]{1,8}", value, re.ASCII):
        hi, lo = value.split("/")
        return (int(hi, 16) << 32) + int(lo, 16)
    raise ValueError("invalid_lsn")


def check_copy(path, size, digest):
    try:
        meta = path.lstat()
        if not stat.S_ISREG(meta.st_mode):
            return "not_regular"
        if meta.st_size != size:
            return "wrong_length"
        h = hashlib.sha256()
        with path.open("rb") as f:
            remaining = size
            while remaining:
                data = f.read(min(remaining, 1048576))
                if not data:
                    return "short_read"
                h.update(data)
                remaining -= len(data)
            if f.read(1):
                return "excess_data"
        return "match" if h.hexdigest() == digest else "digest_mismatch"
    except FileNotFoundError:
        return "missing"
    except OSError:
        return "io_error"


def inspect_archive(roots, *, start, stop, timeline, segment_size, system_id, hashes):
    """Return a JSON-ready audit and a fresh reader only on full success."""
    roots = [Path(p) for p in roots]
    begin, end = lsn(start), lsn(stop)
    size = segment_size
    if (not roots or begin >= end or type(size) is not int
            or not 2**20 <= size <= 2**30 or size & (size - 1)
            or type(timeline) is not int or not 0 < timeline < 2**32
            or type(system_id) is not int or not 0 < system_id < 2**64
            or not isinstance(hashes, dict)):
        raise ValueError("invalid_archive_spec")
    first = begin // size * size
    limit = (end + size - 1) // size * size
    if (limit - first) // size > 65536:
        raise ValueError("split_archive_range")
    report = dict(verified=False, start=first, stop=limit, segments=[], gaps=[])
    paths, expected = [], []
    for pos in range(first, limit, size):
        name = f"{timeline:08X}{pos >> 32:08X}{(pos % 2**32) // size:08X}"
        digest = hashes.get(name)
        entry = dict(name=name, attempts=[], selected=None)
        report["segments"].append(entry)
        if not isinstance(digest, str) or not re.fullmatch("[0-9a-fA-F]{64}", digest):
            entry["error"] = "missing_or_invalid_digest"
        else:
            for root in roots:
                path = root / name
                status = check_copy(path, size, digest.lower())
                entry["attempts"].append(dict(path=str(path), status=status))
                if status == "match":
                    entry["selected"] = str(path)
                    paths.append(str(path))
                    expected.append(digest.lower())
                    break
        if entry["selected"] is None:
            gaps = report["gaps"]
            if gaps and gaps[-1]["stop"] == pos:
                gaps[-1]["stop"] += size
            else:
                gaps.append(dict(start=pos, stop=pos + size))
    if report["gaps"]:
        return report, None
    reader = WalReader(paths[0])
    try:
        reader.parse_manifest(paths, system_id=system_id, timeline=timeline,
                              start=first, stop=limit, segment_size=size, sha256=expected)
    except (WalError, OSError) as exc:
        report["error"] = str(exc)
        return report, None
    report.update(verified=True, records=len(reader.records))
    return report, reader


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("roots", nargs="+")
    args = parser.parse_args()
    try:
        spec = json.loads(args.manifest.read_text(encoding="utf-8"))
        report, _ = inspect_archive(args.roots, **spec)
    except (OSError, TypeError, ValueError) as exc:
        report = dict(verified=False, error=str(exc))
    print(json.dumps(report))
    return 0 if report["verified"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
