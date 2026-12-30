"""mysqlrec.lob - off-page LOB recovery (BLOB / TEXT / JSON / GEOMETRY).

Distilled from ibd2sql v2.x ``innodb_page/lob.py`` + ``index.py`` off-page
handling.

The old ``MysqlRecovery._read_blob_chain`` only followed the legacy 5.7 BLOB
page chain (``data[16]`` next pointer) and used a wrong off-page reference
layout.  Real 8.0 tablespaces store large objects in three different on-disk
shapes depending on row format and version:

* **legacy BLOB** (5.7, COMPACT/DYNAMIC with PRE-ANTELOPE) - a linked list of
  ``FIL_PAGE_BLOB`` pages, each carrying ``[4B size][4B next][payload @ 46]``.
* **FIRST_BLOB** (8.0+, ``FIL_PAGE_LOB_FIRST`` 0x0018) - a LOB index of 60-byte
  entries; the first page holds data from offset 696, data pages from 49.
* **ZLOB_FIRST** (8.0+ compressed, ``FIL_PAGE_ZLOB_FIRST`` 0x0019) - same entry
  idea but each data page is zlib-compressed.

The off-page reference stored inline in the record is 20 bytes:

    [space_id 4B][page_no 4B][blob_header 4B][real_size 8B]   (struct ``>3LQ``)

The previous code read ``[length 4B][space 4B][page 4B]`` - off by one field -
so it pulled the wrong page and the wrong length.  This module fixes that and
adds the 8.0 LOB formats (P0 gap: large BLOB/TEXT recovery was unreliable).
"""
from __future__ import annotations

import hashlib
import struct
import zlib
from typing import Optional

FIL_PAGE_TYPE = 24
_FIL_TRAILER_SIZE = 8

# LOB-related page types
PT_BLOB = 0x000A
PT_ZBLOB = 0x000B
PT_ZBLOB2 = 0x000C
PT_LOB_FIRST = 0x0018
PT_ZLOB_FIRST = 0x0019
PT_LOB_DATA = 0x0017
PT_ZLOB_DATA = 0x001A
PT_ZLOB_INDEX = 0x001B
PT_ZLOB_FRAG = 0x001B  # historical capture profile, data path only
PT_ZLOB_FRAG_NATIVE = 0x001C
PT_LOB_INDEX = 0x0016

UINT32_MAX = 0xFFFFFFFF
_LOB_TYPES = (PT_BLOB, PT_ZBLOB, PT_ZBLOB2, PT_LOB_FIRST, PT_ZLOB_FIRST,
              PT_LOB_DATA, PT_ZLOB_DATA, PT_LOB_INDEX)


class LobError(Exception):
    pass


class _PageDigestMismatch(LobError):
    """A readable page did not match under the available repair context."""


def _page_type(pg: bytes) -> int:
    if len(pg) < FIL_PAGE_TYPE + 2:
        return 0
    return struct.unpack_from(">H", pg, FIL_PAGE_TYPE)[0]


# ---------------------------------------------------------------------------
# legacy BLOB chain (5.7): [4B size][4B next][payload @ 46]
# ---------------------------------------------------------------------------
def read_legacy_blob(scanner, first_page: int, real_size: int,
                     page_size: int) -> Optional[bytes]:
    out = bytearray()
    page = first_page
    seen = set()
    while page and page != UINT32_MAX and page not in seen:
        seen.add(page)
        pg = scanner.page(page)
        if len(pg) < 50:
            break
        if _page_type(pg) not in _LOB_TYPES and _page_type(pg) != PT_BLOB:
            break
        # 5.7 BLOB page: size(4B) + next(4B) at offset 38, payload at 46
        size = struct.unpack_from(">I", pg, 38)[0]
        nxt = struct.unpack_from(">I", pg, 42)[0]
        chunk = pg[46:46 + size]
        out += chunk
        if real_size and len(out) >= real_size:
            break
        if nxt == page or nxt == UINT32_MAX:
            break
        page = nxt
    if real_size and len(out) > real_size:
        out = out[:real_size]
    return bytes(out) if out else None


# ---------------------------------------------------------------------------
# 8.0+ FIRST_BLOB: LOB index of 60-byte entries
# ---------------------------------------------------------------------------
def read_first_blob(scanner, first_page: int, real_size: int,
                    page_size: int, *, first_image=None) -> Optional[bytes]:
    """8.0 LOB format.  The first page carries a LOB index: 60-byte entries
    starting at offset 96.  Each entry's last 12 bytes hold
    ``[page_no 4B][data_len 4B >> 16][lob_version 4B]`` and ``entry[6:12]``
    links to the next entry.  The first page's own data starts at 696; data
    pages start at 49."""
    out = bytearray()
    pg0 = scanner.page(first_page) if first_image is None else first_image
    if len(pg0) < 100:
        return None
    entry_off = 96
    seen = set()
    while entry_off + 60 <= len(pg0):
        entry = pg0[entry_off:entry_off + 60]
        if len(entry) < 12:
            break
        data_page, data_len, _ver = struct.unpack_from(">3L", entry[-12:])
        data_len = data_len >> 16
        if data_page == 0 or data_page == UINT32_MAX:
            break
        if data_page == first_page:
            # first page's own data starts at 696
            chunk = pg0[696:696 + data_len]
        else:
            dpg = scanner.page(data_page)
            if len(dpg) < 49:
                break
            chunk = dpg[49:49 + data_len]
        out += chunk
        if real_size and len(out) >= real_size:
            break
        # next entry in the index
        nxt_page, nxt_off = struct.unpack_from(">LH", entry, 6)
        if nxt_page == 0 or nxt_page == UINT32_MAX:
            break
        if nxt_page in seen:
            break
        seen.add(nxt_page)
        if nxt_page != first_page:
            pg0 = scanner.page(nxt_page)
        entry_off = nxt_off
        if entry_off + 60 > len(pg0):
            break
    if real_size and len(out) > real_size:
        out = out[:real_size]
    return bytes(out) if out else None


# ---------------------------------------------------------------------------
# ZLOB (compressed LOB): zlib stream across pages
# ---------------------------------------------------------------------------
def read_zblob(scanner, first_page: int, real_size: int,
               page_size: int, *, expected_space=None, first_image=None) -> Optional[bytes]:
    out = bytearray()
    page = first_page
    seen = set()
    dec = zlib.decompressobj()
    while page and page != UINT32_MAX and page not in seen:
        seen.add(page)
        pg = first_image if first_image is not None else scanner.page(page)
        first_image = None
        if len(pg) < 40:
            break
        t = _page_type(pg)
        if t not in (PT_ZBLOB, PT_ZBLOB2, PT_ZLOB_FIRST, PT_ZLOB_DATA):
            break
        if expected_space is not None:
            expected = PT_ZBLOB if page == first_page else PT_ZBLOB2
            if (t != expected or struct.unpack_from(">I", pg, 4)[0] != page
                    or struct.unpack_from(">I", pg, 34)[0] != expected_space):
                raise LobError("wrong ZBLOB page identity")
        # ZBLOB pages carry payload from offset 38; prev/next at 8:16
        payload = pg[38:]
        try:
            out += dec.decompress(payload, real_size + 1 - len(out) if real_size else 0)
            if expected_space is not None:
                if len(out) > real_size:
                    raise LobError("ZBLOB exceeds reference length")
                terminal = struct.unpack_from(">I", pg, 12)[0] == UINT32_MAX
                if dec.eof != terminal:
                    raise LobError("ZBLOB stream and page chain disagree")
                if terminal:
                    break
                continue_page = struct.unpack_from(">I", pg, 12)[0]
                if not continue_page or continue_page in seen:
                    raise LobError("cyclic or missing ZBLOB page")
                page = continue_page
                continue
        except zlib.error:
            break
        if real_size and len(out) >= real_size:
            break
        nxt = struct.unpack_from(">I", pg, 12)[0]      # FIL_PAGE_NEXT
        if nxt == page or nxt == UINT32_MAX:
            break
        page = nxt
    if expected_space is not None:
        if not dec.eof or len(out) != real_size:
            raise LobError("incomplete ZBLOB")
        return bytes(out)
    try:
        out += dec.flush()
    except zlib.error as exc:
        raise LobError("compressed LOB stream finalization failed: %s" % exc) from exc
    if not dec.eof:
        raise LobError("compressed LOB chain ended before the zlib stream completed")
    if real_size and len(out) > real_size:
        out = out[:real_size]
    return bytes(out) if out else None


# ---------------------------------------------------------------------------
# unified entry: parse the 20-byte off-page reference and dispatch
# ---------------------------------------------------------------------------
def read_lob(scanner, ref: bytes, page_size: int = 16384) -> Optional[bytes]:
    """Read an off-page LOB given its 20-byte inline reference.

    Reference layout (ibd2sql / MySQL 8.0 ``lob::ref``):
        ``>3LQ`` = space_id(4) page_no(4) blob_header(4) real_size(8)``
    """
    if not ref or len(ref) < 20:
        return None
    try:
        _space, page_no, _hdr, real_size = struct.unpack(">3LQ", ref[:20])
    except struct.error:
        return None
    if page_no == 0 or page_no == UINT32_MAX:
        return None
    pg = scanner.page(page_no)
    if len(pg) < 30:
        return None
    t = _page_type(pg)
    if t in (PT_LOB_FIRST,):
        return read_first_blob(scanner, page_no, real_size, page_size)
    if t in (PT_ZLOB_FIRST, PT_ZBLOB, PT_ZBLOB2):
        return read_zblob(scanner, page_no, real_size, page_size)
    # legacy BLOB / unknown LOB page -> legacy chain walk
    return read_legacy_blob(scanner, page_no, real_size, page_size)



def _zlob_index_link_seam(raw, number):
    """Join the surviving prefix and suffix of a reciprocal local index."""
    end = len(raw) - _FIL_TRAILER_SIZE
    count, = struct.unpack_from(">I", raw, 88)
    if not 2 <= count <= (end-136)//66:
        return

    def walk(anchor, direction):
        chain = []
        seen = set()
        link = struct.unpack_from(">IH", raw, anchor)
        while len(chain) < count:
            page, pos = link
            if (page != number or pos < 136 or (pos-136) % 66
                    or pos+66 > end or pos in seen):
                break
            seen.add(pos)
            chain.append(pos)
            link = struct.unpack_from(">IH", raw, pos+direction)
        return chain

    first, last = walk(92, 6), walk(98, 0)
    ordered = first + last[::-1]
    if not first or not last or len(ordered) != count or len(set(ordered)) != count:
        return
    fixed = bytearray(raw)
    struct.pack_into(">IH", fixed, first[-1]+6, number, last[-1])
    struct.pack_into(">IH", fixed, last[-1], number, first[-1])
    yield "index_link_seam", fixed


def _zlob_candidates(raw, number):
    """Page-local hypotheses only. Caller must verify a trusted page digest."""
    kind = _page_type(raw)
    # FIL type is needed to dispatch even when all payload bytes survive.
    for expected in (PT_ZLOB_FIRST, PT_ZLOB_DATA, PT_ZLOB_FRAG):
        if kind != expected:
            yield "page_kind", raw[:24]+struct.pack(">H", expected)+raw[26:]
    if kind == PT_ZLOB_FIRST:
        # Follow either surviving direction to its actual end, bounded by
        # physical node positions. The digest must verify the entire repair.
        for direction in (0, 6):
            link = struct.unpack_from(">IH", raw, 98-direction)
            seen = set()
            fixed = bytearray(raw)
            previous = (UINT32_MAX, 0)
            while link[0] == number:
                _, pos = link
                if (pos in seen or pos < 136 or (pos-136)%66
                        or pos+66 > len(raw)):
                    break
                seen.add(pos)
                struct.pack_into(">IH", fixed, pos+6-direction, *previous)
                previous = link
                link = struct.unpack_from(">IH", raw, pos+direction)
            if not seen or link[0] != UINT32_MAX:
                continue
            struct.pack_into(">IH", fixed, 92+direction, *previous)
            count_changed = len(seen) != struct.unpack_from(">I", raw, 88)[0]
            links_changed = fixed[92:] != raw[92:]
            if count_changed:
                struct.pack_into(">I", fixed, 88, len(seen))
                yield ("index_count_links" if links_changed else "index_count"), fixed
            elif links_changed:
                yield "links", fixed
        yield from _zlob_index_link_seam(raw, number)
    if kind != PT_ZLOB_FRAG:
        return
    end = len(raw)-10
    count, = struct.unpack_from(">H", raw, end)
    # Directory entries grow backwards. A dense prefix with matching
    # identities supplies a candidate count even when the stored count is zero.
    slots = 0
    highest = 64
    while end-2*(slots+1) >= 64:
        loc = end-2*(slots+1)
        pos, = struct.unpack_from(">H", raw, loc)
        if not 64 <= pos <= loc-8:
            break
        extent, identity = struct.unpack_from(">HH", raw, pos+4)
        if identity != slots or extent <= 8 or max(pos+extent, highest) > loc:
            break
        slots += 1
        highest = max(highest, pos+extent)
    if slots and slots != count:
        yield "frag_count", raw[:end]+struct.pack(">H", slots)+raw[end+2:]
    boundary = end-2*count
    if not count or boundary < 64:
        return
    # Independently recover fragment headers from intact directory slots.
    ids = bytearray(raw)
    lengths = bytearray(raw)
    probes = 0
    for slot in range(count):
        pos, = struct.unpack_from(">H", raw, end-2*(slot+1))
        if not 64 <= pos <= boundary-9:
            continue
        extent, identity = struct.unpack_from(">HH", raw, pos+4)
        if 8 < extent <= boundary-pos:
            struct.pack_into(">H", ids, pos+6, slot)
        if identity != slot or probes >= 16:
            continue
        probes += 1
        payload = raw[pos+8:boundary]
        # A complete stream authenticates its own extent via the Adler
        # trailer. A continuation has no such independently usable length.
        try:
            stream = zlib.decompressobj()
            plain = stream.decompress(payload, 131073)
        except zlib.error:
            plain = None
        if plain and stream.eof and len(plain) <= 131072:
            size = 8+len(payload)-len(stream.unused_data)
            struct.pack_into(">H", lengths, pos+4, size)
        elif 14 < extent <= boundary-pos:
            # Standard zlib window, four legal compression-level flags.
            # The trusted page digest selects the exact original wrapper.
            for flags in (1, 94, 156, 218):
                yield "wrapper", raw[:pos+8]+bytes((120, flags))+raw[pos+10:]
    yield "slot_ids", ids
    yield "extent", lengths

    # A live fragment repeats its slot identity in its eight-byte header.
    # Bound ambiguous header combinations before allocating the product.
    positions = {}
    for pos in range(64, boundary-8):
        extent, slot = struct.unpack_from(">HH", raw, pos+4)
        if slot < count and 8 < extent <= boundary-pos:
            positions.setdefault(slot, []).append(pos)
    from itertools import islice, product
    fixed = bytearray(raw)
    options = []
    for slot, hits in positions.items():
        loc = end-2*(slot+1)
        current, = struct.unpack_from(">H", raw, loc)
        if current in hits:
            continue
        if len(hits) == 1:
            struct.pack_into(">H", fixed, loc, hits[0])
        elif len(options) < 8:
            options.append([(loc, pos) for pos in hits])
    for selection in islice(product(*options), 128):
        candidate = fixed.copy()
        for loc, pos in selection:
            struct.pack_into(">H", candidate, loc, pos)
        yield "directory", candidate

    # Only standalone zlib streams can supply their own lost Adler trailer.
    # Never apply this to an incomplete DATA-chain suffix.
    fixed = bytearray(raw)
    budget = 1 << 20
    for slot in range(count):
        pos, = struct.unpack_from(">H", raw, end-2*(slot+1))
        if pos < 64 or pos+14 > boundary:
            continue
        extent, identity = struct.unpack_from(">HH", raw, pos+4)
        stop = pos+extent
        if identity != slot or extent <= 14 or stop > boundary:
            continue
        header, = struct.unpack_from(">H", raw, pos+8)
        if header % 31 or (header >> 8) & 15 != 8 or header & 32:
            continue
        if budget < 131072:
            break
        budget -= 131072
        dec = zlib.decompressobj(-15)
        try:
            plain = dec.decompress(raw[pos+10:stop-4], 131073)
        except zlib.error:
            continue
        if dec.eof and not dec.unused_data and 0 < len(plain) <= 131072:
            struct.pack_into(">I", fixed, stop-4, zlib.adler32(plain))
    yield "adler", fixed


def _local_zlob_offsets(root, number):
    """Return the ordered offsets of an intact reciprocal local index."""
    page_end = len(root) - _FIL_TRAILER_SIZE
    count, = struct.unpack_from(">I", root, 88)
    if not 1 <= count <= (page_end-136)//66:
        raise LobError("invalid local ZLOB index size")
    link = struct.unpack_from(">IH", root, 92)
    prev = (UINT32_MAX, 0)
    seen = set()
    offsets = []
    for _ in range(count):
        pg, off = link
        if (pg != number or off < 136 or (off-136)%66 or off+66 > page_end
                or off in seen or struct.unpack_from(">IH", root, off) != prev):
            raise LobError("invalid local ZLOB index link")
        seen.add(off)
        offsets.append(off)
        prev, link = link, struct.unpack_from(">IH", root, off+6)
    if prev != struct.unpack_from(">IH", root, 98) or link != (UINT32_MAX, 0):
        raise LobError("ZLOB index coverage mismatch")
    return offsets


def _zlob_fragment_count_extent(raw, fragment, remaining):
    """Infer a directory prefix with the active fragment's trusted extent."""
    end = len(raw)-10
    stored, = struct.unpack_from(">H", raw, end)
    highest = 64
    for slot in range((end-64)//2):
        loc = end-2*(slot+1)
        pos, = struct.unpack_from(">H", raw, loc)
        if not 64 <= pos <= loc-8:
            break
        extent, identity = struct.unpack_from(">HH", raw, pos+4)
        if slot == fragment:
            if extent == remaining+8:
                # The page-local count repair handles an intact active extent.
                return
            active = pos
            extent = remaining+8
        if identity != slot or extent <= 8 or max(highest, pos+extent) > loc:
            break
        highest = max(highest, pos+extent)
        if slot >= fragment and slot+1 != stored:
            fixed = bytearray(raw)
            struct.pack_into(">H", fixed, end, slot+1)
            struct.pack_into(">H", fixed, active+4, remaining+8)
            yield "fragment_count_extent", fixed


def _zlob_link_candidates(raw, number, *, space, version=None,
                          remaining=None, fragment=None, logical_length=None,
                          next_pages=()):
    """Propose repairs from the locator or the already accepted index entry."""
    from itertools import islice

    kind = _page_type(raw)
    if version is not None:
        if version:
            fixed = bytearray(raw)
            struct.pack_into(">I", fixed, 4, number)
            struct.pack_into(">H", fixed, 24, PT_ZLOB_FIRST)
            struct.pack_into(">I", fixed, 34, space)
            struct.pack_into(">I", fixed, 40, version)
            yield "first_locator", fixed
        if kind == PT_ZLOB_FIRST and struct.unpack_from(">I", raw, 12)[0] == UINT32_MAX:
            # An inline chunk with no fragment and no next page must fit
            # entirely in FIRST. Match its index entry by the start page.
            for off in range(136, len(raw)-66+1, 66):
                start, slot, _, packed, revision = struct.unpack_from(">IHIII", raw, off+48)
                if (start == number and slot == 65535 and 0 < revision <= version
                        and 0 < packed <= len(raw)-_FIL_TRAILER_SIZE-off-66):
                    yield "first_payload_length", raw[:54]+struct.pack(">I", packed)+raw[58:]
        if kind == PT_ZLOB_FIRST and logical_length is not None:
            try:
                offsets = _local_zlob_offsets(raw, number)
            except LobError:
                return
            successor, = struct.unpack_from(">I", raw, 12)
            first_bytes, = struct.unpack_from(">I", raw, 54)
            available = len(raw) - _FIL_TRAILER_SIZE - max(offsets) - 66
            collisions = []

            def link_candidates(method, pos, old):
                for candidate in islice(next_pages, 256):
                    if candidate not in (0, old, UINT32_MAX) and (
                            method != "first_next_link" or candidate != number):
                        yield method, raw[:pos]+struct.pack(">I", candidate)+raw[pos+4:]

            lengths = [struct.unpack_from(">I", raw, off+54)[0] for off in offsets]
            delta = logical_length - sum(lengths)
            invalid = [i for i, length in enumerate(lengths) if not 0 < length <= 131072]
            if delta and len(invalid) <= 1:
                for i in invalid or range(len(lengths)):
                    length = lengths[i] + delta
                    if 0 < length <= 131072:
                        pos = offsets[i]+54
                        yield "index_logical_length", raw[:pos]+struct.pack(">I", length)+raw[pos+4:]
            for off in offsets:
                start, slot, plain, packed, revision = struct.unpack_from(">IHIII", raw, off+48)
                if not 0 < plain <= 131072:
                    continue
                if version and not 0 < revision <= version:
                    yield "index_chunk_revision", raw[:off+62]+struct.pack(">I", version)+raw[off+66:]
                if (start == number and slot == 65535 and 0 < revision <= version
                        and successor != UINT32_MAX and 0 < packed <= available):
                    fixed = bytearray(raw)
                    struct.pack_into(">I", fixed, 12, UINT32_MAX)
                    struct.pack_into(">I", fixed, 54, packed)
                    yield "first_terminal_length_link", fixed
                if start == number and 0 < first_bytes <= available:
                    if slot == 65535 and successor == UINT32_MAX and packed != first_bytes:
                        yield ("index_packed_length",
                               raw[:off+58]+struct.pack(">I", first_bytes)+raw[off+62:])
                    if first_bytes < packed <= 262144:
                        link = ("first_next_link", 12, successor)
                        if successor in next_pages:
                            if link not in collisions:
                                collisions.append(link)
                        else:
                            yield from link_candidates(*link)
                elif 0 < packed <= 262144:
                    link = ("index_start_page", off+48, start)
                    if start in next_pages:
                        collisions.append(link)
                    else:
                        yield from link_candidates(*link)
            # A listed page number can still be the wrong target. Search
            # those alternatives after the deterministic repairs above.
            for link in collisions:
                yield from link_candidates(*link)
        return

    # The locator binds page number and tablespace. Both supported body
    # layouts can be proposed when the FIL dispatch header was torn.
    if (struct.unpack_from(">I", raw, 34)[0] != space
            or (kind not in (PT_ZLOB_DATA, PT_ZLOB_FRAG)
                and struct.unpack_from(">I", raw, 4)[0] != number)):
        for expected in (PT_ZLOB_DATA, PT_ZLOB_FRAG) if fragment is not None else (PT_ZLOB_DATA,):
            fixed = bytearray(raw)
            struct.pack_into(">I", fixed, 4, number)
            struct.pack_into(">H", fixed, 24, expected)
            struct.pack_into(">I", fixed, 34, space)
            yield "chain_identity", fixed

    if kind == PT_ZLOB_DATA:
        next_page, = struct.unpack_from(">I", raw, 12)
        stored, = struct.unpack_from(">I", raw, 39)
        capacity = len(raw)-_FIL_TRAILER_SIZE-49
        if fragment is None and 0 < remaining <= capacity:
            if next_page == UINT32_MAX:
                # The last DATA page owns the as-yet unread compressed bytes.
                yield "data_payload_length", raw[:39]+struct.pack(">I", remaining)+raw[43:]
            elif stored == remaining:
                yield "data_end_link", raw[:12]+struct.pack(">I", UINT32_MAX)+raw[16:]
            else:
                fixed = bytearray(raw)
                struct.pack_into(">I", fixed, 12, UINT32_MAX)
                struct.pack_into(">I", fixed, 39, remaining)
                yield "data_terminal_length_link", fixed
        if 0 < stored <= capacity and stored < remaining:
            for successor in islice(next_pages, 256):
                if successor not in (0, number, next_page, UINT32_MAX):
                    yield "data_next_link", raw[:12]+struct.pack(">I", successor)+raw[16:]
        if next_page not in (0, number, UINT32_MAX) and next_page in next_pages:
            limit = min(capacity, remaining-1)
            for length in range(1, limit+1):
                if length != stored:
                    yield "data_intermediate_length", raw[:39]+struct.pack(">I", length)+raw[43:]
    elif kind == PT_ZLOB_FRAG and fragment is not None:
        end = len(raw)-10
        count, = struct.unpack_from(">H", raw, end)
        boundary = end - 2*count
        if fragment < count and boundary >= 64:
            location = end-2*(fragment+1)
            pos, = struct.unpack_from(">H", raw, location)
            plausible = 64 <= pos and 0 < remaining <= boundary-pos-8
            if plausible:
                extent, identity = struct.unpack_from(">HH", raw, pos+4)
                if identity == fragment:
                    # The remaining bytes include only the suffix, so this
                    # also works when FRAG has no zlib header of its own.
                    yield ("fragment_suffix_extent",
                           raw[:pos+4]+struct.pack(">H", remaining+8)+raw[pos+6:])
                else:
                    yield ("fragment_slot_header",
                           raw[:pos+4]+struct.pack(">HH", remaining+8, fragment)+raw[pos+8:])
            if (not plausible or identity != fragment or extent != remaining+8) and remaining > 0:
                # Even an in-range directory pointer can point into a sibling.
                for candidate in range(64, boundary-remaining-7):
                    if candidate == pos or struct.unpack_from(">H", raw, candidate+6)[0] != fragment:
                        continue
                    fixed = bytearray(raw)
                    struct.pack_into(">H", fixed, location, candidate)
                    struct.pack_into(">H", fixed, candidate+4, remaining+8)
                    yield "fragment_directory_offset", fixed
        if 0 < remaining <= end-72:
            yield from _zlob_fragment_count_extent(raw, fragment, remaining)


def _physical_candidates(images, number, kinds=(PT_ZLOB_FIRST, PT_ZLOB_DATA, PT_ZLOB_FRAG)):
    """Yield complete page hypotheses, with offsets in the repaired image."""
    from itertools import permutations
    for source, data in images.items():
        size = len(data)
        fixed = bytearray(size)
        fixed[::2], fixed[1::2] = data[1::2], data[::2]
        yield bytes(fixed), "word_swap", [source], {}
        fixed[::2], fixed[1::2] = data[:size//2], data[size//2:]
        yield bytes(fixed), "byte_lanes", [source], {}

        # Locate a wrapped FIL_PAGE_OFFSET even if the field crosses EOF.
        key = struct.pack(">I", number)
        wrapped = data+data[:26]
        pos = wrapped.find(key)
        while 0 <= pos < size:
            shift = (pos-4) % size
            if shift % 512 and _page_type(wrapped[shift:shift+26]) in kinds:
                yield data[shift:]+data[:shift], "byte_rotate", [source], dict(left_bytes=shift)
            pos = wrapped.find(key, pos+1)

        for width in (512, 256, 128):
            for start in range(0, size, width):
                if any(data[start:start+width]):
                    yield (data[:start]+bytes(width)+data[start+width:], "zero_span",
                           [source], dict(offset=start, length=width))

    # Two complementary tears may have no equal byte at the splice.
    for a, b in permutations(images, 2):
        left, right = images[a], images[b]
        for cut in range(1, len(left)):
            if left[cut-1] != right[cut-1]:
                yield left[:cut]+right[cut:], "torn_join", [a,b], dict(cut=cut)

    for source, data in images.items():
        fixed = bytearray(data)
        for pos, value in enumerate(data):
            for bit in range(8):
                fixed[pos] = value ^ (1 << bit)
                yield bytes(fixed), "single_bit", [source], dict(offset=pos, bit=bit)
            fixed[pos] = value


def _validate_trusted_manifest(trusted, page_size, max_pages, *, image_bytes=None):
    """Validate page evidence before it can influence LOB recovery decisions."""
    if trusted is None:
        return None
    if not isinstance(trusted, dict):
        raise LobError("trusted LOB manifest must be a page mapping")
    if len(trusted) > max_pages:
        raise LobError("trusted LOB manifest exceeds page budget")
    # The read budget limits how many pages can be sampled, independently
    # of their physical positions in a file-backed capture.
    offset_limit = (max_pages * page_size if image_bytes is None else
                    min(image_bytes, UINT32_MAX * page_size) - page_size + 1)
    validated = {}
    for page_no, entry in trusted.items():
        if (not isinstance(page_no, int) or isinstance(page_no, bool)
                or not 1 <= page_no < UINT32_MAX):
            raise LobError("trusted LOB manifest has an invalid page number")
        if not isinstance(entry, dict):
            raise LobError("trusted LOB manifest entry must be an object")
        digest = entry.get("sha256")
        if (not isinstance(digest, str) or len(digest) != 64
                or any(ch not in "0123456789abcdef" for ch in digest)):
            raise LobError("trusted LOB page requires a lowercase SHA-256 digest")
        clean = {"sha256": digest}

        copies = entry.get("copies", [])
        if not isinstance(copies, list) or len(copies) > 8:
            raise LobError("trusted LOB copies must contain at most eight page numbers")
        seen = {page_no}
        checked = []
        for number in copies:
            if (not isinstance(number, int) or isinstance(number, bool)
                    or not 0 <= number < UINT32_MAX or number in seen):
                raise LobError("trusted LOB copies contain an invalid or duplicate page")
            seen.add(number)
            checked.append(number)
        if checked:
            clean["copies"] = checked

        offsets = entry.get("byte_offsets", [])
        if not isinstance(offsets, list) or len(offsets) > 8:
            raise LobError("trusted LOB byte offsets must contain at most eight offsets")
        checked = []
        for offset in offsets:
            if (not isinstance(offset, int) or isinstance(offset, bool)
                    or offset < 0 or offset >= offset_limit):
                raise LobError("trusted LOB byte offset exceeds the capture bounds")
            checked.append(offset)
        if checked:
            clean["byte_offsets"] = checked

        # spans is optional. When present it must describe exactly one page.
        if "spans" in entry:
            spans = entry["spans"]
            if not isinstance(spans, list) or not 1 <= len(spans) <= 32:
                raise LobError("trusted LOB spans must contain 1 to 32 ranges")
            checked = []
            for span in spans:
                if not isinstance(span, (list, tuple)) or len(span) != 3:
                    raise LobError("trusted LOB span must be [page, offset, length]")
                source, offset, length = span
                if (not isinstance(source, int) or isinstance(source, bool)
                        or not 0 <= source < UINT32_MAX
                        or not isinstance(offset, int) or isinstance(offset, bool)
                        or not isinstance(length, int) or isinstance(length, bool)
                        or offset < 0 or length <= 0 or offset + length > page_size):
                    raise LobError("trusted LOB span is outside page bounds")
                checked.append([source, offset, length])
            if sum(span[2] for span in checked) != page_size:
                raise LobError("trusted LOB span coverage mismatch")
            clean["spans"] = checked

        donors = entry.get("xor_pages", [])
        if not isinstance(donors, list) or (donors and not 2 <= len(donors) <= 16):
            raise LobError("trusted LOB XOR repair requires two to sixteen donor pages")
        if donors:
            if (any(not isinstance(number, int) or isinstance(number, bool)
                    or not 1 <= number < UINT32_MAX for number in donors)
                    or len(set(donors)) != len(donors)):
                raise LobError("trusted LOB XOR donors contain invalid or duplicate pages")
            clean["xor_pages"] = list(donors)
        validated[page_no] = clean
    return validated


class _BoundedScanner:
    """Read-only scanner facade enforcing page geometry and a read budget."""
    def __init__(self, scanner, page_size: int, max_pages: int, trace=None, trusted=None,
                 *, leaf_identity=None):
        if (not isinstance(page_size, int) or isinstance(page_size, bool)
                or page_size not in (1024, 2048, 4096, 8192, 16384, 32768, 65536)):
            raise LobError("unsupported page size")
        if (not isinstance(max_pages, int) or isinstance(max_pages, bool)
                or max_pages <= 0):
            raise LobError("max_pages must be a positive integer")
        if trace is not None and not isinstance(trace, list):
            raise LobError("LOB trace must be a list")
        self.leaf_identity = leaf_identity
        # The Page-Zip caller validates its leaf manifest before constructing
        # a reader. Leaf entries also carry a record count and can name page 0.
        image = getattr(scanner, "data", None)
        try:
            image_bytes = memoryview(image).nbytes
        except TypeError:
            image_bytes = None
        self.trusted = (trusted if leaf_identity is not None else
                        _validate_trusted_manifest(trusted, page_size, max_pages,
                                                   image_bytes=image_bytes))
        self.trace = trace
        self._scanner = scanner
        self.page_size = page_size
        self.max_pages = max_pages
        self.read_count = 0
        self._physical_budget = 16 << 20
        self._link_budget = 64 << 20

    def page(self, page_no: int, *, zlob=None) -> bytes:
        if (not isinstance(page_no, int) or isinstance(page_no, bool)
                or page_no < 0 or page_no > UINT32_MAX):
            raise LobError("invalid LOB page number")
        evidence = dict(page=page_no)
        if self.trace is not None:
            self.trace.append(evidence)
        if self.trusted is None:
            raw = self._read(page_no)
        else:
            entry = self.trusted.get(page_no)
            evidence["verified"] = False
            if entry is None:
                raise LobError("unlisted LOB page %d" % page_no)
            images = {}
            evidence["attempts"] = []
            for source in [page_no, *entry.get("copies", [])]:
                attempt = dict(source_page=source)
                evidence["attempts"].append(attempt)
                try:
                    raw = self._read(source)
                except LobError as exc:
                    attempt["error"] = str(exc)
                    if self.read_count > self.max_pages:
                        raise
                    continue
                images[source] = raw
                attempt["sha256"] = hashlib.sha256(raw).hexdigest()
                if attempt["sha256"] == entry["sha256"]:
                    evidence.update(verified=True, source_page=source)
                    break
            else:
                raw = self._reconstruct(entry, images, evidence, zlob=zlob)
                if raw is None:
                    error = _PageDigestMismatch if images else LobError
                    raise error("no matching copy for LOB page %d" % page_no)
        if self.trace is not None:
            evidence.update(sha256=hashlib.sha256(raw).hexdigest(), page_type=_page_type(raw))
        return raw

    def _reconstruct(self, entry, images, evidence, *, zlob=None):
        """Try bounded physical repairs. Only the trusted full-page hash admits bytes."""
        from collections import Counter
        from itertools import product

        def accept(raw, method, sources):
            if len(raw) == self.page_size and hashlib.sha256(raw).hexdigest() == entry["sha256"]:
                evidence.update(verified=True, source_page=None,
                                repair=dict(method=method, sources=sources))
                return True
            return False

        def physical(source):
            if source not in images:
                images[source] = self._read(source)
            return images[source]

        # A carved copy can straddle two physical slots, including a short
        # final slot. Require every requested byte, never pad a truncated tail.
        for offset in entry.get("byte_offsets", []):
            n, start = divmod(offset, self.page_size)
            try:
                raw = self._read(n)[start:]
                if start:
                    raw += self._read(n+1, minimum=start)[:start]
            except LobError as exc:
                if self.read_count > self.max_pages:
                    raise
                evidence.setdefault("offset_errors", []).append(
                    dict(offset=offset, error=str(exc)))
                continue
            if accept(raw, "byte_offsets", [offset]):
                return raw

        # Snapshot replicas only. Parity and slice donors are not replicas.
        replicas = list(images)
        if len(replicas) >= 3:
            voted = bytearray()
            for column in zip(*images.values()):
                value, count = Counter(column).most_common(1)[0]
                if count*2 <= len(replicas):
                    break
                voted.append(value)
            if accept(voted, "vote", replicas):
                return bytes(voted)
        if len(replicas) >= 2:
            choices = []
            combinations = 1
            for pos in range(0, self.page_size, 512):
                sectors = {}
                for source, image in images.items():
                    sectors.setdefault(image[pos:pos+512], source)
                combinations *= len(sectors)
                if combinations > 256:
                    break
                choices.append(list(sectors.items()))
            else:
                for selection in product(*choices):
                    raw = b"".join(data for data, _ in selection)
                    if accept(raw, "sectors", [source for _, source in selection]):
                        return raw
        # Complementary tears inside a single sector. Switch only at
        # equal-byte boundaries and cap the search at 2**8 candidates.
        if len(replicas) == 2:
            left, right = images.values()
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
                    candidate = bytearray(left)
                    patches = []
                    for bit, (start, end) in enumerate(runs):
                        if mask & (1 << bit):
                            candidate[start:end] = right[start:end]
                            patches.append([start, end])
                    if accept(candidate, "runs", replicas):
                        evidence["repair"]["patches_from_second"] = patches
                        return bytes(candidate)
        if len(replicas) == 3:
            a, b, c = (int.from_bytes(data, "big") for data in images.values())
            voted = ((a & b) | (a & c) | (b & c)).to_bytes(self.page_size, "big")
            if accept(voted, "bit_vote", replicas):
                return voted
        for source, data in images.items():
            number = evidence["page"]
            if int.from_bytes(data[4:8], "big") != number:
                fixed = data[:4]+struct.pack(">I", number)+data[8:]
                if accept(fixed, "fil_page", [source]):
                    return fixed
            for shift in range(512, self.page_size, 512):
                if int.from_bytes(data[shift+4:shift+8], "big") != number:
                    continue
                fixed = data[shift:]+data[:shift]
                if accept(fixed, "rotate", [source]):
                    evidence["repair"]["left_bytes"] = shift
                    return fixed
            if zlob is not None:
                for method, fixed in _zlob_link_candidates(data, number, next_pages=self.trusted, **zlob):
                    if self._link_budget < self.page_size:
                        evidence["link_search_limited"] = True
                        break
                    self._link_budget -= self.page_size
                    if fixed != data and accept(fixed, method, [source]):
                        return bytes(fixed)
            if self.leaf_identity is not None:
                from mysqlrec.pagezip import leaf_candidates
                candidates = leaf_candidates(data, entry, *self.leaf_identity)
            else:
                candidates = _zlob_candidates(data, number)
            for method, fixed in candidates:
                if fixed != data and accept(fixed, method, [source]):
                    return bytes(fixed)
        for method, key in (("spans", "spans"), ("xor", "xor_pages")):
            if key not in entry:
                continue
            donors = entry[key]
            try:
                if method == "spans":
                    raw = b"".join(physical(n)[start:start+length] for n,start,length in donors)
                else:
                    value = 0
                    for n in donors:
                        value ^= int.from_bytes(physical(n), "big")
                    raw = value.to_bytes(self.page_size, "big")
            except LobError as exc:
                evidence.setdefault("repair_errors", {})[method] = str(exc)
                if self.read_count > self.max_pages:
                    raise
                continue
            if accept(raw, method, donors):
                return raw
        # Reserve this bounded fallback for pages with trusted digests.
        # Share the extra hashing budget across the reader's page chain.
        if self.leaf_identity is not None:
            from mysqlrec.pagezip import FIL_PAGE_INDEX
            search = _physical_candidates(images, evidence["page"], (FIL_PAGE_INDEX,))
        else:
            search = _physical_candidates(images, evidence["page"])
        for raw, method, sources, detail in search:
            if self._physical_budget < self.page_size:
                evidence["physical_search_limited"] = True
                break
            self._physical_budget -= self.page_size
            if accept(raw, method, sources):
                evidence["repair"].update(detail)
                return raw
        return None

    def _read(self, page_no, minimum=None):
        self.read_count += 1
        if self.read_count > self.max_pages:
            raise LobError("LOB page read budget exceeded")
        try:
            raw = self._scanner.page(page_no)
        except Exception as exc:
            raise LobError("LOB page read failed: %s" % exc) from exc
        if not isinstance(raw, (bytes, bytearray, memoryview)):
            raise LobError("LOB page reader returned non-bytes data")
        required = self.page_size if minimum is None else minimum
        if not required <= len(raw) <= self.page_size:
            raise LobError("short or oversized LOB page: expected %d, got %d" %
                           (self.page_size, len(raw)))
        return bytes(raw)


class PartialZlobError(LobError):
    """Independently decoded chunks and bounded holes in a linked local index."""
    def __init__(self, pieces):
        super().__init__(next(p["gap"] for p in pieces if "gap" in p))
        self.pieces = pieces


def _zlob_index_entries(reader, root, number, space, length):
    """Follow 6-byte FIL addresses in list order, including external pages.

    Keep the root's local slot alignment rule. External nodes are addressed
    by the links themselves, never by scanning for plausible compressed data.
    """
    null = (UINT32_MAX, 0)
    count, = struct.unpack_from(">I", root, 88)
    if not 1 <= count <= min(length, 65536):
        raise LobError("invalid ZLOB index count")
    link = struct.unpack_from(">IH", root, 92)
    last = struct.unpack_from(">IH", root, 98)
    pages = {number: root}
    occupied = {number: set()}
    prev = null
    entries = []
    for _ in range(count):
        pg, off = link
        if pg in (0, UINT32_MAX) or off+66 > len(root)-_FIL_TRAILER_SIZE:
            raise LobError("invalid ZLOB index address")
        if pg == number:
            if off < 136 or (off-136) % 66:
                raise LobError("invalid local ZLOB index link")
        elif off < 39:
            raise LobError("external ZLOB index overlaps page header")
        if pg not in pages:
            page = reader.page(pg)
            if (_page_type(page) != PT_ZLOB_INDEX or page[38] != 0
                    or struct.unpack_from(">I", page, 4)[0] != pg
                    or struct.unpack_from(">I", page, 34)[0] != space):
                raise LobError("external ZLOB index identity mismatch")
            pages[pg] = page
            occupied[pg] = set()
            if reader.trace is not None:
                reader.trace[-1]["role"] = "zlob_index"
        page = pages[pg]
        # A 66-byte interval can conflict only with starts in this window.
        if any(i in occupied[pg] for i in range(off-65, off+66)):
            raise LobError("cyclic or overlapping ZLOB index nodes")
        if struct.unpack_from(">IH", page, off) != prev:
            raise LobError("nonreciprocal ZLOB index link")
        occupied[pg].add(off)
        entries.append(struct.unpack_from(">IHIII", page, off+48))
        prev, link = link, struct.unpack_from(">IH", page, off+6)
    if prev != last or link != null:
        raise LobError("ZLOB index coverage mismatch")
    return entries, max(occupied[number], default=70)+66, set(pages)-{number}


def _indexed_zlob(reader, root, number, space, version, length, decoded_slots=None):
    """Current version only. Linked index, data chains and shared fragment slots."""
    def word(page, off):
        return struct.unpack_from(">I", page, off)[0]

    def check(page, num, kind):
        if (word(page, 4) != num or word(page, 34) != space or
                _page_type(page) != kind or page[38] != 0):
            raise LobError("ZLOB page identity mismatch")

    check(root, number, PT_ZLOB_FIRST)
    if not version or word(root, 40) != version:
        raise LobError("unsupported ZLOB version")
    nodes, payload_start, index_pages = _zlob_index_entries(reader, root, number, space, length)
    payload_end = len(root) - _FIL_TRAILER_SIZE
    entries = []
    for start, frag, size, packed, revision in nodes:
        issue = None
        if not 0 < revision <= version:
            issue = "unsupported ZLOB chunk revision"
        elif not 0 < packed <= 262144:
            issue = "invalid ZLOB compressed length"
        entries.append((start, size, packed, frag, issue))
    # Derive only the hole width, never the contents. Two unknown widths
    # cannot be positioned uniquely from the external reference.
    invalid = [i for i,e in enumerate(entries) if not 0 < e[1] <= 131072]
    if len(invalid) == 1:
        i = invalid[0]
        start, old, packed, frag, _ = entries[i]
        missing = length - sum(e[1] for e in entries) + old
        if not 0 < missing <= 131072:
            raise LobError("invalid ZLOB gap length")
        entries[i] = (start, missing, packed, frag, "inferred ZLOB gap length")
    elif invalid or sum(e[1] for e in entries) != length:
        raise LobError("ZLOB index coverage mismatch")
    visited = {}
    slots = {}
    shared = {}
    unreadable = {}
    rejected_probes = {}

    def decode(start, size, packed, frag, pages, part, prefix):
        # Keep accepted DATA pages available if a sibling authenticates the
        # final FRAG page later. These pages remain owned by this chunk.
        replay = set(prefix)
        needs_slot = frag != 65535
        num = start
        chunks = bytearray()
        root_len = 0
        while num != UINT32_MAX:
            if num in index_pages:
                raise LobError("ZLOB index page reused as payload")
            context = (num, packed-root_len-len(chunks), frag if needs_slot else None)
            if num not in shared and context in rejected_probes:
                pages.append(num)
                raise LobError(rejected_probes[context])
            if num in unreadable:
                pages.append(num)
                raise LobError(unreadable[num])
            if num in visited and visited[num] is not part:
                previous = visited[num]
                previous.pop("data", None)
                previous.pop("sha256", None)
                previous["gap"] = "shared ZLOB chain page"
                pages.append(num)
                raise LobError("shared ZLOB chain page")
            if not num or (num in visited and num not in replay):
                raise LobError("ZLOB chain cycle")
            replay.discard(num)
            visited[num] = part
            pages.append(num)
            if num == number:
                root_len = word(root, 54)
                if not 0 < root_len <= min(packed, payload_end-payload_start):
                    raise LobError("invalid ZLOB first payload size")
                prefix[num] = page = root
            else:
                cached = num in shared
                try:
                    if num in prefix:
                        page = prefix[num]
                    elif cached:
                        page = shared[num]
                    else:
                        page = reader.page(num, zlob=dict(
                            space=space, remaining=context[1], fragment=context[2]))
                except _PageDigestMismatch as exc:
                    # A later fragment can supply a different trusted extent
                    # or slot identity for this physical page.
                    del visited[num]
                    rejected_probes[context] = str(exc)
                    raise
                except LobError as exc:
                    # A failed read cannot establish exclusive DATA ownership.
                    # Keep the original cause for every dependent fragment.
                    unreadable[num] = str(exc)
                    raise
                if _page_type(page) in (PT_ZLOB_FRAG, PT_ZLOB_FRAG_NATIVE):
                    if index_pages and _page_type(page) == PT_ZLOB_INDEX:
                        raise LobError("unexpected ZLOB index in data chain")
                    check(page, num, _page_type(page))
                    # A damaged slot must not poison independent siblings.
                    del visited[num]
                    shared[num] = page
                    if not needs_slot:
                        raise LobError("unexpected ZLOB fragment")
                    if (num, frag) in slots:
                        previous = slots[num, frag]
                        previous.pop("data", None)
                        previous.pop("sha256", None)
                        previous["gap"] = "duplicate ZLOB fragment"
                        raise LobError("duplicate ZLOB fragment")
                    slots[num, frag] = part
                    end = len(page)-10
                    count = struct.unpack_from(">H", page, end)[0]
                    boundary = end - 2*count
                    if frag >= count or boundary < 64:
                        raise LobError("invalid ZLOB fragment directory")
                    pos = struct.unpack_from(">H", page, end-2*(frag+1))[0]
                    if pos < 64 or pos+8 > boundary:
                        raise LobError("invalid ZLOB slot")
                    extent, identity = struct.unpack_from(">HH", page, pos+4)
                    remaining = packed-root_len-len(chunks)
                    if (identity != frag or extent != remaining+8 or remaining <= 0
                            or pos+extent > boundary):
                        raise LobError("ZLOB fragment identity or extent mismatch")
                    # Another live slot must not claim any of these bytes.
                    for other in range(count):
                        if other == frag:
                            continue
                        begin = struct.unpack_from(">H", page, end-2*(other+1))[0]
                        # An address beyond the payload cannot overlap this slot.
                        if not begin or begin >= boundary:
                            continue
                        if begin < 64 or begin+8 > boundary:
                            raise LobError("invalid sibling ZLOB slot")
                        span = struct.unpack_from(">H", page, begin+4)[0]
                        if begin < pos+extent and pos < begin+max(span, 8):
                            raise LobError("overlapping ZLOB slots")
                    chunks.extend(page[pos+8:pos+extent])
                    part.update(fragment_page=num, fragment_offset=pos+8,
                                fragment_length=remaining)
                    if reader.trace is not None:
                        if cached:
                            reader.trace.append(dict(page=num, page_type=_page_type(page),
                                                     cached=True, sha256=hashlib.sha256(page).hexdigest()))
                        reader.trace[-1].update(fragment=frag, offset=pos+8, length=remaining)
                    needs_slot = False
                    break
                check(page, num, PT_ZLOB_DATA)
                n = word(page, 39)
                if not 0 < n <= len(page)-_FIL_TRAILER_SIZE-49:
                    raise LobError("invalid ZLOB data length")
                prefix[num] = page
                chunks.extend(page[49:49+n])
            if root_len + len(chunks) > packed:
                raise LobError("excess ZLOB data")
            num = word(page, 12)
        if needs_slot or root_len + len(chunks) != packed:
            raise LobError("short ZLOB stream")
        # The reserved index/fragment area varies with page size. Accept
        # only one exact zlib stream satisfying both independently stored lengths.
        candidates = [0]
        if root_len:
            candidates = []
            for i in range(payload_start, payload_end-root_len+1):
                cmf = root[i]
                if cmf & 15 != 8 or cmf > 120:
                    continue
                # The header can straddle FIRST and DATA.
                flg = root[i+1] if root_len > 1 else (chunks[0] if chunks else 255)
                if not flg & 32 and (cmf*256 + flg) % 31 == 0:
                    candidates.append(i)
        if len(candidates) > 16:
            raise LobError("too many ZLOB stream candidates")
        matches = []
        for i in candidates:
            dec = zlib.decompressobj()
            try:
                plain = dec.decompress(root[i:i+root_len] + chunks, size+1)
            except zlib.error:
                continue
            if len(plain) == size and dec.eof and not dec.unused_data:
                matches.append(plain)
        if len(matches) != 1:
            raise LobError("missing or ambiguous ZLOB stream")
        return matches[0]

    pieces = []
    deferred = []
    offset = 0
    suspect = {(start, frag) for start, _, _, frag, issue in entries if issue}
    for start, size, packed, frag, issue in entries:
        pages = []
        prefix = {}
        part = dict(offset=offset, length=size, pages=pages, start_page=start,
                    fragment=None if frag == 65535 else frag)
        try:
            if (start, frag) in suspect:
                pages.append(number)
                raise LobError(issue or "conflicting damaged ZLOB index entry")
            data = decode(start, size, packed, frag, pages, part, prefix)
        except _PageDigestMismatch as exc:
            part["gap"] = str(exc)
            if frag != 65535:
                deferred.append((part, start, size, packed, frag, prefix, str(exc)))
        except LobError as exc:
            part["gap"] = str(exc)
        else:
            part["sha256"] = hashlib.sha256(data).hexdigest()
            part["data"] = data
        pieces.append(part)
        offset += size
    # A sibling can authenticate a previously unreadable shared fragment
    # page. Preserve any ownership conflict found after the failed probe.
    for part, start, size, packed, frag, prefix, cause in deferred:
        if part["gap"] != cause or part["pages"][-1] not in shared:
            continue
        part["pages"].clear()
        try:
            data = decode(start, size, packed, frag, part["pages"], part, prefix)
        except LobError as exc:
            part["gap"] = str(exc)
        else:
            part.pop("gap")
            part.update(data=data, sha256=hashlib.sha256(data).hexdigest())
    if any("gap" in p for p in pieces):
        for part in pieces:
            if "data" in part:
                part["hex"] = part.pop("data").hex()
        raise PartialZlobError(pieces)
    if decoded_slots is not None:
        decoded_slots.extend(pieces)
    return b"".join(p["data"] for p in pieces)



def _read_legacy_blob_checked(scanner, first_page: int, real_size: int,
                              page_size: int, space_id: int, *,
                              first_image=None) -> bytes:
    """Read a legacy BLOB chain only when every physical page is attributable.

    Unlike the compatibility reader, this path never truncates an overlong
    chain, accepts a repeated page, or treats an unrelated LOB page as BLOB.
    """
    out = bytearray()
    page = first_page
    seen = set()
    while page != UINT32_MAX:
        if page == 0 or page in seen:
            raise LobError("cyclic or invalid legacy BLOB page chain")
        if len(seen) >= 4096:
            raise LobError("legacy BLOB page read budget exceeded")
        seen.add(page)
        if first_image is not None:
            pg, first_image = first_image, None
        else:
            pg = scanner.page(page)
        if len(pg) != page_size:
            raise LobError("legacy BLOB page is short or oversized")
        if _page_type(pg) != PT_BLOB:
            raise LobError("unexpected page type in legacy BLOB chain")
        if struct.unpack_from(">I", pg, 4)[0] != page:
            raise LobError("legacy BLOB page number mismatch")
        if struct.unpack_from(">I", pg, 34)[0] != space_id:
            raise LobError("legacy BLOB space id mismatch")
        size, nxt = struct.unpack_from(">II", pg, 38)
        if not 0 < size <= page_size - 46 - _FIL_TRAILER_SIZE:
            raise LobError("legacy BLOB payload exceeds page boundary")
        if len(out) + size > real_size:
            raise LobError("legacy BLOB chain exceeds reference length")
        out.extend(pg[46:46 + size])
        if nxt == UINT32_MAX:
            break
        if nxt == page or nxt == 0 or nxt in seen:
            raise LobError("cyclic or invalid legacy BLOB next pointer")
        page = nxt
    if len(out) != real_size:
        raise LobError("incomplete LOB: legacy BLOB expected %d bytes, recovered %d"
                       % (real_size, len(out)))
    return bytes(out)


def read_lob_checked(scanner, ref: bytes, page_size: int = 16384,
                     max_pages: int = 4096,
                     max_lob_bytes: int = 256 * 1024 * 1024, *, zip_space=None, trace=None, trusted=None,
                     decoded_slots=None) -> bytes:
    """Fail-closed LOB read with explicit resource and completeness checks.

    The legacy readers remain available for compatibility. This entry point
    rejects malformed references, unbounded page walks, short page reads and
    output whose length differs from the inline reference. It does not certify
    checksum, transaction visibility, server-version compatibility or LOB
    ownership.
    """
    if (not isinstance(page_size, int) or isinstance(page_size, bool)
            or page_size not in (4096, 8192, 16384, 32768, 65536)
            and not (zip_space is not None and page_size in (1024, 2048))):
        raise LobError("unsupported page size")
    if zip_space is not None and (
            not isinstance(zip_space, int) or isinstance(zip_space, bool)
            or not 0 <= zip_space <= UINT32_MAX):
        raise LobError("invalid ZBLOB tablespace id")
    if (not isinstance(max_pages, int) or isinstance(max_pages, bool)
            or max_pages <= 0):
        raise LobError("max_pages must be a positive integer")
    if (not isinstance(max_lob_bytes, int) or isinstance(max_lob_bytes, bool)
            or max_lob_bytes < 0):
        raise LobError("max_lob_bytes must be a non-negative integer")
    if not isinstance(ref, (bytes, bytearray, memoryview)) or len(ref) != 20:
        raise LobError("LOB reference must be exactly 20 bytes")
    _space, page_no, _hdr, real_size = struct.unpack(">3LQ", bytes(ref))
    if page_no in (0, UINT32_MAX):
        raise LobError("invalid LOB root page")
    if real_size > max_lob_bytes:
        raise LobError("LOB length exceeds configured limit")
    if zip_space is not None:
        if _space != zip_space or not real_size:
            raise LobError("unsupported ZBLOB reference")
        bounded = _BoundedScanner(scanner, page_size, max_pages, trace, trusted)
        root = bounded.page(page_no, zlob=dict(space=_space, version=_hdr,
                                             logical_length=real_size))
        if _page_type(root) == PT_ZLOB_FIRST:
            return _indexed_zlob(bounded, root, page_no, _space, _hdr, real_size, decoded_slots)
        if _hdr not in (12, 38):
            raise LobError("unsupported ZBLOB offset")
        return read_zblob(bounded,
                          page_no, real_size, page_size, expected_space=zip_space, first_image=root)
    if real_size == 0:
        return b""
    bounded = _BoundedScanner(scanner, page_size, max_pages)
    try:
        first = bounded.page(page_no)
        if _page_type(first) == PT_BLOB:
            data = _read_legacy_blob_checked(bounded, page_no, real_size,
                                             page_size, _space, first_image=first)
        elif _page_type(first) == PT_LOB_FIRST:
            data = read_first_blob(bounded, page_no, real_size, page_size, first_image=first)
        elif _page_type(first) in (PT_ZLOB_FIRST, PT_ZBLOB, PT_ZBLOB2):
            data = read_zblob(bounded, page_no, real_size, page_size, first_image=first)
        else:
            raise LobError("unexpected page type in LOB chain")
    except LobError:
        raise
    except Exception as exc:
        raise LobError("LOB decoding failed: %s" % exc) from exc
    if data is None:
        raise LobError("LOB chain is missing or malformed")
    if len(data) != real_size:
        raise LobError("incomplete LOB: expected %d bytes, recovered %d" %
                       (real_size, len(data)))
    return data


__all__ = [
    "LobError", "read_lob", "read_lob_checked", "read_legacy_blob", "read_first_blob",
    "read_zblob",
]

