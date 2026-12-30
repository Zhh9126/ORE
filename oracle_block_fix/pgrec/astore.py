"""Experimental openGauss Astore evidence reader. Synthetic v5 profile only."""
import hashlib
import json
import re
import struct
import os
import tempfile
from collections import Counter
from contextlib import ExitStack
from itertools import combinations, islice, product

from pgrec.pages import (BLOCKSZ, HEAP_HASEXTERNAL, HEAP_HASNULL,
                         HEAP_XMAX_IS_MULTI, HeapTuple, LP_DEAD, LP_NORMAL, LP_REDIRECT)
from pgrec.recover import RowDecoder
from pgrec.types import DecodeError

HEADER = 40
PAGE_PROFILE = struct.pack("<HH", BLOCKSZ, 0x2005)


def page_manifest(path):
    """Load a sparse block-number to SHA-256 map for one relation segment."""
    with open(path, encoding="utf-8") as stream:
        manifest = json.load(stream)
    if (not isinstance(manifest, dict) or not manifest or any(
            not re.fullmatch(r"0|[1-9][0-9]{0,9}", key) or int(key) >= 2**32
            or not isinstance(value, str) or not re.fullmatch(r"[0-9a-fA-F]{64}", value)
            for key, value in manifest.items())):
        raise ValueError("expected a page number to SHA-256 map")
    return {int(key): value.lower() for key, value in manifest.items()}


def _page_repairs(raw):
    """Propose page-local corrections for the supported Astore profile."""
    if HEADER <= len(raw) < BLOCKSZ:
        padded = raw.ljust(BLOCKSZ, b"\x00")
        detail = {"missing_bytes": BLOCKSZ-len(raw)}
        yield "zero_tail", padded, detail
        if padded[16:20] != PAGE_PROFILE:
            yield "zero_tail_profile", padded[:16]+PAGE_PROFILE+padded[20:], detail
        return
    if len(raw) != BLOCKSZ:
        return
    lower, upper, special, version = struct.unpack_from("<4H", raw, 12)

    def patch(offset, fmt, *values):
        fixed = bytearray(raw)
        struct.pack_into("<"+fmt, fixed, offset, *values)
        return bytes(fixed)

    if (special, version) != (BLOCKSZ, 0x2005):
        yield "page_profile", patch(16, "HH", BLOCKSZ, 0x2005), {}

    def directory_ends():
        # Empty or unused line pointers can appear between live items.
        # Use the declared tuple boundary as the upper limit of the walk.
        if HEADER <= upper <= BLOCKSZ:
            for end in range(HEADER, upper+1, 4):
                if end != lower:
                    yield "directory_end", patch(12, "H", end), {"slots": (end-HEADER)//4}

    def tuple_header(pos, length, floor):
        if not floor <= pos <= BLOCKSZ-length or pos % 8 or length < 24:
            return False
        tup = HeapTuple(raw[pos:pos+length])
        bitmap = (tup.natts+7)//8 if tup.infomask & HEAP_HASNULL else 0
        return bool(tup.natts and 23+bitmap <= tup.hoff <= length and not tup.hoff % 8)

    if lower % 4 or not HEADER <= lower <= BLOCKSZ:
        if not HEADER <= upper <= BLOCKSZ:
            # Both bounds are missing. Test directory prefixes that point
            # to valid tuples and derive the start of the tuple region.
            first = BLOCKSZ
            for end in range(HEADER+4, BLOCKSZ+1, 4):
                if end > first:
                    break
                word, = struct.unpack_from("<I", raw, end-4)
                pos, flag, length = word & 32767, (word >> 15) & 3, word >> 17
                if flag in (LP_NORMAL, LP_DEAD) and length:
                    if not tuple_header(pos, length, end):
                        break
                    first = min(first, pos)
                elif word and not (flag == LP_REDIRECT and not length and pos):
                    break
                if first < BLOCKSZ:
                    yield ("directory_bounds", patch(12, "HH", end, first),
                           {"slots": (end-HEADER)//4})
        yield from directory_ends()
        return

    placed = set()
    damaged = []
    slots = [word for (word,) in struct.iter_unpack("<I", raw[HEADER:lower])]
    for index, word in enumerate(slots):
        pos, flag, length = word & 32767, (word >> 15) & 3, word >> 17
        if flag in (LP_NORMAL, LP_DEAD) and length >= 24:
            if tuple_header(pos, length, lower):
                placed.add(pos)
            else:
                damaged.append((index, word, length))
    if placed and min(placed) != upper:
        yield "tuple_area_start", patch(14, "H", min(placed)), {}
    if len(damaged) == 1 and lower <= upper <= BLOCKSZ:
        index, word, length = damaged[0]
        for pos in range((upper+7) & ~7, BLOCKSZ-length+1, 8):
            if pos not in placed and tuple_header(pos, length, lower):
                yield ("slot_offset", patch(HEADER+4*index, "I", (word & ~32767) | pos),
                       {"slot": index+1, "offset": pos})

    for index, word in enumerate(slots):
        pos, flag, length = word & 32767, (word >> 15) & 3, word >> 17
        where = HEADER+4*index
        detail = {"slot": index+1}
        if flag == LP_REDIRECT and not length and not 1 <= pos <= len(slots):
            for target, target_word in enumerate(slots, 1):
                if target != index+1 and target_word:
                    yield "redirect_target", patch(where, "I", (word & ~32767) | target), detail
        if not lower <= pos <= BLOCKSZ-24 or pos % 8:
            continue
        if flag == 0 and tuple_header(pos, length, lower):
            for state in (LP_NORMAL, LP_DEAD):
                yield "slot_state", patch(where, "I", word | (state<<15)), detail
        if flag not in (LP_NORMAL, LP_DEAD):
            continue
        if length < 24 or pos+length > BLOCKSZ:
            stop = min((n for n in placed if n > pos), default=BLOCKSZ)
            if tuple_header(pos, stop-pos, lower):
                for size in range(raw[pos+22], stop-pos+1):
                    yield "slot_length", patch(where, "I", (word & 0x1ffff) | (size<<17)), detail
        elif not tuple_header(pos, length, lower):
            tup = HeapTuple(raw[pos:pos+length])
            if tup.natts:
                bitmap = (tup.natts+7)//8 if tup.infomask & HEAP_HASNULL else 0
                for header_size in range((23+bitmap+7) & ~7, min(130, length)+1, 8):
                    yield "tuple_header_size", patch(pos+22, "B", header_size), detail
    yield from directory_ends()
    # A fragmented heap can have unreferenced space below its first live
    # tuple. The earliest live offset is only an upper bound for pd_upper.
    if placed:
        first = min(placed)
        if not lower <= upper <= first:
            for start in range(first-8, lower-1, -8):
                yield "tuple_area_start", patch(14, "H", start), {}


def _metadata_repairs(raw, expected_columns):
    """Propose corrections to metadata which is still structurally plausible."""
    from collections import Counter
    from itertools import islice

    if len(raw) != BLOCKSZ:
        return
    lower, upper, special, version = struct.unpack_from("<4H", raw, 12)
    if (special, version) != (BLOCKSZ, 0x2005) or lower % 4 or not HEADER <= lower <= upper <= special:
        return

    def patch(offset, fmt, value):
        data = bytearray(raw)
        struct.pack_into("<"+fmt, data, offset, value)
        return data

    slots = [((word & 32767), (word >> 15) & 3, word >> 17)
             for word, in struct.iter_unpack("<I", raw[HEADER:lower])]

    def plausible(pos, length):
        if pos % 8 or not upper <= pos <= special-length or length < 24:
            return False
        natts, flags = struct.unpack_from("<HH", raw, pos+18)
        natts &= 2047
        bitmap = (natts+7)//8 if flags & HEAP_HASNULL else 0
        header = raw[pos+22]
        return bool(natts and 23+bitmap <= header <= length and not header % 8)

    physical = {i: (pos, state, size) for i, (pos, state, size) in enumerate(slots, 1)
                if state in (LP_NORMAL, LP_DEAD) and plausible(pos, size)}
    offsets = Counter(pos for pos, _, _ in physical.values())
    referenced = {pos for pos, state, _ in slots if state in (LP_NORMAL, LP_DEAD)}

    def redirect_proposals():
        for i, (target, state, length) in enumerate(slots, 1):
            if state == LP_REDIRECT and not length:
                for alternate in physical:
                    if alternate not in (i, target):
                        yield "redirect_retarget", i, HEADER+4*(i-1), "I", (LP_REDIRECT<<15)|alternate

    def alias_proposals():
        for i, (pos, state, size) in physical.items():
            if offsets[pos] > 1:
                for alternate in range((upper+7)&~7, special-size+1, 8):
                    if alternate not in referenced and plausible(alternate, size):
                        yield "slot_unalias", i, HEADER+4*(i-1), "I", alternate|(state<<15)|(size<<17)

    def flag_proposals():
        for i, (pos, state, size) in physical.items():
            alternate = LP_DEAD if state == LP_NORMAL else LP_NORMAL
            yield "slot_visibility", i, HEADER+4*(i-1), "I", pos|(alternate<<15)|(size<<17)

    def width_proposals():
        if not expected_columns:
            return
        for i, (pos, _, _) in physical.items():
            word, = struct.unpack_from("<H", raw, pos+18)
            if (word & 2047) != expected_columns:
                yield "tuple_attribute_count", i, pos+18, "H", (word & ~2047)|expected_columns

    def null_proposals():
        for i, (pos, _, _) in physical.items():
            natts, flags = struct.unpack_from("<HH", raw, pos+18)
            if flags & HEAP_HASNULL:
                for bit in range(natts & 2047):
                    offset = pos+23+bit//8
                    yield "tuple_null_bitmap", i, offset, "B", raw[offset] ^ (1 << (bit%8))

    def length_proposals():
        starts = sorted(offsets)
        stops = dict(zip(starts, starts[1:] + [special]))
        for i, (pos, state, size) in physical.items():
            for bit in range(13):
                corrected = size ^ (1 << bit)
                if raw[pos+22] <= corrected <= stops[pos]-pos:
                    yield ("slot_length_bit", i, HEADER+4*(i-1), "I",
                           pos | (state<<15) | (corrected<<17))

    for family in (redirect_proposals, alias_proposals, flag_proposals, width_proposals,
                   null_proposals, length_proposals):
        for method, slot, offset, fmt, value in islice(family(), 256):
            yield method, patch(offset, fmt, value), {"slot": slot}


def _verify_page(raw, expected, budgets, expected_columns):
    if len(raw) == BLOCKSZ and hashlib.sha256(raw).hexdigest() == expected:
        return raw, {"method":"original"}
    candidates = (_page_repairs(raw), _metadata_repairs(raw, expected_columns))
    for family, budget in zip(candidates, budgets):
        for method, candidate, detail in family:
            if not budget[0]:
                break
            budget[0] -= 1
            if hashlib.sha256(candidate).hexdigest() == expected:
                return candidate, dict(method=method, **detail)
    return None, None


def _difference_spans(first, second):
    """Return up to eight contiguous conflict ranges, or None if too many."""
    spans = []
    for i, (a, b) in enumerate(zip(first, second)):
        if a == b:
            continue
        if spans and spans[-1][1] == i:
            spans[-1][1] += 1
        else:
            spans.append([i, i+1])
            if len(spans) > 8:
                return None
    return spans


def _fragment_conflict_edges(parts):
    edges = set()
    for (_, start, first), (_, other, second) in combinations(parts, 2):
        lo, hi = max(start, other), min(start+len(first), other+len(second))
        if lo >= hi or hi-lo == BLOCKSZ:
            continue
        spans = _difference_spans(first[lo-start:hi-start], second[lo-other:hi-other])
        if spans is None:
            continue
        edges.update(lo + boundary for span in spans for boundary in span)
        if len(edges) > 16:
            return ()
    return edges


def _assemble_capture(parts, expected, budgets, expected_columns, conflict_edges=()):
    edges = set(range(0, BLOCKSZ+1, 512))
    edges.update(conflict_edges)
    for _, start, data in parts:
        edges.update((start, start+len(data)))
    edges = sorted(edges)
    choices = []
    gaps = []
    for lo, hi in zip(edges, edges[1:]):
        candidates = {}
        for name, start, data in parts:
            if start <= lo and hi <= start+len(data):
                candidates.setdefault(data[lo-start:hi-start], name)
        if not candidates:
            gaps.append([lo, hi])
            candidates[bytes(hi-lo)] = None
        choices.append(tuple(candidates.items()))
    mixed = any(len(span) > 1 for span in choices)
    for selection in islice(product(*choices), 256):
        candidate = b"".join(data for data, _ in selection)
        method = "capture_zero_gaps" if gaps else "capture_fragments"
        if hashlib.sha256(candidate).hexdigest() != expected:
            if not (gaps or mixed) or candidate[16:20] == PAGE_PROFILE:
                continue
            candidate = candidate[:16] + PAGE_PROFILE + candidate[20:]
            if hashlib.sha256(candidate).hexdigest() != expected:
                continue
            method = "capture_zero_gaps_profile" if gaps else "capture_fragments_profile"
        sources = list(dict.fromkeys(name for _, name in selection if name is not None))
        detail = dict(method=method, sources=sources)
        if method == "capture_zero_gaps_profile":
            # The profile bytes are known metadata, separate from zero fill.
            detail["profile_range"] = [16, 20]
            detail["zero_gaps"] = [
                [start, end] for lo, hi in gaps
                for start, end in ((lo, min(hi, 16)), (max(lo, 20), hi))
                if start < end
            ]
        elif gaps:
            detail["zero_gaps"] = gaps
        return candidate, detail
    if not gaps and not mixed:
        selection = [span[0] for span in choices]
        merged = b"".join(data for data, _ in selection)
        page, repair = _verify_page(merged, expected, budgets, expected_columns)
        if page is not None:
            sources = list(dict.fromkeys(name for _, name in selection))
            return page, dict(method="capture_fragments_repaired", sources=sources,
                              structural_repair=repair)
    return None, None


def _index_image(stream, wanted, found, profile_budget):
    """Index matching Astore pages even when page offsets are unaligned."""
    carry = b""
    marker = PAGE_PROFILE

    def try_profile(start):
        lower, upper = struct.unpack_from("<HH", window, start+12)
        if not HEADER < lower <= upper <= BLOCKSZ or lower % 4 or window[start+16:start+20] == marker:
            return
        raw = window[start:start+BLOCKSZ]
        candidate = raw[:16] + marker + raw[20:]
        profile_budget[0] -= 1
        digest = hashlib.sha256(candidate).hexdigest()
        if digest in wanted and digest not in found:
            found[digest] = (stream, origin+start, True)

    while len(found) < len(wanted) and (data := stream.read(65536)):
        window = carry+data
        origin = stream.tell()-len(window)
        pos = window.find(marker, 16)
        while 16 <= pos <= len(window)-BLOCKSZ+16:
            start = pos-16
            lower, upper = struct.unpack_from("<HH", window, start+12)
            if HEADER <= lower <= upper <= BLOCKSZ and lower % 4 == 0:
                page = window[start:start+BLOCKSZ]
                digest = hashlib.sha256(page).hexdigest()
                if digest in wanted and digest not in found:
                    found[digest] = (stream, origin+start, False)
            pos = window.find(marker, pos+1)
        # A full captured block can preserve the directory and tuple body
        # while losing the two fields used by the displaced-page scanner.
        for start in range((-origin) % BLOCKSZ, len(window)-BLOCKSZ+1, BLOCKSZ):
            if not profile_budget[0] or len(found) == len(wanted):
                break
            try_profile(start)
        # A surviving half of the profile also locates unaligned pages.
        for field, signature in ((18, marker[2:]), (16, marker[:2])):
            pos = window.find(signature, field)
            while (field <= pos <= len(window)-BLOCKSZ+field and profile_budget[0]
                   and len(found) < len(wanted)):
                start = pos-field
                if (origin+start) % BLOCKSZ:
                    try_profile(start)
                pos = window.find(signature, pos+1)
        carry = window[-(BLOCKSZ-1):]


def _capture_corrections(full):
    if len(full) >= 3:
        merged = bytearray()
        for column in zip(*(data for _, data in full)):
            value, votes = Counter(column).most_common(1)[0]
            if votes * 2 <= len(full):
                break
            merged.append(value)
        else:
            yield bytes(merged), dict(method="capture_majority", sources=[name for name, _ in full])
    for name, data in full:
        for cut in range(512, BLOCKSZ, 512):
            yield data[cut:] + data[:cut], dict(method="capture_rotation", source=name, cut=cut)
    for name, data in full:
        # The profile starts 16 bytes into the logical page. Search the
        # circular buffer, including a signature split across its endpoints.
        wrapped = data + data[:len(PAGE_PROFILE)-1]
        pos = wrapped.find(PAGE_PROFILE)
        while pos >= 0:
            cut = (pos-16) % BLOCKSZ
            if cut % 512:
                candidate = data[cut:] + data[:cut]
                lower, upper = struct.unpack_from("<HH", candidate, 12)
                if lower % 4 == 0 and HEADER <= lower <= upper <= BLOCKSZ:
                    yield candidate, dict(method="capture_rotation", source=name, cut=cut)
            pos = wrapped.find(PAGE_PROFILE, pos+1)
    for (first_name, first), (second_name, second) in combinations(full, 2):
        spans = _difference_spans(first, second)
        if spans is not None:
            # An entire sector can disagree at independent byte ranges.
            for mask in range(1, (1 << len(spans))-1):
                selected = [span for i, span in enumerate(spans) if mask & (1 << i)]
                candidate = bytearray(first)
                for start, end in selected:
                    candidate[start:end] = second[start:end]
                yield bytes(candidate), dict(method="capture_byte_ranges",
                                             sources=[first_name, second_name], from_second=selected)
    for (first_name, first), (second_name, second) in combinations(full, 2):
        for cut in range(128, BLOCKSZ, 128):
            yield first[:cut] + second[cut:], dict(method="capture_splice",
                                                  sources=[first_name, second_name], cut=cut)
            yield second[:cut] + first[cut:], dict(method="capture_splice",
                                                  sources=[second_name, first_name], cut=cut)


def _capture_layout_corrections(full):
    """Try acquisition layout hypotheses for validation by the page digest."""
    if len(full) >= 3 and len(full) % 2:
        # Count all per-bit votes in parallel using binary count planes.
        planes = [0] * len(full).bit_length()
        for _, data in full:
            carry = int.from_bytes(data, "little")
            for index, plane in enumerate(planes):
                planes[index] = plane ^ carry
                carry &= plane
        majority = 0
        threshold = len(full) // 2
        for index, plane in enumerate(planes):
            if threshold & (1 << index):
                majority &= plane
            else:
                majority |= plane
        yield majority.to_bytes(BLOCKSZ, "little"), dict(
            method="capture_bit_majority", sources=[name for name, _ in full])
    for name, data in full:
        swapped = bytearray(BLOCKSZ)
        swapped[::2], swapped[1::2] = data[1::2], data[::2]
        yield swapped, dict(method="capture_word_swap", source=name)
        if data[16:20] == PAGE_PROFILE[::-1]:
            for lane in range(4):
                swapped[lane::4] = data[3-lane::4]
            yield swapped, dict(method="capture_dword_swap", source=name)
    if len(full) == 2:
        yield from _capture_torn_seams(full)
    for name, data in full:
        sectors = [data[i:i+512] for i in range(0, BLOCKSZ, 512)]
        for left, right in combinations(range(len(sectors)), 2):
            if sectors[left] != sectors[right]:
                candidate = sectors[:]
                candidate[left], candidate[right] = candidate[right], candidate[left]
                yield b"".join(candidate), dict(method="capture_sector_swap",
                                               source=name, sectors=[left, right])
    if len(full) > 2:
        yield from _capture_torn_seams(full)


def _capture_torn_seams(full):
    for (first_name, first), (second_name, second) in combinations(full, 2):
        # Allow a byte-level seam inside one narrow mismatch window.
        changed = []
        for pos, (a, b) in enumerate(zip(first, second)):
            if a != b:
                if changed and pos-changed[0] >= 128:
                    break
                changed.append(pos)
        else:
            for pos in changed[:-1]:
                cut = pos+1
                yield first[:cut]+second[cut:], dict(method="capture_torn_seam",
                      sources=[first_name, second_name], cut=cut)
                yield second[:cut]+first[cut:], dict(method="capture_torn_seam",
                      sources=[second_name, first_name], cut=cut)

def _recover_capture(primary, sources, images, offset, expected, budgets, expected_columns,
                     capture_budget, layout_budget):
    parts = []
    inputs = ([(primary, 0, "original")] if primary else []) + sources
    for src, base, kind in inputs:
        start = max(base-offset, 0)
        if start >= BLOCKSZ:
            continue
        try:
            physical = max(offset-base, 0)
            src.seek(physical)
            data = src.read(BLOCKSZ-start)
        except OSError:
            continue
        if len(data) == BLOCKSZ and hashlib.sha256(data).hexdigest() == expected:
            detail = dict(method=kind)
            if kind != "original":
                detail.update(source=src.name, source_offset=physical)
            return data, detail
        if data:
            parts.append((src.name, start, data))
    if expected in images:
        src, pos, profile = images[expected]
        try:
            src.seek(pos)
            data = src.read(BLOCKSZ)
        except OSError:
            data = b""
        if len(data) == BLOCKSZ:
            method = "displaced_capture"
            if profile:
                data = data[:16] + PAGE_PROFILE + data[20:]
                method = "displaced_capture_profile"
            if hashlib.sha256(data).hexdigest() == expected:
                return data, dict(method=method, source=src.name, source_offset=pos)
    if len(parts) > 1 or (parts and parts[0][1] > 0):
        page, detail = _assemble_capture(parts, expected, budgets, expected_columns)
        if page is not None:
            return page, detail
    for name, start, data in parts:
        if start:
            continue
        page, detail = _verify_page(data, expected, budgets, expected_columns)
        if page is not None:
            if primary is None or name != primary.name:
                detail["source"] = name
            return page, detail
    extra_edges = _fragment_conflict_edges(parts)
    if extra_edges:
        page, detail = _assemble_capture(parts, expected, budgets, expected_columns, extra_edges)
        if page is not None:
            return page, detail
    distinct = {}
    for name, start, data in parts:
        if not start and len(data) == BLOCKSZ:
            distinct.setdefault(data, name)
    full = [(name, data) for data, name in distinct.items()]
    for corrections, budget in ((_capture_corrections, capture_budget),
                                (_capture_layout_corrections, layout_budget)):
        for candidate, detail in islice(corrections(full), min(512, budget[0])):
            budget[0] -= 1
            if hashlib.sha256(candidate).hexdigest() == expected:
                return candidate, detail
    return None, None


def _export_verified_page(directory, number, data):
    path = directory / ("%d.page" % number)
    staged = tempfile.NamedTemporaryFile(dir=directory, delete=False)
    try:
        with staged:
            staged.write(data)
        os.link(staged.name, path)
    finally:
        os.unlink(staged.name)
    return str(path)


def _full(base, short):
    value = short if short < 3 else base + short
    if value >= 1 << 64:
        raise ValueError("transaction id overflow")
    return value


def _page(buf, loc, decoder, dead, slot, partial, encoding):
    if len(buf) < BLOCKSZ:
        yield dict(loc, error="short page", available=len(buf))
    if not any(buf) and slot is None:
        return
    if len(buf) < HEADER:
        return
    lower, upper, special, version = struct.unpack_from("<4H", buf, 12)
    if (version != 0x2005 or special != BLOCKSZ or lower % 4 or
            not HEADER <= lower <= upper <= special or lower > len(buf)):
        yield dict(loc, error="unsupported or damaged Astore header")
        return
    base, multi = struct.unpack_from("<QQ", buf, 24)
    ranges = {}
    requested = slot
    redirects = {}
    for i, (word,) in enumerate(struct.iter_unpack("<I", buf[HEADER:lower]), 1):
        start, flag, size = word & 32767, (word >> 15) & 3, word >> 17
        if flag == LP_REDIRECT:
            if size:
                yield dict(loc, slot=i, error="invalid redirect length")
            else:
                redirects[i] = start
        if flag not in (LP_NORMAL, LP_DEAD) or (flag == LP_DEAD and not size):
            continue
        end = start + size
        torn = partial and decoder and start+24 <= len(buf) < end <= BLOCKSZ
        if start < upper or start % 8 or (end > len(buf) and not torn) or size < 24:
            yield dict(loc, slot=i, error="invalid tuple extent")
            continue
        ranges.setdefault((start, end), []).append((i, flag))

    # Check all pointers even for targeted recovery. An alias must not
    # conceal a conflict with an unselected slot.
    chain = []
    visited = set()
    while slot in redirects:
        if slot in visited:
            yield dict(loc, slot=requested, error="cyclic redirect", redirect_chain=chain+[slot])
            return
        visited.add(slot)
        chain.append(slot)
        slot = redirects[slot]
    origins = {}
    if requested is None and redirects:
        # Resolve shared suffixes once. A redirect names an existing physical
        # row and must never add a second copy of that row to the output.
        resolved = {i:i for refs in ranges.values() for i, _ in refs}
        for source in redirects:
            if source in resolved:
                continue
            path = []
            seen = set()
            current = source
            while current in redirects and current not in resolved and current not in seen:
                path.append(current)
                seen.add(current)
                current = redirects[current]
            target = resolved.get(current)
            if target is None:
                reason = "cyclic redirect" if current in seen else "broken redirect"
                yield dict(loc, slot=source, error=reason, redirect_chain=path+[current])
            for ref in path:
                resolved[ref] = target
                if target is not None:
                    origins.setdefault(target, []).append(ref)

    ordered = sorted(ranges)
    occupied = 0
    found = False
    for j, (start, end) in enumerate(ordered):
        overlap = start < occupied or (j+1 < len(ordered) and ordered[j+1][0] < end)
        occupied = max(occupied, end)
        refs = ranges[start, end]
        slots = [i for i, flag in refs if dead or flag == LP_NORMAL]
        if not slots or (slot is not None and slot not in slots):
            continue
        found = True
        where = dict(loc, slots=slots, offset=start)
        if origins:
            aliases = sorted(ref for i in slots for ref in origins.get(i, ()))
            if aliases:
                where["redirect_slots"] = aliases
        if chain:
            where["redirect_from"] = requested
            where["redirect_chain"] = chain+[slot]
        if end > len(buf):
            where["missing_tuple_bytes"] = end-len(buf)
        if overlap:
            yield dict(where, error="overlapping tuples")
            continue
        if len(refs) > 1:
            yield dict(where, error="aliased tuple", aliases=[i for i, _ in refs])
        raw = buf[start:end]
        t = HeapTuple(raw)
        bitmap = (t.natts + 7) // 8 if t.infomask & HEAP_HASNULL else 0
        if not t.natts or not 23 + bitmap <= t.hoff <= len(raw) or t.hoff % 8:
            yield dict(where, error="invalid tuple header")
            continue
        is_multi = bool(t.infomask & HEAP_XMAX_IS_MULTI)
        high, low, item = struct.unpack_from("<HHH", raw, 12)
        row = dict(where, profile="experimental-astore-v5", raw_hex=raw.hex(),
                   dead_slots=[i for i, flag in refs if flag == LP_DEAD],
                   xmin_short=t.xmin, xmax_short=t.xmax, xmax_multi=is_multi,
                   ctid=[(high << 16) | low, item])
        try:
            row.update(xmin=_full(base, t.xmin),
                       xmax=_full(multi if is_multi else base, t.xmax))
            if decoder:
                if t.natts > len(decoder.cols) or (not partial and (
                        t.natts != len(decoder.cols) or t.infomask & HEAP_HASEXTERNAL)):
                    raise ValueError("schema mismatch or external value")
                errors = [] if partial else None
                values = decoder.decode(t, strict_inline=True, encoding=encoding, column_errors=errors)
                absent = [c.name for c in decoder.cols[t.natts:]]
                if not errors and t.infomask & HEAP_HASEXTERNAL:
                    raise ValueError("external flag without pointer")
                if errors or absent or end > len(buf):
                    # The generic decoder pads old rows with NULL. Do not
                    # confuse those synthetic placeholders with stored NULLs.
                    values = values[:t.natts]
                    failed = {e["index"] for e in errors}
                    row["partial_values"] = {decoder.cols[i].name: value
                                             for i, value in enumerate(values) if i not in failed}
                    row["column_errors"] = errors
                    row["unread_columns"] = [c.name for i,c in enumerate(decoder.cols)
                                             if i >= len(values) and i not in failed]
                    if absent:
                        row["not_stored"] = absent
                    yield dict(where, error="partial tuple", column_errors=errors)
                else:
                    row["values"] = values
        except (DecodeError, ValueError, OverflowError, struct.error) as exc:
            yield dict(where, error=str(exc), raw_hex=raw.hex())
            continue
        yield row
    if slot is not None and not found:
        yield dict(loc, error="no eligible slot", slot=requested)


def scan(path, columns=None, dead=False, page=None, slot=None, *,
         partial=False, encoding="utf-8", hashes=None, mirrors=(), slices=(),
         images=(), export=None):
    decoder = RowDecoder(columns) if columns else None
    number = page or 0
    blank = True
    try:
        with ExitStack() as stack:
            primary_error = None
            try:
                src = stack.enter_context(open(path, "rb"))
            except OSError as exc:
                if hashes is None or not (mirrors or slices or images):
                    raise
                src = None
                primary_error = str(exc)
            if hashes is not None:
                budgets = ([8192], [4096])
                capture_budget, profile_budget, layout_budget = [8192], [8192], [8192]
                count = len(decoder.cols) if decoder and len(decoder.cols) <= 2047 else None
                numbers = sorted(hashes) if page is None else [page]
                sources = []
                for source, base, kind in ([(p, 0, "mirror") for p in mirrors]
                                           + [(p, o, "slice") for o, p in slices]):
                    try:
                        stream = stack.enter_context(open(source, "rb"))
                    except OSError as exc:
                        yield dict(file=source, error=str(exc))
                        continue
                    sources.append((stream, base, kind))
                wanted = {hashes[n] for n in numbers if n in hashes}
                found = {}
                for image in images:
                    try:
                        stream = stack.enter_context(open(image, "rb"))
                        _index_image(stream, wanted, found, profile_budget)
                    except OSError as exc:
                        yield dict(file=image, error=str(exc))
                for number in numbers:
                    loc = dict(file=path, page=number)
                    if number not in hashes:
                        yield dict(loc, error="missing trusted page digest")
                        continue
                    buf, repair = _recover_capture(
                        src, sources, found, number*BLOCKSZ, hashes[number], budgets, count,
                        capture_budget, layout_budget)
                    if buf is None:
                        if primary_error is not None:
                            loc["primary_error"] = primary_error
                        yield dict(loc, error="page digest mismatch" if all(b[0] for b in budgets)
                                   else "page repair search limit")
                        continue
                    if src is None:
                        repair["primary_unavailable"] = True
                    loc.update(page_sha256=hashes[number], page_repair=repair)
                    if export is not None:
                        try:
                            loc["page_export"] = _export_verified_page(export, number, buf)
                        except OSError as exc:
                            yield dict(loc, error=str(exc))
                    yield from _page(buf, loc, decoder, dead, slot, partial, encoding)
                return
            src.seek(number * BLOCKSZ)
            while True:
                buf = src.read(BLOCKSZ)
                if not buf:
                    if page is not None or not number:
                        yield dict(file=path, page=number, error="page missing")
                    elif blank and slot is None:
                        yield dict(file=path, pages=number, error="all pages zero-filled")
                    return
                if blank and (len(buf) != BLOCKSZ or any(buf)):
                    blank = False
                if page is not None and len(buf) == BLOCKSZ and not any(buf):
                    yield dict(file=path, page=number, error="empty target page")
                    return
                yield from _page(buf, dict(file=path, page=number), decoder, dead, slot, partial, encoding)
                if page is not None:
                    return
                number += 1
    except (OSError, OverflowError) as exc:
        yield dict(file=path, page=number, error=str(exc))
