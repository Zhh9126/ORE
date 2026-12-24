"""Read-only PostgreSQL WAL archive selection and verification.

Each root may contain raw segments or single-member .gz and .bz2 archives.
Manifest keys are bare segment names and SHA-256 covers uncompressed bytes.
A root contributes at most one copy per segment. retry_ranges uses half-open
byte LSN intervals clipped to the request. Verification reads whole segments.
"""
import argparse
import hashlib
import json
import os
import re
import stat
from pathlib import Path

from .wal import WalReader, WalError, segment_chunks


def lsn(value):
    if type(value) is int and 0 <= value < 2**64:
        return value
    if isinstance(value, str) and re.fullmatch(r"[\da-fA-F]{1,8}/[\da-fA-F]{1,8}", value, re.ASCII):
        hi, lo = value.split("/")
        return (int(hi, 16) << 32) + int(lo, 16)
    raise ValueError("invalid_lsn")


def check_copy(path, size, digest, *, seen=None):
    try:
        meta = path.lstat()
        if not stat.S_ISREG(meta.st_mode):
            return "not_regular"
        if path.suffix not in (".gz", ".bz2") and meta.st_size != size:
            return "wrong_length"
        h = hashlib.sha256()
        with path.open("rb") as f:
            opened = os.fstat(f.fileno())
            identity = (opened.st_dev, opened.st_ino)
            if not os.path.samestat(meta, opened):
                return "changed"
            remaining = size
            for data in segment_chunks(f, path, 65536):
                if len(data) > remaining:
                    return "excess_data"
                h.update(data)
                remaining -= len(data)
            if remaining:
                return "short_read"
        if h.hexdigest() != digest:
            return "digest_mismatch"
        if seen is not None:
            if identity in seen:
                return "duplicate"
            seen.add(identity)
        return "match"
    except WalError:
        return "invalid_compression"
    except FileNotFoundError:
        return "missing"
    except OSError:
        return "io_error"


def _extend(intervals, pos, size):
    if intervals and intervals[-1]["stop"] == pos:
        intervals[-1]["stop"] += size
    else:
        intervals.append(dict(start=pos, stop=pos + size))


def inspect_archive(roots, *, start, stop, timeline, segment_size, system_id, hashes, min_copies=None):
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
    audit = min_copies is not None
    if audit:
        if type(min_copies) is not int or not 1 <= min_copies <= len(roots):
            raise ValueError("invalid_min_copies")
        if (limit - first) // size * len(roots) > 65536:
            raise ValueError("split_replica_audit")
        report.update(min_copies=min_copies, under_replicated=[],
                      roots=[dict(path=str(root), counts={}) for root in roots])
    report.update(retry_ranges=[], selected_formats={})
    paths, expected = [], []
    for pos in range(first, limit, size):
        name = f"{timeline:08X}{pos >> 32:08X}{(pos % 2**32) // size:08X}"
        seen = set() if audit else None
        matched_roots = set()
        digest = hashes.get(name)
        entry = dict(name=name, attempts=[], selected=None)
        report["segments"].append(entry)
        if not isinstance(digest, str) or not re.fullmatch("[0-9a-fA-F]{64}", digest):
            entry["error"] = "missing_or_invalid_digest"
        else:
            for index, root in enumerate(roots):
                for suffix, codec in (("", "raw"), (".gz", "gzip"), (".bz2", "bzip2")):
                    path = root / (name + suffix)
                    status = check_copy(path, size, digest.lower(), seen=seen)
                    if suffix and status == "missing":
                        continue
                    if audit:
                        counts = report["roots"][index]["counts"]
                        counts[status] = counts.get(status, 0) + 1
                    entry["attempts"].append(dict(path=str(path), status=status, format=codec))
                    if status == "match":
                        matched_roots.add(index)
                        if entry["selected"] is None:
                            entry.update(selected=str(path), format=codec)
                            formats = report["selected_formats"]
                            formats[codec] = formats.get(codec, 0) + 1
                            paths.append(str(path))
                            expected.append(digest.lower())
                        if not audit:
                            break
                if entry["selected"] and not audit:
                    break
        if audit:
            entry["copies"] = len(matched_roots)
        if entry["selected"] is None:
            _extend(report["gaps"], pos, size)
        elif audit and len(matched_roots) < min_copies:
            _extend(report["under_replicated"], pos, size)
        if entry["selected"] is None or (audit and len(matched_roots) < min_copies):
            left = max(begin, pos)
            _extend(report["retry_ranges"], left, min(end, pos+size)-left)
    if report["gaps"] or report.get("under_replicated"):
        return report, None
    reader = WalReader(paths[0])
    try:
        reader.parse_manifest(paths, system_id=system_id, timeline=timeline,
                              start=first, stop=limit, segment_size=size, sha256=expected)
    except (WalError, OSError) as exc:
        report["error"] = str(exc)
        report["retry_ranges"] = [dict(start=begin, stop=end)]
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
