"""Bounded InnoDB ROW_FORMAT=COMPRESSED (Page-Zip) frame decoder.

This module separates Page-Zip from FIL_PAGE_COMPRESSED. It validates the
physical compressed-page envelope, inflates the zlib record stream, and
reconstructs dense-directory metadata. Clustered leaves support bounded record
updates, free-list clears and packed fixed-width appends.
"""
from __future__ import annotations

import hashlib
import struct
import zlib
from typing import Optional

FIL_PAGE_INDEX = 0x45BF
FIL_PAGE_TYPE_OFFSET = 24
PAGE_DATA = 94
PAGE_N_DIR_SLOTS_OFFSET = 38
PAGE_HEAP_TOP_OFFSET = 40
PAGE_N_HEAP_OFFSET = 42
PAGE_FREE_OFFSET = 44
PAGE_N_RECS_OFFSET = 54
PAGE_LEVEL_OFFSET = 64
PAGE_HEAP_NO_USER_LOW = 2
PAGE_NEW_INFIMUM = 99
PAGE_NEW_SUPREMUM = 112
PAGE_DIR_TRAILER_SIZE = 8
REC_N_NEW_EXTRA_BYTES = 5
REC_HEAP_NO_SHIFT = 3
REC_INFO_DELETED_FLAG = 0x20
PAGE_ZIP_DIR_SLOT_SIZE = 2
PAGE_ZIP_DIR_SLOT_MASK = 0x3FFF
PAGE_ZIP_DIR_SLOT_OWNED = 0x4000
PAGE_ZIP_DIR_SLOT_DEL = 0x8000
PAGE_ZIP_START = 120
PAGE_ZIP_START_MIN = PAGE_ZIP_START + 5


def _decode_field_descriptor(prefix: bytes, *, leaf: bool) -> dict:
    """Decode and strictly validate the native Page-Zip field descriptor."""
    if not isinstance(prefix, (bytes, bytearray, memoryview)):
        raise PageZipError("Page-Zip field descriptor must be bytes-like")
    prefix = bytes(prefix)
    if len(prefix) < 3 or len(prefix) > 4096:
        raise PageZipError("Page-Zip field descriptor length is outside bounds")
    position = 0
    tokens = 0
    while position < len(prefix):
        value = prefix[position]
        position += 1
        tokens += 1
        if value & 0x80:
            if position >= len(prefix):
                raise PageZipError("truncated Page-Zip field descriptor")
            position += 1
    if tokens < 2:
        raise PageZipError("Page-Zip field descriptor has no fields")
    field_count = tokens - 1
    if field_count > 1024:
        raise PageZipError("Page-Zip field descriptor has too many fields")

    def read_token(cursor):
        if cursor >= len(prefix):
            raise PageZipError("truncated Page-Zip field descriptor token")
        value = prefix[cursor]
        cursor += 1
        extended = bool(value & 0x80)
        if extended:
            if cursor >= len(prefix):
                raise PageZipError("truncated Page-Zip extended field descriptor")
            value = ((value & 0x7F) << 8) | prefix[cursor]
            cursor += 1
        return value, cursor, extended

    position = 0
    fields = []
    nullable_count = 0
    for _ in range(field_count):
        value, position, extended = read_token(position)
        not_null = bool(value & 1)
        if not not_null:
            nullable_count += 1
        if extended:
            field = {"kind": "fixed", "length": value >> 1}
        elif value >= 126:
            field = {"kind": "variable", "max_length": 0x7FFF}
        elif value <= 1:
            field = {"kind": "variable", "max_length": 255}
        else:
            field = {"kind": "fixed", "length": value >> 1}
        if field["kind"] == "fixed" and field["length"] <= 0:
            raise PageZipError("Page-Zip fixed field has an invalid length")
        field["not_null"] = not_null
        fields.append(field)

    final_value, position, _ = read_token(position)
    if position != len(prefix):
        raise PageZipError("Page-Zip field descriptor has trailing bytes")
    if leaf:
        if final_value > field_count:
            raise PageZipError("Page-Zip leaf field marker is out of range")
        return {"trx_id_column": final_value or None,
                "fields": fields, "field_count": field_count,
                "field_marker": final_value,
                "nullable_fields": nullable_count}
    if final_value < nullable_count or final_value > field_count:
        raise PageZipError("Page-Zip nullable-field count is inconsistent")
    return {"fields": fields, "field_count": field_count,
            "field_marker": final_value, "nullable_fields": final_value}


def _inflate_field_descriptor_block(payload: bytes, *, logical_page_size: int):
    """Use zlib Z_BLOCK boundaries to isolate native Page-Zip field metadata.

    CPython's zlib.decompressobj does not expose Z_BLOCK. This optional ctypes
    path uses the system zlib ABI; when unavailable, raw stream metadata remains
    available without claiming that the field descriptor was decoded.
    """
    try:
        import ctypes
        import ctypes.util
        library_name = ctypes.util.find_library("z")
        if not library_name:
            return None
        lib = ctypes.CDLL(library_name)
        class ZStream(ctypes.Structure):
            _fields_ = [("next_in", ctypes.POINTER(ctypes.c_ubyte)),
                        ("avail_in", ctypes.c_uint), ("total_in", ctypes.c_ulong),
                        ("next_out", ctypes.POINTER(ctypes.c_ubyte)),
                        ("avail_out", ctypes.c_uint), ("total_out", ctypes.c_ulong),
                        ("msg", ctypes.c_char_p), ("state", ctypes.c_void_p),
                        ("zalloc", ctypes.c_void_p), ("zfree", ctypes.c_void_p),
                        ("opaque", ctypes.c_void_p), ("data_type", ctypes.c_int),
                        ("adler", ctypes.c_ulong), ("reserved", ctypes.c_ulong)]
        lib.zlibVersion.restype = ctypes.c_char_p
        lib.inflateInit2_.argtypes = [ctypes.POINTER(ZStream), ctypes.c_int,
                                      ctypes.c_char_p, ctypes.c_int]
        lib.inflateInit2_.restype = ctypes.c_int
        lib.inflate.argtypes = [ctypes.POINTER(ZStream), ctypes.c_int]
        lib.inflate.restype = ctypes.c_int
        lib.inflateEnd.argtypes = [ctypes.POINTER(ZStream)]
        source = (ctypes.c_ubyte * len(payload)).from_buffer_copy(payload)
        output = (ctypes.c_ubyte * logical_page_size)()
        stream = ZStream()
        stream.next_in = ctypes.cast(source, ctypes.POINTER(ctypes.c_ubyte))
        stream.avail_in = len(payload)
        stream.next_out = ctypes.cast(output, ctypes.POINTER(ctypes.c_ubyte))
        stream.avail_out = logical_page_size
        window_bits = logical_page_size.bit_length() - 1
        initialized = lib.inflateInit2_(ctypes.byref(stream), window_bits,
                                        lib.zlibVersion(), ctypes.sizeof(ZStream))
        if initialized != 0:
            return None
        try:
            first = lib.inflate(ctypes.byref(stream), 5)
            if first != 0 or not (stream.data_type & 128):
                return None
            second = lib.inflate(ctypes.byref(stream), 5)
            if second != 0 or not (stream.data_type & 128):
                return None
            return bytes(output[:stream.total_out])
        finally:
            lib.inflateEnd(ctypes.byref(stream))
    except (AttributeError, OSError, TypeError, ValueError):
        return None

class PageZipError(ValueError):
    """Malformed or unsupported InnoDB Page-Zip page."""


def _cluster_layout(page, offset, floor, descriptor, lengths=None):
    """Read compact NULL flags and reverse length bytes before the header."""
    marker = descriptor["trx_id_column"]
    fields = descriptor["fields"]
    if not marker or marker >= len(fields):
        raise PageZipError("missing clustered transaction field")
    nulls = offset - 6
    pos = nulls - (descriptor["nullable_fields"] + 7) // 8
    if pos + 1 < floor:
        raise PageZipError("overlapping clustered NULL bitmap")
    nullable = 0
    total = 0
    external = []
    for j, field in enumerate(fields):
        if j == marker:
            if field.get("length", 0) < 13 or not field["not_null"]:
                raise PageZipError("invalid transaction field group")
            trx = total
        if not field["not_null"]:
            missing = page[nulls - nullable//8] & (1 << (nullable % 8))
            nullable += 1
            if missing:
                if lengths is not None:
                    lengths.append(None)
                continue
        remote = False
        if field["kind"] == "fixed":
            size = field["length"]
        else:
            if pos < floor:
                raise PageZipError("short clustered length array")
            size = page[pos]
            pos -= 1
            if field["max_length"] > 255 and size & 128:
                remote = bool(size & 64)
                if pos < floor:
                    raise PageZipError("short two-byte field length")
                size = ((size & 63) << 8) | page[pos]
                pos -= 1
        if remote:
            if size < 20 or j <= marker:
                raise PageZipError("invalid external field layout")
            external.append((j, offset + total, offset + total + size - 20))
        if lengths is not None:
            lengths.append(size)
        total += size
    return trx, total, external, pos + 1


def _append_inline(stream, log, offsets, descriptor, heap_top):
    """Expand a packed suffix whose initial images lead the modification log."""
    out = bytearray(stream)
    pos = 0
    first = None
    while pos < len(log):
        code = log[pos]
        pos += 1
        if code & 128:
            if pos == len(log):
                break
            code = ((code & 127) << 8) | log[pos]
            pos += 1
        idx = (code >> 1) - 1
        if first is None:
            first = idx
        if code & 1 or not 0 <= idx < len(offsets):
            break
        start = PAGE_ZIP_START + len(out) + idx*18
        span = offsets[idx] - start - 5
        if not 0 <= span <= 3*descriptor["field_count"] or pos+span >= len(log):
            break
        meta = log[pos:pos+span][::-1]
        _, size, external, base = _cluster_layout(meta + bytes(5), span+5, 0, descriptor)
        if base or external or offsets[idx]+size > heap_top:
            break
        pos += span
        if pos + size-13 >= len(log):
            break
        out.extend(meta)
        out.extend(log[pos:pos+size-13])
        pos += size-13
        if idx+1 == len(offsets):
            if offsets[idx]+size == heap_top:
                return bytes(out), first
            break
        if pos >= len(log):
            break
        nxt = log[pos]
        if nxt & 128 and pos+1 < len(log):
            nxt = ((nxt & 127) << 8) | log[pos+1]
        if nxt != 2*(idx+2):
            break
    raise PageZipError("incomplete variable heap allocation")


def _apply_updates(page, log, offsets, layouts, extras, skips, descriptor,
                   heap_top, free_offsets, existing):
    """Apply heap operations in log order, validating physical capacity."""
    pos = 0
    history, inserted, cleared = [], [], set()
    while pos < len(log):
        code = log[pos]
        pos += 1
        if not code:
            if any(log[pos:]):
                raise PageZipError("non-zero bytes follow modification-log terminator")
            if existing != len(offsets) or not cleared.issubset(free_offsets):
                raise PageZipError("incomplete insertion or cleared live record")
            return history, inserted, sorted(offsets.index(o)+2 for o in cleared)
        if code & 128:
            if pos >= len(log):
                raise PageZipError("truncated modification identifier")
            code = ((code & 127) << 8) | log[pos]
            pos += 1
        index = (code >> 1) - 1
        if not 0 <= index < len(offsets) or index > existing:
            raise PageZipError("invalid or skipped heap number")
        off = offsets[index]
        if code & 1:
            if index == existing or len(skips[off]) != 1 or off in cleared:
                raise PageZipError("unsupported or repeated clear target")
            size = layouts[off][0]
            page[off:off+size] = bytes(size)
            cleared.add(off)
            history.append(index + 2)
            continue
        if index == existing:
            inserted.append(index+2)
            existing += 1
        cleared.discard(off)
        extra = extras[off]
        if log[pos:pos+len(extra)] != extra:
            if len(skips[off]) != 1:
                raise PageZipError("external layout change")
            prev = offsets[index-1] if index else None
            floor = prev + layouts[prev][0] if prev else PAGE_ZIP_START
            target = off - REC_N_NEW_EXTRA_BYTES
            # Metadata is stored in reverse address order in the log.
            span = min(target-floor, len(log)-pos, 3*descriptor["field_count"])
            if span < 0:
                raise PageZipError("overlapping record metadata")
            scratch = bytearray(span+5)
            scratch[:span] = log[pos:pos+span][::-1]
            trx, size, external, first = _cluster_layout(scratch, span+5, 0, descriptor)
            limit = heap_top
            if index+1 < len(offsets):
                nxt = offsets[index+1]
                limit = nxt - REC_N_NEW_EXTRA_BYTES - len(extras[nxt])
            if external or off+size > limit:
                raise PageZipError("unsupported external or overlapping update")
            extra = bytes(scratch[first:span])[::-1]
            page[target-len(extra):target] = extra[::-1]
            extras[off] = extra
            layouts[off] = (size, layouts[off][1])
            skips[off] = [(off+trx, 13)]
        pos += len(extra)
        start = off
        for end, width in skips[off] + [(off + layouts[off][0], 0)]:
            length = end - start
            if length < 0 or pos + length >= len(log):
                raise PageZipError("truncated modification record")
            page[start:end] = log[pos:pos+length]
            pos += length
            start = end + width
        system_at = skips[off][0][0]
        page[system_at:system_at+13] = layouts[off][1]
        history.append(index + 2)
    raise PageZipError("unterminated modification log")


def reconstruct_secondary_leaf_page(raw: bytes, frame: dict, *, index_is_clustered: bool) -> dict:
    """Compatibility entry for both leaf layouts, with bounded clustered updates."""
    raw = bytes(raw)
    if decode_page_zip_frame(raw) != frame:
        raise PageZipError("Page-Zip frame metadata no longer matches input")
    if not isinstance(frame, dict) or frame.get("format") != "innodb-page-zip-v1":
        raise PageZipError("validated Page-Zip frame metadata is required")
    if not frame.get("field_descriptor_decoded"):
        raise PageZipError("system zlib field descriptor decoding is unavailable")
    descriptor = frame.get("field_descriptor") or {}
    if not index_is_clustered and descriptor.get("field_marker") != 0:
        raise PageZipError("unexpected secondary-index field marker")
    if struct.unpack_from(">H", raw, PAGE_LEVEL_OFFSET)[0] != 0:
        raise PageZipError("only index leaf pages are supported by this reconstruction path")
    trailing = frame.get("post_stream_bytes", b"")
    if not isinstance(trailing, bytes):
        raise PageZipError("Page-Zip modification log evidence must be bytes")
    if not trailing:
        raise PageZipError("Page-Zip modification log terminator is missing")
    if not index_is_clustered and any(trailing):
        raise PageZipError("secondary Page-Zip page has non-zero modification-log bytes")
    if len(raw) != frame.get("physical_page_size"):
        raise PageZipError("Page-Zip physical frame size changed after validation")
    if (struct.unpack_from(">I", raw, 4)[0] != frame.get("page_number") or
            struct.unpack_from(">H", raw, FIL_PAGE_TYPE_OFFSET)[0] != FIL_PAGE_INDEX):
        raise PageZipError("Page-Zip frame identity changed after validation")
    n_dense = frame.get("heap_records")
    n_records = frame.get("live_records")
    slots = frame.get("dense_directory")
    if not isinstance(n_dense, int) or not isinstance(n_records, int) or not isinstance(slots, list):
        raise PageZipError("Page-Zip dense directory metadata is incomplete")
    if len(slots) != n_dense or n_records > n_dense:
        raise PageZipError("Page-Zip dense directory counters are inconsistent")
    raw_heap = struct.unpack_from(">H", raw, PAGE_N_HEAP_OFFSET)[0] & 0x7FFF
    raw_records = struct.unpack_from(">H", raw, PAGE_N_RECS_OFFSET)[0]
    if raw_heap - PAGE_HEAP_NO_USER_LOW != n_dense or raw_records != n_records:
        raise PageZipError("Page-Zip heap/record counters changed after validation")
    heap_top = struct.unpack_from(">H", raw, PAGE_HEAP_TOP_OFFSET)[0]
    n_slots = struct.unpack_from(">H", raw, PAGE_N_DIR_SLOTS_OFFSET)[0]
    free_head = struct.unpack_from(">H", raw, PAGE_FREE_OFFSET)[0]
    if heap_top < PAGE_ZIP_START or heap_top > frame["logical_page_size"]:
        raise PageZipError("Page-Zip PAGE_HEAP_TOP is outside logical page")
    physical_offsets = frame.get("physical_record_offsets", [])
    if len(physical_offsets) != n_dense or physical_offsets != sorted(physical_offsets):
        raise PageZipError("Page-Zip physical record offset order is invalid")
    expected_stream_length = heap_top - PAGE_ZIP_START - n_dense * REC_N_NEW_EXTRA_BYTES
    if index_is_clustered:
        if len(trailing) < 1 + 13*n_dense:
            raise PageZipError("transaction trailer overlaps stream")
        if not raw[PAGE_N_HEAP_OFFSET] & 128:
            raise PageZipError("compact page required")
        expected_stream_length -= 13*n_dense
    descriptor_length = frame.get("field_descriptor_length")
    if not isinstance(descriptor_length, int) or descriptor_length < 0:
        raise PageZipError("Page-Zip field descriptor boundary is unavailable")
    inflated = frame.get("record_stream", b"")
    record_stream = inflated[descriptor_length:]
    gap = expected_stream_length - len(record_stream)
    existing = n_dense
    if (gap > 0 and index_is_clustered and trailing[0]
            and all(f["kind"] == "fixed" and f["not_null"] for f in descriptor["fields"])):
        # A packed fixed-width suffix may exist only in the modification log.
        width = sum(f["length"] for f in descriptor["fields"])
        stride = width - 13
        if (stride <= 0 or gap % stride or gap > n_dense * stride
                or heap_top != PAGE_ZIP_START + n_dense*(width+5)
                or any(off != PAGE_ZIP_START_MIN + j*(width+5)
                       for j, off in enumerate(physical_offsets))):
            raise PageZipError("ambiguous newly allocated heap records")
        existing -= gap // stride
        record_stream += bytes(gap)
        gap = 0
    if gap > 0 and index_is_clustered and trailing[0]:
        # The bounded clustered layout parser handles native two-byte
        # variable-length encoding. A gap can also be entirely due to
        # existing external references stored after the modification log.
        try:
            appended, first_new = _append_inline(
                record_stream, trailing[:len(trailing)-13*n_dense], physical_offsets,
                descriptor, heap_top)
        except PageZipError:
            if gap % 20 or len(trailing) <= gap + 13*n_dense:
                raise
            # The reconstruction below must account for every byte in
            # the gap as a reference in a valid clustered record.
        else:
            if len(appended) != expected_stream_length:
                raise PageZipError("variable insertion geometry mismatch")
            record_stream, existing, gap = appended, first_new, 0
    if gap < 0 or (gap and not index_is_clustered) or gap % 20:
        raise PageZipError("invalid external reference geometry")
    if gap and len(trailing) <= gap + 13*n_dense:
        raise PageZipError("external references overlap stream")
    page_size = frame["logical_page_size"]
    page = bytearray(page_size)
    page[:PAGE_DATA] = raw[:PAGE_DATA]
    page[PAGE_NEW_INFIMUM - REC_N_NEW_EXTRA_BYTES:PAGE_NEW_INFIMUM] = bytes((1, 0, 2, 0, 0))
    page[PAGE_NEW_INFIMUM:PAGE_NEW_INFIMUM + 8] = bytes((0x69, 0x6E, 0x66, 0x69, 0x6D, 0x75, 0x6D, 0))
    page[PAGE_NEW_SUPREMUM - REC_N_NEW_EXTRA_BYTES + 1:
         PAGE_NEW_SUPREMUM - REC_N_NEW_EXTRA_BYTES + 1 + 12] = bytes(
             (0, 0x0B, 0, 0, 0x73, 0x75, 0x70, 0x72, 0x65, 0x6D, 0x75, 0x6D))
    cursor = 0
    current_out = PAGE_ZIP_START
    heap_status = PAGE_HEAP_NO_USER_LOW << REC_HEAP_NO_SHIFT
    layouts = {}
    skips, extras, refs = {}, {}, {}
    free_offsets = {s["offset"] for s in slots[n_records:]}
    trailer = frame["directory_start"] - 13*n_dense
    remaining = gap
    floor = current_out
    if heap_top > page_size - PAGE_DIR_TRAILER_SIZE - n_slots*2:
        raise PageZipError("heap overlaps sparse directory")
    for ordinal, offset in enumerate(physical_offsets):
        target = offset - REC_N_NEW_EXTRA_BYTES
        if (offset < PAGE_ZIP_START_MIN or offset > heap_top or
                target < current_out or target > heap_top):
            raise PageZipError("Page-Zip record offset overlaps or exceeds heap top")
        length = target - current_out
        if cursor + length > len(record_stream):
            raise PageZipError("short record stream")
        page[current_out:target] = record_stream[cursor:cursor + length]
        cursor += length
        page[target] = 0
        struct.pack_into(">H", page, offset - 4, heap_status)
        heap_status += 1 << REC_HEAP_NO_SHIFT
        current_out = offset
        if index_is_clustered:
            trx, total, external, first = _cluster_layout(page, offset, floor, descriptor)
            extras[offset] = bytes(page[first:target])[::-1]
            skips[offset] = [(offset + trx, 13)]
            refs[offset] = []
            floor = offset + total
            if floor > heap_top or cursor + trx > len(record_stream):
                raise PageZipError("clustered record exceeds heap")
            page[offset:offset+trx] = record_stream[cursor:cursor+trx]
            cursor += trx
            stop = frame["directory_start"] - ordinal*13
            system = raw[stop-13:stop]
            page[offset+trx:offset+trx+13] = system
            layouts[offset] = (total, system)
            current_out += trx + 13
            for field, start, pointer in external:
                length = pointer - current_out
                if (offset in free_offsets or remaining < 20 or length < 0
                        or cursor + length > len(record_stream)):
                    raise PageZipError("unsupported or incomplete external field")
                page[current_out:pointer] = record_stream[cursor:cursor+length]
                cursor += length
                trailer -= 20
                remaining -= 20
                page[pointer:pointer+20] = raw[trailer:trailer+20]
                skips[offset].append((pointer, 20))
                refs[offset].append((field, start, pointer))
                current_out = pointer + 20
    if remaining:
        raise PageZipError("unmatched external reference bytes")
    tail_length = heap_top - current_out
    if cursor + tail_length != len(record_stream):
        raise PageZipError("invalid heap tail")
    page[current_out:heap_top] = record_stream[cursor:cursor + tail_length]
    cursor += tail_length
    if cursor != len(record_stream):
        raise PageZipError("Page-Zip record stream was not consumed exactly")
    history, inserted, cleared = [], [], []
    if index_is_clustered:
        log = trailing[:len(trailing)-13*n_dense-gap]
        history, inserted, cleared = _apply_updates(
            page, log, physical_offsets, layouts, extras, skips, descriptor,
            heap_top, free_offsets, existing)
    live_slots = slots[:n_records]
    free_slots = slots[n_records:]
    if bool(free_slots) != bool(free_head):
        raise PageZipError("Page-Zip free-list head and dense directory disagree")
    if free_slots and free_head != free_slots[0]["offset"]:
        raise PageZipError("Page-Zip free-list head does not match first free slot")
    current_record = PAGE_NEW_INFIMUM
    owned_count = 0
    owned_count_in_group = 1
    info_bits = 0
    for slot in live_slots:
        if slot["deleted"]:
            info_bits |= REC_INFO_DELETED_FLAG
        if slot["owned"]:
            info_bits |= owned_count_in_group
            owned_count_in_group = 1
            owned_count += 1
        else:
            owned_count_in_group += 1
        struct.pack_into(">H", page, current_record - 2, slot["offset"])
        page[slot["offset"] - REC_N_NEW_EXTRA_BYTES] = info_bits
        info_bits = 0
        current_record = slot["offset"]
    struct.pack_into(">H", page, current_record - 2, PAGE_NEW_SUPREMUM)
    page[PAGE_NEW_SUPREMUM - REC_N_NEW_EXTRA_BYTES] = owned_count_in_group
    for index, slot in enumerate(free_slots):
        offset = slot["offset"]
        page[offset - REC_N_NEW_EXTRA_BYTES] = 0
        next_offset = free_slots[index + 1]["offset"] if index + 1 < len(free_slots) else 0
        struct.pack_into(">H", page, offset - 2, next_offset)
    expected_slots = owned_count + 2
    if n_slots != expected_slots:
        raise PageZipError("Page-Zip sparse directory slot count does not match owned records")
    slot_position = page_size - PAGE_DIR_TRAILER_SIZE - 2
    struct.pack_into(">H", page, slot_position, PAGE_NEW_INFIMUM)
    slot_position -= 2
    for slot in live_slots:
        if slot["owned"]:
            struct.pack_into(">H", page, slot_position, slot["offset"])
            slot_position -= 2
    struct.pack_into(">H", page, slot_position, PAGE_NEW_SUPREMUM)
    expected_last_slot = page_size - PAGE_DIR_TRAILER_SIZE - n_slots * 2
    if slot_position != expected_last_slot:
        raise PageZipError("Page-Zip sparse directory bounds are inconsistent")
    page[page_size - PAGE_DIR_TRAILER_SIZE:page_size] = bytes(PAGE_DIR_TRAILER_SIZE)
    if index_is_clustered:
        # COMPACT links are relative, including backward links in key order.
        for start, group, last in ((PAGE_NEW_INFIMUM, live_slots, PAGE_NEW_SUPREMUM),
                                   (None, free_slots, None)):
            prev = start
            for item in group:
                off = item["offset"]
                if prev is not None:
                    struct.pack_into(">H", page, prev-2, (off-prev) & 0xffff)
                prev = off
            if prev is not None:
                struct.pack_into(">H", page, prev-2, 0 if last is None else (last-prev) & 0xffff)
    records = []
    for slot in live_slots:
        offset = slot["offset"]
        following = [item for item in physical_offsets if item > offset]
        end = following[0] - REC_N_NEW_EXTRA_BYTES if following else heap_top
        if index_is_clustered:
            length, system = layouts[offset]
            end = offset + length
        if end < offset:
            raise PageZipError("Page-Zip record body has negative length")
        record_raw = bytes(page[offset:end])
        records.append({"offset": offset, "deleted": slot["deleted"],
                        "owned": slot["owned"], "raw": record_raw,
                        "sha256": hashlib.sha256(record_raw).hexdigest()})
        if index_is_clustered:
            records[-1]["external"] = [
                dict(field_group=j, prefix=bytes(page[start:ptr]), ref=bytes(page[ptr:ptr+20]))
                for j, start, ptr in refs[offset]]
            lengths = []
            _cluster_layout(page, offset, offset-5-len(extras[offset]), descriptor, lengths)
            records[-1]["group_lengths"] = lengths
            records[-1].update(trx_id=int.from_bytes(system[:6], "big"), roll_ptr=system[6:])
    return {"format": ("innodb-page-zip-clustered-leaf-v1" if index_is_clustered
                       else "innodb-page-zip-secondary-leaf-v1"),
            "verified": True, "page": bytes(page),
            "record_count": len(records), "records": records,
            "record_bodies_reconstructed": True, "sql_rows_decoded": False,
            "modification_log_replayed": bool(index_is_clustered),
            "modification_log_terminated": bool(index_is_clustered),
            "modification_log_operation_count": len(history),
            "updated_heap_numbers": history,
            "inserted_heap_numbers": inserted, "cleared_heap_numbers": cleared}


def decode_page_zip_frame(raw: bytes, *, logical_page_size: int = 16384,
                          max_output: Optional[int] = None) -> dict:
    """Inflate the Page-Zip zlib stream and validate its dense page directory.

    raw is one physical compressed page (KEY_BLOCK_SIZE bytes), not a
    transparent FIL_PAGE_COMPRESSED page. The returned record_stream is the
    zlib output after the fixed page header; it still contains the InnoDB
    field descriptor and compressed record stream.
    """
    if not isinstance(raw, (bytes, bytearray, memoryview)):
        raise PageZipError("Page-Zip input must be bytes-like")
    raw = bytes(raw)
    if len(raw) < PAGE_DATA + 8 or len(raw) & (len(raw) - 1):
        raise PageZipError("physical Page-Zip page size must be a power of two")
    if len(raw) not in (1024, 2048, 4096, 8192):
        raise PageZipError("unsupported physical Page-Zip key-block size")
    if logical_page_size != 16384:
        raise PageZipError("ROW_FORMAT=COMPRESSED Page-Zip currently requires a 16KB logical page")
    if len(raw) >= logical_page_size:
        raise PageZipError("physical compressed page must be smaller than logical page")
    if struct.unpack_from(">H", raw, FIL_PAGE_TYPE_OFFSET)[0] != FIL_PAGE_INDEX:
        raise PageZipError("Page-Zip frame is not an InnoDB INDEX page")
    heap_word = struct.unpack_from(">H", raw, PAGE_N_HEAP_OFFSET)[0]
    n_heap = heap_word & 0x7FFF
    n_records = struct.unpack_from(">H", raw, PAGE_N_RECS_OFFSET)[0]
    if n_heap < PAGE_HEAP_NO_USER_LOW or n_records > n_heap - PAGE_HEAP_NO_USER_LOW:
        raise PageZipError("invalid PAGE_N_HEAP / PAGE_N_RECS counters")
    n_dense = n_heap - PAGE_HEAP_NO_USER_LOW
    directory_bytes = n_dense * PAGE_ZIP_DIR_SLOT_SIZE
    if directory_bytes >= len(raw) - PAGE_DATA:
        raise PageZipError("dense page directory overlaps Page-Zip header")
    directory_start = len(raw) - directory_bytes
    slots = []
    for index in range(n_dense):
        value = struct.unpack_from(">H", raw, len(raw) - (index + 1) * PAGE_ZIP_DIR_SLOT_SIZE)[0]
        offset = value & PAGE_ZIP_DIR_SLOT_MASK
        if offset < PAGE_ZIP_START_MIN or offset >= logical_page_size:
            raise PageZipError("dense directory record offset is outside logical page")
        if index >= n_records and value & ~PAGE_ZIP_DIR_SLOT_MASK:
            raise PageZipError("free-list dense-directory entry contains unsupported flags")
        slots.append({"offset": offset, "owned": bool(value & PAGE_ZIP_DIR_SLOT_OWNED),
                      "deleted": bool(value & PAGE_ZIP_DIR_SLOT_DEL), "raw": value})
    if len({item["offset"] for item in slots}) != len(slots):
        raise PageZipError("dense page directory contains duplicate record offsets")
    physical_order = sorted(item["offset"] for item in slots)
    payload = raw[PAGE_DATA:directory_start]
    if not payload:
        raise PageZipError("Page-Zip compressed payload is empty")
    decoder = zlib.decompressobj(wbits=logical_page_size.bit_length() - 1)
    limit = max_output if max_output is not None else logical_page_size - PAGE_ZIP_START
    if isinstance(limit, bool) or not isinstance(limit, int) or limit <= 0 or limit > logical_page_size:
        raise PageZipError("invalid Page-Zip decompression output limit")
    try:
        inflated = decoder.decompress(payload, limit + 1)
    except zlib.error as exc:
        raise PageZipError("Page-Zip zlib stream is corrupt: %s" % exc) from exc
    if len(inflated) > limit:
        raise PageZipError("Page-Zip decompressed stream exceeds configured output limit")
    if not decoder.eof or decoder.unconsumed_tail:
        raise PageZipError("Page-Zip zlib stream is truncated or exceeds output limit")
    modification_log = decoder.unused_data
    if len(modification_log) > logical_page_size:
        raise PageZipError("Page-Zip modification log exceeds logical page bounds")
    if not inflated:
        raise PageZipError("Page-Zip zlib stream contains no record metadata")
    field_prefix = _inflate_field_descriptor_block(
        payload, logical_page_size=logical_page_size)
    field_descriptor = (_decode_field_descriptor(
        field_prefix, leaf=struct.unpack_from(">H", raw, 64)[0] == 0)
        if field_prefix is not None else None)
    return {
        "format": "innodb-page-zip-v1",
        "physical_page_size": len(raw),
        "logical_page_size": logical_page_size,
        "page_number": struct.unpack_from(">I", raw, 4)[0],
        "page_level": struct.unpack_from(">H", raw, PAGE_LEVEL_OFFSET)[0],
        "index_id": struct.unpack_from(">Q", raw, 66)[0],
        "heap_records": n_dense,
        "live_records": n_records,
        "dense_directory": slots,
        "physical_record_offsets": physical_order,
        "directory_start": directory_start,
        "record_stream": inflated,
        "record_stream_sha256": hashlib.sha256(inflated).hexdigest(),
        "field_descriptor": field_descriptor,
        "field_descriptor_length": len(field_prefix) if field_prefix is not None else None,
        "field_descriptor_decoded": field_descriptor is not None,
        "post_stream_bytes": modification_log,
        "modification_log_decoded": False,
        "record_stream_decoded": False,
        "remaining_stage": "leaf reconstruction and optional ZBLOB resolution via view_page_zip_records",
    }


def leaf_candidates(raw, entry, space_id, index_id):
    """Propose repairs for the scanner's mandatory full-page digest check."""
    fixed = bytearray(raw)
    struct.pack_into(">I", fixed, 4, entry["page"])
    struct.pack_into(">H", fixed, FIL_PAGE_TYPE_OFFSET, FIL_PAGE_INDEX)
    struct.pack_into(">I", fixed, 34, space_id)
    struct.pack_into(">HQ", fixed, PAGE_LEVEL_OFFSET, 0, index_id)
    yield "leaf_identity", fixed

    # Active slots precede free slots in dense-directory order. Only infer
    # the heap size from live rows when no free-list head survives.
    count = entry["records"]
    if 2 * count < len(raw) - PAGE_DATA:
        owned = sum(bool(struct.unpack_from(">H", raw, -2*i)[0] & PAGE_ZIP_DIR_SLOT_OWNED)
                    for i in range(1, count+1))
        fixed = bytearray(raw)
        struct.pack_into(">H", fixed, PAGE_N_DIR_SLOTS_OFFSET, 2+owned)
        struct.pack_into(">H", fixed, PAGE_N_RECS_OFFSET, count)
        yield "leaf_directory", bytes(fixed)
        if not struct.unpack_from(">H", raw, PAGE_FREE_OFFSET)[0]:
            struct.pack_into(">H", fixed, PAGE_N_HEAP_OFFSET,
                             0x8000 | (count + PAGE_HEAP_NO_USER_LOW))
            yield "leaf_directory", fixed

    yield "leaf_dword", b"".join(raw[i:i+4][::-1] for i in range(0, len(raw), 4))

    # Find the exact end of raw DEFLATE without consuming the modification
    # log or relying on an intact RFC1950 wrapper.
    decoder = zlib.decompressobj(-15)
    try:
        plain = decoder.decompress(raw[PAGE_DATA+2:], 65537)
    except zlib.error:
        return
    if not decoder.eof or len(plain) > 65536 or len(decoder.unused_data) < 4:
        return
    end = len(raw) - len(decoder.unused_data)
    fixed = bytearray(raw)
    struct.pack_into(">I", fixed, end, zlib.adler32(plain))
    yield "leaf_adler", bytes(fixed)
    # RFC1950, no preset dictionary. Also recover a lost trailer together
    # with the header. Never recompress or change the record stream.
    for window in range(8):
        for level in range(4):
            header = (window << 12) | 0x800 | (level << 6)
            struct.pack_into(">H", fixed, PAGE_DATA, header + (-header % 31))
            yield "leaf_wrapper", bytes(fixed)
