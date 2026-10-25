"""Content carving: recover deleted files from an ext4 image *by content*.

Why this module exists
----------------------
``ext4_undelete`` rebuilds files from their inode block map.  That works only
while the inode survives.  A real ``rm`` on a mounted ext4 makes the kernel
evict the inode: on disk the inode is truncated (``i_size = 0``, ``i_block``
cleared) and the data blocks are only *marked free* - the bytes are still
there, but nothing points at them any more.

Carving is the answer: scan the raw device for file signatures and rebuild the
files from the bytes themselves, without any metadata.

How accuracy is kept high
-------------------------
1. **Block-bitmap guidance.**  When the source is an ext4 filesystem we read
   the real block bitmaps and only search *free* blocks.  Live files are
   skipped entirely, and a free/used transition is a hard boundary for a carved
   run - which removes the vast majority of false positives.
2. **Structural size, not guessing.**  Where a format records its own length we
   use it (SQLite page count, ZIP end-of-central-directory, 7z next-header,
   Oracle ``kccfhfsz``, ELF section/segment tables, gzip stream end).  Only
   formats without any length information fall back to footer / free-run
   detection.
3. **Validation + confidence.**  Every candidate is validated by a
   format-specific check and gets a 0..1 confidence so callers can rank or
   filter results.

Typical use::

    from linux_recovery.carve import carve
    res = carve("/mnt/evidence/disk.img", "/mnt/evidence/out")

Dependency-free (stdlib only) and strictly read-only on the source.
"""
from __future__ import annotations

import bz2
import hashlib
import os
import struct
import zlib
from dataclasses import dataclass
from pathlib import Path
from typing import (BinaryIO, Callable, Dict, Iterator, List, Optional,
                    Sequence, Tuple)

READ_CHUNK = 1 << 20          # scanning window
COPY_CHUNK = 1 << 20          # output write buffer
_MAX_MAGIC = 8                # longest signature -> window overlap
DEFAULT_MAX_SIZE = 256 << 20  # upper bound for footer / run scanning
MAX_CHAIN_BLOCKS = 1 << 16    # cap on block-by-block reassembly work

# kcbh.frmt -> block size (real 11.2.0.4 8K datafile uses 0xA2)
FRMT_BLOCK_SIZE = {0x62: 2048, 0x82: 4096, 0xA2: 8192,
                   0xC2: 16384, 0xE2: 32768}


# ---------------------------------------------------------------------------
# byte helpers
# ---------------------------------------------------------------------------
def _find_after(fh: BinaryIO, off: int, needle: bytes, limit: int,
                last: bool = False) -> Optional[int]:
    """Find ``needle`` at/after absolute ``off``; return end offset *relative*
    to ``off`` (i.e. the carved size), or None.  ``last=True`` keeps the final
    match inside ``limit`` (ZIP EOCD / PDF incremental updates)."""
    fh.seek(off)
    tail = b""
    base = 0
    best = None
    while base < limit:
        buf = fh.read(READ_CHUNK)
        if not buf:
            break
        data = tail + buf
        pos = 0
        while True:
            p = data.find(needle, pos)
            if p < 0:
                break
            end = base - len(tail) + p + len(needle)
            if not last:
                return end
            best = end
            pos = p + 1
        base += len(buf)
        tail = data[-(len(needle) - 1):] if len(needle) > 1 else b""
    return best


def _read_at(fh: BinaryIO, off: int, n: int) -> bytes:
    try:
        fh.seek(off)
        return fh.read(n)
    except OSError:
        return b""


# ---------------------------------------------------------------------------
# size detectors ("sizers")
# ---------------------------------------------------------------------------
def _size_zip(fh: BinaryIO, off: int) -> Optional[int]:
    rel = _find_after(fh, off, b"PK\x05\x06", DEFAULT_MAX_SIZE, last=True)
    if rel is None or rel < 22:
        return None
    raw = _read_at(fh, off + rel + 16, 2)     # EOCD: comment length @ +20
    if len(raw) < 2:
        return None
    # rel is the end of the "PK\x05\x06" signature; the EOCD record is 22 bytes
    return rel + 18 + struct.unpack("<H", raw)[0]


_DECOMP_CHUNK = 1 << 20     # decompressed bytes materialised per call
_DECOMP_TOTAL = 1 << 30     # cap on total output we are willing to walk past


def _bounded_decompress_gzip(d: "zlib._Decompress", buf: bytes) -> bool:
    """Feed ``buf`` to the gzip decompressor without ever materialising more
    than _DECOMP_CHUNK of output.  Returns False when the total output
    exceeds _DECOMP_TOTAL (a decompression bomb / garbage false positive)."""
    fed_total = 0
    while True:
        fed_total += len(d.decompress(buf, _DECOMP_CHUNK))
        if fed_total > _DECOMP_TOTAL:
            return False
        if d.eof:
            return True
        if d.unconsumed_tail:
            buf = d.unconsumed_tail
            continue
        return True


def _size_gzip(fh: BinaryIO, off: int) -> Optional[int]:
    """Stream the deflate stream until it ends; size = header + data + 8."""
    head = _read_at(fh, off, 10)
    if len(head) < 10 or head[0] != 0x1F or head[1] != 0x8B:
        return None
    flg = head[3]
    p = 10
    if flg & 0x04:                                   # FEXTRA
        raw = _read_at(fh, off + p, 2)
        if len(raw) < 2:
            return None
        p += 2 + struct.unpack("<H", raw)[0]
    for bit in (0x08, 0x10):                          # FNAME / FCOMMENT
        if flg & bit:
            while True:
                c = _read_at(fh, off + p, 1)
                p += 1
                if not c or c == b"\x00":
                    break
    if flg & 0x02:                                    # FHCRC
        p += 2
    d = zlib.decompressobj(-15)
    fed = 0
    fh.seek(off + p)
    while fed < DEFAULT_MAX_SIZE:
        buf = fh.read(COPY_CHUNK)
        if not buf:
            return None
        fed += len(buf)
        if not _bounded_decompress_gzip(d, buf):
            return None
        if d.eof:
            return (p + fed - len(d.unused_data)) + 8   # + crc32 + isize
    return None


def _size_bz2(fh: BinaryIO, off: int) -> Optional[int]:
    """Stream the bzip2 stream until it ends.

    A bzip2 stream ends with the 48-bit EOS magic, but that magic is
    bit-packed - it is *not* byte aligned, so a byte-wise footer search misses
    it (measured on a real stream: trailing bytes ``29 c2 84 82 3d cc 63 58``).
    Decoding the stream is the only reliable way to find the end.
    """
    d = bz2.BZ2Decompressor()
    fed = 0
    fh.seek(off)
    while fed < DEFAULT_MAX_SIZE:
        buf = fh.read(COPY_CHUNK)
        if not buf:
            return None
        fed += len(buf)
        try:
            out_total = 0
            while not d.eof:
                out_total += len(d.decompress(buf, _DECOMP_CHUNK))
                if out_total > _DECOMP_TOTAL:
                    return None               # decompression bomb
                if d.eof or d.needs_input:
                    break
                buf = b""                     # drain buffered input
        except OSError:                              # not a valid bz2 stream
            return None
        if d.eof:
            return fed - len(getattr(d, "unused_data", b""))
    return None


def _size_sqlite(fh: BinaryIO, off: int) -> Optional[int]:
    h = _read_at(fh, off, 100)
    if len(h) < 100 or h[:16] != b"SQLite format 3\x00":
        return None
    page_size = struct.unpack_from(">H", h, 16)[0]
    if page_size == 1:
        page_size = 65536
    if page_size not in (512, 1024, 2048, 4096, 8192, 16384, 32768, 65536):
        return None
    pages = struct.unpack_from(">I", h, 28)[0]
    if pages <= 0 or pages > (1 << 26):
        return None
    return pages * page_size


def _size_oracle(fh: BinaryIO, off: int) -> Optional[int]:
    """Oracle datafile: ``kccfhfsz`` (blocks) * ``kccfhbsz``.

    Calibrated against a real 11.2.0.4 8K datafile (dbnx 'ORCL11G'): block 0 is
    the OS header, block 1 (offset ``bsz``) is the kcvfh - so a file that still
    has its OS block is one block larger than ``fsz * bsz``.
    """
    h = _read_at(fh, off, 2)
    if len(h) < 2:
        return None
    bsz = FRMT_BLOCK_SIZE.get(h[1])
    if not bsz:
        return None
    kcvfh = off if h[0] == 0x0B else off + bsz      # 0x00 == OS header block
    blk = _read_at(fh, kcvfh, 64)
    if len(blk) < 64 or blk[0] != 0x0B:
        return None
    for order in ("<", ">"):
        fsz = struct.unpack_from(order + "I", blk, 44)[0]
        b2 = struct.unpack_from(order + "I", blk, 48)[0]
        if b2 in FRMT_BLOCK_SIZE.values() and 0 < fsz <= (1 << 24) \
                and fsz * b2 <= (1 << 44):
            return fsz * b2 + (kcvfh - off)
    return None


def _prepend_oracle(fh: BinaryIO, off: int) -> int:
    """A real datafile starts with a dummy OS block (block 0) *before* the
    kcvfh.  Our magic matches the kcvfh, so step back one block when the
    preceding block carries the same ``frmt`` byte (verified on a real
    11.2.0.4 8K datafile: block 0 = ``00 a2 00 00 00 00 c0 ff``)."""
    h = _read_at(fh, off, 2)
    if len(h) < 2:
        return off
    bsz = FRMT_BLOCK_SIZE.get(h[1])
    if not bsz or off < bsz:
        return off
    prev = _read_at(fh, off - bsz, 4)
    if len(prev) == 4 and prev[0] == 0x00 and prev[1] == h[1] and prev[3] == 0x00:
        return off - bsz
    return off


def _valid_oracle(fh: BinaryIO, off: int, size: int) -> bool:
    """Accept only the file-header block (rdba block number 1) + sane db name."""
    h = _read_at(fh, off, 2)
    if len(h) < 2:
        return False
    bsz = FRMT_BLOCK_SIZE.get(h[1], 0)
    kcvfh = off if h[0] == 0x0B else off + bsz
    blk = _read_at(fh, kcvfh, 40)
    if len(blk) < 40:
        return False
    le = struct.unpack_from("<I", blk, 4)[0]
    be = struct.unpack_from(">I", blk, 4)[0]
    if (le & 0x3FFFFF) != 1 and (be & 0x3FFFFF) != 1:
        return False
    name = blk[32:40].rstrip(b"\x00")
    return all(32 <= c < 127 for c in name) and len(name) >= 2


def _oracle_block_size_of(frmt: int
                          ) -> Callable[[BinaryIO, int], Optional[int]]:
    def f(fh: BinaryIO, off: int) -> Optional[int]:
        h = _read_at(fh, off, 2)
        if len(h) < 2 or h[1] != frmt:
            return None
        return FRMT_BLOCK_SIZE[frmt]
    return f


def _oracle_block_head(frmt: int) -> Callable[[bytes], bool]:
    """kcbh layout: ``type, frmt, spare(2), rdba(4)`` - the spare word is 0."""
    def f(head: bytes) -> bool:
        return (len(head) >= 8 and head[1] == frmt
                and head[2] == 0 and head[3] == 0)
    return f


def _oracle_block_id(frmt: int) -> Callable[[bytes], Optional[int]]:
    """The block's own rdba, used to place it in the reassembled file.

    Block 0 of a datafile is a dummy OS header whose rdba is garbage (measured
    on a real 8K datafile: ``00 a2 00 00 00 00 c0 ff``), so it carries no
    usable number.  Assumes the little-endian rdba of x86_64 datafiles.
    """
    def f(head: bytes) -> Optional[int]:
        if len(head) < 8 or head[0] == 0x00:
            return None
        return struct.unpack_from("<I", head, 4)[0]
    return f


# --------------------------------------------------------------- InnoDB .ibd
# FIL header - all integers BIG-endian (verified against real MySQL 8.0.46):
#   @0  FIL_PAGE_SPACE_OR_CHKSUM u32 - page checksum (random-looking)
#   @4  FIL_PAGE_OFFSET     u32 BE - the page's own number (like Oracle rdba)
#   @24 FIL_PAGE_TYPE       u16 BE - 0x0008 == FSP_HDR (page 0 / xdes)
# FSP header (page 0; offsets calibrated against live 8.0 files - FSP_SIZE
# tracks the page count exactly: 7 pages -> 7, 14 pages -> 14):
#   @46 FSP_SIZE            u32 BE - tablespace size in pages
#   @54 FSP_SPACE_FLAGS     u32 BE - bits 6-9 = logical page size code
_INNODB_PAGE_SSIZE = {0: 16384, 1: 1024, 2: 2048, 3: 4096, 4: 8192,
                      5: 16384, 6: 32768, 7: 65536}
# MySQL 8.0 fil0fil.h page types (mirrors mysqlrec.innodb.PAGE_TYPES; kept
# inline so linux_recovery stays dependency-free)
_INNODB_PAGE_TYPES = frozenset(
    list(range(0x0000, 0x000B))        # ALLOCATED..BLOB (incl. FSP_HDR/XDES)
    + list(range(0x000C, 0x001E))      # ZBLOB2..ZLOB_FRAG_ENTRY
    + [0x45BD, 0x45BE, 0x45BF])        # SDI / RTREE / INDEX


def _innodb_page_size(fh: BinaryIO, off: int) -> Optional[int]:
    """Page size of the tablespace anchored at ``off`` (page 0, FSP_HDR)."""
    h = _read_at(fh, off, 64)
    if len(h) < 64 or struct.unpack_from(">H", h, 24)[0] != 0x0008:
        return None
    flags = struct.unpack_from(">I", h, 54)[0]
    return _INNODB_PAGE_SSIZE.get((flags >> 6) & 0xF)


def _size_ibd(fh: BinaryIO, off: int) -> Optional[int]:
    """InnoDB tablespace: ``FSP_SIZE`` (pages) * page size (from flags)."""
    psz = _innodb_page_size(fh, off)
    if psz is None:
        return None
    h = _read_at(fh, off, 64)
    fsp_size = struct.unpack_from(">I", h, 46)[0]
    if not 1 < fsp_size <= (1 << 32) // psz:
        return None
    return fsp_size * psz


def _innodb_block_head(head: bytes) -> bool:
    """Structurally plausible InnoDB page: known FIL page type and a sane
    page number (never 0xFFFFFFFF)."""
    if len(head) < 26:
        return False
    pno = struct.unpack_from(">I", head, 4)[0]
    ptype = struct.unpack_from(">H", head, 24)[0]
    return pno != 0xFFFFFFFF and ptype in _INNODB_PAGE_TYPES


def _innodb_block_id(head: bytes) -> Optional[int]:
    """The page's own FIL_PAGE_OFFSET - places it in the reassembled file."""
    if len(head) < 8:
        return None
    return struct.unpack_from(">I", head, 4)[0]


def _size_7z(fh: BinaryIO, off: int) -> Optional[int]:
    h = _read_at(fh, off, 32)
    if len(h) < 32:
        return None
    nho, nhs = struct.unpack_from("<QQ", h, 12)
    if nhs > (1 << 34):
        return None
    return 32 + nho + nhs


def _size_elf(fh: BinaryIO, off: int) -> Optional[int]:
    h = _read_at(fh, off, 64)
    if len(h) < 64 or h[:4] != b"\x7fELF":
        return None
    end = "<" if h[5] == 1 else ">"
    if h[4] == 2:                                     # ELF64
        phoff = struct.unpack_from(end + "Q", h, 0x20)[0]
        shoff = struct.unpack_from(end + "Q", h, 0x28)[0]
        phentsize, phnum = struct.unpack_from(end + "HH", h, 0x36)
        shentsize, shnum = struct.unpack_from(end + "HH", h, 0x3A)
    else:                                             # ELF32
        phoff = struct.unpack_from(end + "I", h, 0x1C)[0]
        shoff = struct.unpack_from(end + "I", h, 0x20)[0]
        phentsize, phnum = struct.unpack_from(end + "HH", h, 0x2A)
        shentsize, shnum = struct.unpack_from(end + "HH", h, 0x2E)
    size = max(shoff + shentsize * shnum, phoff + phentsize * phnum)
    return size if 64 < size <= DEFAULT_MAX_SIZE else None


def _size_tar(fh: BinaryIO, off: int) -> Optional[int]:
    """Archive end = first pair of consecutive zero blocks."""
    fh.seek(off)
    zeros = 0
    pos = 0
    limit = DEFAULT_MAX_SIZE
    while pos < limit:
        blk = fh.read(512)
        if len(blk) < 512:
            return None
        pos += 512
        if blk == b"\x00" * 512:
            zeros += 1
            if zeros >= 2:
                return pos
        else:
            zeros = 0
    return None


def _size_pdf(fh: BinaryIO, off: int) -> Optional[int]:
    rel = _find_after(fh, off, b"%%EOF", DEFAULT_MAX_SIZE, last=True)
    if rel is None:
        return None
    tail = _read_at(fh, off + rel, 4)
    n = 0
    for c in tail:
        if c in (0x0D, 0x0A):
            n += 1
        else:
            break
    return rel + n


def _size_riff_or_bmp(fh: BinaryIO, off: int, size_off: int = 4,
                      _unused: int = 0) -> Optional[int]:
    """Read a 4-byte little-endian size at ``size_off``.

    BMP stores the full file size at offset 2; RIFF (WEBP/WAV/AVI) stores a
    chunk size at offset 4 that does NOT include the 8-byte ``RIFF``+size
    header, so the real file length is chunk_size + 8.
    """
    raw = _read_at(fh, off + size_off, 4)
    if len(raw) < 4:
        return None
    v = int.from_bytes(raw, "little")
    if size_off == 4:                       # RIFF: add back the header
        v += 8
    if 0 < v < (200 << 20):                 # sanity: < 200 MB
        return v
    return None


def _valid_jpeg(head: bytes) -> bool:
    return len(head) >= 4 and head[0] == 0xFF and head[1] == 0xD8 \
        and head[2] == 0xFF and (
            head[3] in (0xDB, 0xE0, 0xE1, 0xE2, 0xEE, 0xFE)
            or 0xC0 <= head[3] <= 0xCF)


def _valid_sqlite(head: bytes) -> bool:
    if len(head) < 100 or head[:16] != b"SQLite format 3\x00":
        return False
    page_size = struct.unpack_from(">H", head, 16)[0]
    if page_size == 1:
        page_size = 65536
    return page_size in (512, 1024, 2048, 4096, 8192, 16384, 32768, 65536)


def _valid_elf(head: bytes) -> bool:
    return len(head) >= 6 and head[:4] == b"\x7fELF" and head[4] in (1, 2) \
        and head[5] in (1, 2)


def _valid_7z(head: bytes) -> bool:
    return len(head) >= 32 and head[:6] == b"7z\xbc\xaf\x27\x1c"


def _valid_gzip(head: bytes) -> bool:
    return len(head) >= 3 and head[:2] == b"\x1f\x8b" and head[2] == 0x08


# ---------------------------------------------------------------------------
# signature table
# ---------------------------------------------------------------------------
@dataclass
class Signature:
    """A recognisable file type.

    ``sizer`` returns the exact file length when the format records it;
    ``footer`` is the fallback end marker; otherwise the carver follows the
    free-block run.  ``validator`` rejects false positives on the first bytes.
    """

    name: str
    ext: str
    magic: bytes
    strength: float
    magic_offset: int = 0        # where the magic sits *inside* the file
    footer: Optional[bytes] = None
    sizer: Optional[Callable[[BinaryIO, int], Optional[int]]] = None
    validator: Optional[Callable[[bytes], bool]] = None
    check: Optional[Callable[[BinaryIO, int, int], bool]] = None
    prepend: Optional[Callable[[BinaryIO, int], int]] = None
    footer_last: bool = False
    max_size: int = DEFAULT_MAX_SIZE
    # --- fragmented (multi-segment) reassembly -----------------------------
    # A format whose payload is a sequence of fixed-size blocks can be rebuilt
    # block by block even when the file is fragmented, *provided each block
    # carries a monotonic identifier* (Oracle rdba, InnoDB page number).
    # ``block_size_of`` reads the block size out of the header; ``block_head``
    # says whether a 64-byte block head is structurally plausible; ``block_id``
    # returns the block's own identifier (None for a format's dummy block 0).
    block_size_of: Optional[Callable[[BinaryIO, int], Optional[int]]] = None
    block_head: Optional[Callable[[bytes], bool]] = None
    block_id: Optional[Callable[[bytes], Optional[int]]] = None

    def valid(self, head: bytes) -> bool:
        return True if self.validator is None else self.validator(head)


def _oracle_signatures() -> List[Signature]:
    """One signature per kcbh.frmt value (block size)."""
    out = []
    for frmt in sorted(FRMT_BLOCK_SIZE):
        out.append(Signature(
            name="oracle", ext="dbf", magic=bytes([0x0B, frmt, 0x00, 0x00]),
            strength=0.90, sizer=_size_oracle, check=_valid_oracle,
            prepend=_prepend_oracle,
            block_size_of=_oracle_block_size_of(frmt),
            block_head=_oracle_block_head(frmt),
            block_id=_oracle_block_id(frmt)))
    return out


SIGNATURES: List[Signature] = _oracle_signatures() + [
    Signature("png", "png", b"\x89PNG\r\n\x1a\n", 0.95,
              footer=b"IEND\xaeB`\x82",
              validator=lambda h: h[:8] == b"\x89PNG\r\n\x1a\n"),
    Signature("jpeg", "jpg", b"\xff\xd8\xff", 0.80,
              footer=b"\xff\xd9", validator=_valid_jpeg),
    Signature("gif", "gif", b"GIF8", 0.85, footer=b"\x00\x3b",
              validator=lambda h: h[:6] in (b"GIF87a", b"GIF89a")),
    Signature("pdf", "pdf", b"%PDF-", 0.90, sizer=_size_pdf,
              validator=lambda h: h[:5] == b"%PDF-"),
    Signature("zip", "zip", b"PK\x03\x04", 0.85, sizer=_size_zip,
              validator=lambda h: h[:4] == b"PK\x03\x04"),
    Signature("gzip", "gz", b"\x1f\x8b\x08", 0.85, sizer=_size_gzip,
              validator=_valid_gzip),
    Signature("bz2", "bz2", b"BZh", 0.85, sizer=_size_bz2,
              validator=lambda h: h[:3] == b"BZh" and h[3] in b"123456789"),
    Signature("xz", "xz", b"\xfd7zXZ\x00", 0.90, footer=b"YZ",
              validator=lambda h: h[:6] == b"\xfd7zXZ\x00"),
    Signature("7z", "7z", b"7z\xbc\xaf\x27\x1c", 0.90, sizer=_size_7z,
              validator=_valid_7z),
    # "ustar" lives at offset 257 of every tar header, so the file starts 257
    # bytes earlier; headers are 512-byte aligned.
    Signature("tar", "tar", b"ustar", 0.70, magic_offset=257, sizer=_size_tar,
              validator=lambda h: True,
              check=lambda fh, off, size: off % 512 == 0),
    Signature("sqlite", "sqlite", b"SQLite format 3\x00", 0.95,
              sizer=_size_sqlite, validator=_valid_sqlite),
    Signature("elf", "elf", b"\x7fELF", 0.90, sizer=_size_elf,
              validator=_valid_elf),
    # ---- v1.8 expanded type coverage (distilled from photorec signatures) ----
    Signature("bmp", "bmp", b"BM", 0.60,
              sizer=lambda fh, off: _size_riff_or_bmp(fh, off, 2, 6),
              validator=lambda h: h[:2] == b"BM" and 0 < int.from_bytes(h[2:6], "little") < 100 << 20),
    Signature("tiff", "tif", b"II*\x00", 0.80, footer=None,
              validator=lambda h: h[:4] in (b"II*\x00", b"MM\x00*")),
    Signature("webp", "webp", b"RIFF", 0.80,
              sizer=lambda fh, off: _size_riff_or_bmp(fh, off, 4, 8),
              validator=lambda h: h[:4] == b"RIFF" and h[8:12] == b"WEBP",
              check=lambda fh, off, size: _read_at(fh, off + 8, 4) == b"WEBP"),
    Signature("wav", "wav", b"RIFF", 0.75, footer=b"data",
              validator=lambda h: h[:4] == b"RIFF" and h[8:12] == b"WAVE",
              check=lambda fh, off, size: _read_at(fh, off + 8, 4) == b"WAVE"),
    Signature("avi", "avi", b"RIFF", 0.75, footer=b"idx1",
              validator=lambda h: h[:4] == b"RIFF" and h[8:12] == b"AVI ",
              check=lambda fh, off, size: _read_at(fh, off + 8, 4) == b"AVI "),
    Signature("mp3", "mp3", b"ID3", 0.70, footer=None,
              validator=lambda h: h[:3] == b"ID3" or (h[0] == 0xFF and (h[1] & 0xE0) == 0xE0)),
    # anchor on the box type: the 4-byte size prefix is mostly zeros on real
    # files, so a zero-byte magic would hit every zero run in the image
    Signature("mp4", "mp4", b"ftyp", 0.65, magic_offset=4,
              validator=lambda h: h[4:8] == b"ftyp",
              check=lambda fh, off, size: _read_at(fh, off + 4, 4) == b"ftyp"),
    Signature("flac", "flac", b"fLaC", 0.85, footer=None,
              validator=lambda h: h[:4] == b"fLaC"),
    Signature("ogg", "ogg", b"OggS", 0.85, footer=b"OggS",
              validator=lambda h: h[:4] == b"OggS"),
    # MS Office legacy (doc/xls/ppt) - OLE2 compound document
    Signature("ole2", "doc", b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1", 0.90,
              footer=None,
              validator=lambda h: h[:8] == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"),
    # InnoDB .ibd page (MySQL data) - FIL header page_type 0x0008 @24-25.
    # Anchor on the page-type bytes themselves: an 8-zero-byte magic would
    # match every position inside a zero run and flood the scanner.
    # Sizer + block callbacks enable full-size recovery and page-number
    # based reassembly of fragmented tablespaces (mirrors the Oracle path).
    Signature("innodb", "ibd", b"\x00\x08", 0.40, magic_offset=24,
              validator=lambda h: len(h) >= 26 and h[24] == 0x00 and h[25] == 0x08,
              check=lambda fh, off, size: _read_at(fh, off + 24, 2) == b"\x00\x08",
              sizer=_size_ibd,
              block_size_of=_innodb_page_size,
              block_head=_innodb_block_head,
              block_id=_innodb_block_id),
    # plain text / source - low confidence, ASCII printable run
    Signature("utf8text", "txt", b"\xef\xbb\xbf", 0.50, footer=None,
              validator=lambda h: h[:3] == b"\xef\xbb\xbf"),
    Signature("html", "html", b"<!DOCTYPE html", 0.65, footer=b"</html>",
              validator=lambda h: h[:13].lower() == b"<!doctype html" or h[:6].lower() == b"<html>"),
]

SIGNATURES_BY_NAME: Dict[str, Signature] = {s.name: s for s in SIGNATURES}


# ---------------------------------------------------------------------------
# knowledge-base integration  (v1.9 - online-updatable signature packs)
# ---------------------------------------------------------------------------
def effective_signatures() -> List[Signature]:
    """Builtin SIGNATURES merged with any cached knowledge packs.

    Pack entries override builtin by name and add new types, so a ``kb update``
    can teach the carver a new file format without a code change.  Falls back
    to the builtin list when no packs are cached (offline-first)."""
    try:
        from recovery.knowledge_base import load_signatures
        sigs, _packs = load_signatures(SIGNATURES)
        return sigs
    except Exception:
        return SIGNATURES


# register builtin validators/sizers so packs can reference them by name
try:
    from recovery.knowledge_base import register_validator, register_sizer
    register_validator("jpeg")(_valid_jpeg)
    register_validator("sqlite")(_valid_sqlite)
    register_validator("elf")(_valid_elf)
    register_validator("7z")(_valid_7z)
    register_validator("gzip")(_valid_gzip)
    register_sizer("zip")(_size_zip)
    register_sizer("gzip")(_size_gzip)
    register_sizer("bz2")(_size_bz2)
    register_sizer("sqlite")(_size_sqlite)
    register_sizer("oracle")(_size_oracle)
    register_sizer("7z")(_size_7z)
    register_sizer("elf")(_size_elf)
    register_sizer("tar")(_size_tar)
    register_sizer("pdf")(_size_pdf)
    register_sizer("riff")(_size_riff_or_bmp)
except Exception:
    pass


# ---------------------------------------------------------------------------
# ext4 free-block map
# ---------------------------------------------------------------------------
class Ext4FreeMap:
    """Free/used view of an ext4 filesystem built from its block bitmaps.

    Duck-typed on an :class:`~linux_recovery.ext4_undelete.Ext4Undelete`
    instance (needs ``block_size``, ``groups``, ``s_blocks_per_group``,
    ``s_blocks_count``, ``s_first_data_block`` and ``read_block``).
    """

    def __init__(self, fs):
        self.fs = fs
        self._bits: Dict[int, bytes] = {}

    def _group_bits(self, g: int) -> bytes:
        if g not in self._bits:
            try:
                raw = self.fs.read_block(self.fs._group_descriptor(g)["block_bitmap"])
            except Exception:                       # noqa: BLE001
                raw = b""
            self._bits[g] = raw
        return self._bits[g]

    def is_free(self, block: int) -> bool:
        fs = self.fs
        if block < fs.s_first_data_block or block >= fs.s_blocks_count:
            return False
        rel = block - fs.s_first_data_block
        g, idx = divmod(rel, fs.s_blocks_per_group)
        bits = self._group_bits(g)
        byte = bits[idx >> 3] if (idx >> 3) < len(bits) else 0xFF
        return not (byte & (1 << (idx & 7)))

    def iter_free_extents(self) -> Iterator[Tuple[int, int]]:
        """Yield ``(first_block, last_block)`` inclusive runs of free blocks."""
        fs = self.fs
        cur: Optional[int] = None
        for g in range(fs.groups):
            bits = self._group_bits(g)
            first = fs.s_first_data_block + g * fs.s_blocks_per_group
            nblk = min(fs.s_blocks_per_group, fs.s_blocks_count - first)
            if nblk <= 0:
                break
            for i in range((nblk + 7) // 8):
                byte = bits[i] if i < len(bits) else 0xFF
                if byte == 0x00:
                    if cur is None:
                        cur = first + i * 8
                    continue
                if byte == 0xFF:
                    if cur is not None:
                        yield (cur, first + i * 8 - 1)
                        cur = None
                    continue
                for k in range(8):
                    blk = first + i * 8 + k
                    if blk >= first + nblk:
                        break
                    if not (byte & (1 << k)):
                        if cur is None:
                            cur = blk
                    elif cur is not None:
                        yield (cur, blk - 1)
                        cur = None
        if cur is not None:
            yield (cur, fs.s_blocks_count - 1)


# ---------------------------------------------------------------------------
# carver
# ---------------------------------------------------------------------------
@dataclass
class Candidate:
    offset: int
    size: int                       # bytes actually recovered
    sig: Signature
    end_source: str
    confidence: float
    segments: Optional[List[Tuple[int, int]]] = None   # (offset, length) runs
    expected_size: Optional[int] = None                # logical size if known

    @property
    def runs(self) -> List[Tuple[int, int]]:
        return self.segments or [(self.offset, self.size)]

    @property
    def fragmented(self) -> bool:
        return len(self.runs) > 1

    @property
    def complete(self) -> bool:
        return self.expected_size is None or self.size >= self.expected_size


class ContentCarver:
    """Scan a raw image / block device for files by content.

    ``fs`` may be an :class:`Ext4Undelete` for the same image; when given, only
    free blocks are searched and the free/used layout bounds each carved run.
    """

    def __init__(self, image: str, fs=None, block_size: Optional[int] = None):
        self.path = str(image)
        self.fh = open(self.path, "rb")
        self.fs = fs
        self.block_size = int(getattr(fs, "block_size", 0) or block_size or 4096)
        self.freemap = Ext4FreeMap(fs) if fs is not None else None
        self.size = os.fstat(self.fh.fileno()).st_size
        if self.size <= 0:
            # Block devices report st_size == 0; lseek(SEEK_END) still gives
            # the real device size, so carving works directly on /dev/sdX.
            try:
                self.size = self.fh.seek(0, os.SEEK_END)
            except OSError:
                self.size = 0
            self.fh.seek(0)
        # Free-guided mode: every format block we place must live entirely
        # inside free space, because a deleted file's own blocks are exactly
        # the free ones.  A block that overlaps a still-allocated block has
        # been split by an extent boundary (possible when the format block size
        # is larger than the fs block size), so its tail bytes belong to a
        # *different* extent and must not be trusted.
        self._free_guided = False

    # ------------------------------------------------------------------ util
    def _read(self, off: int, n: int) -> bytes:
        if off < 0 or off >= self.size:
            return b""
        self.fh.seek(off)
        return self.fh.read(n)

    def _iter_windows(self, start: int, end: int) -> Iterator[Tuple[int, bytes]]:
        overlap = _MAX_MAGIC - 1
        pos = start
        while pos < end:
            buf = self._read(pos, min(READ_CHUNK + overlap, end - pos))
            if not buf:
                return
            yield pos, buf
            if len(buf) <= overlap:
                return
            pos += len(buf) - overlap

    def _free_ratio(self, start: int, end: int) -> Optional[float]:
        """Fraction of the blocks covering [start, end) that are free."""
        if self.freemap is None:
            return None
        bs = self.block_size
        b0, b1 = start // bs, max(start // bs, (end - 1) // bs)
        total = b1 - b0 + 1
        step = max(1, total // 4096)
        checked = free = 0
        for b in range(b0, b1 + 1, step):
            checked += 1
            if self.freemap.is_free(b):
                free += 1
        return free / checked if checked else 0.0

    def _block_is_free(self, pos: int, length: int) -> bool:
        """True when the fs blocks covering ``[pos, pos+length)`` are all free.

        Always True outside free-guided mode.  In free-guided mode a block that
        overlaps an allocated block cannot be one of the deleted file's blocks:
        a fragmented file's extent boundary can cut a format block in two, and
        the bytes past the boundary physically belong to a different extent.
        """
        if not self._free_guided or self.freemap is None:
            return True
        bs = self.block_size
        b0, b1 = pos // bs, (pos + length - 1) // bs
        for b in range(b0, b1 + 1):
            if not self.freemap.is_free(b):
                return False
        return True

    def _extend_run(self, off: int, max_size: int) -> int:
        """Follow physically contiguous non-zero free blocks (last resort)."""
        bs = self.block_size
        cur = off // bs
        last = cur
        limit_blocks = max_size // bs
        while last - cur < limit_blocks:
            chunk = self._read((last + 1) * bs, bs * 64)
            if len(chunk) < bs:
                break
            for i in range(len(chunk) // bs):
                blk = last + 1 + i
                piece = chunk[i * bs:(i + 1) * bs]
                if piece == b"\x00" * bs:
                    return (blk) * bs - off
                if self.freemap is not None and not self.freemap.is_free(blk):
                    return blk * bs - off
                last = blk
        return (last + 1) * bs - off

    # -------------------------------------------------------------- scanning
    def candidates(self, types: Optional[Sequence[str]] = None,
                   min_confidence: float = 0.0,
                   progress: Optional[Callable[[int, int], None]] = None,
                   include_used: bool = False,
                   start_offset: int = 0,
                   end_offset: Optional[int] = None
                   ) -> List[Candidate]:
        """Find carvable files without writing anything.

        By default only *free* blocks are searched, so files that are still
        linked (and files whose deletion the kernel has not checkpointed yet)
        are skipped - use ``include_used=True`` to scan the whole image
        (slower, lower confidence on hits, but also covers the window where a
        deleted file's blocks are still marked in use).
        """
        sigs = effective_signatures() if not types else [
            s for s in effective_signatures() if s.name in set(types)]
        out: List[Candidate] = []
        seen_off: set = set()
        self._free_guided = self.freemap is not None and not include_used

        if self.freemap is None or include_used:
            ranges = [(0, max(0, self.size // self.block_size - 1))]
        else:
            ranges = self.freemap.iter_free_extents()
        for first, last in ranges:
            start, end = first * self.block_size, min(
                (last + 1) * self.block_size, self.size)
            # Resumable scan: clip the range to [start_offset, end_offset) so a
            # job that was interrupted can continue from its checkpoint.
            if start_offset:
                if end <= start_offset:
                    continue
                start = max(start, start_offset)
            if end_offset is not None:
                if start >= end_offset:
                    continue
                end = min(end, end_offset)
            for wpos, buf in self._iter_windows(start, end):
                for sig in sigs:
                    pos = 0
                    while True:
                        p = buf.find(sig.magic, pos)
                        if p < 0:
                            break
                        pos = p + 1
                        off = wpos + p
                        if off in seen_off:
                            continue
                        cand = self._evaluate(off, sig)
                        if cand and cand.confidence >= min_confidence:
                            # remember only *validated* offsets: high-frequency
                            # magics can hit millions of times on images with
                            # large zero runs, and remembering every raw hit
                            # would balloon this set into an OOM
                            seen_off.add(off)
                            out.append(cand)
                if progress:
                    progress(min(wpos, self.size), self.size)
        return self._drop_nested(out)

    @staticmethod
    def _drop_nested(cands: List["Candidate"]) -> List["Candidate"]:
        """Drop candidates fully contained in a better one.

        Archives carry their member magic inside (a second ``PK\\x03\\x04``
        local header, a second ``ustar`` header), which would otherwise be
        carved again as a truncated copy of the same file.
        """
        kept: List[Candidate] = []
        for c in sorted(cands, key=lambda c: (-c.confidence, c.offset)):
            if not c.fragmented:
                # a reassembled (multi-run) candidate spans blocks that belong
                # to other files, so containment is meaningless for it
                end = c.offset + c.size
                if any(not k.fragmented and k.offset <= c.offset
                       and end <= k.offset + k.size for k in kept):
                    continue
            kept.append(c)
        kept.sort(key=lambda c: c.offset)
        return kept

    # -------------------------------------------------- fragmented reassembly
    def _iter_blocks(self) -> Iterator[int]:
        """Block-aligned offsets to search, free blocks only when we have a
        bitmap (a deleted file's blocks are exactly the free ones)."""
        bs = self.block_size
        if self.freemap is None:
            for off in range(0, max(0, self.size - bs + 1), bs):
                yield off
            return
        for first, last in self.freemap.iter_free_extents():
            for b in range(first, last + 1):
                off = b * bs
                if off + bs <= self.size:
                    yield off

    def _block_matches(self, off: int, sig: Signature, bsz: int,
                       want_id: Optional[int], allow_prefix: bool) -> bool:
        """Is the block at ``off`` the next block of our file?"""
        if not self._block_is_free(off, bsz):
            return False
        head = self._read(off, 64)
        if len(head) < 64:
            return False
        if head == b"\x00" * 64:
            # an all-zero block is position independent: its bytes are the same
            # wherever it lives, so it can always be spliced in
            return True
        if not sig.block_head(head):
            return False
        bid = sig.block_id(head)
        if bid is None:
            return allow_prefix               # the format's dummy block 0
        return bid == want_id

    def _resolve_blocks(self, start: int, sig: Signature, want: int
                        ) -> Optional[List[Tuple[int, int]]]:
        """Reassemble a block-structured file that may be fragmented.

        Walks the file block by block.  Blocks are placed by their *own*
        identifier (Oracle rdba / InnoDB page number), not by position, so a
        file whose blocks are scattered over the device is rebuilt in the right
        order.  Returns the runs to concatenate, or None to fall back to the
        plain contiguous read.
        """
        bsz = sig.block_size_of(self.fh, start)
        if not bsz or bsz <= 0 or want <= 0 or want % bsz:
            return None
        nblk = want // bsz
        if nblk > MAX_CHAIN_BLOCKS:
            return None

        # anchor: the first block carrying a usable identifier (a format may
        # keep a dummy block 0 - Oracle's OS header - in front of it)
        anchor_id: Optional[int] = None
        anchor_idx = 0
        for k in (0, 1):
            head = self._read(start + k * bsz, 64)
            if len(head) < 8 or not sig.block_head(head):
                continue
            bid = sig.block_id(head)
            if bid is not None:
                anchor_id, anchor_idx = bid, k
                break
        if anchor_id is None:
            return None

        have: Dict[int, int] = {}
        off = start
        i = 0
        while i < nblk and off + bsz <= self.size:
            if (self._read(off, 64) == b"\x00" * 64
                    and self._block_is_free(off, bsz)):
                # An all-zero block carries no identifier, so it is only part
                # of this file when the next *identified* block proves the run
                # really continues here.  Without this check a fragmented file
                # would walk off the end of its extent into unallocated (zero)
                # space and swallow whatever happens to follow.
                j, probe = i, off
                while (j < nblk and probe + bsz <= self.size
                       and self._block_is_free(probe, bsz)
                       and self._read(probe, 64) == b"\x00" * 64):
                    j += 1
                    probe += bsz
                if j < nblk:
                    nxt = self._read(probe, 64)
                    if not (len(nxt) >= 8 and sig.block_head(nxt)
                            and sig.block_id(nxt)
                            == anchor_id + (j - anchor_idx)):
                        break
                for k in range(i, j):
                    have[k] = off + (k - i) * bsz
                i, off = j, probe
                continue
            # a block without an identifier can only be the format's dummy
            # block 0 (Oracle's OS header sits in front of the kcvfh)
            if not self._block_matches(off, sig, bsz,
                                       anchor_id + (i - anchor_idx),
                                       allow_prefix=(i == 0)):
                break
            have[i] = off
            i += 1
            off += bsz
        if len(have) >= nblk:
            return [(start, want)]            # contiguous, nothing to do

        # the tail is elsewhere: look for each missing block by its identifier
        used = set(have.values())
        zeros: List[int] = []
        missing = set(range(len(have), nblk))
        for blk_off in self._iter_blocks():
            if blk_off in used or blk_off + bsz > self.size:
                continue
            head = self._read(blk_off, 64)
            if len(head) < 64:
                continue
            if head == b"\x00" * 64:
                # only a FULLY zero block may stand in for a missing one - a
                # block that merely starts with zeros would smuggle junk into
                # the reassembled file
                if self._read(blk_off, bsz) == b"\x00" * bsz:
                    zeros.append(blk_off)
                continue
            if not sig.block_head(head):
                continue
            if not self._block_is_free(blk_off, bsz):
                continue
            bid = sig.block_id(head)
            if bid is None:
                continue
            i = bid - anchor_id + anchor_idx
            if i in missing:
                have[i] = blk_off
                used.add(blk_off)
                missing.discard(i)
                if not missing:
                    break
        while missing and zeros:
            i = missing.pop()
            have[i] = zeros.pop(0)            # zero bytes: any zero block fits

        # only a contiguous *prefix* of the file can be written out
        segs: List[List[int]] = []
        for i in range(nblk):
            if i not in have:
                break
            pos = have[i]
            if segs and segs[-1][0] + segs[-1][1] == pos:
                segs[-1][1] += bsz
            else:
                segs.append([pos, bsz])
        if not segs:
            return None
        got = sum(length for _, length in segs)
        if got < want:
            # incomplete.  Keep the partial rebuild only with real evidence
            # of fragmentation - otherwise the plain contiguous read is safer.
            if len(segs) > 1:
                # blocks were found at several disjoint places: a contiguous
                # read would silently produce interleaved garbage
                return [(o, length) for o, length in segs]
            nxt = (segs[-1][0] + segs[-1][1]) // self.block_size
            if self.freemap is not None and not self.freemap.is_free(nxt):
                return [(o, length) for o, length in segs]
            # no bitmap (raw blob / device)?  An identified block of the same
            # format sitting right after our run whose id is NOT the next
            # expected page is fragmentation evidence on its own.
            nxt_off = segs[-1][0] + segs[-1][1]
            head = self._read(nxt_off, 64)
            if len(head) >= 8 and sig.block_head(head):
                bid = sig.block_id(head)
                if bid != anchor_id + (nblk - anchor_idx):
                    return [(o, length) for o, length in segs]
            return None
        return [(o, length) for o, length in segs]

    def _evaluate(self, off: int, sig: Signature) -> Optional[Candidate]:
        # the magic may sit inside the file (tar "ustar" @257) and some formats
        # keep a header block before it (Oracle OS block 0)
        start = off - sig.magic_offset
        if start < 0:
            return None
        if sig.prepend:
            start = sig.prepend(self.fh, start)
        if not sig.valid(self._read(start, 4096)):
            return None
        size: Optional[int] = None
        source = ""
        if sig.sizer is not None:
            try:
                size = sig.sizer(self.fh, start)
            except Exception:                        # noqa: BLE001
                size = None
            if size:
                source = "header"
        if not size and sig.footer:
            rel = _find_after(self.fh, start, sig.footer, sig.max_size,
                              last=sig.footer_last)
            if rel:
                size, source = rel, "footer"
        if not size:
            size = self._extend_run(start, sig.max_size)
            source = "run"
        if not size or size <= 0:
            return None
        logical = size                       # size recorded by the format
        segs: Optional[List[Tuple[int, int]]] = None
        if source == "header" and sig.block_size_of is not None:
            segs = self._resolve_blocks(start, sig, logical)
        size = (sum(length for _, length in segs) if segs is not None
                else min(logical, self.size - start))
        if size < len(sig.magic):
            return None
        if sig.check is not None:
            try:
                if not sig.check(self.fh, start, size):
                    return None
            except Exception:                        # noqa: BLE001
                return None

        conf = sig.strength
        if source == "header":
            conf += 0.05
        elif source == "footer":
            conf += 0.03
        if segs is not None and size < logical:
            # incomplete reassembly: the tail could not be located
            conf *= 0.5 + 0.5 * (size / logical)
        if self.freemap is None:
            ratio = None
        elif segs:
            free = 0.0
            for o, length in segs:
                r = self._free_ratio(o, o + length)
                free += (r if r is not None else 0.0) * length
            ratio = free / max(1, size)
        else:
            ratio = self._free_ratio(start, start + size)
        if ratio is None:
            conf -= 0.05
        else:
            conf = conf * (0.6 + 0.4 * ratio)
        return Candidate(start, size, sig, source,
                         round(max(0.05, min(1.0, conf)), 3),
                         segments=segs, expected_size=logical)

    # ----------------------------------------------------------------- emit
    def scan(self, outdir: str, types: Optional[Sequence[str]] = None,
             min_confidence: float = 0.0,
             progress: Optional[Callable[[int, int], None]] = None,
             include_used: bool = False,
             start_offset: int = 0,
             end_offset: Optional[int] = None
             ) -> List[Dict[str, object]]:
        """Carve every candidate into ``outdir``; return result dicts.

        ``start_offset`` / ``end_offset`` limit the scan to a byte range, which
        is how an interrupted job resumes from its checkpoint.
        """
        out = Path(outdir)
        out.mkdir(parents=True, exist_ok=True)
        results: List[Dict[str, object]] = []
        seen_md5: set = set()
        cands = self.candidates(types, min_confidence, progress,
                                include_used=include_used,
                                start_offset=start_offset,
                                end_offset=end_offset)
        for i, cand in enumerate(cands):
            name = out / ("carve_%012d_%s.%s" % (cand.offset, cand.sig.name,
                                                 cand.sig.ext))
            md5 = hashlib.md5()
            try:
                with open(name, "wb") as dst:
                    for seg_off, seg_len in cand.runs:
                        left = seg_len
                        pos = seg_off
                        while left > 0:
                            buf = self._read(pos, min(COPY_CHUNK, left))
                            if not buf:
                                break
                            dst.write(buf)
                            md5.update(buf)
                            pos += len(buf)
                            left -= len(buf)
            except OSError as e:
                results.append({"offset": cand.offset, "type": cand.sig.name,
                                "size": cand.size, "recovered": False,
                                "output": "", "error": str(e),
                                "source": "carve"})
                continue
            digest = md5.hexdigest()
            if digest in seen_md5:
                try:
                    os.unlink(name)
                except OSError:
                    pass
                continue
            seen_md5.add(digest)
            results.append({
                "offset": cand.offset,
                "block": cand.offset // self.block_size,
                "type": cand.sig.name,
                "size": cand.size,
                "confidence": cand.confidence,
                "end_source": cand.end_source,
                "fragmented": cand.fragmented,
                "segments": len(cand.runs),
                "runs": [[o, length] for o, length in cand.runs],
                "expected_size": cand.expected_size,
                "complete": cand.complete,
                "md5": digest,
                "recovered": True,
                "output": str(name),
                "error": "",
                "source": "carve",
            })
        return results

    def close(self) -> None:
        if self.fh:
            self.fh.close()
            self.fh = None  # type: ignore

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()


def carve(image: str, outdir: str, fs=None, types: Optional[Sequence[str]] = None,
          min_confidence: float = 0.0,
          progress: Optional[Callable[[int, int], None]] = None,
          include_used: bool = False,
          start_offset: int = 0,
          end_offset: Optional[int] = None
          ) -> List[Dict[str, object]]:
    """One-shot helper: carve ``image`` into ``outdir``."""
    with ContentCarver(image, fs=fs) as c:
        return c.scan(outdir, types=types, min_confidence=min_confidence,
                      progress=progress, include_used=include_used,
                      start_offset=start_offset, end_offset=end_offset)


def carve_source(image: str, outdir: str,
                 types: Optional[Sequence[str]] = None,
                 min_confidence: float = 0.0,
                 include_used: bool = False,
                 progress: Optional[Callable[[int, int], None]] = None,
                 start_offset: int = 0,
                 end_offset: Optional[int] = None
                 ) -> List[Dict[str, object]]:
    """Carve any source: an ext4 image/device gets block-bitmap guidance, and
    anything else (raw device, dd image of an unknown filesystem, a filesystem
    we cannot parse) falls back to plain content carving.

    This is the entry point the CLI and the Web API use, so the tool also works
    on hosts where the image is not ext4 or where no superblock is reachable.
    """
    fs = None
    try:
        from .ext4_undelete import Ext4Undelete
        fs = Ext4Undelete(image)
    except Exception:                                # noqa: BLE001
        fs = None
    try:
        return carve(image, outdir, fs=fs, types=types,
                     min_confidence=min_confidence, include_used=include_used,
                     progress=progress, start_offset=start_offset,
                     end_offset=end_offset)
    finally:
        if fs is not None:
            fs.close()
