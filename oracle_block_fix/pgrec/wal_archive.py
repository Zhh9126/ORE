"""Read-only PostgreSQL WAL archive selection and verification.

Each root may contain raw segments or single-member .gz, .bz2 or .xz archives.
With --recover-dir, optional page_hashes maps a bare name to a list of
SHA-256 strings for successive 8192-byte uncompressed pages. Page runs
are zero-based and stop-exclusive. Only a verified chain gets WAL names.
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
import tempfile
from pathlib import Path

from .wal import BLOCKSZ, WalReader, WalError, segment_chunks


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
        if path.suffix not in (".gz", ".bz2", ".xz") and meta.st_size != size:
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


def _assemble(entry, stage, size, digest, hashes):
    """Only individually authenticated full pages can enter the scratch image."""
    count = size // BLOCKSZ
    if (not isinstance(hashes, list) or len(hashes) != count or
            not all(isinstance(h, str) and re.fullmatch("[0-9a-fA-F]{64}", h) for h in hashes)):
        raise ValueError("invalid_page_hashes")
    sources = [None] * count
    target = stage / entry["name"]
    left = count
    with target.open("xb") as out:
        for attempt in entry["attempts"]:
            if attempt["status"] in ("not_regular", "missing", "changed"):
                continue
            path = Path(attempt["path"])
            try:
                before = path.lstat()
                if not stat.S_ISREG(before.st_mode):
                    continue
                with path.open("rb") as f:
                    if not os.path.samestat(before, os.fstat(f.fileno())):
                        continue
                    for i, page in enumerate(segment_chunks(f, path, BLOCKSZ)):
                        if i >= count or len(page) != BLOCKSZ:
                            break
                        if sources[i] is None and hashlib.sha256(page).hexdigest() == hashes[i].lower():
                            out.seek(i * BLOCKSZ)
                            out.write(page)
                            sources[i] = str(path)
                            left -= 1
            except WalError:
                # Pages already authenticated do not depend on the archive trailer.
                continue
            if not left:
                break
    runs = entry["page_runs"] = []
    for i, source in enumerate(sources):
        if not runs or runs[-1]["source"] != source:
            runs.append(dict(start=i, stop=i, source=source))
        runs[-1]["stop"] += 1
    if left:
        entry["error"] = "missing_verified_pages"
        return None
    if check_copy(target, size, digest) != "match":
        entry["error"] = "rebuilt_digest_mismatch"
        return None
    return target


def _publish(report, stage, output, size, hashes):
    """Publish only verified chains as bare WAL names. Fragments stay separate."""
    output.mkdir(mode=0o700)
    for entry in report["segments"]:
        name = entry["name"]
        if report["verified"]:
            path = Path(entry["selected"])
            dest = output / name
            if entry["format"] == "rebuilt":
                entry["selected"] = str(dest)
            else:
                tmp = stage / name
                with path.open("rb") as src, tmp.open("xb") as out:
                    for chunk in segment_chunks(src, path, 65536):
                        if out.tell()+len(chunk) > size:
                            raise WalError("source grew during export")
                        out.write(chunk)
                path = tmp
            if check_copy(path, size, hashes[name].lower()) != "match":
                raise WalError("export digest mismatch")
            entry["output"] = str(dest)
        elif "page_runs" in entry:
            entry["selected"] = None
            with (stage/name).open("rb") as src:
                for run in entry["page_runs"]:
                    if run["source"] is None:
                        continue
                    src.seek(run["start"]*BLOCKSZ)
                    dest = output / (name + ".%d.part" % run["start"])
                    with dest.open("xb") as out:
                        for _ in range(run["start"], run["stop"]):
                            page = src.read(BLOCKSZ)
                            if len(page) != BLOCKSZ:
                                raise WalError("short scratch read")
                            out.write(page)
                    run["output"] = str(dest)
    if report["verified"]:
        for entry in report["segments"]:
            os.link(stage/entry["name"], entry["output"])


def inspect_archive(roots, *, start, stop, timeline, segment_size, system_id, hashes, min_copies=None, page_hashes=None, _stage=None):
    """Return a JSON-ready audit and a fresh reader only on full success."""
    if page_hashes is not None and (not isinstance(page_hashes, dict) or _stage is None):
        raise ValueError("page_hashes requires --recover-dir")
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
                for suffix, codec in (("", "raw"), (".gz", "gzip"), (".bz2", "bzip2"), (".xz", "xz")):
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
        if (entry["selected"] is None and "error" not in entry
                and page_hashes is not None and name in page_hashes):
            rebuilt = _assemble(entry, _stage, size, digest.lower(), page_hashes[name])
            if entry.get("error") == "missing_verified_pages":
                for run in entry["page_runs"]:
                    if run["source"] is None:
                        _extend(report.setdefault("missing_page_ranges", []),
                                pos + run["start"]*BLOCKSZ,
                                (run["stop"]-run["start"])*BLOCKSZ)
            if rebuilt:
                entry.update(selected=str(rebuilt), format="rebuilt")
                paths.append(str(rebuilt))
                expected.append(digest.lower())
                formats = report["selected_formats"]
                formats["rebuilt"] = formats.get("rebuilt", 0)+1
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
    parser.add_argument("--recover-dir", type=Path, help="new directory for verified WAL or authenticated page runs")
    parser.add_argument("manifest", type=Path)
    parser.add_argument("roots", nargs="+")
    args = parser.parse_args()
    try:
        spec = json.loads(args.manifest.read_text(encoding="utf-8"))
        if not isinstance(spec, dict) or "_stage" in spec:
            raise ValueError("invalid manifest")
        if args.recover_dir is None:
            report, _ = inspect_archive(args.roots, **spec)
        else:
            with tempfile.TemporaryDirectory(dir=args.recover_dir.parent) as tmp:
                report, _ = inspect_archive(args.roots, _stage=Path(tmp), **spec)
                _publish(report, Path(tmp), args.recover_dir, spec["segment_size"], spec["hashes"])
    except (OSError, TypeError, ValueError, WalError) as exc:
        report = dict(verified=False, error=str(exc))
    print(json.dumps(report))
    return 0 if report["verified"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
