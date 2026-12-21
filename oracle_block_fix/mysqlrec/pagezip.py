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
PAGE_ZIP_START_MIN = 120


class PageZipError(ValueError):
    """Malformed or unsupported InnoDB Page-Zip page."""


def decode_page_zip_frame(raw: bytes, *, logical_page_size: int = 16384,
                          max_output: int | None = None) -> dict:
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
    if len(raw) not in (1024, 2048, 4096, 8192, 16384):
        raise PageZipError("unsupported physical Page-Zip page size")
    if logical_page_size not in (4096, 8192, 16384, 32768, 65536):
        raise PageZipError("unsupported logical InnoDB page size")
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
        value = struct.unpack_from(">H", raw, directory_start + index * 2)[0]
        offset = value & PAGE_ZIP_DIR_SLOT_MASK
        if offset < PAGE_ZIP_START_MIN or offset >= logical_page_size:
            raise PageZipError("dense directory record offset is outside logical page")
        if index < n_records and value & PAGE_ZIP_DIR_SLOT_DEL:
            raise PageZipError("live page-directory entry is marked deleted")
        slots.append({"offset": offset, "owned": bool(value & PAGE_ZIP_DIR_SLOT_OWNED),
                      "deleted": bool(value & PAGE_ZIP_DIR_SLOT_DEL), "raw": value})
    if len({item["offset"] for item in slots}) != len(slots):
        raise PageZipError("dense page directory contains duplicate record offsets")
    ordered_offsets = [item["offset"] for item in slots]
    if ordered_offsets != sorted(ordered_offsets):
        raise PageZipError("dense page directory is not in physical-address order")
    payload = raw[PAGE_DATA:directory_start]
    if not payload or payload[-1] != 0:
        raise PageZipError("Page-Zip modification-log terminator is missing")
    decoder = zlib.decompressobj()
    limit = max_output if max_output is not None else logical_page_size - PAGE_ZIP_START_MIN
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
    if modification_log and modification_log[-1] != 0:
        raise PageZipError("Page-Zip modification log is not terminated")
    if not inflated:
        raise PageZipError("Page-Zip zlib stream contains no record metadata")
    return {
        "format": "innodb-page-zip-v1",
        "physical_page_size": len(raw),
        "logical_page_size": logical_page_size,
        "page_number": struct.unpack_from(">I", raw, 4)[0],
        "index_id": struct.unpack_from(">Q", raw, 66)[0],
        "heap_records": n_dense,
        "live_records": n_records,
        "dense_directory": slots,
        "directory_start": directory_start,
        "record_stream": inflated,
        "record_stream_sha256": hashlib.sha256(inflated).hexdigest(),
        "modification_log": modification_log,
        "record_stream_decoded": False,
        "remaining_stage": "field-descriptor, record-bitstream, trx/roll-pointer and external-LOB reconstruction",
    }
