"""Bounded InnoDB ROW_FORMAT=COMPRESSED (Page-Zip) frame decoder.

This module separates Page-Zip from FIL_PAGE_COMPRESSED. It validates the
physical compressed-page envelope, inflates the zlib record stream, and
reconstructs dense-directory metadata. The record stream still requires the
field descriptor, record bitstream, transaction fields and LOB reconstruction.
"""
from __future__ import annotations

import hashlib
import struct
import zlib
from typing import Optional

FIL_PAGE_INDEX = 0x45BF
FIL_PAGE_TYPE_OFFSET = 24
PAGE_DATA = 94
PAGE_N_HEAP_OFFSET = 42
PAGE_N_RECS_OFFSET = 54
PAGE_HEAP_NO_USER_LOW = 2
PAGE_ZIP_DIR_SLOT_SIZE = 2
PAGE_ZIP_DIR_SLOT_MASK = 0x3FFF
PAGE_ZIP_DIR_SLOT_OWNED = 0x4000
PAGE_ZIP_DIR_SLOT_DEL = 0x8000
PAGE_ZIP_START = 120
PAGE_ZIP_START_MIN = PAGE_ZIP_START + 5


def _decode_field_descriptor(prefix: bytes, *, leaf: bool) -> dict:
    """Decode the compact index-field descriptor emitted as the second zlib block."""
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
    position = 0
    fields = []
    nullable_count = 0
    for _ in range(field_count):
        value = prefix[position]
        position += 1
        large_fixed = bool(value & 0x80)
        if large_fixed:
            value = ((value & 0x7F) << 8) | prefix[position]
            position += 1
        not_null = bool(value & 1)
        if not not_null:
            nullable_count += 1
        if large_fixed:
            field = {"kind": "fixed", "length": value >> 1}
        elif value >= 126:
            field = {"kind": "variable", "max_length": 0x7FFF}
        elif value <= 1:
            field = {"kind": "variable", "max_length": 255}
        else:
            field = {"kind": "fixed", "length": value >> 1}
        field["not_null"] = not_null
        fields.append(field)
    final_value = prefix[position]
    position += 1
    if final_value & 0x80:
        final_value = ((final_value & 0x7F) << 8) | prefix[position]
        position += 1
    if position != len(prefix):
        raise PageZipError("Page-Zip field descriptor has trailing bytes")
    if leaf:
        if final_value and final_value >= field_count:
            raise PageZipError("Page-Zip transaction-id field position is out of range")
        return {"fields": fields, "field_count": field_count,
                "trx_id_column": None if final_value == 0 else final_value,
                "nullable_fields": nullable_count}
    if final_value < nullable_count:
        raise PageZipError("Page-Zip nullable-field count is inconsistent")
    return {"fields": fields, "field_count": field_count,
            "nullable_fields": final_value}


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
    if not decoder.eof:
        raise PageZipError("Page-Zip zlib stream is truncated or exceeds output limit")
    modification_log = decoder.unused_data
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
        "index_id": struct.unpack_from(">Q", raw, 66)[0],
        "heap_records": n_dense,
        "live_records": n_records,
        "dense_directory": slots,
        "physical_record_offsets": physical_order,
        "directory_start": directory_start,
        "record_stream": inflated,
        "record_stream_sha256": hashlib.sha256(inflated).hexdigest(),
        "field_descriptor": field_descriptor,
        "field_descriptor_decoded": field_descriptor is not None,
        "post_stream_bytes": modification_log,
        "modification_log_decoded": False,
        "record_stream_decoded": False,
        "remaining_stage": "field-descriptor, record-bitstream, trx/roll-pointer and external-LOB reconstruction",
    }
