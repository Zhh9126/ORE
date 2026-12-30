"""Read-only PostgreSQL WAL archive selection and verification.

Each root may contain raw segments or single-member .gz, .bz2, .xz, .lzma,
.zlib, .deflate (raw) or .zst (requires zstandard) archives.
With --recover-dir, optional page_hashes maps a bare name to a list of
SHA-256 strings for successive 8192-byte uncompressed pages. Page runs
are zero-based and stop-exclusive. Only a verified chain gets WAL names.
With page hashes the roots may also contain NAME.partial with optional compression
or prior NAME.PAGE.part outputs. A full segment in a zero-offset part, slice
or partial file can be reused with the segment hash alone. NAME.BYTE.slice is
a range with a decimal byte offset. Multi-member .partial.gz/.bz2/.xz
requires page hashes or explicit --segment-salvage. source_offset is in decompressed bytes.
With --wal-image and page hashes, individual WAL pages may be recovered from
unaligned image offsets. Explicit segment salvage can also retry a failed page
assembly against the whole-segment digest.
Manifest keys are bare segment names and SHA-256 covers uncompressed bytes.
A root contributes at most one copy per segment. retry_ranges uses half-open
byte LSN intervals clipped to the request. Verification reads whole segments.
"""
import argparse
import gzip
import zlib
from contextlib import ExitStack, contextmanager
from collections import Counter
from itertools import chain, combinations, islice, product
import hashlib
import json
import os
import re
import stat
import tempfile
from pathlib import Path

from .wal import ARCHIVE_FORMATS, XLOG_PAGE_MAGIC_V, BLOCKSZ, WalReader, WalError, segment_chunks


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
        if path.suffix not in ARCHIVE_FORMATS and meta.st_size != size:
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
        yield from segment_chunks(stream, path, BLOCKSZ, partial_members=path.name.endswith((".partial.bz2", ".partial.xz")))


def _page_candidates(stream, path, size, base, start):
    """Yield logical page, uncompressed source offset and bytes for hash checks."""
    previous = b""
    # Permit a bounded wrapper before the logical segment or fragment.
    max_capture_prefix = 1 << 20
    for i, chunk in enumerate(_salvage_chunks(stream, path)):
        if i >= (size+max_capture_prefix) // BLOCKSZ:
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
                        m = re.fullmatch(r"([A-F0-9]{24})\.(0|[1-9][0-9]{0,9})\.((?:slice|part)(?:\.(?:gz|bz2|xz|deflate|zlib|lzma|zst))?)", f.name)
                        if m and f.is_file(follow_symlinks=False):
                            offset = int(m[2]) * (1 if m[3].startswith("slice") else BLOCKSZ)
                            if offset < count*BLOCKSZ:
                                found.setdefault(m[1], []).append((offset, f.path))
            except OSError:
                pass
        for offset, path in sorted(cache[root].get(name, [])):
            if ".slice" in Path(path).suffixes:
                yield dict(path=path, status="candidate", format="slice", byte_offset=offset)
            else:
                yield dict(path=path, status="candidate", format="part", start_page=offset//BLOCKSZ)
        for suffix in ("", *ARCHIVE_FORMATS):
            path = root / (name + ".partial" + suffix)
            if path.is_file() and not path.is_symlink():
                yield dict(path=str(path), status="candidate", format="partial")


def _physical_candidates(full):
    """Yield page hypotheses only. The caller authenticates every candidate."""
    if len(full) == 2:
        # A continuous mismatch can still contain a write boundary. Try
        # either side of the seam without assuming which copy was newer.
        a, b = full
        first = next((i for i in range(BLOCKSZ) if a[i] != b[i]), None)
        if first is not None:
            last = next(i for i in reversed(range(BLOCKSZ)) if a[i] != b[i])
            for cut in range(first+1, last+1):
                if a[cut-1] != b[cut-1]:
                    yield "torn_seam", a[:cut]+b[cut:]
                    yield "torn_seam", b[:cut]+a[cut:]
    for data in full:
        # Some image readers swap adjacent bytes in each 16-bit word.
        words = bytearray(BLOCKSZ)
        words[::2], words[1::2] = data[1::2], data[::2]
        yield "word_order", words
        sectors = [data[i:i+512] for i in range(0, BLOCKSZ, 512)]
        half = len(sectors)//2
        for left, right in ((sectors[:half], sectors[half:]),
                            (sectors[half:], sectors[:half])):
            yield "stripe_merge", b"".join(s for pair in zip(left, right) for s in pair)
        zero = bytes(512)
        for i, sector in enumerate(sectors):
            if sector != zero:
                yield "zero_sector", b"".join(sectors[:i]+[zero]+sectors[i+1:])
        for i in range(len(sectors)):
            for j in range(i+1, len(sectors)):
                if sectors[i] != sectors[j]:
                    sectors[i], sectors[j] = sectors[j], sectors[i]
                    yield "sector_swap", b"".join(sectors)
                    sectors[i], sectors[j] = sectors[j], sectors[i]


def _layout_candidates(full, address):
    """Undo page-local acquisition errors without inventing payload bytes."""
    for data in full:
        # The LSN itself can straddle the wrap point.
        wrapped = data + data[:16]
        for match in _MAGIC.finditer(wrapped):
            pos = match.start()
            if (pos < BLOCKSZ and pos % 512 and
                    int.from_bytes(wrapped[pos+8:pos+16], "little") == address):
                yield "byte_rotation", data[pos:]+data[:pos]
        fixed = bytearray(BLOCKSZ)
        fixed[::2], fixed[1::2] = data[:BLOCKSZ//2], data[BLOCKSZ//2:]
        yield "byte_lanes", bytes(fixed)
        for lane in range(4):
            fixed[lane::4] = data[3-lane::4]
        yield "dword_order", bytes(fixed)
        sectors = [data[i:i+512] for i in range(0, BLOCKSZ, 512)]
        yield "sector_reverse", b"".join(reversed(sectors))
        width = len(sectors)//4
        yield "four_stripes", b"".join(sectors[lane*width+i]
                                      for i in range(width) for lane in range(4))

    # A displaced sector shifts the intervening run. Adjacent exchanges
    # are already handled by sector_swap. Try cheap layouts on all copies first.
    for data in full:
        sectors = [data[i:i+512] for i in range(0, BLOCKSZ, 512)]
        for src in range(len(sectors)):
            rest = sectors[:src]+sectors[src+1:]
            for dst in range(len(sectors)):
                if abs(src-dst) > 1:
                    yield "sector_move", b"".join(rest[:dst]+[sectors[src]]+rest[dst:])


def _compound_page_candidates(full, address):
    distinct = list(dict.fromkeys(full))
    if len(distinct) >= 5 and len(distinct) % 2:
        # The binary count planes hold independent per-bit votes.
        planes = [0] * len(distinct).bit_length()
        for data in distinct:
            carry = int.from_bytes(data, "little")
            for index, plane in enumerate(planes):
                planes[index] = plane ^ carry
                carry &= plane
        majority = 0
        threshold = len(distinct)//2
        for index, plane in enumerate(planes):
            majority = (majority & plane) if threshold & (1 << index) else (majority | plane)
        yield "bit_majority", majority.to_bytes(BLOCKSZ, "little")

    for data in distinct:
        fixed = bytearray(BLOCKSZ)
        fixed[1::2], fixed[::2] = data[:BLOCKSZ//2], data[BLOCKSZ//2:]
        yield "odd_first_byte_lanes", fixed
        fixed[::2], fixed[1::2] = data[1::2], data[::2]
        for cut in range(512, BLOCKSZ, 512):
            header = fixed[cut:cut+16]
            if (int.from_bytes(header[:2], "little") in XLOG_PAGE_MAGIC_V
                    and int.from_bytes(header[8:16], "little") == address):
                yield "word_order_sector_rotation", fixed[cut:]+fixed[:cut]

    if len(distinct) > 2:
        for left, right in combinations(distinct, 2):
            first = next(i for i in range(BLOCKSZ) if left[i] != right[i])
            end = min(first+128, BLOCKSZ)
            if left[end:] != right[end:]:
                continue
            last = next(i for i in range(end-1, first-1, -1) if left[i] != right[i])
            for cut in range(first+1, last+1):
                if left[cut-1] != right[cut-1]:
                    yield "replica_torn_seam", left[:cut]+right[cut:]
                    yield "replica_torn_seam", right[:cut]+left[cut:]


def _slice_conflict_candidates(parts, cuts):
    """Split overlapping slices at byte-level conflict boundaries."""
    conflicts = set()
    for (a, b, left, _), (c, d, right, _) in combinations(parts, 2):
        start, end = max(a, c), min(b, d)
        if start >= end or end-start == BLOCKSZ:
            continue
        differs = False
        for pos in range(start, end):
            mismatch = left[pos-a] != right[pos-c]
            if mismatch != differs:
                conflicts.add(pos)
                if len(conflicts) > 16:
                    return
                differs = mismatch
        if differs:
            conflicts.add(end)
            if len(conflicts) > 16:
                return
    if not conflicts.difference(cuts):
        return
    edges = sorted(set(cuts) | conflicts)
    choices = []
    for start, stop in zip(edges, edges[1:]):
        variants = {data[start-a:stop-a] for a,b,data,_ in parts if a <= start and stop <= b}
        choices.append(sorted(variants) if variants else [bytes(stop-start)])
    for selection in product(*choices):
        yield "slice_conflict_ranges", b"".join(selection)


def _repair_pages(entry, out, sources, offsets, hashes, segment_base):
    """Bound raw copy fan-in and search work. No guessed bytes are published."""
    budget = 4096
    # Separate 32 MiB of digest trials so new probes cannot starve the
    # existing sector assembly on subsequent pages.
    physical_budget = 4096
    layout_budget = 4096  # independent 32 MiB per segment
    compound_budget = 4096
    with ExitStack() as stack:
        inputs = []
        for attempt in entry["attempts"]:
            path = Path(attempt["path"])
            if attempt["status"] in ("missing", "changed", "not_regular"):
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
            length = meta.st_size
            if path.suffix in ARCHIVE_FORMATS:
                # Keep random access off heap. Never spool beyond the segment.
                scratch = stack.enter_context(tempfile.TemporaryFile(dir=Path(out.name).parent))
                remaining = len(sources)*BLOCKSZ - base
                if remaining <= 0:
                    continue
                chunks = _salvage_chunks(stream, path)
                length = 0
                while remaining > 0:
                    try:
                        chunk = next(chunks, b"")
                    except (WalError, OSError):
                        # Only a page digest can admit any decoded prefix.
                        attempt["incomplete_stream"] = True
                        break
                    if not chunk:
                        break
                    chunk = chunk[:remaining]
                    lo = (base+length)//BLOCKSZ
                    hi = (base+length+len(chunk)-1)//BLOCKSZ
                    if sources[lo] is None or sources[hi] is None:
                        scratch.seek(length)
                        scratch.write(chunk)
                    length += len(chunk)
                    remaining -= len(chunk)
                chunks.close()
                if not length:
                    continue
                stream = scratch
            inputs.append((base, length, stream, str(path)))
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
            if not parts:
                continue
            # Split at every slice boundary and at physical sector boundaries.
            cuts = sorted(set(range(0, BLOCKSZ+1, 512)) |
                          {x for a,b,_,_ in parts for x in (a,b)})
            choices = []
            zero_ranges = []
            for a,b in zip(cuts, cuts[1:]):
                variants = {data[a-lo:b-lo] for lo,hi,data,_ in parts if lo <= a and b <= hi}
                if not variants:
                    _extend(zero_ranges, a, b-a)
                    variants.add(bytes(b-a))
                choices.append(sorted(variants))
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
                        if zero_ranges:
                            method = "zero_fill_"+method
                        break
            # Only after ordinary sector assembly fails. Each additional
            # digest trial consumes the same per-segment search budget.
            if page is None and budget and len(full) == 3:
                budget -= 1
                a, b, c = (int.from_bytes(x, "little") for x in full)
                candidate = ((a & b) | (b & c) | (a & c)).to_bytes(BLOCKSZ, "little")
                if hashlib.sha256(candidate).hexdigest() == digest:
                    page, method = candidate, "bit_majority"
            if page is None and budget and len(full) == 2:
                left, right = full
                runs = []
                for pos, (a, b) in enumerate(zip(left, right)):
                    if a != b:
                        if runs and runs[-1][1] == pos:
                            runs[-1][1] += 1
                        else:
                            runs.append([pos, pos+1])
                            if len(runs) > 8:
                                break
                else:
                    for mask in range(1, (1 << len(runs))-1):
                        if not budget:
                            break
                        budget -= 1
                        patch = bytearray(left)
                        for bit, (lo, hi) in enumerate(runs):
                            if mask & (1 << bit):
                                patch[lo:hi] = right[lo:hi]
                        if hashlib.sha256(patch).hexdigest() == digest:
                            page, method = patch, "runs"
                            break
            if page is None and len(full) == 1:
                raw = full[0]
                for shift in range(512, BLOCKSZ, 512):
                    if not budget:
                        break
                    budget -= 1
                    candidate = raw[shift:] + raw[:shift]
                    if hashlib.sha256(candidate).hexdigest() == digest:
                        page, method = candidate, "sector_rotation"
                        break
            if page is None and full:
                for method, candidate in _physical_candidates(full):
                    if not physical_budget:
                        entry["search_exhausted"] = True
                        break
                    physical_budget -= 1
                    if hashlib.sha256(candidate).hexdigest() == digest:
                        page = candidate
                        break
            if page is None and full:
                for method, candidate in _layout_candidates(full, segment_base+start):
                    if not layout_budget:
                        entry["search_exhausted"] = True
                        break
                    layout_budget -= 1
                    if hashlib.sha256(candidate).hexdigest() == digest:
                        page = candidate
                        break
            if page is None and compound_budget:
                search = chain(_compound_page_candidates(full, segment_base+start),
                               _slice_conflict_candidates(parts, cuts))
                for method, candidate in islice(search, min(256, compound_budget)):
                    compound_budget -= 1
                    if hashlib.sha256(candidate).hexdigest() == digest:
                        page = candidate
                        break
            if page is None and not compound_budget:
                entry["search_exhausted"] = True
            if page is None and not budget:
                entry["search_exhausted"] = True
            if page is not None:
                out.seek(start)
                out.write(page)
                sources[index] = "reconstructed:" + method
                offsets[index] = start
                entry.setdefault("repair_inputs", {})[str(index)] = sorted({p[3] for p in parts})
                if zero_ranges:
                    entry.setdefault("repair_zero_ranges", {})[str(index)] = zero_ranges


def _assemble(entry, stage, size, digest, hashes, base, image_pages=()):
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
        for i, physical, path in image_pages:
            try:
                meta = path.lstat()
                if not stat.S_ISREG(meta.st_mode):
                    continue
                with path.open("rb") as src:
                    if not os.path.samestat(meta, os.fstat(src.fileno())):
                        continue
                    src.seek(physical)
                    page = src.read(BLOCKSZ)
            except OSError:
                continue
            if len(page) == BLOCKSZ and hashlib.sha256(page).hexdigest() == hashes[i].lower():
                out.seek(i*BLOCKSZ)
                out.write(page)
                sources[i], offsets[i] = str(path), physical
                left -= 1
        for attempt in entry["attempts"]:
            if not left:
                break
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
            _repair_pages(entry, out, sources, offsets, hashes, base)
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
                if entry["format"] == "rebuilt":
                    entry["selected"] = None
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


@contextmanager
def _open_image(path, issues):
    def report(exc):
        issue = dict(path=str(path), error=str(exc))
        if issue not in issues:
            issues.append(issue)

    with ExitStack() as stack:
        try:
            meta = path.lstat()
            if not stat.S_ISREG(meta.st_mode):
                raise ValueError("expected regular WAL image")
            stream = stack.enter_context(path.open("rb"))
            if not os.path.samestat(meta, os.fstat(stream.fileno())):
                raise WalError("WAL image changed before scanning")
        except (OSError, ValueError, WalError) as exc:
            report(exc)
            yield None
        else:
            try:
                yield stream
            except OSError as exc:
                report(exc)


def _image_page_index(images, page_hashes, size, timeline, first, limit, issues):
    """Locate individually authenticated WAL pages at arbitrary image offsets."""
    found = {}
    for path in images:
        with _open_image(path, issues) as src:
            if src is None:
                continue
            carry = b""
            while chunk := src.read(65536):
                window = carry+chunk
                origin = src.tell()-len(window)
                for match in _MAGIC.finditer(window):
                    p = match.start()
                    if p+BLOCKSZ > len(window):
                        break
                    addr = int.from_bytes(window[p+8:p+16], "little")
                    if (not first <= addr < limit or addr % BLOCKSZ or
                            int.from_bytes(window[p+4:p+8], "little") != timeline):
                        continue
                    name = f"{timeline:08X}{addr >> 32:08X}{(addr % 2**32)//size:08X}"
                    checks = page_hashes.get(name)
                    slot = (addr % size)//BLOCKSZ
                    if (not isinstance(checks, list) or slot >= len(checks)
                            or not isinstance(checks[slot], str)
                            or (name, slot) in found):
                        continue
                    if hashlib.sha256(window[p:p+BLOCKSZ]).hexdigest() == checks[slot].lower():
                        found[name, slot] = (slot, origin+p, path)
                carry = window[-(BLOCKSZ-1):]
    grouped = {}
    for (name, _), hit in found.items():
        grouped.setdefault(name, []).append(hit)
    return grouped


def _segment_index(roots, images, size, hashes, timeline, first, limit, issues):
    """Index raw mislabeled segments and embedded long headers once per run."""
    index = {}
    wanted = {v.lower() for v in hashes.values() if isinstance(v, str)}
    for root in roots:
        try:
            with os.scandir(root) as files:
                for item in files:
                    path = Path(item.path)
                    compressed = path.suffix in ARCHIVE_FORMATS
                    named = re.fullmatch("[0-9A-Fa-f]{24}", path.stem if compressed else path.name)
                    try:
                        meta = item.stat(follow_symlinks=False)
                        if not stat.S_ISREG(meta.st_mode) or (not compressed and meta.st_size != size):
                            continue
                        with path.open("rb") as src:
                            if not os.path.samestat(meta, os.fstat(src.fileno())):
                                continue
                            if not named and not compressed:
                                header = src.read(40)
                                address = int.from_bytes(header[8:16], "little")
                                if (len(header) != 40 or not _MAGIC.match(header) or not header[2] & 2
                                        or int.from_bytes(header[4:8], "little") != timeline
                                        or not first <= address < limit or address % size
                                        or int.from_bytes(header[32:36], "little") != size):
                                    continue
                                src.seek(0)
                            h = hashlib.sha256()
                            remaining = size
                            for chunk in segment_chunks(src, path, 65536):
                                remaining -= len(chunk)
                                if remaining < 0:
                                    break
                                h.update(chunk)
                            digest = h.hexdigest()
                        if remaining == 0 and digest in wanted:
                            hits = index.setdefault(digest, [])
                            if len(hits) < 32:
                                hits.append((item.path, 0, "renamed_archive" if compressed else "renamed"))
                    except (WalError, OSError):
                        continue
        except OSError:
            continue
    for image in images:
        with _open_image(image, issues) as src:
            if src is None:
                continue
            work_left = max(128 << 20, 2*size)
            # Keep the last 39 bytes for headers crossing read boundaries.
            carry = b""
            limited = False
            while not limited and (chunk := src.read(65536)):
                window = carry + chunk
                origin = src.tell() - len(window)
                for match in _MAGIC.finditer(window):
                    p = match.start()
                    if p+40 > len(window):
                        break
                    addr = int.from_bytes(window[p+8:p+16], "little")
                    if (not window[p+2] & 2 or not first <= addr < limit or addr % size
                            or int.from_bytes(window[p+4:p+8], "little") != timeline
                            or int.from_bytes(window[p+32:p+36], "little") != size):
                        continue
                    name = f"{timeline:08X}{addr >> 32:08X}{(addr % 2**32)//size:08X}"
                    digest = hashes.get(name)
                    if not isinstance(digest, str) or not re.fullmatch("[0-9a-fA-F]{64}", digest):
                        continue
                    digest = digest.lower()
                    hits = index.get(digest, ())
                    if len(hits) >= 32:
                        continue
                    if work_left < size:
                        issue = dict(path=str(image), error="WAL image segment verification limit")
                        if issue not in issues:
                            issues.append(issue)
                        limited = True
                        break
                    work_left -= size
                    resume = src.tell()
                    try:
                        src.seek(origin+p)
                        h = hashlib.sha256()
                        remaining = size
                        while remaining:
                            part = src.read(min(remaining, 65536))
                            if not part:
                                break
                            h.update(part)
                            remaining -= len(part)
                    finally:
                        src.seek(resume)
                    if not remaining and h.hexdigest() == digest:
                        index.setdefault(digest, []).append((str(image), origin+p, "image"))
                carry = window[-39:]
    return index


def _repair_structure(target, size, digest, base, timeline, system_id):
    """Repair a complete scratch segment only. No trusted page hashes needed."""
    import struct
    from .wal_integrity import crc32c

    if size > 64 << 20:
        return None
    with target.open("rb") as src:
        data = bytearray(size)
        if src.readinto(data) != size:
            return None
    changes = Counter()
    pages = range(0, size, BLOCKSZ)
    magic_counts = Counter(struct.unpack_from("<H",data,p)[0] for p in pages)
    known = [(n,m) for m,n in magic_counts.items() if m in XLOG_PAGE_MAGIC_V]
    if not known:
        return None
    magic = max(known)[1]

    # Reorder only a complete bijection. Never overwrite duplicate addresses.
    addresses = [struct.unpack_from("<Q",data,p+8)[0]-base for p in pages]
    if set(addresses) == set(pages):
        for i,p in enumerate(pages):
            while addresses[i] != p:
                q = addresses[i]
                j = q//BLOCKSZ
                data[p:p+BLOCKSZ], data[q:q+BLOCKSZ] = data[q:q+BLOCKSZ], data[p:p+BLOCKSZ]
                addresses[i], addresses[j] = addresses[j], addresses[i]
                changes["reorder"] += 1

    def patch(kind, pos, fmt, *values):
        packed = struct.pack("<"+fmt, *values)
        if data[pos:pos+len(packed)] != packed:
            data[pos:pos+len(packed)] = packed
            changes[kind] += 1

    def verified():
        if changes and hashlib.sha256(data).hexdigest() == digest:
            target.write_bytes(data)
            return dict(changes)

    for p in pages:
        if p and not any(data[p:p+BLOCKSZ]):
            continue
        flags = struct.unpack_from("<H",data,p+2)[0]
        flags = flags & ~2 if p else flags | 2
        patch("page_identity" if p else "long_header",p,"HHIQ",magic,flags,timeline,base+p)
        if not p:
            patch("long_header",24,"QII",system_id,size,BLOCKSZ)
    result = verified()
    if result:
        return result

    # Keep physical spans so a record header split across pages can be
    # patched without touching the continuation header in between.
    previous = None
    p, pos = 0, 40
    if data[2] & 1:
        # The preceding segment owns this record. Skip its local suffix.
        remaining = struct.unpack_from("<I",data,16)[0]
        while remaining > BLOCKSZ-pos:
            remaining -= BLOCKSZ-pos
            p, pos = p+BLOCKSZ, 24
            if p >= size:
                return None
        pos += (remaining+7) & ~7
    while p < size:
        if pos+4 > BLOCKSZ:
            p, pos = p+BLOCKSZ, 24
            continue
        length = struct.unpack_from("<I",data,p+pos)[0]
        if not length:
            p, pos = p+BLOCKSZ, 24
            continue
        if not 24 <= length <= 16 << 20:
            break
        start = p+pos
        record = bytearray()
        spans = []
        while len(record) < length:
            take = min(BLOCKSZ-pos, length-len(record))
            spans.append((p+pos,len(record),take))
            record.extend(data[p+pos:p+pos+take])
            pos += take
            if len(record) == length:
                break
            p, pos = p+BLOCKSZ, 24
            if p >= size:
                break
            patch("continuation",p+2,"H",struct.unpack_from("<H",data,p+2)[0] | 1)
            patch("continuation",p+16,"I",length-len(record))
        if previous is not None and len(record) >= 16:
            if struct.unpack_from("<Q",record,8)[0] != previous:
                struct.pack_into("<Q",record,8,previous)
                changes["prev"] += 1
        if len(record) == length:
            crc = crc32c(record[24:],record[:20])
            if struct.unpack_from("<I",record,20)[0] != crc:
                struct.pack_into("<I",record,20,crc)
                changes["crc"] += 1
        for dst, off, count in spans:
            if off >= 24:
                break
            n = min(count,24-off)
            data[dst:dst+n] = record[off:off+n]
        previous = base+start
        pos = (pos+7) & ~7
    return verified()


def _salvage_segment(entry, target, size, digest, index, fragments, base, timeline, system_id):
    """Only a whole digest match may leave scratch. Never infer zero-filled gaps."""
    for path, offset, method in index.get(digest, ()):
        try:
            meta = os.lstat(path)
            if not stat.S_ISREG(meta.st_mode):
                continue
            with open(path, "rb") as src, target.open("wb") as dst:
                if not os.path.samestat(meta, os.fstat(src.fileno())):
                    continue
                remaining = size
                if method == "renamed_archive":
                    for chunk in segment_chunks(src, path, 65536):
                        if len(chunk) > remaining:
                            raise WalError("renamed WAL grew during export")
                        dst.write(chunk)
                        remaining -= len(chunk)
                else:
                    src.seek(offset)
                    while remaining:
                        data = src.read(min(remaining, 65536))
                        if not data:
                            break
                        dst.write(data)
                        remaining -= len(data)
        except (OSError, WalError):
            target.unlink(missing_ok=True)
            continue
        if check_copy(target, size, digest) == "match":
            entry["salvage"] = dict(method=method, source=path, offset=offset)
            return target
        target.unlink()
    pieces = [a for a in entry["attempts"] if a["status"] in
              ("wrong_length", "digest_mismatch", "short_read", "invalid_compression", "excess_data")]
    pieces.extend(fragments)

    def position(item):
        return item.get("byte_offset", item.get("start_page", 0)*BLOCKSZ)

    def assemble(order, *, record_errors):
        runs = []
        with target.open("wb") as dst:
            for item in order:
                path = Path(item["path"])
                start = position(item)
                # The scratch file holds at most one fragment. Retain a
                # decoded prefix on decoder failure only when a whole-segment
                # digest can validate the resulting overlay.
                with tempfile.TemporaryFile(dir=target.parent) as piece:
                    incomplete = False
                    try:
                        meta = path.lstat()
                        if not stat.S_ISREG(meta.st_mode):
                            continue
                        with path.open("rb") as src:
                            if not os.path.samestat(meta, os.fstat(src.fileno())):
                                continue
                            try:
                                for chunk in _salvage_chunks(src, path):
                                    if start+piece.tell()+len(chunk) > size:
                                        piece.truncate(0)
                                        raise WalError("oversized segment fragment")
                                    piece.write(chunk)
                                    if (piece.tell() == size and path.suffix in ARCHIVE_FORMATS
                                            and item["status"] != "candidate"):
                                        # Only a digest match may recover a complete segment
                                        # from a named compressed stream with a damaged tail.
                                        piece.seek(0)
                                        h = hashlib.sha256()
                                        for data in iter(lambda: piece.read(65536), b""):
                                            h.update(data)
                                        if h.hexdigest() == digest:
                                            entry["salvage"] = dict(
                                                method="archive_prefix", source=str(path), offset=0)
                                            dst.seek(0)
                                            dst.truncate()
                                            piece.seek(0)
                                            for data in iter(lambda: piece.read(65536), b""):
                                                dst.write(data)
                                            return None
                                        piece.seek(size)
                            except WalError as exc:
                                incomplete = True
                                if record_errors:
                                    entry.setdefault("fragment_errors", []).append(
                                        dict(path=str(path), error=str(exc)))
                    except OSError as exc:
                        if record_errors:
                            entry.setdefault("fragment_errors", []).append(
                                dict(path=str(path), error=str(exc)))
                        continue
                    piece.seek(0)
                    dst.seek(start)
                    for chunk in iter(lambda: piece.read(65536), b""):
                        dst.write(chunk)
                    if dst.tell() > start:
                        run = dict(source=str(path), start=start, stop=dst.tell())
                        if incomplete:
                            run["incomplete_stream"] = True
                        runs.append(run)
        return runs

    ordered = sorted(pieces, key=position)
    runs = assemble(ordered, record_errors=True)
    if runs is None:
        return target
    end = 0
    gaps = []
    overlap = False
    for run in runs:
        if end < run["start"]:
            gaps.append([end, run["start"]])
        elif run["start"] < end:
            overlap = True
        end = max(end, run["stop"])
    if end < size:
        gaps.append([end, size])
    if gaps:
        entry["missing_bytes"] = gaps

        def authenticate_sparse(writes, method):
            # Unwritten ranges read as zeros. The whole digest must
            # independently verify both those bytes and overlap precedence.
            with target.open("r+b") as dst:
                dst.truncate(size)
            if check_copy(target, size, digest) != "match":
                return False
            entry.pop("missing_bytes")
            entry["salvage"] = dict(method=method, writes=writes, zero_ranges=gaps)
            return True

        if runs and authenticate_sparse(runs, "zero_ranges"):
            return target
        if overlap and len(ordered) <= 32:
            reverse_runs = assemble(reversed(ordered), record_errors=False)
            if reverse_runs is None or (reverse_runs and authenticate_sparse(
                    reverse_runs, "reverse_zero_ranges")):
                return target
    else:
        if check_copy(target, size, digest) == "match":
            entry["salvage"] = dict(method="ranges", writes=runs)
            return target
        repairs = _repair_structure(target, size, digest, base, timeline, system_id)
        if repairs:
            entry["salvage"] = dict(method="structure", writes=runs, repairs=repairs)
            return target
        # An overlapping later fragment is not inherently the better copy.
        # Bound the retry and leave the original source untouched.
        if overlap and len(ordered) <= 32:
            runs = assemble(reversed(ordered), record_errors=False)
            if runs is None:
                return target
            if check_copy(target, size, digest) == "match":
                entry["salvage"] = dict(method="reverse_overlay", writes=runs)
                return target
            repairs = _repair_structure(target, size, digest, base, timeline, system_id)
            if repairs:
                entry["salvage"] = dict(method="reverse_structure", writes=runs, repairs=repairs)
                return target
        if overlap and len(ordered) <= 32:
            max_retries = min(8, (64 << 20)//size)
            # Giving one intermediate overlapping donor final precedence is
            # different from trusting all later or all earlier captures.
            for i, item in enumerate(ordered[1:-1], 1):
                if not max_retries:
                    break
                max_retries -= 1
                runs = assemble([*ordered[:i], *ordered[i+1:], item], record_errors=False)
                if runs is None:
                    return target
                if check_copy(target, size, digest) == "match":
                    entry["salvage"] = dict(method="preferred_overlay", writes=runs,
                                            preferred=item["path"])
                    return target
        entry["salvage_error"] = "segment_digest_mismatch"
    target.unlink()
    return None


def _reuse_full_fragment(entry, fragments, target, size, digest):
    for item in fragments:
        if item.get("byte_offset", item.get("start_page", 0)*BLOCKSZ) != 0:
            continue
        path = Path(item["path"])
        status = check_copy(path, size, digest)
        entry["attempts"].append({**item, "status": status})
        if status != "match":
            continue
        try:
            meta = path.lstat()
            if not stat.S_ISREG(meta.st_mode):
                continue
            with path.open("rb") as src, target.open("xb") as dst:
                if not os.path.samestat(meta, os.fstat(src.fileno())):
                    raise WalError("prior fragment changed before recovery")
                for chunk in segment_chunks(src, path, 65536):
                    if dst.tell()+len(chunk) > size:
                        raise WalError("prior fragment grew during recovery")
                    dst.write(chunk)
            if check_copy(target, size, digest) != "match":
                raise WalError("prior fragment changed during recovery")
        except (OSError, WalError):
            target.unlink(missing_ok=True)
            entry["attempts"][-1]["status"] = "changed"
            continue
        entry.pop("salvage_error", None)
        entry.pop("missing_bytes", None)
        entry["page_runs"] = [dict(start=0, stop=size//BLOCKSZ,
                                   source=str(path), source_offset=0)]
        entry["salvage"] = dict(method="full_fragment", source=str(path), offset=0)
        return target
    return None


def inspect_archive(roots, *, start, stop, timeline, segment_size, system_id, hashes, min_copies=None, page_hashes=None, _stage=None, _salvage=False, _images=()):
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
    image_issues = []
    if _images:
        report["image_issues"] = image_issues
    salvage_index = None
    image_pages = None

    def salvage(entry, target, digest, base, fragments):
        nonlocal salvage_index
        if salvage_index is None:
            salvage_index = _segment_index(roots, _images, size, hashes, timeline, first, limit, image_issues)
        return _salvage_segment(entry, target, size, digest, salvage_index,
                                fragments, base, timeline, system_id)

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
                for suffix, codec in (("", "raw"), *ARCHIVE_FORMATS.items()):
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
        if (_salvage and entry["selected"] is None and "error" not in entry
                and (page_hashes is None or name not in page_hashes)):
            target = salvage(entry, _stage/name, digest.lower(), pos,
                             _fragment_inputs(roots, name, size//BLOCKSZ, fragment_cache))
            if target:
                entry.update(selected=str(target), format="rebuilt")
                paths.append(str(target))
                expected.append(digest.lower())
                formats = report["selected_formats"]
                formats["rebuilt"] = formats.get("rebuilt", 0)+1
        if (entry["selected"] is None and "error" not in entry
                and page_hashes is not None and name in page_hashes):
            fragments = list(_fragment_inputs(roots, name, size//BLOCKSZ, fragment_cache))
            entry["attempts"].extend(fragments)
            if image_pages is None:
                image_pages = _image_page_index(_images, page_hashes, size, timeline, first, limit, image_issues)
            rebuilt = _assemble(entry, _stage, size, digest.lower(), page_hashes[name], pos,
                                image_pages.get(name, ()))
            if rebuilt is None and _salvage:
                # Keep authenticated page runs available if the alternate
                # whole-segment attempt also fails.
                with tempfile.TemporaryDirectory(dir=_stage) as tmp:
                    recovered = salvage(entry, Path(tmp)/name, digest.lower(), pos, fragments)
                    if recovered:
                        rebuilt = _stage/name
                        recovered.replace(rebuilt)
                        entry.pop("page_runs", None)
                        entry.pop("error", None)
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
            target = _reuse_full_fragment(
                entry, _fragment_inputs(roots, name, size//BLOCKSZ, fragment_cache),
                _stage/name, size, digest.lower())
            if target:
                entry.update(selected=str(target), format="rebuilt")
                paths.append(str(target))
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


def _unique_manifest_fields(items):
    result = {}
    for key, value in items:
        if key in result:
            raise ValueError("duplicate_manifest_key")
        result[key] = value
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--recover-dir", type=Path, help="new directory for verified WAL or authenticated page runs")
    parser.add_argument("--segment-salvage", action="store_true",
                        help="recover renamed WAL, fragments and damaged headers/records (structural repair up to 64 MiB) with segment SHA-256 when page hashes are absent")
    parser.add_argument("--wal-image", type=Path, action="append", default=[],
                        help="scan raw image for embedded WAL segments, implies --segment-salvage")
    parser.add_argument("manifest", type=Path)
    parser.add_argument("roots", nargs="+")
    args = parser.parse_args()
    try:
        spec = json.loads(args.manifest.read_text(encoding="utf-8"),
                          object_pairs_hook=_unique_manifest_fields)
        if not isinstance(spec, dict) or any(k.startswith("_") for k in spec):
            raise ValueError("invalid manifest")
        if args.segment_salvage or args.wal_image:
            if args.recover_dir is None:
                raise ValueError("segment salvage requires --recover-dir")
            spec.update(_salvage=True, _images=args.wal_image)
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
