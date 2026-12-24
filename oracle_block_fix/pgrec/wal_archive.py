"""Read-only PostgreSQL WAL archive selection and verification.

Each root may contain raw segments or single-member .gz, .bz2 or .xz archives.
With --recover-dir, optional page_hashes maps a bare name to a list of
SHA-256 strings for successive 8192-byte uncompressed pages. Page runs
are zero-based and stop-exclusive. Only a verified chain gets WAL names.
With page hashes the roots may also contain NAME.partial[.gz|.xz|.bz2]
or prior NAME.PAGE.part[.gz|.xz|.bz2] outputs. NAME.BYTE.slice is
an uncompressed range with a decimal byte offset. Multi-member .partial.gz
is accepted only in page-authenticated salvage. source_offset is in decompressed bytes.
Manifest keys are bare segment names and SHA-256 covers uncompressed bytes.
A root contributes at most one copy per segment. retry_ranges uses half-open
byte LSN intervals clipped to the request. Verification reads whole segments.
"""
import argparse
import gzip
import zlib
from contextlib import ExitStack
from collections import Counter
from itertools import product
import hashlib
import json
import os
import re
import stat
import tempfile
from pathlib import Path

from .wal import XLOG_PAGE_MAGIC_V, BLOCKSZ, WalReader, WalError, segment_chunks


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


_MAGIC = re.compile(b"(?=(?:" + b"|".join(re.escape(m.to_bytes(2, "little"))
                                        for m in XLOG_PAGE_MAGIC_V) + b"))")


def _salvage_chunks(stream, path):
    if path.name.endswith(".partial.gz"):
        try:
            with gzip.GzipFile(fileobj=stream, mode="rb") as src:
                yield from iter(lambda: src.read(BLOCKSZ), b"")
        except (EOFError, OSError, zlib.error) as exc:
            raise WalError("damaged partial gzip") from exc
    else:
        yield from segment_chunks(stream, path, BLOCKSZ)


def _page_candidates(stream, path, size, base, start):
    """Yield logical page, uncompressed source offset and bytes for hash checks."""
    previous = b""
    for i, chunk in enumerate(_salvage_chunks(stream, path)):
        # Allow one extra page of drift, never decompress an unbounded archive.
        if i > size // BLOCKSZ:
            break
        if len(chunk) == BLOCKSZ and start+i < size // BLOCKSZ:
            yield start+i, i*BLOCKSZ, chunk
        window = previous + chunk
        origin = i*BLOCKSZ-len(previous)
        # Scan each complete window once. A header suggests a destination only.
        for match in _MAGIC.finditer(window):
            pos = match.start()
            if pos+BLOCKSZ > len(window):
                break
            physical = origin+pos
            if previous and pos == 0:
                continue
            address = int.from_bytes(window[pos+8:pos+16], "little") - base
            if (0 <= address < size and address % BLOCKSZ == 0
                    and address != start*BLOCKSZ+physical):
                yield address//BLOCKSZ, physical, window[pos:pos+BLOCKSZ]
        previous = chunk


def _fragment_inputs(roots, name, count, cache):
    """Index prior recovery outputs once per root without following links."""
    for root in roots:
        if root not in cache:
            found = cache[root] = {}
            try:
                with os.scandir(root) as files:
                    for f in files:
                        m = re.fullmatch(r"([A-F0-9]{24})\.(0|[1-9][0-9]{0,9})\.(slice|part(?:\.(?:gz|bz2|xz))?)", f.name)
                        if m and f.is_file(follow_symlinks=False):
                            offset = int(m[2]) * (1 if m[3] == "slice" else BLOCKSZ)
                            if offset < count*BLOCKSZ:
                                found.setdefault(m[1], []).append((offset, f.path))
            except OSError:
                pass
        for offset, path in sorted(cache[root].get(name, [])):
            if path.endswith(".slice"):
                yield dict(path=path, status="candidate", format="slice", byte_offset=offset)
            else:
                yield dict(path=path, status="candidate", format="part", start_page=offset//BLOCKSZ)
        for suffix in ("", ".gz", ".bz2", ".xz"):
            path = root / (name + ".partial" + suffix)
            if path.is_file() and not path.is_symlink():
                yield dict(path=str(path), status="candidate", format="partial")


def _repair_pages(entry, out, sources, offsets, hashes):
    """Bound raw copy fan-in and search work. No guessed bytes are published."""
    budget = 4096
    with ExitStack() as stack:
        inputs = []
        for attempt in entry["attempts"]:
            path = Path(attempt["path"])
            if (attempt["status"] in ("missing", "changed", "not_regular")
                    or path.suffix in (".gz", ".bz2", ".xz")):
                continue
            try:
                meta = path.lstat()
                if not stat.S_ISREG(meta.st_mode):
                    continue
                stream = stack.enter_context(path.open("rb"))
                if not os.path.samestat(meta, os.fstat(stream.fileno())):
                    continue
            except OSError:
                continue
            base = attempt.get("byte_offset", attempt.get("start_page", 0)*BLOCKSZ)
            inputs.append((base, meta.st_size, stream, str(path)))
            if len(inputs) == 32:
                break
        for index, source in enumerate(sources):
            if source is not None:
                continue
            start = index*BLOCKSZ
            parts = []
            for base, size, stream, path in inputs:
                lo, hi = max(start, base), min(start+BLOCKSZ, base+size)
                if lo >= hi:
                    continue
                try:
                    stream.seek(lo-base)
                    data = stream.read(hi-lo)
                except OSError:
                    continue
                if len(data) == hi-lo:
                    parts.append((lo-start, hi-start, data, path))
            if not parts or (len(parts) == 1 and not parts[0][3].endswith(".slice")):
                continue
            # Split at every slice boundary and at physical sector boundaries.
            cuts = sorted(set(range(0, BLOCKSZ+1, 512)) |
                          {x for a,b,_,_ in parts for x in (a,b)})
            choices = []
            for a,b in zip(cuts, cuts[1:]):
                variants = {data[a-lo:b-lo] for lo,hi,data,_ in parts if lo <= a and b <= hi}
                if not variants:
                    break
                choices.append(sorted(variants))
            else:
                digest = hashes[index].lower()
                full = [data for _,_,data,_ in parts if len(data) == BLOCKSZ]
                page = None
                if len(full) >= 3 and budget:
                    budget -= 1
                    vote = bytearray()
                    for column in zip(*full):
                        value, n = Counter(column).most_common(1)[0]
                        if n*2 <= len(full):
                            break
                        vote.append(value)
                    if len(vote) == BLOCKSZ and hashlib.sha256(vote).hexdigest() == digest:
                        page, method = vote, "majority"
                if page is None:
                    ambiguous = any(len(v) > 1 for v in choices)
                    for pieces in product(*choices):
                        if ambiguous:
                            if not budget:
                                entry["search_exhausted"] = True
                                break
                            budget -= 1
                        candidate = b"".join(pieces)
                        if hashlib.sha256(candidate).hexdigest() == digest:
                            page, method = candidate, "sectors" if ambiguous else "slices"
                            break
                if page is not None:
                    out.seek(start)
                    out.write(page)
                    sources[index] = "reconstructed:" + method
                    offsets[index] = start
                    entry.setdefault("repair_inputs", {})[str(index)] = sorted({p[3] for p in parts})


def _assemble(entry, stage, size, digest, hashes, base):
    """Only individually authenticated full pages can enter the scratch image."""
    count = size // BLOCKSZ
    if (not isinstance(hashes, list) or len(hashes) != count or
            not all(isinstance(h, str) and re.fullmatch("[0-9a-fA-F]{64}", h) for h in hashes)):
        raise ValueError("invalid_page_hashes")
    sources = [None] * count
    offsets = [None] * count
    target = stage / entry["name"]
    left = count
    with target.open("xb") as out:
        for attempt in entry["attempts"]:
            if attempt["status"] in ("not_regular", "missing", "changed"):
                continue
            if attempt["format"] == "slice":
                continue
            path = Path(attempt["path"])
            try:
                before = path.lstat()
                if not stat.S_ISREG(before.st_mode):
                    continue
                with path.open("rb") as f:
                    if not os.path.samestat(before, os.fstat(f.fileno())):
                        continue
                    for i, physical, page in _page_candidates(
                            f, path, size, base, attempt.get("start_page", 0)):
                        if sources[i] is not None or hashlib.sha256(page).hexdigest() != hashes[i].lower():
                            continue
                        out.seek(i * BLOCKSZ)
                        out.write(page)
                        sources[i] = str(path)
                        offsets[i] = physical
                        left -= 1
                        if not left:
                            break
            except WalError:
                # Pages already authenticated do not depend on the archive trailer.
                continue
            if not left:
                break
        if left:
            _repair_pages(entry, out, sources, offsets, hashes)
            left = sources.count(None)
    runs = entry["page_runs"] = []
    for i, source in enumerate(sources):
        if (not runs or runs[-1]["source"] != source
                or (source and offsets[i] != offsets[i-1]+BLOCKSZ)):
            runs.append(dict(start=i, stop=i, source=source))
            if source:
                runs[-1]["source_offset"] = offsets[i]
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
        if report["verified"] or (entry["selected"] and "page_runs" not in entry):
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
            if report["verified"]:
                entry["output"] = str(dest)
            else:
                # An intact segment separated by a gap is evidence only.
                fragment = output / (name + ".0.part")
                os.link(path, fragment)
                entry["fragment_output"] = str(fragment)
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
    fragment_cache = {}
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
            entry["attempts"].extend(_fragment_inputs(roots, name, size//BLOCKSZ, fragment_cache))
            rebuilt = _assemble(entry, _stage, size, digest.lower(), page_hashes[name], pos)
            if entry.get("error") == "missing_verified_pages":
                for run in entry["page_runs"]:
                    if run["source"] is None:
                        _extend(report.setdefault("missing_page_ranges", []),
                                pos + run["start"]*BLOCKSZ,
                                (run["stop"]-run["start"])*BLOCKSZ)
                        left = max(begin, pos+run["start"]*BLOCKSZ)
                        right = min(end, pos+run["stop"]*BLOCKSZ)
                        if left < right:
                            _extend(report.setdefault("page_retry_ranges", []), left, right-left)
            if rebuilt:
                entry.update(selected=str(rebuilt), format="rebuilt")
                paths.append(str(rebuilt))
                expected.append(digest.lower())
                formats = report["selected_formats"]
                formats["rebuilt"] = formats.get("rebuilt", 0)+1
        elif entry["selected"] is None and "error" not in entry and _stage is not None:
            # A full isolated run can be reused with just the segment hash.
            # It is not an additional replica for min_copies accounting.
            for root in roots:
                prior = root / (name + ".0.part")
                status = check_copy(prior, size, digest.lower())
                if status == "missing":
                    continue
                entry["attempts"].append(dict(path=str(prior), status=status, format="part"))
                if status != "match":
                    continue
                target = _stage / name
                with prior.open("rb") as src, target.open("xb") as dst:
                    for chunk in segment_chunks(src, prior, 65536):
                        if dst.tell()+len(chunk) > size:
                            raise WalError("prior fragment grew during recovery")
                        dst.write(chunk)
                if check_copy(target, size, digest.lower()) != "match":
                    raise WalError("prior fragment changed during recovery")
                entry.update(selected=str(target), format="rebuilt",
                             page_runs=[dict(start=0, stop=size//BLOCKSZ,
                                             source=str(prior), source_offset=0)])
                paths.append(str(target))
                expected.append(digest.lower())
                formats = report["selected_formats"]
                formats["rebuilt"] = formats.get("rebuilt", 0)+1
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
