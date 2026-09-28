"""mysqlrec.pagereader - transparent page decompression + B-tree navigation.

Distilled from ibd2sql v2.x ``innodb_page/page.py`` / ``fsp.py`` / ``inode.py``.

The old ``InnodbScanner.page(n)`` returned raw bytes, so a page that MySQL had
transparent-compressed (``innodb_page_compression``, FIL type 0x000E) or a
file-per-table .ibd that only links its leaf pages via ``FIL_PAGE_NEXT`` were
both opaque to the record decoder:

* a compressed page decoded as garbage (P0 gap G9),
* every salvage walked *every* page linearly instead of following the leaf
  chain - slow and it pulled in secondary-index / non-leaf garbage.

This module gives the scanner two things:

* :func:`decompress_page` - undo transparent page compression (zlib or lz4),
  rebuild the FIL header, hand back a normal INDEX page.  Non-compressed pages
  pass through unchanged, so existing single-page tests keep working.
* :func:`walk_leaf_chain` / :func:`find_leaf_from_root` / :func:`find_root_from_inode`
  - walk the clustered-index leaf chain the way InnoDB does, so salvage reads
  only the live data pages and in the right order.

Encrypted tablespaces (FIL type 0x000F) need the keyring + master key; without
a keyring file we raise a clear error rather than silently returning ciphertext.
"""
from __future__ import annotations

import struct
import zlib
from typing import Iterator, Optional

# FIL header offsets (mirror mysqlrec.innodb, kept local to avoid an import
# cycle when innodb imports this module).
_F_PAGE_TYPE = 24
_F_PAGE_NO = 4
_F_NEXT = 12                 # FIL_PAGE_NEXT: 4-byte big-endian leaf-chain ptr
_F_PAGE_LEVEL = 64
_F_PAGE_INDEX_ID = 66

FIL_PAGE_INDEX = 0x45BF
FIL_PAGE_COMPRESSED = 0x000E
FIL_PAGE_ENCRYPTED = 0x000F
FIL_PAGE_COMPRESSED_ENCRYPTED = 0x0010
FIL_PAGE_INODE = 0x0003
FIL_PAGE_FSP_HDR = 0x0008

FSEG_MAGIC = 97937874        # 0x05D67E2A - valid segment marker
SEG_SIZE = 192               # one inode segment entry
UINT32_MAX = 0xFFFFFFFF


class PageError(Exception):
    """Raised when a page cannot be decompressed / decrypted."""


# ---------------------------------------------------------------------------
# LZ4 block decompression (pure python, no third-party dependency)
# ---------------------------------------------------------------------------
def lz4_decompress(data: bytes, expected: int = 0) -> bytes:
    """Decompress an LZ4 *block* (not frame).  Used by transparent page
    compression when the on-disk algorithm byte == 2."""
    out = bytearray()
    pos = 0
    n = len(data)
    while pos < n:
        token = data[pos]
        pos += 1
        lit = token >> 4
        if lit == 15:
            while pos < n:
                b = data[pos]; pos += 1
                lit += b
                if b != 255:
                    break
        if lit:
            out += data[pos:pos + lit]
            pos += lit
        if pos >= n:
            break
        if pos + 2 > n:
            break
        offset = data[pos] | (data[pos + 1] << 8)
        pos += 2
        mlen = (token & 0x0F) + 4
        if (token & 0x0F) == 15:
            while pos < n:
                b = data[pos]; pos += 1
                mlen += b
                if b != 255:
                    break
        start = len(out) - offset
        if start < 0:
            break
        for i in range(mlen):
            out.append(out[start + i])
    if expected and len(out) >= expected:
        return bytes(out[:expected])
    return bytes(out)


# ---------------------------------------------------------------------------
# transparent page compression  (FIL_PAGE_COMPRESSED, 0x000E)
# ---------------------------------------------------------------------------
def decompress_page(pg: bytes, page_size: int = 0) -> bytes:
    """Undo transparent page compression.  Non-compressed pages pass through.

    Layout of a compressed page (fil0fil.h):
        [FIL header 38B][compression info 8B][compressed payload]
    The 8-byte info at offset 26 holds:
        algorithm(1)  original_type(1)  original_size(2)  compress_size(2)
    We rebuild the original FIL header (type restored, checksum zeroed) and
    append the decompressed payload so the record decoder sees a normal page.
    """
    ps = page_size or len(pg)
    if len(pg) < 38:
        return pg
    ptype = struct.unpack_from(">H", pg, _F_PAGE_TYPE)[0]
    if ptype != FIL_PAGE_COMPRESSED:
        # leave encrypted pages to the caller; everything else passes through
        return pg
    if len(pg) < 38:
        return pg
    algorithm = pg[26]
    original_type = struct.unpack_from(">H", pg, 27)[0]
    original_size = struct.unpack_from(">H", pg, 29)[0]
    compress_size = struct.unpack_from(">H", pg, 31)[0]
    payload = pg[38:38 + compress_size]
    if algorithm == 1:                       # zlib
        raw = zlib.decompress(payload, -15) if payload[:2] == b"\x78\x9c" else \
            zlib.decompress(payload)
    elif algorithm == 2:                     # lz4
        raw = lz4_decompress(payload, original_size)
    else:
        raise PageError("unknown page compression algorithm %d" % algorithm)
    if original_size and len(raw) > original_size:
        raw = raw[:original_size]
    # rebuild a plain FIL header: copy first 24 bytes, restore original type,
    # zero the checksum field (offset 0..3) - the record decoder does not
    # re-verify the checksum of a page we just decompressed.
    head = bytearray(pg[:24])
    struct.pack_into(">H", head, _F_PAGE_TYPE, original_type or FIL_PAGE_INDEX)
    return bytes(head) + raw


def is_encrypted(pg: bytes) -> bool:
    if len(pg) < 26:
        return False
    t = struct.unpack_from(">H", pg, _F_PAGE_TYPE)[0]
    return t in (FIL_PAGE_ENCRYPTED, FIL_PAGE_COMPRESSED_ENCRYPTED)


# ---------------------------------------------------------------------------
# B-tree navigation  (distilled from ibd2sql FIND_LEAF_PAGE_FROM_ROOT / INODE)
# ---------------------------------------------------------------------------
def walk_leaf_chain(scanner, start: int) -> Iterator[int]:
    """Yield leaf page numbers following ``FIL_PAGE_NEXT`` (offset 12).

    This is the fast path InnoDB itself uses to scan a clustered index: each
    leaf page links to the next leaf, so we read only data pages and never
    touch non-leaf B-tree nodes or secondary indexes.  ``start`` is the first
    leaf (use :func:`find_leaf_from_root` to find it)."""
    page = start
    seen = set()
    while page and page != UINT32_MAX and page not in seen:
        seen.add(page)
        yield page
        pg = scanner.page(page)
        if len(pg) < 16:
            break
        nxt = struct.unpack_from(">I", pg, _F_NEXT)[0]
        if nxt == page:
            break
        page = nxt


def find_root_from_inode(scanner) -> Optional[int]:
    """Locate the clustered-index root page from the INODE entry.

    Page 2 of a file-per-table .ibd is the first INODE page.  Each 192-byte
    segment entry carries ``FSEG_FRAG_ARR`` (32 × 4-byte page numbers); the
    first non-zero one is the root page of the segment's fragment list, which
    for the clustered index is the B-tree root.  8.0 (SDI in the tablespace)
    keeps the clustered index in segment slot 0 and the SDI index in slot 1;
    5.7 has no SDI so slot 0 is the clustered index."""
    inode_page = 2
    while inode_page and inode_page != UINT32_MAX:
        pg = scanner.page(inode_page)
        if len(pg) < 50 + SEG_SIZE:
            break
        # 8.0 (SDI in tablespace) keeps the clustered index in segment slot 1
        # and the SDI index in slot 0; 5.7 has no SDI so slot 0 is clustered.
        # Try slot 1 first, then 0, and validate the candidate is an INDEX
        # page so an SDI root (FIL_PAGE_SDI) is not mistaken for the data root.
        for slot in (1, 0):
            base = 50 + slot * SEG_SIZE
            seg = pg[base:base + SEG_SIZE]
            if len(seg) < 68:
                continue
            magic = struct.unpack_from(">I", seg, 60)[0]
            if magic != FSEG_MAGIC:
                continue
            frag_off = base + 64
            for i in range(32):
                pno = struct.unpack_from(">I", pg, frag_off + i * 4)[0]
                if not pno or pno == UINT32_MAX:
                    continue
                cand = scanner.page(pno)
                if len(cand) >= 26 and \
                        struct.unpack_from(">H", cand, 24)[0] == FIL_PAGE_INDEX:
                    return pno
        # next INODE page (FIL header PREV/NEXT at offset 12)
        if len(pg) >= 16:
            inode_page = struct.unpack_from(">I", pg, _F_NEXT)[0]
        else:
            break
    return None


def find_leaf_from_root(scanner, root: int) -> int:
    """Descend a B+tree from the root to its left-most leaf page.

    Non-leaf (level > 0) INDEX pages store, after each key, a 4-byte child
    page pointer.  We follow the first user record's child pointer down until
    we reach a level-0 (leaf) page.  This mirrors ibd2sql's
    ``FIND_LEAF_PAGE_FROM_ROOT``."""
    page = root
    seen = set()
    while page and page != UINT32_MAX and page not in seen:
        seen.add(page)
        pg = scanner.page(page)
        if len(pg) < 66:
            return page
        level = struct.unpack_from(">H", pg, _F_PAGE_LEVEL)[0]
        if level == 0:
            return page
        # non-leaf: the first child pointer sits just after the infimum record.
        # infimum is at offset 99; its "next" gives the first node_ptr record;
        # the child page is the 4 bytes right after that record's key header.
        nxt = struct.unpack_from(">h", pg, 97)[0] if len(pg) > 99 else 0
        child_rec = 99 + nxt
        if child_rec + 9 > len(pg):
            return page
        # node_ptr record: 5-byte header + key + 4-byte child page number.
        # We take the 4 bytes at the record tail; for the left-most child the
        # key is empty so the child pointer immediately follows the header.
        child = struct.unpack_from(">I", pg, child_rec + 5)[0] \
            if len(pg) >= child_rec + 9 else 0
        if not child or child == UINT32_MAX:
            return page
        page = child
    return page


__all__ = [
    "PageError", "lz4_decompress", "decompress_page", "is_encrypted",
    "walk_leaf_chain", "find_root_from_inode", "find_leaf_from_root",
    "FIL_PAGE_INDEX", "UINT32_MAX",
]
