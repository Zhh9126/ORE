"""pgrec.wal: WAL segment parsing -> INSERT/DELETE/UPDATE row extraction.

Fixes vs the PDU.py reference engine:
* XLogLongPageHeaderData on segment page 0 (40 B) handled
* cross-page continuation via XLP_FIRST_IS_CONTRECORD + xlp_rem_len with
  MAXALIGN progression (records spanning pages are joined, not dropped)
* block references decoded per the full BKPBLOCK_* flag protocol
  (SAME_REL / HAS_DATA / HAS_IMAGE / WILL_INIT, fork byte)
* RM_HEAP and RM_HEAP2 payload extraction: xl_heap_header + tuple body ->
  real INSERT/UPDATE SQL; DELETE positions the row for data-page recovery
* FPI (full page images) with hole handling and pglz decompression

Not implemented (honestly): zstd/lz4 FPI compression (hint raised), xl_crc
verification (reference C implementation skips it too; checksums are on-page
anyway for recovery use).
"""
from __future__ import annotations

import bz2
import lzma
import zlib
import hashlib
import re
import os
import struct
from typing import Any, Dict, List, Optional

from pgrec import types as T
from pgrec.pages import BLOCKSZ

# Upstream values from PostgreSQL REL_13_STABLE through REL_17_STABLE,
# src/include/access/xlog_internal.h. Recognizing a header does not certify
# every record type or an end-to-end restore for that database version.
XLOG_PAGE_MAGIC_V = {0xD087,  # retained legacy format
                     0xD106,  # PostgreSQL 13
                     0xD10D,  # PostgreSQL 14
                     0xD110,  # PostgreSQL 15
                     0xD113,  # PostgreSQL 16
                     0xD116,  # PostgreSQL 17
                     0xD118,  # retained field-sample format, vendor unspecified
                     0xD101}  # existing KingBase path; also used by upstream PG12
# 0xD101 alone cannot distinguish KingBase from upstream PostgreSQL 12.
# Do not advertise upstream PG12 heap decoding without explicit engine routing.
XLP_FIRST_IS_CONTRECORD = 0x0001
XLP_LONG_HEADER = 0x0002
XLP_FIRST_IS_OVERWRITE_CONTRECORD = 0x0008

XLR_BLOCK_ID_DATA_SHORT = 255
XLR_BLOCK_ID_DATA_LONG = 254
XLR_BLOCK_ID_ORIGIN = 253

BKPBLOCK_FORK_MASK = 0x0F
BKPBLOCK_HAS_IMAGE = 0x10
BKPBLOCK_HAS_DATA = 0x20
BKPBLOCK_WILL_INIT = 0x40
BKPBLOCK_SAME_REL = 0x80

BKPIMAGE_HAS_HOLE = 0x01
BKPIMAGE_IS_COMPRESSED = 0x02
BKPIMAGE_APPLY = 0x04
BKPIMAGE_PGLZ = 0x04
BKPIMAGE_LZ4 = 0x08
BKPIMAGE_ZSTD = 0x10

RM_XACT_ID = 1
RM_HEAP2_ID = 9          # 5 is TABLESPACE - heap2 is 9 (regression fix)
RM_HEAP_ID = 10

# KingBase V9 renumbers resource managers (sys_waldump --rmgr=list,
# V009R001C001B0030@170 byte-verified 2026-11-07): Heap2=12, Heap=13,
# Btree=14.  The earlier "heap2=14 候选" guess was wrong - 14 is Btree,
# whose records must never run through the heap payload parser.
RM_XACT_ID_KES = 1
RM_HEAP2_ID_KES = 12
RM_HEAP_ID_KES = 13

XLOG_HEAP_INSERT = 0x00
XLOG_HEAP_DELETE = 0x10
XLOG_HEAP_UPDATE = 0x20
XLOG_HEAP_HOT_UPDATE = 0x30
XLOG_HEAP_TRUNCATE = 0x40
XLOG_HEAP2_MULTI_INSERT = 0x00        # within RM_HEAP2
XLOG_HEAP2_LOGICAL_MSG = 0x10

SIZEOF_XLOG_RECORD = 24


def validate_segment_filename(path, timeline, segment_size, first_page_address):
    """Match a PostgreSQL 24-hex WAL filename to its first page header.

    The filename encodes timeline, log-id and segment-id. This check catches
    mislabelled, reordered or cross-timeline archive files before parsing.
    """
    name = os.path.basename(os.fspath(path))
    if len(name) != 24 or any(ch not in "0123456789abcdefABCDEF" for ch in name):
        raise ValueError("WAL segment filename must be 24 hexadecimal characters")
    if (type(timeline) is not int or timeline <= 0 or
            type(segment_size) is not int or segment_size <= 0 or
            (1 << 32) % segment_size):
        raise ValueError("invalid WAL segment identity geometry")
    file_timeline = int(name[:8], 16)
    log_id = int(name[8:16], 16)
    segment_id = int(name[16:24], 16)
    segments_per_log = (1 << 32) // segment_size
    if segment_id >= segments_per_log:
        raise ValueError("WAL filename segment index exceeds segment size")
    expected_address = (log_id * segments_per_log + segment_id) * segment_size
    if file_timeline != timeline:
        raise ValueError("WAL filename timeline does not match page header")
    if first_page_address != expected_address:
        raise ValueError("WAL filename segment address does not match page header")
    return {
        "timeline": file_timeline,
        "log_id": log_id,
        "segment_id": segment_id,
        "segment_size": segment_size,
        "first_page_address": expected_address,
    }


class WalError(Exception):
    pass


ARCHIVE_FORMATS = {".gz": "gzip", ".bz2": "bzip2", ".xz": "xz",
                   ".zlib": "zlib", ".deflate": "deflate", ".lzma": "lzma",
                   ".zst": "zstd"}


def _zstd_chunks(fh, chunk_size):
    try:
        import zstandard as zstd
    except ImportError as exc:
        raise WalError("Zstandard WAL requires zstandard") from exc
    buf = bytearray()
    try:
        decoder = zstd.ZstdDecompressor(max_window_size=128 << 20).decompressobj()
        while not decoder.eof:
            # decompressobj has no output limit. Bound compressed input per
            # call even for a frame consisting entirely of RLE blocks.
            block = fh.read(128)
            if not block:
                raise WalError("truncated Zstandard WAL")
            buf.extend(decoder.decompress(block))
            end = len(buf)//chunk_size*chunk_size
            for i in range(0,end,chunk_size):
                yield bytes(buf[i:i+chunk_size])
            del buf[:end]
        if decoder.unused_data or fh.read(1):
            raise WalError("trailing Zstandard WAL data")
        if buf:
            yield bytes(buf)
    except zstd.ZstdError as exc:
        raise WalError("corrupt Zstandard WAL") from exc


def segment_chunks(fh, path, chunk_size, *, partial_members=False):
    """Read bounded gzip members, or a single stream for other codecs by default."""
    suffix = os.path.splitext(os.fspath(path))[1]
    if suffix == ".zst":
        yield from _zstd_chunks(fh, chunk_size)
        return
    windows = {".gz":31, ".zlib":15, ".deflate":-15}
    zstream = suffix in windows
    if zstream:
        def factory():
            return zlib.decompressobj(windows[suffix])
        decoder = factory()
    elif suffix in (".xz", ".lzma"):
        fmt = lzma.FORMAT_XZ if suffix == ".xz" else lzma.FORMAT_ALONE
        def factory():
            return lzma.LZMADecompressor(format=fmt, memlimit=128 << 20)
        decoder = factory()
    elif suffix == ".bz2":
        factory = bz2.BZ2Decompressor
        decoder = factory()
    else:
        while True:
            data = fh.read(chunk_size)
            if not data:
                return
            yield data
    buf = bytearray()
    pending = b""
    members = 1
    multiple = suffix == ".gz" or (partial_members and suffix in (".xz", ".bz2"))
    while True:
        if decoder.eof:
            if not multiple:
                break
            pending = decoder.unused_data or fh.read(65536)
            if not pending:
                break
            members += 1
            if members > 4096:
                raise WalError("too many compressed WAL members")
            decoder = factory()
        if not pending and (zstream or decoder.needs_input):
            pending = fh.read(65536)
            if not pending:
                raise WalError("truncated compressed WAL")
        try:
            buf.extend(decoder.decompress(pending, chunk_size-len(buf)))
        except (OSError, EOFError, lzma.LZMAError, zlib.error) as exc:
            raise WalError("corrupt compressed WAL") from exc
        pending = decoder.unconsumed_tail if zstream else b""
        if len(buf) == chunk_size:
            yield bytes(buf)
            buf.clear()
    if decoder.unused_data or fh.read(1):
        raise WalError("trailing compressed WAL data")
    if buf:
        yield bytes(buf)


class WalManifestError(WalError):
    def __init__(self, code, index=None):
        self.code = code
        self.index = index
        super().__init__(code if index is None else f"{code} at segment {index}")


class WalRecord:
    __slots__ = ("lsn", "end_lsn", "xid", "rmid", "info", "op", "blocks", "main_data")

    def __init__(self, lsn: int, xid: int, rmid: int, info: int):
        self.lsn = lsn
        self.end_lsn = lsn
        self.xid = xid
        self.rmid = rmid
        self.info = info
        self.op = info & 0xF0
        self.blocks: List[Dict[str, Any]] = []
        self.main_data = b""


class WalReader:
    """Stream WAL records from one segment file (24-char hex name, optional
    .gz or .bz2 for single-member compressed segments)."""

    def __init__(self, path: str):
        self.path = path
        self.records: List[WalRecord] = []
        self.kes = False
        self.stats: Dict[str, int] = {}
        self.fpis: List[Dict[str, Any]] = []
        self.warnings: List[str] = []

    def parse(self) -> Dict[str, int]:
        return self._parse_pages(self._pages([self.path], strict=False))

    def parse_segments(self, paths, *, verify_records=False, verify_filenames=False) -> Dict[str, int]:
        """Parse ordered, complete segments on one timeline.

        Continuations survive file boundaries. Missing pages, mixed clusters,
        timelines and segment sizes raise WalError. No timeline switch or
        transaction-consistent PITR is implied. Input order is caller supplied.
        On failure partial output is discarded.
        """
        try:
            paths = list(paths)
            if not paths:
                raise WalError("at least one WAL segment is required")
            return self._parse_pages(self._pages(paths, strict=True,
                                                  verify_filenames=verify_filenames),
                                     verify_records)
        except (WalError, OSError, TypeError, ValueError):
            self.records.clear()
            self.fpis.clear()
            self.stats.clear()
            self.warnings.clear()
            raise

    def parse_manifest(self, paths, *, system_id, timeline, start, stop,
                       segment_size, sha256):
        """Bind strict WAL parsing to trusted, ordered full-segment evidence."""
        try:
            if (any(type(x) is not int for x in
                    (system_id, timeline, start, stop, segment_size))
                    or not 0 < system_id < 2**64 or not 0 < timeline < 2**32
                    or not 2**20 <= segment_size <= 2**30
                    or segment_size & (segment_size - 1)
                    or not 0 <= start < stop <= 2**64
                    or start % segment_size or stop % segment_size):
                raise WalManifestError("invalid_wal_range")
            count = (stop - start) // segment_size
            if (not isinstance(paths, (list, tuple))
                    or not isinstance(sha256, (list, tuple))
                    or len(paths) != count or len(sha256) != count):
                raise WalManifestError("wal_coverage")
            paths, hashes = tuple(paths), tuple(sha256)
            for i, digest in enumerate(hashes):
                if not isinstance(digest, str) or not re.fullmatch("[0-9a-fA-F]{64}", digest):
                    raise WalManifestError("invalid_wal_digest", i)
            manifest = (system_id, timeline, start, segment_size, hashes)
            pages = self._pages(paths, True, True, manifest)
            return self._parse_pages(pages, verify_records=True)
        except Exception:
            self.records.clear()
            self.fpis.clear()
            self.stats.clear()
            self.warnings.clear()
            self.kes = False
            raise

    def _pages(self, paths, strict, verify_filenames=False, manifest=None):
        identity = None
        expected = None
        for index, path in enumerate(paths):
            if manifest is not None:
                sid, tli, start, size, hashes = manifest
                digest = hashlib.sha256()
            if os.fspath(path).endswith(".lz4"):
                raise WalError("lz4 archive: decompress first (gzip/lz4 tool)")
            with open(path, "rb") as fh:
                count = 0
                segment_size = None
                for page in segment_chunks(fh, path, BLOCKSZ):
                    if len(page) != BLOCKSZ:
                        if strict:
                            raise WalError("truncated WAL page")
                        self.warnings.append("truncated WAL page at end of segment")
                        break
                    if strict:
                        magic, flags, timeline, address = struct.unpack_from("<HHIQ", page)
                        if timeline == 0:
                            raise WalError("invalid zero WAL timeline")
                        if address % BLOCKSZ or address > (1 << 64) - BLOCKSZ:
                            raise WalError("invalid WAL page address")
                        if magic not in XLOG_PAGE_MAGIC_V:
                            raise WalError("invalid WAL page magic")
                        if expected is not None and address != expected:
                            raise WalError("WAL page address discontinuity")
                        if count == 0:
                            if not flags & XLP_LONG_HEADER:
                                raise WalError("segment requires a long WAL header")
                            system_id, segment_size, block_size = struct.unpack_from("<QII", page, 24)
                            if (block_size != BLOCKSZ or segment_size < 1024 * 1024 or
                                    segment_size > 1024 * 1024 * 1024 or
                                    segment_size & (segment_size - 1) or address % segment_size):
                                raise WalError("invalid WAL segment dimensions")
                            if system_id == 0:
                                raise WalError("invalid zero WAL system identifier")
                            if manifest is not None and (
                                    system_id != sid or timeline != tli or
                                    segment_size != size or address != start + index * size):
                                raise WalManifestError("wal_identity_mismatch", index)
                            if verify_filenames:
                                try:
                                    logical = os.fspath(path)
                                    if logical.endswith(tuple(ARCHIVE_FORMATS)):
                                        logical = os.path.splitext(logical)[0]
                                    validate_segment_filename(logical, timeline,
                                                              segment_size, address)
                                except ValueError as exc:
                                    raise WalError(str(exc)) from exc
                            current = (magic, timeline, system_id, segment_size)
                            if identity is not None and identity != current:
                                raise WalError("WAL cluster, timeline or format mismatch")
                            identity = current
                        elif (magic, timeline) != identity[:2] or flags & XLP_LONG_HEADER:
                            raise WalError("WAL page timeline or header mismatch")
                        if count >= segment_size:
                            raise WalError("WAL segment exceeds declared size")
                        expected = address + BLOCKSZ
                    count += BLOCKSZ
                    if manifest is not None:
                        digest.update(page)
                    yield page
                if strict and count == 0:
                    raise WalError("empty WAL segment")
                if strict and count != segment_size:
                    raise WalError("incomplete WAL segment")
                if manifest is not None and digest.hexdigest() != hashes[index].lower():
                    raise WalManifestError("wal_digest_mismatch", index)

    def _parse_pages(self, pages, verify_records=False) -> Dict[str, int]:
        self.records.clear()
        self.fpis.clear()
        self.warnings.clear()
        self.stats.clear()
        self.kes = False
        pending: bytearray = bytearray()
        pending_lsn = 0
        previous_page = None
        previous_record = None

        def finish(raw, lsn, end_lsn):
            nonlocal previous_record
            if verify_records:
                from pgrec.wal_integrity import validate_record
                if self.kes:
                    raise WalError("record verification not validated for Kingbase")
                try:
                    validate_record(raw, lsn, previous_record)
                except ValueError as exc:
                    raise WalError("%s at LSN %X" % (exc, lsn)) from exc
                previous_record = lsn
            rec = self._finish_record(raw, lsn)
            if rec is not None:
                rec.end_lsn = end_lsn
            return rec

        for data in pages:
            page_start = 0
            magic, xlp_info, tli, pageaddr, rem_len = struct.unpack_from(
                "<H H I Q I", data, page_start)
            if magic not in XLOG_PAGE_MAGIC_V:
                if pending:
                    self.warnings.append("WAL continuation interrupted by invalid page")
                pending.clear()
                previous_page = None
                continue
            if magic == 0xD101:
                self.kes = True
            long_hdr = bool(xlp_info & XLP_LONG_HEADER)
            phdr_len = 40 if long_hdr else 24
            pos = page_start + phdr_len
            if previous_page is not None and previous_page != (tli, pageaddr - BLOCKSZ):
                self.warnings.append("WAL page address or timeline discontinuity")
                pending.clear()
            previous_page = (tli, pageaddr)
            continuation = bool(xlp_info & XLP_FIRST_IS_CONTRECORD)
            overwrite = bool(xlp_info & XLP_FIRST_IS_OVERWRITE_CONTRECORD)
            if verify_records and not overwrite:
                if continuation and not pending:
                    raise WalError("orphan WAL continuation at LSN %X" % pageaddr)
                if rem_len and not continuation:
                    raise WalError("unexpected WAL continuation length at LSN %X" % pageaddr)
            if pending and (not continuation or overwrite or
                            rem_len != struct.unpack_from("<I", pending)[0] - len(pending)):
                self.warnings.append("WAL continuation length or flags mismatch")
                pending.clear()
            if continuation and not overwrite:
                if not rem_len:
                    self.warnings.append("invalid zero-length WAL continuation")
                    pending.clear()
                    continue
                rem = min(rem_len, BLOCKSZ - phdr_len)
                if pending:
                    pending += data[pos:pos + rem]
                pos += (rem + 7) & ~7
                if rem < rem_len:
                    continue
                if pending:
                    rec = finish(bytes(pending), pending_lsn, pageaddr + pos - page_start)
                    if rec:
                        self.records.append(rec)
                    pending.clear()
            # NOTE (PG16.2 byte-verified): a record may START with fewer
            # than SizeOfXLogRecord bytes left in the page - its fixed
            # header then continues on the next page (real case: a 64B
            # Btree INSERT_LEAF with 16B left: tot_len+xid+prev in-page,
            # info/rmid/crc+body across the boundary).  The loop must
            # therefore run while the 4-byte tot_len still fits, and let
            # the continuation logic handle the split header - the old
            # "pos + SizeOfXLogRecord <= page end" condition silently
            # orphaned such records and dropped EVERYTHING after them in
            # the segment (numeric rows included).
            while pos + 4 <= page_start + BLOCKSZ:
                tot_len = struct.unpack_from("<I", data, pos)[0]
                if tot_len < SIZEOF_XLOG_RECORD or \
                        tot_len > (16 << 20 if verify_records else BLOCKSZ * 32):
                    if verify_records and tot_len:
                        raise WalError("invalid or unsupported WAL record length %d at LSN %X"
                                       % (tot_len, pageaddr + pos))
                    break                              # padding or best-effort scan
                end = pos + tot_len
                if end > page_start + BLOCKSZ or end > len(data):
                    pending = bytearray(
                        data[pos:min(page_start + BLOCKSZ, len(data))])
                    pending_lsn = pageaddr + (pos - page_start)
                    break                              # continuation
                next_pos = pos + ((tot_len + 7) & ~7)
                rec = finish(data[pos:end], pageaddr + pos - page_start,
                             pageaddr + next_pos - page_start)
                if rec:
                    self.records.append(rec)
                pos = next_pos
        if pending:
            self.warnings.append("WAL record continues beyond available segment")
        if verify_records and (self.warnings or previous_record is None):
            raise WalError("WAL record verification incomplete; inspect warnings")
        return self._summary()

    def _reattach_trailing(self, rec: WalRecord, raw: bytes, pos: int) -> None:
        """Reattach an unmarked trailing section (PG14+/KES heap records
        carry their main data WITHOUT a DATA_SHORT marker, as plain bytes
        behind the last block reference):
        - INSERT (0x00): [tuple tail...][xl_heap_insert {offnum, flags}]
          -> tuple tail goes to the block, last 3 bytes are the main data
        - UPDATE / HOT_UPDATE (0x20 / 0x30 / 0x40): the whole trailing is
          the 14..16-byte xl_heap_(hot_)update main
          {old_xmax u32, old_offnum u16, old_infobits u8, old_flags u8,
           [pad u32], new_offnum u16} (layout verified against pg_waldump
          + pg_walex on a live PG16; PG16 logs HOT_UPDATE as 0x40)
        - DELETE (0x10): 8-byte xl_heap_delete
          {old_xmax u32, offnum u16, infobits u8, flags u8} -> offnum@4
        Without this the tuple continuation is lost and varlena datums
        (numeric etc.) decode truncated (100.50 -> 100.00)."""
        if pos >= len(raw) or raw[pos] in (255, 254, 253):
            return
        trailing = raw[pos:]
        base_op = rec.op & 0x70
        if rec.rmid == RM_HEAP_ID and base_op in (0x20, 0x30, 0x40):
            rec.main_data = trailing
            return
        if len(trailing) > 3 and rec.blocks:
            cont, rec.main_data = trailing[:-3], trailing[-3:]
            blk = rec.blocks[-1]
            if blk.get("has_data"):
                blk["data"] = blk["data"] + cont
            else:
                blk["data"] = cont
                blk["has_data"] = True
        elif rec.main_data in (None, b""):
            rec.main_data = trailing

    def _finish_record(self, raw: bytes, lsn: int) -> Optional[WalRecord]:
        """PG14+/KES record layout (verified byte-exact against a live
        PG16 via pg_waldump + cross-checked with the pg_walex research
        tool): section HEADERS come first (block refs, then main-data
        marker), and the FPI images / block data / main data are PACKED at
        the record tail in block-id order.  The previous single-pass
        "data inline after each ref" model only worked for single-block
        records by alignment luck and silently corrupted multi-block
        records and prefix-compressed UPDATEs.

        FPI hole-length model (任务2 root cause, PG16.2 byte-verified):
        PG15+ DERIVES the hole length at restore time and no longer
        stores the 2-byte field behind ``bimg_info``; PG14- engines still
        store it.  Guessing wrong desyncs the block-ref parse by exactly
        2 bytes: rnode/blkno come out garbage, the FPI and main data are
        lost, and - when the ref carries block data - the packed-tail
        split clips the tuple's LAST 2 bytes, so the trailing varlena
        datum keeps its header (dscale intact) but loses its trailing
        digit bytes: numeric 100.50 -> 100.00, 200.75 -> 200.00.  Offline
        page decode of the same value is unaffected, which makes it look
        like a "RowDecoder typmod/scale" bug while it is pure record
        layout drift.  Both models are therefore tried and the one whose
        header walk + packed tail accounts for EVERY byte of the record
        (exact-fit check) wins."""
        if len(raw) < SIZEOF_XLOG_RECORD:
            self.warnings.append("short record at lsn %d" % lsn)
            return None
        tot_len, xid, prev, info_b, rmid = struct.unpack_from(
            "<I I Q B B", raw, 0)
        # Only HEAP/HEAP2 records carry row tuples - the only thing row
        # recovery consumes.  Feeding other rmgr records (XLOG/XACT/BTREE,
        # e.g. KES info=0xB0 housekeeping records observed on a live V9R3)
        # through the block-ref parser raises "past end" and DROPS the
        # neighbouring heap records' statistics - skip them instead.
        heap_id = RM_HEAP_ID_KES if self.kes else RM_HEAP_ID
        heap2_id = RM_HEAP2_ID_KES if self.kes else RM_HEAP2_ID
        if rmid not in (heap_id, heap2_id):
            rec = WalRecord(lsn, xid, rmid, info_b)
            rec.main_data = raw[SIZEOF_XLOG_RECORD:]
            return rec
        err = ""
        # model arbitration, exact-fit decided (任务2 第三轮+第四轮):
        # the block-ref FIELD ORDER is identical across generations (FPI
        # triplet before rnode, xlogrecord.h standard); what drifts is
        #   "modern" - PG15+/PG16: hole_length field GONE (derived at
        #     restore), bimg_info renumbered (0x02=APPLY, 0x04=COMPRESSED)
        #   "legacy" - PG<=14 / KES V9 (PG12.1 kernel): 2-byte hole_length
        #     stored behind bimg_info of compressed+hole refs, old bits
        #     (0x02=IS_COMPRESSED, 0x04=APPLY)
        # KES V9R1B30 (170 实测 2026-11-07) parses cleanly under legacy
        # semantics - the real blocker was the PAGE SIGNATURE: KES
        # security pages (version 5, shifted header) failed the vanilla
        # pd_special@16 check, so every restored FPI was rejected and the
        # exact-fit fell through ("FPI layout ambiguous" x24 on seg9).
        # _splice_hole now validates the KES signature (30/32-byte header
        # block, special@46/48, version@48/50) and the arbitration closes.
        models = (True, False) if self.kes else (False, True)
        for hole_len_stored in models:
            rec, fpis, exact, e = self._parse_heap_body(raw, lsn,
                                                        hole_len_stored)
            if exact:
                self.fpis.extend(fpis)
                return rec
            if e:
                err = e
        # neither model accounts for the record exactly - keep the first
        # parse (clamped to what the record carries) and flag it honestly
        self.warnings.append("record at lsn %d: %s" % (lsn, err or
                                                       "FPI layout ambiguous"))
        rec, fpis, _, _ = self._parse_heap_body(raw, lsn, models[0])
        self.fpis.extend(fpis)
        return rec

    def _parse_heap_body(self, raw: bytes, lsn: int,
                         hole_len_stored: bool):
        """Parse one heap/heap2 record body under one FPI hole-length
        model (legacy=stored / modern=derived - see _finish_record).
        Returns (WalRecord, fpis, exact_fit, error).  ``exact_fit`` is
        True only when the header walk reached the main-data marker and
        the packed tail (FPIs + block data + main) accounts for every
        byte of the record."""
        tot_len, xid, prev, info_b, rmid = struct.unpack_from(
            "<I I Q B B", raw, 0)
        rec = WalRecord(lsn, xid, rmid, info_b)
        fpis: List[Dict[str, Any]] = []
        pos = SIZEOF_XLOG_RECORD
        last_rnode: Optional[tuple] = None
        refs: List[dict] = []                # header metadata, in order
        main_len = 0
        marker_seen = False
        try:
            while pos < len(raw):
                block_id = raw[pos]
                if block_id == XLR_BLOCK_ID_DATA_SHORT:
                    main_len = raw[pos + 1]
                    marker_seen = True
                    pos += 2
                    break
                elif block_id == XLR_BLOCK_ID_DATA_LONG:
                    main_len = struct.unpack_from("<I", raw, pos + 1)[0]
                    marker_seen = True
                    pos += 5
                    break
                elif block_id == XLR_BLOCK_ID_ORIGIN:
                    pos += 5                 # 4-byte origin id
                elif block_id == 252:
                    pos += 5                 # top-level xid (PG16+)
                elif block_id <= 31:
                    if pos + 2 > len(raw):
                        break
                    flags = raw[pos + 1]
                    fork = flags & BKPBLOCK_FORK_MASK
                    p = pos + 2
                    # NOTE (verified against real PG15/16 WAL bytes): the
                    # data_len field is present on EVERY block reference -
                    # even bare refs (no HAS_DATA/HAS_IMAGE) and image-only
                    # refs.  Reading it conditionally desyncs bare refs by
                    # 2 bytes and loses DELETE records entirely.
                    data_len = struct.unpack_from("<H", raw, p)[0]
                    p += 2
                    has_image = bool(flags & BKPBLOCK_HAS_IMAGE)
                    bimg_len = hole_off = 0
                    bimg_info = 0
                    if has_image:
                        # XLogRecordBlockImageHeader sits between the block
                        # header and the rnode in EVERY generation (the
                        # earlier "KES moves the triplet" reading was a
                        # misparse - sys_waldump -b + the standard layout
                        # agree byte-for-byte)
                        bimg_len, hole_off = struct.unpack_from(
                            "<H H", raw, p)
                        p += 4
                        bimg_info = raw[p]
                        p += 1
                        if hole_len_stored and \
                                bimg_info & BKPIMAGE_IS_COMPRESSED and \
                                bimg_info & BKPIMAGE_HAS_HOLE:
                            p += 2                    # hole_length stored
                    if not flags & BKPBLOCK_SAME_REL:
                        if p + 12 > len(raw):
                            if os.environ.get("ORE_WAL_DEBUG"):
                                print("[wal-debug] past-end @lsn %d raw[:96]=%s"
                                      % (lsn, raw[:96].hex()))
                            raise WalError("block ref past end")
                        rnode = struct.unpack_from("<I I I", raw, p)
                        p += 12
                        last_rnode = rnode
                    else:
                        rnode = last_rnode or (0, 0, 0)
                    blkno = struct.unpack_from("<I", raw, p)[0]
                    p += 4
                    refs.append({"id": block_id, "rnode": rnode,
                                 "blkno": blkno, "fork": fork,
                                 "has_data": bool(flags & BKPBLOCK_HAS_DATA),
                                 "has_image": has_image,
                                 "data_len": data_len,
                                 "bimg_len": bimg_len, "hole_off": hole_off,
                                 "bimg_info": bimg_info})
                    pos = p
                else:
                    # unknown section id: stop the header walk; whatever
                    # remains is handled by the length accounting below
                    break
            # ---- packed tail: FPI images, then block data, then main
            datatotal = sum((r["data_len"] if r["has_data"] else 0) +
                            (r["bimg_len"] if r["has_image"] else 0)
                            for r in refs) + main_len
            exact = marker_seen and pos + datatotal == len(raw)
            if pos + datatotal > len(raw):
                # be tolerant: clamp to what the record actually carries
                datatotal = len(raw) - pos
            cur = pos
            data_by_id: Dict[int, dict] = {}
            for r in refs:                       # images first, id order
                if r["has_image"]:
                    img = raw[cur:cur + r["bimg_len"]]
                    cur += r["bimg_len"]
                    r["fpi_raw"] = img
            for r in refs:                       # then block data
                if r["has_data"]:
                    r["data_raw"] = raw[cur:cur + r["data_len"]]
                    cur += r["data_len"]
            rec.main_data = raw[cur:cur + main_len] if main_len else \
                raw[cur:] if cur < len(raw) else b""
            for r in refs:
                block = {"id": r["id"], "rnode": r["rnode"],
                         "blkno": r["blkno"], "fork": r["fork"],
                         "has_data": r["has_data"],
                         "data": r.get("data_raw", b"")}
                if r["has_image"]:
                    img = r.get("fpi_raw", b"")
                    restored = self._restore_fpi(img, r["bimg_info"],
                                                 r["hole_off"], r["blkno"],
                                                 legacy=hole_len_stored,
                                                 kes=self.kes)
                    block["fpi"] = restored
                    if restored is None:
                        exact = False      # wrong-model parse ruins the FPI
                    fpis.append({"rnode": r["rnode"],
                                 "blkno": r["blkno"],
                                 "fork": r["fork"]})
                data_by_id[r["id"]] = block
            rec.blocks = [data_by_id[k] for k in sorted(data_by_id)]
        except (WalError, struct.error) as e:
            return rec, fpis, False, str(e)
        return rec, fpis, exact, ""

    def _restore_fpi(self, img: bytes, bimg_info: int, hole_off: int,
                     blkno: int, legacy: bool = False,
                     kes: bool = False) -> Optional[bytes]:
        """Splice a full-page image back into a whole block.

        ``legacy``/``kes`` select the engine-generation layout, decided per
        record by the exact-fit check (see _finish_record):

        * legacy (PG <= 14 / vanilla PG12-based): BKPIMAGE_HAS_HOLE=0x01,
          BKPIMAGE_IS_COMPRESSED=0x02, BKPIMAGE_APPLY=0x04, and a
          compressed+hole image stores the 2-byte hole_length behind
          bimg_info (the caller already skipped it in that model).
        * modern (PG15+/PG16, byte-verified on 16.2): 0x02 became
          BKPIMAGE_APPLY, 0x04 became BKPIMAGE_IS_COMPRESSED, the
          hole_length field is GONE (length = BLCKSZ - stored size for
          plain images) and a compressed image is a bare pglz stream (no
          rawsize prefix).
        * kes (KES V9, 170 实测 2026-11-07): legacy bit semantics apply
          (0x02=IS_COMPRESSED, 0x04=APPLY) and the page image is a KES
          security page - a 30/32-byte header block shifts the standard
          header (V9R3 special@46/version@48, V9R1B30 special@48/
          version@50, page version 5); the vanilla pd_special@16 check
          rejected EVERY real KES FPI, which was the actual seg9
          "FPI layout ambiguous" root cause.

        The restored page is validated (pd_special == BLCKSZ and layout
        version 4 - or the KES equivalent) so a wrong model can never leak
        a corrupt page into row recovery - it falls through to the other
        model instead.
        """
        if not img:
            return None
        if legacy or kes:
            is_comp = bool(bimg_info & BKPIMAGE_IS_COMPRESSED)
        else:
            is_comp = bool(bimg_info & 0x04)      # BKPIMAGE_IS_COMPRESSED
            if bimg_info & 0x10:
                self.warnings.append("lz4 FPI on blk %d: not supported"
                                     % blkno)
                return None
            if bimg_info & 0x20:
                self.warnings.append("zstd FPI on blk %d: not supported"
                                     % blkno)
                return None
        try:
            if is_comp:
                # try the rawsize-prefixed form first, then a bare pglz
                # stream (PG15+ stores no prefix); the page validation
                # decides which one is real
                candidates = []
                if legacy or kes:
                    rawsize = struct.unpack_from("<I", img, 0)[0] \
                        if len(img) >= 4 else 0
                    candidates.append(img[4:] if 0 < rawsize <= BLOCKSZ
                                      else img)
                else:
                    if len(img) >= 4:
                        rawsize = struct.unpack_from("<I", img, 0)[0]
                        if 0 < rawsize <= BLOCKSZ:
                            candidates.append(img[4:])
                    candidates.append(img)
                for stream in candidates:
                    plain = T.pglz_decompress(stream, BLOCKSZ)
                    page = self._splice_hole(plain, hole_off, by_header=True)
                    if page is not None:
                        return page
                return None
            # plain (uncompressed) image: the stored bytes are the page
            # with the hole removed, so hole length = BLCKSZ - stored size
            # (the hole may sit anywhere, NOT always the page tail)
            page = self._splice_hole(img, hole_off, by_header=False)
            return page
        except Exception as e:
            self.warnings.append("FPI restore blk %d: %s" % (blkno, e))
            return None

    @staticmethod
    def _splice_hole(frag: bytes, hole_off: int, by_header: bool
                     ) -> Optional[bytes]:
        """Insert the hole back into a hole-less page fragment."""
        if not frag or hole_off < 0 or hole_off > len(frag):
            return None
        if hole_off == 0:
            hole_length = 0
        elif by_header and len(frag) >= 16:
            # hole length from the fragment's own page header
            # (pd_upper - pd_lower), robust across engine generations
            lower = struct.unpack_from("<H", frag, 12)[0]
            upper = struct.unpack_from("<H", frag, 14)[0]
            hole_length = upper - lower
        else:
            hole_length = BLOCKSZ - len(frag)
        if hole_length < 0 or hole_off + hole_length > BLOCKSZ or \
                len(frag) + hole_length != BLOCKSZ:
            return None
        page = frag[:hole_off] + b"\x00" * hole_length + frag[hole_off:]
        # validate: pd_special == BLCKSZ and layout version 4 - or the
        # KES security-page equivalent.  The KES block size is a
        # per-build VARIABLE (30 on V9R3, 32 on V9R1B30, future builds
        # may differ) - use the same generic shift detection as the page
        # parser, never a hardcoded list of observed builds.
        if len(page) == BLOCKSZ and len(page) >= 24:
            special, pv = struct.unpack_from("<H H", page, 16)
            if special == BLOCKSZ and (pv & 0xFF) == 4:
                return page
            from pgrec.pages import detect_kes_shift
            if detect_kes_shift(page):
                return page
        return None

    def _summary(self) -> Dict[str, int]:
        heap_id = RM_HEAP_ID_KES if self.kes else RM_HEAP_ID
        heap2_id = RM_HEAP2_ID_KES if self.kes else RM_HEAP2_ID
        for r in self.records:
            if r.rmid == heap_id:
                key = {0x00: "insert", 0x10: "delete", 0x20: "update",
                       0x30: "heap" if self.kes else "truncate", 0x40: "hot_update",
                       0x50: "truncate" if self.kes else "confirm"}.get(r.op & 0x70, "heap")
            elif r.rmid == heap2_id:
                key = {0x00: "multi_insert"}.get(r.op, "heap2")
            elif r.rmid == RM_XACT_ID:
                key = "xact"
            else:
                key = "rmid_%d" % r.rmid
            self.stats[key] = self.stats.get(key, 0) + 1
        self.stats["records"] = len(self.records)
        return self.stats


# ---------------------------------------------------------------------------
# payload -> rows / SQL
# ---------------------------------------------------------------------------
def _rebuild_tuple(leading: int, chunk: bytes, overflow: bytes = b"") -> Optional[bytes]:
    """Rebuild a full tuple image from WAL-logged data.

    PG logs heap tuples *without* the leading ``leading`` bytes of the
    fixed header, so the image is reconstructed with zeroed xmin/xmax/cid
    (visibility must come from the WAL context, not the image).
    ``leading`` is 18 for RM_HEAP insert/update (PG14+ block data starts
    at t_infomask2, i.e. tuple offset 18) and 12 for heap2 multi_insert
    (logged from t_ctid, offset 12)."""
    img = b"\x00" * leading + chunk + overflow
    if len(img) < 24:
        return None
    hoff = img[22]
    if not (23 <= hoff <= len(img)):
        return None
    infomask2 = struct.unpack_from("<H", img, 18)[0]
    if (infomask2 & 0x07FF) == 0:            # HEAP_NATTS_MASK: no attributes
        return None
    return img


def extract_rows(rec: WalRecord, columns: List,
                 kes: bool = False) -> List[Dict[str, Any]]:
    """Decode RM_HEAP / RM_HEAP2 payloads into row dicts against columns.

    ``kes``: KingBase V9 renumbers resource managers (Heap2=12, Heap=13,
    Btree=14 - sys_waldump --rmgr=list verified on V009R001C001B0030;
    the earlier "heap2=14 候选" guess was wrong) while keeping the record
    payload layout identical - verified against live KES instances.
    """
    from pgrec.recover import RowDecoder
    out = []
    dec = RowDecoder(columns)
    heap_id = RM_HEAP_ID_KES if kes else RM_HEAP_ID
    heap2_id = RM_HEAP2_ID_KES if kes else RM_HEAP2_ID
    if rec.rmid == heap_id:
        # xl_info carries the op in bits 0x70; XLOG_HEAP_INIT_PAGE (0x80) may
        # be ORed on top for the first tuple of a fresh page (regression: a
        # plain INSERT into a new page was missed entirely).  PG16 logs
        # HOT_UPDATE as 0x40 (verified against pg_waldump + pg_walex).
        base_op = rec.op & 0x70
        if base_op in (0x00, 0x20, 0x30, 0x40):   # insert / update / hot update
            blk = next((b for b in rec.blocks if b.get("has_data")), None)
            # block payload (PG14+ packed layout): xl_heap_header
            # {infomask2 u16, infomask u16, hoff u8} + t_bits + tuple body -
            # the complete tuple from offset 18 on.  Rebuild with 18 zeroed
            # leading bytes (xmin/xmax/cid/ctid are unknown; visibility
            # comes from the WAL context).
            payload = blk["data"] if blk else b""
            img = _rebuild_tuple(18, payload) if payload else None
            if img is None:
                # PG15+ omits the new tuple bytes when the record carries a
                # full-page image (taken AFTER the modification) - decode
                # the row straight from the restored image instead
                fpi = next((b.get("fpi") for b in rec.blocks
                            if b.get("fpi")), None)
                if fpi:
                    from pgrec.redo import _values_from_fpi
                    if base_op == 0x00:
                        offnum = struct.unpack_from("<H", rec.main_data, 0)[0] \
                            if rec.main_data and len(rec.main_data) >= 2 else 0
                    else:
                        from pgrec.redo import offnum_hint
                        offnum = offnum_hint(rec.main_data or b"") or 0
                    vals = _values_from_fpi(fpi, columns, offnum)
                    if vals is not None:
                        out.append({"op": "INSERT" if base_op == 0x00
                                    else "UPDATE",
                                    "xid": rec.xid, "lsn": rec.lsn,
                                    "values": vals})
            if img:
                from pgrec.pages import HeapTuple
                try:
                    tup = HeapTuple(img)
                    out.append({"op": "INSERT" if base_op == 0x00
                                else "UPDATE",
                                "xid": rec.xid, "lsn": rec.lsn,
                                "values": dec.decode(tup)})
                except Exception:
                    pass
        elif base_op == 0x10:                     # delete: no tuple body
            blk = next((b for b in rec.blocks if b["fork"] == 0), None)
            out.append({"op": "DELETE", "xid": rec.xid, "lsn": rec.lsn,
                        "blkno": blk["blkno"] if blk else None,
                        "values": None})
    elif rec.rmid == heap2_id and (rec.op & 0x70) == 0x50:  # multi_insert (COPY)
        main = rec.main_data or b""
        if len(main) >= 4:
            # main = flags u8, pad u8, ntuples u16 @2, offsets[] @4; block
            # data (pg_walex-verified): per tuple, 2-byte aligned,
            # [datalen u16][im2 u16][infm u16][hoff u8][body]
            ntuples = struct.unpack_from("<H", main, 2)[0]
            blk = next((b for b in rec.blocks if b.get("id") == 0 and b.get("fork") == 0), None)
            if blk and ntuples and blk.get("has_data"):
                data = blk["data"]
                from pgrec.pages import HeapTuple
                # PG14+/KES: the block payload opens with a 2-byte prefix
                # [0xff][ntuples u8] before the first per-tuple unit
                # (byte-verified on PG16 COPY: ff 04 + 4x{datalen...}).
                # Older layouts start directly at the first datalen.
                ptr = 2 if len(data) > 2 and data[0] == 0xFF else 0
                for i in range(ntuples):
                    ptr = (ptr + 1) & ~1
                    if ptr + 7 > len(data):
                        break
                    datalen = struct.unpack_from("<H", data, ptr)[0]
                    if ptr + 7 + datalen > len(data):
                        break
                    im2, infm = struct.unpack_from("<HH", data, ptr + 2)
                    hoff = data[ptr + 6]
                    body = data[ptr + 7:ptr + 7 + datalen]
                    ptr += 7 + datalen
                    chunk = struct.pack("<HHB", im2, infm, hoff) + body
                    img = _rebuild_tuple(18, chunk)
                    if not img:
                        continue
                    try:
                        tup = HeapTuple(img)
                        out.append({"op": "INSERT", "xid": rec.xid,
                                    "lsn": rec.lsn,
                                    "values": dec.decode(tup)})
                    except Exception:
                        pass
            elif blk and blk.get("fpi") and 0 < ntuples <= (BLOCKSZ - 24) // 4:
                # The page image can include older rows. The WAL record,
                # rather than the image, identifies the inserted slots.
                if rec.op & 0x80:
                    if len(main) != 4:
                        return out
                    offsets = range(1, ntuples+1)
                else:
                    if len(main) != 4 + 2*ntuples:
                        return out
                    offsets = struct.unpack_from("<%dH" % ntuples, main, 4)
                    if not all(offsets) or len(set(offsets)) != ntuples:
                        return out
                from pgrec.redo import _values_from_fpi
                for offnum in offsets:
                    vals = _values_from_fpi(blk["fpi"], columns, offnum)
                    if vals is not None:
                        out.append({"op": "INSERT", "xid": rec.xid, "lsn": rec.lsn,
                                    "blkno": blk["blkno"], "values": vals})
    return out


def find_file_by_rnode(pgdata: str, dboid: int, rnode: tuple) -> Optional[str]:
    spc, rel, fork = rnode
    if spc == 0:
        p = os.path.join(pgdata, "base", str(dboid), str(rel))
    else:
        p = os.path.join(pgdata, str(spc), str(rel))
    return p if os.path.exists(p) else None
