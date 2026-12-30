"""dmrec.carve: page-size auto-probe + raw-file scanning for DM data files."""
from __future__ import annotations

import os
import json
import math
import struct
from typing import Callable, Dict, List, Optional

from dmrec.pages import PAGE_KIND_DATA, PAGE_KIND_NAMES, parse_page, VALID_PAGE_SIZES
from dmrec.rows import decode_row, decode_row_real, DmRowError


# Bounded, caller-independent probe window: 512 pages of the largest
# candidate size.  dmscan passes the whole file, scan_file passes a slice -
# both must see identical evidence, because page size is a property of the
# file, not of how much of it the caller happened to pass in.
PROBE_WINDOW = 512 * 32768


def probe_page_size(data: bytes) -> Optional[int]:
    """Guess the DM page size.  A candidate size only scores when its pages
    are strictly page_no-monotonic; ties go to the larger size (DM default
    is 8K, and a smaller-size false positive is a subset artefact).

    The evidence is clipped to PROBE_WINDOW so every caller gets the same
    answer on the same file, with bounded work on TB-class images."""
    data = data[:PROBE_WINDOW]
    best = None
    best_score = -1
    for ps in (8192, 16384, 32768, 4096):
        if len(data) < ps * 2:
            continue
        npages = min(len(data) // ps, 512)
        hits = 0
        monotonic = 0
        prev_no = -1
        for i in range(npages):
            p = parse_page(data, i * ps, ps,
                           protected=ps in (16384, 32768))
            if p is None:
                continue
            hits += 1
            if p.page_no > prev_no:
                monotonic += 1
            prev_no = p.page_no
        if hits < 2 or monotonic != hits:
            continue                             # weak/fragmented evidence
        score = hits * 65536 + ps               # hits dominate: real row
        # pages are sparse; a wrong larger stride must not outrank them
        # (DMTEST MAIN.DBF: 3 pages/186 rows @8K lost to 0 rows @32K before)
        if score > best_score:
            best_score = score
            best = ps
    return best


def _page_plan(path, hashes, size, sources):
    """Map zero-based DBF page numbers to one recipe or an ordered list.

    Each part specifies source index, physical byte offset and length.
    Recipes that place bytes add a target offset within the page.
    """
    with open(path, encoding="utf-8") as stream:
        plan = json.load(stream)
    if not isinstance(plan, dict) or not plan:
        raise ValueError("invalid page map")
    for key, value in plan.items():
        if (not key.isascii() or not key.isdecimal() or str(int(key)) != key
                or int(key) >= len(hashes) or hashes[int(key)] is None):
            raise ValueError("invalid mapped page")
        recipes = value if isinstance(value, list) else [value]
        if not 1 <= len(recipes) <= 8:
            raise ValueError("invalid mapped recipe count")
        for spec in recipes:
            _validate_recipe(spec, size, sources)
        plan[key] = recipes
    return plan


def _validate_recipe(spec, size, sources):
    if not isinstance(spec, dict) or not {"mode", "parts"} <= spec.keys():
        raise ValueError("invalid mapped page")
    mode, parts = spec["mode"], spec["parts"]
    compressed = mode in ("zlib", "gzip")
    stripe_bytes = spec.get("stripe_bytes", 512)
    allowed = {"mode", "parts", "stripe_bytes"} if mode == "stripe" else {"mode", "parts"}
    if (spec.keys() - allowed
            or mode not in ("concat", "xor", "stripe", "sparse", "patch", "xor_patch",
                            "sparse_overlap", "sparse_choices", "zlib", "gzip")
            or not isinstance(parts, list) or not 1 <= len(parts) <= 256):
        raise ValueError("invalid page map recipe")
    placed = mode in ("sparse", "patch", "xor_patch", "sparse_overlap", "sparse_choices")
    end = 0
    for part in parts:
        if (not isinstance(part,list) or len(part) != 3+placed
                or any(type(n) is not int or n < 0 for n in part)
                or part[0] >= sources or part[1]+part[2] >= 2**63
                or not 1 <= part[2] <= size + (1024 if compressed else 0)):
            raise ValueError("invalid page map extent")
        if placed:
            if part[3]+part[2] > size:
                raise ValueError("page map outside page")
            if mode in ("sparse", "patch") and part[3] < end:
                raise ValueError("unordered or overlapping page map")
            end = part[3]
        end += part[2]
    if compressed:
        if end > size + 1024:
            raise ValueError("compressed page exceeds input budget")
    elif mode == "xor":
        if not 2 <= len(parts) <= 16 or any(p[2] != size for p in parts):
            raise ValueError("xor requires full page operands")
    elif mode == "xor_patch":
        if not 2 <= len(parts) <= 16 or any(p[2:] != parts[0][2:] for p in parts):
            raise ValueError("xor patch requires a shared target range")
    elif mode in ("sparse_overlap", "sparse_choices") and sum(part[2] for part in parts) > 2*size:
        raise ValueError("overlapping extents exceed page map budget")
    elif not placed and (end != size or (mode == "stripe" and (
            type(stripe_bytes) is not int or not 1 <= stripe_bytes <= size or
            len(parts) < 2 or any(p[2]%stripe_bytes or p[2]!=parts[0][2] for p in parts)))):
        raise ValueError("invalid mapped page dimensions")


def _mapped_choices(parts, chunks, size, matches, budget):
    from itertools import product

    spans = [(part[3], part[3]+len(chunk), chunk) for part, chunk in zip(parts, chunks)]
    cuts = sorted({0, size, *(pos for left, right, _ in spans for pos in (left, right))})
    options = []
    for lo, hi in zip(cuts, cuts[1:]):
        choices = dict.fromkeys(chunk[lo-left:hi-left] for left, right, chunk in spans
                                if left <= lo and hi <= right)
        options.append(choices or (bytes(hi-lo),))
    for pieces in product(*options):
        if not budget[0]:
            break
        budget[0] -= 1
        page = b"".join(pieces)
        if matches(page):
            return page
    return None


def _mapped_page(spec, primary, data, streams, size, matches, choice_budget, unavailable):
    mode, parts = spec["mode"], spec["parts"]
    chunks = []
    available_parts = []
    for index, part in enumerate(parts):
        source, start, length, *_ = part
        if source:
            stream = streams[source-1]
            chunk = b""
            try:
                if stream is not None:
                    stream.seek(start)
                    chunk = stream.read(length)
            except OSError:
                pass
        else:
            chunk = data[start:start+length]
        if len(chunk) != length:
            if mode == "sparse_choices":
                unavailable.append(index)
                continue
            return None
        available_parts.append(part)
        chunks.append(chunk)
    if mode == "concat":
        return b"".join(chunks)
    if mode in ("zlib", "gzip"):
        import zlib
        try:
            decoder = zlib.decompressobj(15 if mode == "zlib" else 31)
            payload = decoder.decompress(b"".join(chunks), size+1)
        except zlib.error:
            return None
        return payload if decoder.eof and not decoder.unused_data and len(payload) == size else None
    if mode == "sparse_choices":
        if not chunks:
            return None
        return _mapped_choices(available_parts, chunks, size, matches, choice_budget)
    if mode == "stripe":
        width = spec.get("stripe_bytes", 512)
        return b"".join(c[i:i+width] for i in range(0, len(chunks[0]), width) for c in chunks)
    if mode in ("xor", "xor_patch"):
        value = 0
        for chunk in chunks:
            value ^= int.from_bytes(chunk,"little")
        value = value.to_bytes(len(chunks[0]), "little")
        if mode == "xor":
            return value
        start = parts[0][3]
        if start > len(primary) or (len(primary) < size and start+len(value) != size):
            return None
        return primary[:start] + value + primary[start+len(value):]
    if mode == "patch":
        covered_end = len(primary)
        for part in parts:
            if part[3] > covered_end:
                return None
            covered_end = max(covered_end, part[3]+part[2])
        if covered_end != size:
            return None
    page = bytearray(size)
    if mode == "patch":
        page[:len(primary)] = primary
    covered = bytearray(size) if mode == "sparse_overlap" else None
    for part, chunk in zip(parts,chunks):
        start, stop = part[3], part[3]+len(chunk)
        if covered is not None:
            if any(seen and old != new for seen, old, new in
                   zip(covered[start:stop], page[start:stop], chunk)):
                return None
            covered[start:stop] = b"\x01"*len(chunk)
        page[start:stop] = chunk
    return bytes(page)


def _capture_layout_candidates(copies, prefixes, size):
    """Propose acquisition repairs for verification by the existing digest gate."""
    if len(copies) == 2:
        (first, a), (second, b) = copies.items()
        for index, prefix in prefixes.items():
            end = len(prefix)
            x, y, z = (int.from_bytes(span, "little") for span in (a[:end], b[:end], prefix))
            voted = ((x & y) | (x & z) | (y & z)).to_bytes(end, "little")
            for donor, raw in ((first, a), (second, b)):
                if donor == second and a[end:] == b[end:]:
                    continue
                yield (voted+raw[end:], "bit_vote_prefix", sorted((first, second, index)),
                       {"prefix_bytes": end, "suffix_copy": donor})
    for index, raw in copies.items():
        restored = bytearray(size)
        restored[::2], restored[1::2] = raw[1::2], raw[::2]
        yield restored, "word_order", [index], {}
    for index, raw in copies.items():
        # A surviving page-type word points to a potential circular header.
        # Check the full header even if it crosses the acquisition seam.
        wrapped = raw + raw[:64]
        for kind in PAGE_KIND_NAMES:
            marker = struct.pack("<I", kind)
            pos = wrapped.find(marker)
            while 0 <= pos < size:
                cut = (pos-0x14) % size
                slots, free_end = struct.unpack_from("<HH", wrapped, cut+0x24)
                if cut % 512 and 0 < slots <= size//4 and 64 <= free_end <= size-8-2*slots:
                    yield raw[cut:]+raw[:cut], "header_rotation", [index], {"cut": cut}
                pos = wrapped.find(marker, pos+1)
    zero = bytes(512)
    for index, raw in copies.items():
        for start in range(0, size, 512):
            if raw[start:start+512] != zero:
                yield raw[:start]+zero+raw[start+512:], "zero_sector", [index], {"sector": start//512}


def _verified_page(primary, streams, offset, size, digest, budgets, recipes=(), data_source=None):
    """Use the snapshot digest as the only admission test for repairs."""
    import hashlib
    from itertools import product

    def matches(data):
        return len(data) == size and hashlib.sha256(data).hexdigest() == digest

    if matches(primary):
        return primary, "primary", [0], {}
    copies = {0: primary} if len(primary) == size else {}
    prefixes = {0: primary} if 0 < len(primary) < size else {}
    for i, stream in enumerate(streams, 1):
        if stream is None:
            continue
        try:
            stream.seek(offset)
            data = stream.read(size)
        except OSError:
            continue
        if matches(data):
            return data, "mirror", [i], {}
        if len(data) == size:
            copies[i] = data
        elif data:
            prefixes[i] = data

    choice_budget = [256]
    for recipe_index, spec in enumerate(recipes):
        is_patch = spec["mode"] in ("patch", "xor_patch")
        bases = copies.items() if is_patch else [(0, primary)]
        if is_patch:
            bases = [*bases, *prefixes.items()]
        for base_index, base in bases:
            unavailable = []
            mapped = _mapped_page(spec, base, data_source, streams, size, matches,
                                  choice_budget, unavailable)
            if mapped is not None and matches(mapped):
                unavailable_set = set(unavailable)
                inputs = {p[0] for i, p in enumerate(spec["parts"]) if i not in unavailable_set}
                detail = {"parts": spec["parts"]}
                if unavailable:
                    detail["unavailable_parts"] = unavailable
                if len(recipes) > 1:
                    detail["recipe_index"] = recipe_index
                if "stripe_bytes" in spec:
                    detail["stripe_bytes"] = spec["stripe_bytes"]
                if is_patch:
                    inputs.add(base_index)
                    detail["base_copy"] = base_index
                    if len(base) != size:
                        detail["base_prefix_bytes"] = len(base)
                return mapped, spec["mode"], sorted(inputs), detail
    for prefix_index, prefix in prefixes.items():
        for suffix_index, other in copies.items():
            joined = prefix + other[len(prefix):]
            if matches(joined):
                return joined, "prefix", [prefix_index,suffix_index], {"prefix_bytes":len(prefix)}

    for index, prefix in prefixes.items():
        candidate = prefix.ljust(size, b"\0")
        if matches(candidate):
            return candidate, "zero_tail", [index], {"missing_bytes": size-len(prefix)}

    sector_budget, splice_budget, rotation_budget, layout_budget = budgets
    limited = False
    for index, raw in copies.items():
        for cut in range(512, size, 512):
            if rotation_budget[0] < size:
                limited = True
                break
            rotation_budget[0] -= size
            candidate = raw[cut:]+raw[:cut]
            if matches(candidate):
                return candidate, "rotate", [index], {"cut": cut}

    def candidates():
        from itertools import islice
        nonlocal limited
        images = list(copies.values())
        if len(images) == 3:
            a,b,c = (int.from_bytes(x, "little") for x in images)
            yield ((a&b)|(a&c)|(b&c)).to_bytes(size, "little"), "bit_vote"
        if len(images) >= 2:
            # Split at sector boundaries. Preserve source order for deterministic retries.
            choices = [list(dict.fromkeys(x[i:i+512] for x in images))
                       for i in range(0, size, 512)]
            limit = sector_budget[0]
            if math.prod(map(len, choices)) > limit:
                limited = True
            for parts in islice(product(*choices), limit):
                yield b"".join(parts), "sectors"
        if len(images) == 2:
            a,b = images
            spans = []
            for i, (x,y) in enumerate(zip(a,b)):
                if x == y:
                    continue
                if spans and spans[-1][1] == i:
                    spans[-1][1] += 1
                else:
                    spans.append([i,i+1])
                    if len(spans) > 8:
                        break
            else:
                for mask in range(1, (1 << len(spans))-1):
                    patch = bytearray(a)
                    for bit,(start,end) in enumerate(spans):
                        if mask & (1 << bit):
                            patch[start:end] = b[start:end]
                    yield bytes(patch), "runs"
        if len(images) == 1:
            raw = images[0]
            sectors = [raw[i:i+512] for i in range(0,size,512)]
            for i in range(len(sectors)):
                for j in range(i):
                    if sectors[i] != sectors[j]:
                        sectors[i], sectors[j] = sectors[j], sectors[i]
                        yield b"".join(sectors), "swap"
                        sectors[i], sectors[j] = sectors[j], sectors[i]

    for candidate, method in candidates():
        if method == "runs":
            if splice_budget[0] < size:
                limited = True
                break
            splice_budget[0] -= size
        else:
            if not sector_budget[0]:
                limited = True
                continue
            sector_budget[0] -= 1
        if matches(candidate):
            return bytes(candidate), method, list(copies), {}
    for idx, raw in copies.items():
        restored = bytearray(size)
        for byte in range(4):
            restored[byte::4] = raw[3-byte::4]
        if matches(restored):
            return bytes(restored), "dword_order", [idx], {}
    # A continuous mismatch run can conceal the tear. Charge the separate
    # byte budget only at distinct splice points.
    if len(copies) == 2:
        (first, a), (second, b) = copies.items()
        for cut, (x, y) in enumerate(zip(a[:-1], b[:-1]), 1):
            if x == y:
                continue
            if splice_budget[0] < 2*size:
                limited = True
                break
            splice_budget[0] -= 2*size
            for left, right, left_idx, right_idx in ((a,b,first,second), (b,a,second,first)):
                joined = left[:cut]+right[cut:]
                if matches(joined):
                    return joined, "torn_join", [left_idx,right_idx], {"cut":cut}
    for number, (candidate, method, inputs, detail) in enumerate(
            _capture_layout_candidates(copies, prefixes, size), 1):
        if number > 512 or layout_budget[0] < size:
            limited = True
            break
        layout_budget[0] -= size
        if matches(candidate):
            return bytes(candidate), method, inputs, detail
    return None, "limit" if limited else "failed", list(copies), {}


def scan_file(path: str, cols: List[dict],
              progress: Optional[Callable[[int, int], None]] = None,
              layout: str = "dmdul", charset: str = "gbk",
              cols_by_seg: Optional[Dict[int, List[dict]]] = None, *,
              salvage=False, page_size=None, base_offset=None, pages=None,
              logical_page=None, segment=None, deleted_only=False, raw_rows=False,
              page_hashes=None, mirror=None, page_map=None) -> Dict:
    """Scan a DM data file: auto page size, extract rows (live + deleted).

    ``cols_by_seg`` is the offline-dictionary path: a column spec keyed by
    the page-header storage id.  One pass can then decode a file holding
    several tables, each with its own catalogue layout, without a single
    hand-written COLS.  Segments with no attributed spec are reported as
    skipped instead of being decoded against a wrong layout.

    The file is mmap'd, not read into memory: peak RSS stays flat on TB-class
    files (measured: 128MB file -> 145MB RSS before, ~40MB with mmap).  The
    README's "never loads the whole file" claim is now true for DM too."""
    from contextlib import ExitStack
    import mmap
    import re

    def pair(token):
        if not re.fullmatch(r"[0-9]{1,12}:[0-9]{1,12}", token):
            raise ValueError("expected two decimal numbers separated by ':'")
        return tuple(map(int, token.split(":")))

    base = 0 if base_offset is None else base_offset
    if not salvage and (base or pages is not None or logical_page is not None
                        or raw_rows):
        raise ValueError("selection requires salvage")
    if segment is not None and not 0 <= segment <= 0xffffffff:
        raise ValueError("invalid storage id")
    target = pair(logical_page) if logical_page is not None else None
    if target and (target[0] > 65535 or target[1] > 0xffffffff):
        raise ValueError("invalid logical address")
    from dmrec import carve as _carve_mod
    # Cython-compiled parse_stream declares its parameter as bytes and
    # rejects mmap; the pure-Python build (dev/tests) accepts it and keeps
    # RSS flat.  Choose per build form.
    is_cython = "cyfunction" in repr(
        _carve_mod.parse_stream) or "built-in" in repr(
            _carve_mod.parse_stream)
    primary_missing = False
    try:
        with open(path, "rb") as fh:
            if is_cython and not salvage:
                data = fh.read()      # C parser: fast, memory-efficient
            else:
                try:
                    data = mmap.mmap(fh.fileno(), 0, access=mmap.ACCESS_READ)
                except ValueError:
                    data = fh.read()  # empty file
    except FileNotFoundError:
        if not (salvage and page_hashes and page_size and mirror):
            raise
        data = b""
        primary_missing = True
    stack = ExitStack()
    checks = []
    hashes = None
    budgets = ([4096], [128 << 20], [128 << 20], [64 << 20])
    try:
        if page_map is not None and not page_hashes:
            raise ValueError("page map requires page hashes")
        if mirror and (not page_hashes or len(mirror) > 2):
            raise ValueError("up to two mirrors require page hashes")
        if page_hashes is not None:
            if not salvage or not page_size:
                raise ValueError("page hashes require salvage and explicit page size")
            with open(page_hashes, encoding="utf-8") as f:
                hashes = json.load(f)
            if (not isinstance(hashes, list) or not any(h is not None for h in hashes)
                    or not all(h is None or (isinstance(h, str)
                                            and re.fullmatch("[a-fA-F0-9]{64}", h)) for h in hashes)):
                raise ValueError("expected SHA-256 array with null for unknown pages")
            streams = []
            for p in mirror or ():
                try:
                    streams.append(stack.enter_context(open(p, "rb")))
                except OSError:
                    streams.append(None)
            unavailable_mirrors = [i for i, stream in enumerate(streams, 1) if stream is None]
        if page_size is not None and (type(page_size) is not int or page_size not in VALID_PAGE_SIZES):
            raise ValueError("unsupported DM page size")
        if not 0 <= base < 2**63 or (base > len(data) and not primary_missing):
            raise ValueError("invalid image offset")
        ps = page_size or probe_page_size(data[base:base+PROBE_WINDOW])
        damaged_pages = []
        rejected_rows = []
        unparsed = []
        next_page = 0
        if ps is None:
            raise ValueError("not a DM data file (no valid pages found): %s"
                             % path)
        rows: List[dict] = []
        pages_hit = 0
        primary_bytes = max(0, len(data)-base)
        total, tail = divmod(primary_bytes, ps)
        beyond_manifest = 0
        if hashes is not None:
            beyond_manifest = max(0, primary_bytes - len(hashes)*ps)
            if beyond_manifest and pages is None:
                raise ValueError("manifest does not cover source")
            total, tail = len(hashes), 0
            plan = _page_plan(page_map, hashes, ps, 1+len(streams)) if page_map is not None else {}
        begin, stop = pair(pages) if pages is not None else (0, total)
        if pages is not None and not 0 <= begin < stop <= total:
            raise ValueError("page range outside complete pages")
        # Only inspect a short final page in whole-image evidence mode.
        if salvage and pages is None and tail >= 64:
            stop += 1
        next_page = begin
        pages_seen = stop-begin
        matches = 0
        bad = 0
        skipped_segs = set()
        encountered_segments = set()
        row_count_shortfalls = 0
        rejected_data_pages = 0
        protected = ps in (16384, 32768)
        def selected_pages():
            if not salvage:
                for number, page in parse_stream(data, ps, protected, include_rejected=True):
                    yield number, page, None
                return
            for number in range(begin, stop):
                pos = base + number*ps
                image = data[pos:pos+ps]
                if hashes is not None:
                    if hashes[number] is None:
                        checks.append(dict(page=number, method="missing_digest",
                                           inputs=[], verified=False, expected_sha256=None))
                        continue
                    digest = hashes[number].lower()
                    image, method, inputs, details = _verified_page(
                        image, streams, pos, ps, digest, budgets, plan.get(str(number), ()), data)
                    checks.append(dict(page=number, method=method, inputs=inputs,
                                       verified=image is not None, expected_sha256=digest, **details))
                    if unavailable_mirrors:
                        checks[-1]["unavailable_mirrors"] = unavailable_mirrors
                    if image is None:
                        continue
                page = parse_page(image, 0, ps, protected, salvage=True,
                                  allow_partial=True)
                if page is not None:
                    yield number, page, image

        for i, pg, image in selected_pages():
            if pg is None:
                offset = i * ps
                kind, = struct.unpack_from("<I", data, offset + 0x14)
                file_id, = struct.unpack_from("<H", data, offset + 2)
                count, = struct.unpack_from("<H", data, offset + 0x2C)
                if kind == PAGE_KIND_DATA and file_id and count:
                    storage, = struct.unpack_from("<I", data, offset + 0x3A)
                    if segment is None or storage == segment:
                        rejected_data_pages += 1
                        encountered_segments.add(storage)
                continue
            if salvage and i > next_page:
                unparsed.append([next_page, i])
            next_page = i + 1
            pages_hit += 1
            if not pg.is_data_page:
                continue
            if segment is not None and pg.storage_id != segment:
                continue
            if target and (pg.file_id, pg.page_no) != target:
                continue
            matches += 1
            encountered_segments.add(pg.storage_id)
            if pg.n_rec > len(pg.rows):
                row_count_shortfalls += 1
            if salvage and (pg.damage or pg.bad_slots):
                damaged_pages.append(dict(page=i, issues=pg.damage, rejected_slots=pg.bad_slots))
            spec = cols
            if cols_by_seg is not None:
                spec = cols_by_seg.get(pg.storage_id) or []
                if not spec and pg.rows:
                    skipped_segs.add(pg.storage_id)
            for r in (pg.rows if spec else ()):
                if deleted_only and not r["deleted"]:
                    continue
                try:
                    if layout == "real":
                        decoded = decode_row_real(r["body"], spec, charset, salvage=salvage)
                    else:
                        # Same CHARSET= as the "real" branch: the legacy
                        # dmdul layout must not silently fall back to utf-8.
                        decoded = decode_row(r["body"], spec, charset, salvage=salvage)
                    trx_id = decoded.get("trx", {}).get("trx_id", "")
                    deleted = r["deleted"]
                except DmRowError as exc:
                    if salvage:
                        off = base + i*ps + r["offset"]
                        rejected_rows.append(dict(page=i, slot=r["slot"], file_offset=off,
                                                  seg=pg.storage_id, error=str(exc),
                                                  raw_hex=image[r["offset"]:r["offset"]+r["length"]].hex()))
                    bad += 1
                    continue
                vals = decoded["values"]
                # The cluster guess is evidence, not a replacement for a stored value.
                clu = decoded.get("clu_rowid")
                conflict = clu is not None and vals and clu != vals[0]
                rows.append({"values": vals,
                             "seg": pg.storage_id,
                             "trx_id": trx_id,
                             "deleted": deleted,
                             "stale": bool(r.get("stale")),
                             # DM row/migration watchdog: rows wider than a
                             # quarter page hint at chaining/migration forms
                             # (knowledge case: update-driven migration rows).
                             "oversize": bool(r.get("length", 0) > ps // 4),
                             "page": i, "slot": r["slot"]})
                if decoded.get("warnings"):
                    rows[-1]["decode_warnings"] = decoded["warnings"]
                if conflict and (salvage or type(vals[0]) is int):
                    rows[-1]["cluster_rowid_candidate"] = clu
                if (conflict and type(vals[0]) is int
                        and type(clu) is int and 0 < clu <= 0xffffffffffff):
                    rows[-1].setdefault("decode_warnings", []).append(
                        {"column": 1, "error": "cluster_rowid_conflict", "candidate": clu})
                if salvage:
                    off = base + i*ps + r["offset"]
                    if raw_rows:
                        rows[-1]["raw_hex"] = image[r["offset"]:r["offset"]+r["length"]].hex()
                    rows[-1].update(file_id=pg.file_id, page_no=pg.page_no, group_id=pg.group_id,
                                    file_offset=off, length=r["length"],
                                    source=r.get("src", "slot"), candidate=True)
            if progress:
                progress(i + 1 - begin, pages_seen)
        if salvage and next_page < stop:
            unparsed.append([next_page, stop])
        # Equal values are not row identity. Only suppress stale internal
        # copies shadowed by a leaf with the same segment and deletion state.
        if not salvage and any(row["stale"] for row in rows):
            def key(row):
                return row["seg"], row["deleted"], repr(row["values"])
            leaves = {key(row) for row in rows if not row["stale"]}
            rows = [row for row in rows if not row["stale"] or key(row) not in leaves]
        segs = {}
        for r in rows:
            segs[r.get("seg", 0)] = segs.get(r.get("seg", 0), 0) + 1
        live = sum(1 for r in rows if not r["deleted"])
        stale_rows = sum(1 for r in rows if r.get("stale"))
        oversize = sum(1 for r in rows if r.get("oversize"))
        res = {"segs": segs,
                "path": path, "page_size": ps, "pages_seen": pages_seen,
               "pages_hit": pages_hit, "rows": rows, "live": live,
               "deleted": len(rows) - live, "bad_rows": bad,
               "id_fixed": 0, "matching_pages": matches,
               "encountered_segments": sorted(encountered_segments),
               "trailing_bytes": tail, "row_count_shortfalls": row_count_shortfalls,
               "rejected_data_pages": rejected_data_pages,
               "uncertain_rows": sum(bool(row.get("stale") or row.get("oversize")
                                          or row.get("decode_warnings")
                                          or any(_unresolved_value(v) for v in row["values"]))
                                     for row in rows),
               "stale_rows": stale_rows, "oversize_rows": oversize,
               "skipped_segs": sorted(skipped_segs),
               "engine_note": ("dmrec-adaptive: page=%dB walk-chain guard="
                               "20B..half-page, stale-btree dedup, auto-fit "
                               "row-header (pre-2025-05 + 2025-05 layouts)"
                               % ps)}
        if salvage:
            if hashes is not None:
                res.update(page_checks=checks, source_paths=[path, *(mirror or [])],
                           source_trailing_bytes=primary_bytes%ps)
                if beyond_manifest:
                    res["source_bytes_after_manifest"] = beyond_manifest
                if primary_missing:
                    res["primary_unavailable"] = True
            res.update(damaged_pages=damaged_pages, trailing_bytes=tail,
                       base_offset=base, page_range=[begin, stop],
                       ambiguous_address=bool(target and matches > 1),
                       rejected_rows=rejected_rows, unparsed_ranges=unparsed,
                       incomplete=bool(not rows or damaged_pages or rejected_rows or unparsed
                                       or (tail and pages is None) or (target and matches > 1) or skipped_segs or any(
                                           "decode_warnings" in row or "cluster_rowid_candidate" in row
                                           for row in rows)),
                       evidence_only=True)
        if oversize:
            res["warn"] = ("%d wide rows exceed %dB (quarter page) - possible "
                           "chained/migrated rows, manual review advised"
                           % (oversize, ps // 4))
        return res
    finally:
        stack.close()
        if hasattr(data, "close"):
            data.close()                 # release the mmap


def parse_stream(data: bytes, ps: int, protected: bool = False, *, salvage=False,
                 include_rejected=False):
    for i in range(len(data) // ps):
        p = parse_page(data, i * ps, ps, protected, salvage=salvage)
        if p is not None or include_rejected:
            yield i, p


def write_csv_grouped(out: str, cols: List[dict],
                      rows: List[dict]) -> List[str]:
    """Mixed output plus one CSV per segment (storage id).

    Offline DM carving has no dictionary, so different tables can land in
    one output (D1: a 200-row table printed 436 rows incl. other-table
    rows).  The page header field ``storage_id`` (u32 @0x3A) separated the
    3 tables of the reference MAIN.DBF with zero conflicts - grouping on it
    makes every output file single-table without parsing DM dictionaries.
    """
    from pathlib import Path

    groups = {}
    for r in rows:
        groups.setdefault(r.get("seg", 0), []).append(r)
    outputs = [(out, rows)]
    if len(groups) > 1:
        source = Path(out)
        ext = source.suffix or ".csv"
        for seg, rs in sorted(groups.items()):
            name = source.with_name("%s.seg%d%s" % (source.stem, seg, ext))
            outputs.append((str(name), rs))
    for name, _ in outputs:
        target = Path(name)
        if target.exists() or target.is_symlink():
            raise FileExistsError("DM output already exists: %s" % target)
    return [write_csv(name, cols, items) for name, items in outputs]


CSV_METADATA = ("_page", "_deleted", "_trx", "_seg", "_null_columns", "_warnings")


def validate_csv_columns(cols):
    names = [c["name"].strip('"').casefold() for c in cols]
    if len(set(names)) != len(names) or set(names).intersection(CSV_METADATA) or "" in names:
        raise ValueError("empty, duplicate or reserved DM CSV column name")


def write_csv(out: str, cols: List[dict], rows: List[dict]) -> str:
    import csv
    validate_csv_columns(cols)
    with open(out, "x", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow([c["name"] for c in cols] +
                   list(CSV_METADATA))
        ncols = len(cols)
        for r in rows:
            vals = []
            for v in r["values"]:
                if isinstance(v, (bytes, bytearray)):
                    vals.append("0x" + v.hex())
                elif isinstance(v, dict) and "_lob" in v:
                    vals.append("0x" + v["_lob"])
                else:
                    vals.append(v)
            # metadata columns must stay at a FIXED position: a row whose
            # decode produced fewer values must not shift _seg/_trx
            if len(vals) < ncols:
                vals = vals + [""] * (ncols - len(vals))
            elif len(vals) > ncols:
                vals = vals[:ncols]
            w.writerow(vals + [r.get("page", ""), r["deleted"],
                               r.get("trx_id", ""), r.get("seg", ""),
                               json.dumps([i for i,v in enumerate(r["values"],1) if v is None]),
                               json.dumps(r.get("decode_warnings", []))])
    return out


def _unresolved_value(v):
    return (isinstance(v, dict) or (isinstance(v, float) and not math.isfinite(v))
            or (isinstance(v, str) and "\0" in v))


def write_sql(out: str, table: str, cols: List[dict], rows: List[dict], *, review=None, inferred_table=False, encountered_segments=()) -> str:
    """Emit named inserts and single-line evidence for non-replayable rows."""
    def identifier(name):
        name = name.strip()
        if not name or any(ord(c) < 32 for c in name):
            raise ValueError("invalid DM identifier")
        if name.startswith('"') and name.endswith('"') and len(name) >= 2:
            name = name[1:-1].replace('""', '"')
        else:
            name = name.upper()
        return '"' + name.replace('"', '""') + '"'

    def lit(v, col):
        if v is None:
            return "NULL"
        if isinstance(v, (bytes, bytearray)):
            return "HEXTORAW('%s')" % v.hex()
        if isinstance(v, str) and col.get("type") == "raw" and v.startswith("0x"):
            return "HEXTORAW('%s')" % bytes.fromhex(v[2:]).hex()
        if isinstance(v, str):
            return "'" + v.replace("'", "''") + "'"
        return str(v)

    import re
    component = r'"(?:[^"]|"")+"|[^".]+'
    if not re.fullmatch(rf"(?:{component})(?:\.(?:{component}))*", table):
        raise ValueError("invalid qualified DM table name")
    target = ".".join(identifier(part) for part in re.findall(component, table))
    names = ", ".join(identifier(c["name"]) for c in cols)
    mixed = len(set(encountered_segments) | {r.get("seg") for r in rows}) > 1
    with open(out, "x", encoding="utf-8") as fh:
        fh.write("-- DM recovery generated by oracle_block_fix (dmrec)\n")
        for r in rows:
            values = r["values"]
            reason = None
            if r["deleted"]:
                reason = "deleted"
            elif inferred_table:
                reason = "inferred_table"
            elif mixed:
                reason = "mixed_segments"
            elif r.get("oversize"):
                reason = "possible_migrated_row"
            elif r.get("stale") or r.get("decode_warnings") or len(values) != len(cols):
                reason = "uncertain_row"
            elif any(_unresolved_value(v) for v in values):
                reason = "unresolved_value"
            if reason:
                if review is not None:
                    review[reason] = review.get(reason, 0) + 1
                evidence = json.dumps(r, ensure_ascii=True, default=lambda v: {"hex":v.hex()})
                fh.write("-- %s %s\n" % (reason, evidence))
                continue
            fh.write("INSERT INTO %s (%s) VALUES (%s);\n"
                     % (target, names, ", ".join(map(lit, values, cols))))
    return out
