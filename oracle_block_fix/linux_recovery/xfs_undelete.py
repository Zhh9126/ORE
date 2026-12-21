"""XfsUndelete: scan an XFS filesystem image (or block device) and rebuild
file content - both live files (damaged-FS recovery) and recently deleted
files (rm) via the XFS log.

How XFS deletion works (and why recovery differs from ext4):
  `rm` unlinks the dirent and xfs_ifree() clears di_mode/di_nlink AND drops
  the extent map from the on-disk inode (fork zeroed, di_nextents -> 0).
  Unlike ext4, the block map is *gone* from the inode - so an inode scan
  alone cannot rebuild a deleted file.  The pre-deletion inode image
  (core + extent fork, copied verbatim on every inode flush) survives in
  the XFS log (sb_logstart..+sb_logblocks) until it wraps.  We therefore
  recover deleted files by mining the log for inode images whose on-disk
  counterpart is already freed, then reading their data blocks (still
  physically present, just marked free) from the filesystem.

Live files (mode!=0, nlink>0) are recovered straight from their on-disk
extent fork - the path used when a filesystem is damaged but the AGs and
inodes are intact.

All on-disk structures are big-endian.  Dependency-free parser.

Verified against real mkfs.xfs images (mount/rm/scan) in the test suite.
"""
from __future__ import annotations

import struct
from pathlib import Path
from typing import Dict, List, Optional, Tuple

XFS_SB_MAGIC = 0x58465342          # "XFSB"
XFS_INO_MAGIC = 0x494E             # "IN" - inode core magic
# format constants as observed on disk (root dir inline = 1, extent file = 2)
XFS_DINODE_FMT_DEV = 0
XFS_DINODE_FMT_LOCAL = 1
XFS_DINODE_FMT_EXTENTS = 2
XFS_DINODE_FMT_BTREE = 3

# XFS inode core field offsets - byte-calibrated against a real mkfs.xfs
# (crc=1) image, not against memory:
#   magic u16 @0, mode u16 @2, version u8 @4 (=3 on v5 fs), format u8 @5,
#   uid u32 @8, gid u32 @12, nlink u32 @16, atime/mtime/ctime 8B @32/40/48,
#   size u64 @56, nblocks u64 @64, extsize u32 @72, nextents u32 @76,
#   anextents u16 @80, forkoff u8 @82, aformat u8 @83, dmevmask @84,
#   gen @92;  v3 only: crtime @144, di_ino u64 @152, uuid @160..175.
INO_MODE = 2
INO_VERSION = 4
INO_FORMAT = 5
INO_UID = 8
INO_GID = 12
INO_NLINK = 16
INO_SIZE = 56
INO_NBLOCKS = 64
INO_NEXTENTS = 76
INO_FORKOFF = 82
# data fork offset in the literal area
FORK_OFF_V2 = 100
FORK_OFF_V3 = 176


def _be16(b: bytes, o: int) -> int:
    return struct.unpack_from(">H", b, o)[0]


def _be32(b: bytes, o: int) -> int:
    return struct.unpack_from(">I", b, o)[0]


def _be64(b: bytes, o: int) -> int:
    return struct.unpack_from(">Q", b, o)[0]


class XfsInode:
    """Parsed XFS inode core (fields we need only)."""

    __slots__ = ("offset", "ino", "mode", "version", "fmt", "uid", "gid",
                 "nlink", "size", "nextents", "forkoff", "gen", "raw")

    def __init__(self, offset: int, raw: bytes):
        self.offset = offset
        self.raw = raw
        self.mode = _be16(raw, INO_MODE)
        self.version = raw[INO_VERSION]        # u8
        self.fmt = raw[INO_FORMAT]             # u8
        self.uid = _be32(raw, INO_UID)
        self.gid = _be32(raw, INO_GID)
        self.nlink = _be32(raw, INO_NLINK)
        self.size = _be64(raw, INO_SIZE)
        self.nextents = (_be64(raw, 24) if self.version == 3 and
                         _be64(raw, 120) & (1 << 4) else
                         _be32(raw, INO_NEXTENTS))
        self.forkoff = raw[INO_FORKOFF]
        self.gen = _be32(raw, 92)
        if self.version >= 3:
            self.ino = _be64(raw, 152)
        else:
            # v2 inodes carry their number implicitly (offset/ag)
            self.ino = 0

    @property
    def is_regular(self) -> bool:
        return (self.mode & 0xF000) == 0x8000

    @property
    def is_dir(self) -> bool:
        return (self.mode & 0xF000) == 0x4000

    @property
    def is_freed(self) -> bool:
        return self.mode == 0 and self.nlink == 0

    @property
    def fork_offset(self) -> int:
        return FORK_OFF_V3 if self.version >= 3 else FORK_OFF_V2


def decode_bmbt_rec(rec: bytes) -> Tuple[int, int, int, int]:
    """Decode one 128-bit big-endian bmap extent record.
    Returns (startoff, startblock, blockcount, flag)."""
    l0, l1 = struct.unpack(">QQ", rec)
    flag = l0 >> 63
    startoff = (l0 >> 9) & ((1 << 54) - 1)
    startblock = ((l0 & 0x1FF) << 43) | (l1 >> 21)
    blockcount = l1 & 0x1FFFFF
    return startoff, startblock, blockcount, flag



def _crc32c(data: bytes) -> int:
    """Return the reflected Castagnoli CRC32C used by XFS metadata."""
    crc = 0xFFFFFFFF
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = (crc >> 1) ^ (0x82F63B78 if crc & 1 else 0)
    return crc ^ 0xFFFFFFFF


def verify_xfs_crc32c(raw: bytes, crc_offset: int) -> bool:
    """Verify a little-endian XFS CRC32C with its checksum field zeroed."""
    if (not isinstance(crc_offset, int) or isinstance(crc_offset, bool) or
            crc_offset < 0 or crc_offset + 4 > len(raw)):
        raise ValueError("invalid XFS checksum field offset")
    expected = struct.unpack_from("<I", raw, crc_offset)[0]
    checked = bytearray(raw)
    checked[crc_offset:crc_offset + 4] = bytes(4)
    return _crc32c(checked) == expected

XFS_SB_FEAT_RO_COMPAT_REFLINK = 1 << 2


def decode_superblock_features(sb: bytes) -> Dict[str, object]:
    """Decode v5 read-only-compatible features relevant to recovery."""
    if len(sb) < 224 or _be32(sb, 0) != XFS_SB_MAGIC:
        raise ValueError("invalid XFS superblock feature buffer")
    version = _be16(sb, 100) & 0x0F
    features = _be32(sb, 212) if version == 5 else 0
    return {
        "version": version,
        "features_ro_compat": features,
        "reflink_enabled": bool(features & XFS_SB_FEAT_RO_COMPAT_REFLINK),
        "refcount_btree_required": bool(features & XFS_SB_FEAT_RO_COMPAT_REFLINK),
        "refcount_btree_verified": False,
    }
def validate_inode_candidate(raw: bytes, inode_size: int, max_size: int = 1 << 40) -> None:
    """Validate an XFS inode core and inline fork before admitting a scan candidate."""
    if (not isinstance(raw, (bytes, bytearray)) or isinstance(inode_size, bool)
            or not isinstance(inode_size, int) or inode_size not in (256, 512, 1024, 2048)
            or len(raw) != inode_size):
        raise ValueError("invalid XFS inode buffer or declared inode size")
    if raw[:2] != b"IN":
        raise ValueError("invalid XFS inode magic")
    version = raw[INO_VERSION]
    if version not in (2, 3):
        raise ValueError("unsupported XFS inode version")
    fork_start = FORK_OFF_V3 if version == 3 else FORK_OFF_V2
    if inode_size < fork_start + 4:
        raise ValueError("XFS inode is too small for its data fork")
    fmt = raw[INO_FORMAT]
    if fmt not in (XFS_DINODE_FMT_DEV, XFS_DINODE_FMT_LOCAL,
                   XFS_DINODE_FMT_EXTENTS, XFS_DINODE_FMT_BTREE):
        raise ValueError("unsupported XFS inode fork format")
    mode = _be16(raw, INO_MODE)
    nlink = _be32(raw, INO_NLINK)
    if mode == 0:
        if nlink != 0:
            raise ValueError("freed XFS inode has nonzero link count")
    elif (mode & 0xF000) not in (0x1000, 0x2000, 0x4000, 0x6000, 0x8000, 0xA000, 0xC000):
        raise ValueError("invalid XFS inode file type")
    size = _be64(raw, INO_SIZE)
    if isinstance(max_size, bool) or not isinstance(max_size, int) or max_size < 0:
        raise ValueError("invalid XFS inode size limit")
    if size > max_size:
        raise ValueError("XFS inode size exceeds recovery limit")
    forkoff = raw[INO_FORKOFF]
    fork_bytes = inode_size - fork_start
    if forkoff and forkoff * 8 > fork_bytes:
        raise ValueError("XFS attribute fork offset exceeds inode bounds")
    data_bytes = forkoff * 8 if forkoff else fork_bytes
    nextents = (_be64(raw, 24) if version == 3 and (_be64(raw, 120) & (1 << 4))
                else _be32(raw, INO_NEXTENTS))
    if fmt == XFS_DINODE_FMT_EXTENTS and nextents * 16 > data_bytes:
        raise ValueError("XFS extent count exceeds inline data fork")
    if fmt == XFS_DINODE_FMT_BTREE:
        if data_bytes < 4:
            raise ValueError("XFS B-tree root exceeds inline data fork")
        level, count = struct.unpack_from(">HH", raw, fork_start)
        capacity = (data_bytes - 4) // 16
        if not 1 <= level <= 64 or not 1 <= count <= capacity:
            raise ValueError("invalid XFS inline B-tree root geometry")
    if fmt == XFS_DINODE_FMT_LOCAL and size > data_bytes:
        raise ValueError("XFS local data exceeds inline data fork")


class XfsUndelete:
    """Read-only XFS image scanner / recovery engine."""

    def __init__(self, image: str, *, offset: int = 0, length=None):
        self.path = image
        if length is None:
            if offset != 0:
                raise ValueError("partition offset requires length")
            self.f = open(image, "rb")
        else:
            from linux_recovery.partition_view import PartitionView
            self.f = PartitionView(image, offset, length)
        try:
            self._read_superblock()
        except Exception:
            self.f.close()
            raise

    # -- context manager (same usage style as Ext4Undelete) ---------------
    def __enter__(self) -> "XfsUndelete":
        return self

    def __exit__(self, *exc) -> None:
        self.f.close()

    def close(self) -> None:
        self.f.close()

    # ----------------------------------------------------------- superblock
    def _read_superblock(self) -> None:
        self.f.seek(0)
        sb = self.f.read(512)
        if len(sb) < 128 or _be32(sb, 0) != XFS_SB_MAGIC:
            raise ValueError("not an XFS filesystem (bad magic)")
        self.sb_blocksize = _be32(sb, 4)
        if (self.sb_blocksize < 512 or self.sb_blocksize > 65536 or
                self.sb_blocksize & (self.sb_blocksize - 1)):
            raise ValueError("invalid XFS filesystem block size")
        self.sb_dblocks = _be64(sb, 8)
        if self.sb_dblocks <= 0:
            raise ValueError("invalid XFS data block count")
        self.sb_logstart = _be64(sb, 48)
        self.sb_rootino = _be64(sb, 56)
        self.sb_uuid = bytes(sb[32:48])
        self.sb_agblocks = _be32(sb, 84)
        self.sb_agcount = _be32(sb, 88)
        self.sb_logblocks = _be32(sb, 96)
        self.sb_versionnum = _be16(sb, 100)
        self.sb_sectsize = _be16(sb, 102)
        self.sb_inodesize = _be16(sb, 104)
        self.sb_inopblock = _be16(sb, 106)
        self.sb_agblklog = sb[124]
        if (not self.sb_agblocks or not self.sb_agcount or
                self.sb_agblklog != (self.sb_agblocks - 1).bit_length() or
                (self.sb_agcount - 1) * self.sb_agblocks >= self.sb_dblocks or
                self.sb_agcount * self.sb_agblocks < self.sb_dblocks):
            raise ValueError("invalid XFS allocation group geometry")
        if (self.sb_sectsize < 512 or self.sb_sectsize > self.sb_blocksize or
                self.sb_sectsize & (self.sb_sectsize - 1) or
                self.sb_inodesize not in (256, 512, 1024, 2048) or
                self.sb_inodesize > self.sb_blocksize // 2 or
                self.sb_blocksize % self.sb_inodesize or
                self.sb_inopblock != self.sb_blocksize // self.sb_inodesize):
            raise ValueError("invalid XFS sector or inode size")
        self.sb_version = self.sb_versionnum & 0x0F
        feature_info = decode_superblock_features(sb)
        self.sb_features_ro_compat = feature_info['features_ro_compat']
        self.reflink_enabled = feature_info['reflink_enabled']
        if self.sb_version not in (4, 5):
            raise ValueError("unsupported XFS superblock version")
        if self.sb_version == 5 and self.sb_inodesize < 512:
            raise ValueError("XFS v5 inode size below 512 bytes is unsupported")
        self.block_size = self.sb_blocksize
        self.image_size = self.sb_dblocks * self.block_size
        self.f.seek(0, 2)
        self.source_size = self.f.tell()
        if self.source_size < self.image_size:
            raise ValueError("truncated XFS image: declared data area exceeds source")
        # log region (in fs blocks; sb_logstart==0 -> external device)
        self.log_first = (self._physical_block(self.sb_logstart, self.sb_logblocks)
                          if self.sb_logstart else 0)
        self.log_nblocks = self.sb_logblocks

    # -------------------------------------------------------------- helpers
    def _physical_block(self, fsblock: int, count: int = 1) -> int:
        """Convert an AG-encoded XFS fsblock to a linear image block."""
        if (isinstance(fsblock, bool) or not isinstance(fsblock, int) or
                isinstance(count, bool) or not isinstance(count, int) or
                fsblock < 0 or count <= 0):
            raise ValueError("invalid XFS filesystem block range")
        ag = fsblock >> self.sb_agblklog
        block = fsblock & ((1 << self.sb_agblklog) - 1)
        physical = ag * self.sb_agblocks + block
        if (count <= 0 or ag >= self.sb_agcount or
                block + count > self.sb_agblocks or
                physical + count > self.sb_dblocks):
            raise ValueError("XFS extent outside allocation group or filesystem")
        return physical

    def read_block(self, block_no: int, count: int = 1) -> bytes:
        if (isinstance(block_no, bool) or not isinstance(block_no, int) or
                isinstance(count, bool) or not isinstance(count, int) or
                block_no < 0 or count <= 0 or
                block_no + count > self.sb_dblocks):
            raise ValueError("XFS block read outside declared data area")
        return self.read_bytes(block_no * self.block_size,
                               count * self.block_size)

    def read_bytes(self, off: int, n: int) -> bytes:
        if (isinstance(off, bool) or not isinstance(off, int) or
                isinstance(n, bool) or not isinstance(n, int) or
                off < 0 or n < 0 or off + n > self.image_size):
            raise ValueError("XFS byte read outside declared data area")
        self.f.seek(off)
        raw = self.f.read(n)
        if len(raw) != n:
            raise ValueError("truncated XFS source read")
        return raw

    def _in_log_region(self, block_no: int, count: int = 1) -> bool:
        if not self.log_first or not self.log_nblocks or count <= 0:
            return False
        return (block_no < self.log_first + self.log_nblocks and
                block_no + count > self.log_first)

    # ------------------------------------------------------------- extents
    def _walk_extents(self, raw: bytes, base: int, fmt: int,
                      depth_level: int = -1, expected_owner=None) -> List[Tuple[int, int, int]]:
        """Walk the inode's four-byte bmdr root, then external BMAP nodes."""
        if fmt != XFS_DINODE_FMT_BTREE:
            return []
        end = base + raw[INO_FORKOFF] * 8 if raw[INO_FORKOFF] else len(raw)
        if not base + 4 <= end <= len(raw):
            raise ValueError("invalid XFS B-tree root fork bounds")
        level, count = struct.unpack_from(">HH", raw, base)
        capacity = (end - base - 4) // 16  # 8-byte key plus 8-byte pointer
        if not 1 <= level <= 64 or not 1 <= count <= capacity:
            raise ValueError("invalid XFS B-tree root level or count")
        keys = [_be64(raw, base + 4 + index * 8) for index in range(count)]
        if any(keys[index] >= keys[index + 1] for index in range(len(keys) - 1)):
            raise ValueError("XFS B-tree root keys are not strictly increasing")
        pointers = base + 4 + capacity * 8
        seen = set()
        sibling_blocks = {}
        result = []
        for index in range(count):
            pointer = _be64(raw, pointers + index * 8)
            child = self._read_bmbt_child(pointer, level - 1, seen,
                                          expected_owner, sibling_blocks)
            if child and min(item[0] for item in child) != keys[index]:
                raise ValueError("XFS B-tree root separator key does not match child")
            result += child
        nullfsblock = (1 << 64) - 1
        for tree_level, blocks in sibling_blocks.items():
            for index, (block, left, right) in enumerate(blocks):
                expected_left = blocks[index - 1][0] if index else nullfsblock
                expected_right = blocks[index + 1][0] if index + 1 < len(blocks) else nullfsblock
                if left != expected_left or right != expected_right:
                    raise ValueError("XFS B-tree sibling links are inconsistent")
        return result

    def _read_bmbt_child(self, pointer: int, level: int, seen: set,
                         expected_owner=None, sibling_blocks=None) -> List[Tuple[int, int, int]]:
        if not pointer or pointer in seen:
            raise ValueError("null, repeated or cyclic XFS B-tree pointer")
        seen.add(pointer)
        block = self._physical_block(pointer)
        if self._in_log_region(block):
            raise ValueError("XFS B-tree pointer overlaps internal log")
        return self._walk_bmbt_block(self.read_block(block), level, seen,
                                     expected_block=pointer, expected_owner=expected_owner,
                                     sibling_blocks=sibling_blocks)

    def _walk_bmbt_block(self, blk: bytes, expected_level=None, seen=None,
                         expected_block=None, expected_owner=None,
                         sibling_blocks=None) -> List[Tuple[int, int, int]]:
        if len(blk) != self.block_size:
            raise ValueError("truncated XFS B-tree block")
        magic = blk[:4]
        expected_magic = b"BMA3" if self.sb_version == 5 else b"BMAP"
        if magic != expected_magic:
            raise ValueError("invalid XFS B-tree block magic")
        # Long-pointer btree headers include siblings. CRC-enabled v5
        # headers additionally include block identity, owner and checksum.
        header = 72 if magic == b"BMA3" else 24
        if magic == b"BMA3":
            if not verify_xfs_crc32c(blk, 64):
                raise ValueError("XFS B-tree CRC32C checksum mismatch")
            recorded_block = _be64(blk, 24)
            recorded_uuid = bytes(blk[40:56])
            recorded_owner = _be64(blk, 56)
            if expected_block is not None and recorded_block != expected_block:
                raise ValueError("XFS B-tree block address identity mismatch")
            if recorded_uuid != self.sb_uuid:
                raise ValueError("XFS B-tree block UUID mismatch")
            if expected_owner is not None and recorded_owner != expected_owner:
                raise ValueError("XFS B-tree owner inode mismatch")
        level, count = struct.unpack_from(">HH", blk, 4)
        if expected_block is not None and sibling_blocks is not None:
            left_sibling, right_sibling = struct.unpack_from(">QQ", blk, 8)
            sibling_blocks.setdefault(level, []).append(
                (expected_block, left_sibling, right_sibling))
        capacity = (len(blk) - header) // 16
        if (not 0 <= level < 64 or not 1 <= count <= capacity or
                (expected_level is not None and level != expected_level)):
            raise ValueError("invalid XFS B-tree level or record count")
        if level == 0:
            result = []
            previous_end = 0
            for index in range(count):
                offset = header + index * 16
                logical, block, length, flag = decode_bmbt_rec(blk[offset:offset + 16])
                if not length:
                    raise ValueError("zero-length XFS B-tree extent")
                if logical < previous_end:
                    raise ValueError("XFS B-tree leaf extents overlap or are out of order")
                previous_end = logical + length
                if not flag:
                    result.append((logical, block, length))
            return result
        keys = [_be64(blk, header + index * 8) for index in range(count)]
        if any(keys[index] >= keys[index + 1] for index in range(len(keys) - 1)):
            raise ValueError("XFS B-tree internal keys are not strictly increasing")
        pointers = header + capacity * 8
        seen = seen if seen is not None else set()
        result = []
        for index in range(count):
            pointer = _be64(blk, pointers + index * 8)
            if pointer in (0, (1 << 64) - 1):
                raise ValueError("XFS B-tree contains an invalid child pointer")
            child_extents = self._read_bmbt_child(
                pointer, level - 1, seen, expected_owner, sibling_blocks)
            if child_extents and min(item[0] for item in child_extents) != keys[index]:
                raise ValueError("XFS B-tree separator key does not match child extent")
            result += child_extents
        return result

    def inode_extents(self, ino: XfsInode,
                      nextents: Optional[int] = None
                      ) -> List[Tuple[int, int, int]]:
        """Decode the data fork extent map of an inode."""
        n = nextents if nextents is not None else ino.nextents
        if ino.fmt == XFS_DINODE_FMT_EXTENTS:
            base = ino.fork_offset
            end = base + ino.forkoff * 8 if ino.forkoff else len(ino.raw)
            if not base <= end <= len(ino.raw) or n < 0 or n * 16 > end - base:
                raise ValueError("XFS extent count exceeds data fork")
            out: List[Tuple[int, int, int]] = []
            for i in range(n):
                off = base + i * 16
                if off + 16 > len(ino.raw):
                    break
                so, sb, bc, _fl = decode_bmbt_rec(ino.raw[off:off + 16])
                if not _fl:
                    out.append((so, sb, bc))
            return out
        if ino.fmt == XFS_DINODE_FMT_BTREE:
            return self._walk_extents(ino.raw, ino.fork_offset,
                                      XFS_DINODE_FMT_BTREE,
                                      expected_owner=ino.ino if ino.version >= 3 else None)
        return []

    # --------------------------------------------------------- file content
    def read_file_data(self, ino: XfsInode,
                       nextents: Optional[int] = None,
                       max_size: int = 8 * 1024 * 1024 * 1024) -> bytes:
        """Reconstruct file bytes from an extent map."""
        if _be16(ino.raw, 90) & 1:
            raise ValueError("XFS realtime data requires the separate realtime device")
        size = ino.size
        if size <= 0:
            return b""
        if size > max_size:
            raise ValueError("inode too large (%d bytes) for recovery" % size)
        bs = self.block_size
        data = bytearray(size)
        extents = sorted(self.inode_extents(ino, nextents),
                         key=lambda e: e[0])
        previous_end = 0
        for so, sb, bc in extents:
            if (isinstance(so, bool) or not isinstance(so, int) or
                    isinstance(sb, bool) or not isinstance(sb, int) or
                    isinstance(bc, bool) or not isinstance(bc, int) or
                    so < 0 or bc <= 0 or sb < 0 or
                    so + bc > (1 << 54)):
                raise ValueError("invalid XFS logical extent range")
            if so < previous_end:
                raise ValueError("overlapping XFS logical extents")
            previous_end = so + bc
            if so * bs >= size or sb == 0:
                continue
            physical = self._physical_block(sb, bc)
            if self._in_log_region(physical, bc):
                raise ValueError("XFS data extent overlaps internal log")
            start = so * bs
            if start >= size:
                continue
            want = min(bc * bs, size - start)
            raw = self.read_bytes(physical * bs, want)
            if len(raw) != want:
                raise ValueError("truncated XFS data extent")
            data[start:start + want] = raw
        return bytes(data)

    # ------------------------------------------------------------ inode scan
    def _scan_inodes_disk(self, progress: Optional[callable] = None
                          ) -> List[XfsInode]:
        """Brute-scan the data area at inode-size granularity for inode
        cores (IN magic + plausible fields).  The log region is skipped -
        inode copies living there are handled by scan_log()."""
        found: List[XfsInode] = []
        isz = self.sb_inodesize
        total = self.sb_dblocks
        nblocks = total
        step = isz
        pos = 0
        CH = 64 * 1024 * 1024
        blk_of = lambda off: off // self.block_size
        while pos < self.image_size:
            n = min(CH, self.image_size - pos)
            buf = self.read_bytes(pos, n)
            if not self._in_log_region(blk_of(pos), blk_of(pos + n - 1) + 1
                                       - blk_of(pos) + 0):
                # fast path: chunk fully outside the log
                self._scan_buf_inodes(buf, pos, isz, found)
            else:
                # scan per-inode so we can skip log blocks precisely
                for o in range(0, n, step):
                    bno = (pos + o) // self.block_size
                    if self._in_log_region(bno):
                        continue
                    raw = buf[o:o + isz]
                    if len(raw) < isz:
                        break
                    self._maybe_inode(raw, pos + o, found)
            if progress:
                progress(pos + n, self.image_size)
            pos += n
        return found

    def _scan_buf_inodes(self, buf: bytes, base: int, isz: int,
                         found: List[XfsInode]) -> None:
        for o in range(0, len(buf) - isz + 1, isz):
            raw = buf[o:o + isz]
            self._maybe_inode(raw, base + o, found)

    def _maybe_inode(self, raw: bytes, off: int, found: List[XfsInode]) -> None:
        try:
            validate_inode_candidate(raw, self.sb_inodesize)
        except (ValueError, struct.error, TypeError):
            return
        fmt = raw[INO_FORMAT]
        if fmt not in (XFS_DINODE_FMT_LOCAL, XFS_DINODE_FMT_EXTENTS,
                       XFS_DINODE_FMT_BTREE):
            return
        found.append(XfsInode(off, raw))

    # ------------------------------------------------------------- log mining
    def scan_log(self) -> List[XfsInode]:
        """Mine the XFS log for inode images with a live extent map.

        Every inode flush copies the full core + literal area into the
        log, so the log holds *historical* inode versions - including the
        last pre-deletion state (nlink>0, extents intact) of rm'd files.
        """
        if not self.log_first or not self.log_nblocks:
            return []
        raw = self.read_block(self.log_first, self.log_nblocks)
        isz = self.sb_inodesize
        found: List[XfsInode] = []
        for o in range(0, len(raw) - isz + 1, 8):
            if raw[o:o + 2] != b"IN":
                continue
            img = raw[o:o + isz]
            if len(img) != isz:
                break
            try:
                validate_inode_candidate(img, isz)
            except (ValueError, struct.error, TypeError):
                continue
            ver = img[INO_VERSION]
            fmt = img[INO_FORMAT]
            if ver != 3 or fmt not in (XFS_DINODE_FMT_EXTENTS, XFS_DINODE_FMT_BTREE):
                continue
            nlink = _be32(img, INO_NLINK)
            size = _be64(img, INO_SIZE)
            nextents = XfsInode(0, img).nextents
            if nlink == 0 or size == 0 or nextents == 0:
                continue
            found.append(XfsInode(self.log_first * self.block_size + o, img))
        # keep the last (most recent = highest offset) image per inode no
        latest: Dict[int, XfsInode] = {}
        for ino in found:
            latest[ino.ino] = ino        # scan is in ascending log order
        return list(latest.values())

    def scan_refcount_btrees(self, *, strict=False):
        """Validate every AG refcount tree on reflink-enabled v5 filesystems."""
        if not self.reflink_enabled:
            return {"enabled": False, "verified": True, "records": [], "errors": []}
        from linux_recovery.xfs_refcount import parse_agf, walk_refcount_tree
        records = []
        errors = []
        for agno in range(self.sb_agcount):
            ag_start = agno * self.sb_agblocks
            expected_length = min(self.sb_agblocks, self.sb_dblocks - ag_start)
            try:
                agf_offset = (ag_start + 1) * self.block_size
                agf_raw = self.read_bytes(agf_offset, self.sb_sectsize)
                agf = parse_agf(agf_raw, agno=agno, expected_uuid=self.sb_uuid,
                                sector_size=self.sb_sectsize,
                                expected_length=expected_length)
                if agf['levels'] == 0:
                    continue
                ag_records = walk_refcount_tree(
                    lambda group, block: self.read_block(
                        (group << self.sb_agblklog) | block),
                    root=agf['root'], levels=agf['levels'], agno=agno,
                    ag_length=expected_length, block_size=self.block_size,
                    expected_uuid=self.sb_uuid, ag_start_block=ag_start)
                records.extend(ag_records)
            except (ValueError, OSError) as exc:
                errors.append({"agno": agno, "reason": str(exc)})
                if strict:
                    raise
        return {"enabled": True, "verified": not errors,
                "records": records, "errors": errors,
                "allocation_groups_checked": self.sb_agcount}

    def shared_extent_ranges(self, ino: XfsInode, inventory=None):
        """Map an inode's physical extents to verified shared-refcount ranges."""
        inventory = inventory or self.scan_refcount_btrees()
        if not inventory.get('enabled') or not inventory.get('records'):
            return []
        by_ag = {}
        for record in inventory['records']:
            if record['refcount'] > 1 and not record['cow_staging']:
                by_ag.setdefault(record['agno'], []).append(record)
        output = []
        for logical, physical, count in self.inode_extents(ino):
            agno = physical >> self.sb_agblklog
            agbno = physical & ((1 << self.sb_agblklog) - 1)
            end = agbno + count
            for record in by_ag.get(agno, []):
                left = max(agbno, record['startblock'])
                right = min(end, record['startblock'] + record['blockcount'])
                if left < right:
                    output.append({"logical_block": logical + left - agbno,
                                   "agno": agno, "startblock": left,
                                   "blockcount": right - left,
                                   "refcount": record['refcount']})
        return output

    # ---------------------------------------------------------------- scan
    def scan(self, outdir: str, progress: Optional[callable] = None,
             report_path: Optional[str] = None) -> List[Dict[str, object]]:
        """Recover files into outdir.

        1. live regular files (mode!=0, nlink>0, size>0) from their
           on-disk extent fork  -> rec_<ino>.bin
        2. deleted files: log-mined pre-deletion inode images whose
           on-disk inode is freed/absent -> rec_log_<ino>.bin
        Returns result dicts in the same shape as Ext4Undelete.scan().
        """
        out = Path(outdir)
        out.mkdir(parents=True, exist_ok=True)
        results: List[Dict[str, object]] = []

        refcount_inventory = self.scan_refcount_btrees()
        disk = self._scan_inodes_disk()
        live = [i for i in disk if i.is_regular and i.nlink > 0
                and i.size > 0]
        freed = [i for i in disk if i.is_freed]
        freed_inos = {i.ino for i in freed} \
            if self.sb_version >= 3 else set()

        # honest reporting: freed inodes (mode/nlink cleared) cannot be
        # rebuilt from disk - xfs_ifree zeroed their extent fork; they are
        # listed so the operator knows what existed and what was lost
        for ino in freed:
            results.append({
                "inode": ino.ino or ino.offset,
                "size": 0,
                "mode": 0,
                "extent_based": False,
                "recovered": False,
                "output": "",
                "error": "freed on disk: extent fork zeroed by xfs_ifree; "
                         "data blocks carved separately if signature known",
                "source": "disk",
                "reflink_enabled": self.reflink_enabled,
"""XfsUndelete: scan an XFS filesystem image (or block device) and rebuild
file content - both live files (damaged-FS recovery) and recently deleted
files (rm) via the XFS log.

How XFS deletion works (and why recovery differs from ext4):
  `rm` unlinks the dirent and xfs_ifree() clears di_mode/di_nlink AND drops
  the extent map from the on-disk inode (fork zeroed, di_nextents -> 0).
  Unlike ext4, the block map is *gone* from the inode - so an inode scan
  alone cannot rebuild a deleted file.  The pre-deletion inode image
  (core + extent fork, copied verbatim on every inode flush) survives in
  the XFS log (sb_logstart..+sb_logblocks) until it wraps.  We therefore
  recover deleted files by mining the log for inode images whose on-disk
  counterpart is already freed, then reading their data blocks (still
  physically present, just marked free) from the filesystem.

Live files (mode!=0, nlink>0) are recovered straight from their on-disk
extent fork - the path used when a filesystem is damaged but the AGs and
inodes are intact.

All on-disk structures are big-endian.  Dependency-free parser.

Verified against real mkfs.xfs images (mount/rm/scan) in the test suite.
"""
from __future__ import annotations

import struct
from pathlib import Path
from typing import Dict, List, Optional, Tuple

XFS_SB_MAGIC = 0x58465342          # "XFSB"
XFS_INO_MAGIC = 0x494E             # "IN" - inode core magic
# format constants as observed on disk (root dir inline = 1, extent file = 2)
XFS_DINODE_FMT_DEV = 0
XFS_DINODE_FMT_LOCAL = 1
XFS_DINODE_FMT_EXTENTS = 2
XFS_DINODE_FMT_BTREE = 3

# XFS inode core field offsets - byte-calibrated against a real mkfs.xfs
# (crc=1) image, not against memory:
#   magic u16 @0, mode u16 @2, version u8 @4 (=3 on v5 fs), format u8 @5,
#   uid u32 @8, gid u32 @12, nlink u32 @16, atime/mtime/ctime 8B @32/40/48,
#   size u64 @56, nblocks u64 @64, extsize u32 @72, nextents u32 @76,
#   anextents u16 @80, forkoff u8 @82, aformat u8 @83, dmevmask @84,
#   gen @92;  v3 only: crtime @144, di_ino u64 @152, uuid @160..175.
INO_MODE = 2
INO_VERSION = 4
INO_FORMAT = 5
INO_UID = 8
INO_GID = 12
INO_NLINK = 16
INO_SIZE = 56
INO_NBLOCKS = 64
INO_NEXTENTS = 76
INO_FORKOFF = 82
# data fork offset in the literal area
FORK_OFF_V2 = 100
FORK_OFF_V3 = 176


def _be16(b: bytes, o: int) -> int:
    return struct.unpack_from(">H", b, o)[0]


def _be32(b: bytes, o: int) -> int:
    return struct.unpack_from(">I", b, o)[0]


def _be64(b: bytes, o: int) -> int:
    return struct.unpack_from(">Q", b, o)[0]


class XfsInode:
    """Parsed XFS inode core (fields we need only)."""

    __slots__ = ("offset", "ino", "mode", "version", "fmt", "uid", "gid",
                 "nlink", "size", "nextents", "forkoff", "gen", "raw")

    def __init__(self, offset: int, raw: bytes):
        self.offset = offset
        self.raw = raw
        self.mode = _be16(raw, INO_MODE)
        self.version = raw[INO_VERSION]        # u8
        self.fmt = raw[INO_FORMAT]             # u8
        self.uid = _be32(raw, INO_UID)
        self.gid = _be32(raw, INO_GID)
        self.nlink = _be32(raw, INO_NLINK)
        self.size = _be64(raw, INO_SIZE)
        self.nextents = (_be64(raw, 24) if self.version == 3 and
                         _be64(raw, 120) & (1 << 4) else
                         _be32(raw, INO_NEXTENTS))
        self.forkoff = raw[INO_FORKOFF]
        self.gen = _be32(raw, 92)
        if self.version >= 3:
            self.ino = _be64(raw, 152)
        else:
            # v2 inodes carry their number implicitly (offset/ag)
            self.ino = 0

    @property
    def is_regular(self) -> bool:
        return (self.mode & 0xF000) == 0x8000

    @property
    def is_dir(self) -> bool:
        return (self.mode & 0xF000) == 0x4000

    @property
    def is_freed(self) -> bool:
        return self.mode == 0 and self.nlink == 0

    @property
    def fork_offset(self) -> int:
        return FORK_OFF_V3 if self.version >= 3 else FORK_OFF_V2


def decode_bmbt_rec(rec: bytes) -> Tuple[int, int, int, int]:
    """Decode one 128-bit big-endian bmap extent record.
    Returns (startoff, startblock, blockcount, flag)."""
    l0, l1 = struct.unpack(">QQ", rec)
    flag = l0 >> 63
    startoff = (l0 >> 9) & ((1 << 54) - 1)
    startblock = ((l0 & 0x1FF) << 43) | (l1 >> 21)
    blockcount = l1 & 0x1FFFFF
    return startoff, startblock, blockcount, flag



def _crc32c(data: bytes) -> int:
    """Return the reflected Castagnoli CRC32C used by XFS metadata."""
    crc = 0xFFFFFFFF
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = (crc >> 1) ^ (0x82F63B78 if crc & 1 else 0)
    return crc ^ 0xFFFFFFFF


def verify_xfs_crc32c(raw: bytes, crc_offset: int) -> bool:
    """Verify a little-endian XFS CRC32C with its checksum field zeroed."""
    if (not isinstance(crc_offset, int) or isinstance(crc_offset, bool) or
            crc_offset < 0 or crc_offset + 4 > len(raw)):
        raise ValueError("invalid XFS checksum field offset")
    expected = struct.unpack_from("<I", raw, crc_offset)[0]
    checked = bytearray(raw)
    checked[crc_offset:crc_offset + 4] = bytes(4)
    return _crc32c(checked) == expected

XFS_SB_FEAT_RO_COMPAT_REFLINK = 1 << 2


def decode_superblock_features(sb: bytes) -> Dict[str, object]:
    """Decode v5 read-only-compatible features relevant to recovery."""
    if len(sb) < 224 or _be32(sb, 0) != XFS_SB_MAGIC:
        raise ValueError("invalid XFS superblock feature buffer")
    version = _be16(sb, 100) & 0x0F
    features = _be32(sb, 212) if version == 5 else 0
    return {
        "version": version,
        "features_ro_compat": features,
        "reflink_enabled": bool(features & XFS_SB_FEAT_RO_COMPAT_REFLINK),
        "refcount_btree_required": bool(features & XFS_SB_FEAT_RO_COMPAT_REFLINK),
        "refcount_btree_verified": False,
    }
def validate_inode_candidate(raw: bytes, inode_size: int, max_size: int = 1 << 40) -> None:
    """Validate an XFS inode core and inline fork before admitting a scan candidate."""
    if (not isinstance(raw, (bytes, bytearray)) or isinstance(inode_size, bool)
            or not isinstance(inode_size, int) or inode_size not in (256, 512, 1024, 2048)
            or len(raw) != inode_size):
        raise ValueError("invalid XFS inode buffer or declared inode size")
    if raw[:2] != b"IN":
        raise ValueError("invalid XFS inode magic")
    version = raw[INO_VERSION]
    if version not in (2, 3):
        raise ValueError("unsupported XFS inode version")
    fork_start = FORK_OFF_V3 if version == 3 else FORK_OFF_V2
    if inode_size < fork_start + 4:
        raise ValueError("XFS inode is too small for its data fork")
    fmt = raw[INO_FORMAT]
    if fmt not in (XFS_DINODE_FMT_DEV, XFS_DINODE_FMT_LOCAL,
                   XFS_DINODE_FMT_EXTENTS, XFS_DINODE_FMT_BTREE):
        raise ValueError("unsupported XFS inode fork format")
    mode = _be16(raw, INO_MODE)
    nlink = _be32(raw, INO_NLINK)
    if mode == 0:
        if nlink != 0:
            raise ValueError("freed XFS inode has nonzero link count")
    elif (mode & 0xF000) not in (0x1000, 0x2000, 0x4000, 0x6000, 0x8000, 0xA000, 0xC000):
        raise ValueError("invalid XFS inode file type")
    size = _be64(raw, INO_SIZE)
    if isinstance(max_size, bool) or not isinstance(max_size, int) or max_size < 0:
        raise ValueError("invalid XFS inode size limit")
    if size > max_size:
        raise ValueError("XFS inode size exceeds recovery limit")
    forkoff = raw[INO_FORKOFF]
    fork_bytes = inode_size - fork_start
    if forkoff and forkoff * 8 > fork_bytes:
        raise ValueError("XFS attribute fork offset exceeds inode bounds")
    data_bytes = forkoff * 8 if forkoff else fork_bytes
    nextents = (_be64(raw, 24) if version == 3 and (_be64(raw, 120) & (1 << 4))
                else _be32(raw, INO_NEXTENTS))
    if fmt == XFS_DINODE_FMT_EXTENTS and nextents * 16 > data_bytes:
        raise ValueError("XFS extent count exceeds inline data fork")
    if fmt == XFS_DINODE_FMT_BTREE:
        if data_bytes < 4:
            raise ValueError("XFS B-tree root exceeds inline data fork")
        level, count = struct.unpack_from(">HH", raw, fork_start)
        capacity = (data_bytes - 4) // 16
        if not 1 <= level <= 64 or not 1 <= count <= capacity:
            raise ValueError("invalid XFS inline B-tree root geometry")
    if fmt == XFS_DINODE_FMT_LOCAL and size > data_bytes:
        raise ValueError("XFS local data exceeds inline data fork")


class XfsUndelete:
    """Read-only XFS image scanner / recovery engine."""

    def __init__(self, image: str, *, offset: int = 0, length=None):
        self.path = image
        if length is None:
            if offset != 0:
                raise ValueError("partition offset requires length")
            self.f = open(image, "rb")
        else:
            from linux_recovery.partition_view import PartitionView
            self.f = PartitionView(image, offset, length)
        try:
            self._read_superblock()
        except Exception:
            self.f.close()
            raise

    # -- context manager (same usage style as Ext4Undelete) ---------------
    def __enter__(self) -> "XfsUndelete":
        return self

    def __exit__(self, *exc) -> None:
        self.f.close()

    def close(self) -> None:
        self.f.close()

    # ----------------------------------------------------------- superblock
    def _read_superblock(self) -> None:
        self.f.seek(0)
        sb = self.f.read(512)
        if len(sb) < 128 or _be32(sb, 0) != XFS_SB_MAGIC:
            raise ValueError("not an XFS filesystem (bad magic)")
        self.sb_blocksize = _be32(sb, 4)
        if (self.sb_blocksize < 512 or self.sb_blocksize > 65536 or
                self.sb_blocksize & (self.sb_blocksize - 1)):
            raise ValueError("invalid XFS filesystem block size")
        self.sb_dblocks = _be64(sb, 8)
        if self.sb_dblocks <= 0:
            raise ValueError("invalid XFS data block count")
        self.sb_logstart = _be64(sb, 48)
        self.sb_rootino = _be64(sb, 56)
        self.sb_uuid = bytes(sb[32:48])
        self.sb_agblocks = _be32(sb, 84)
        self.sb_agcount = _be32(sb, 88)
        self.sb_logblocks = _be32(sb, 96)
        self.sb_versionnum = _be16(sb, 100)
        self.sb_sectsize = _be16(sb, 102)
        self.sb_inodesize = _be16(sb, 104)
        self.sb_inopblock = _be16(sb, 106)
        self.sb_agblklog = sb[124]
        if (not self.sb_agblocks or not self.sb_agcount or
                self.sb_agblklog != (self.sb_agblocks - 1).bit_length() or
                (self.sb_agcount - 1) * self.sb_agblocks >= self.sb_dblocks or
                self.sb_agcount * self.sb_agblocks < self.sb_dblocks):
            raise ValueError("invalid XFS allocation group geometry")
        if (self.sb_sectsize < 512 or self.sb_sectsize > self.sb_blocksize or
                self.sb_sectsize & (self.sb_sectsize - 1) or
                self.sb_inodesize not in (256, 512, 1024, 2048) or
                self.sb_inodesize > self.sb_blocksize // 2 or
                self.sb_blocksize % self.sb_inodesize or
                self.sb_inopblock != self.sb_blocksize // self.sb_inodesize):
            raise ValueError("invalid XFS sector or inode size")
        self.sb_version = self.sb_versionnum & 0x0F
        feature_info = decode_superblock_features(sb)
        self.sb_features_ro_compat = feature_info['features_ro_compat']
        self.reflink_enabled = feature_info['reflink_enabled']
        if self.sb_version not in (4, 5):
            raise ValueError("unsupported XFS superblock version")
        if self.sb_version == 5 and self.sb_inodesize < 512:
            raise ValueError("XFS v5 inode size below 512 bytes is unsupported")
        self.block_size = self.sb_blocksize
        self.image_size = self.sb_dblocks * self.block_size
        self.f.seek(0, 2)
        self.source_size = self.f.tell()
        if self.source_size < self.image_size:
            raise ValueError("truncated XFS image: declared data area exceeds source")
        # log region (in fs blocks; sb_logstart==0 -> external device)
        self.log_first = (self._physical_block(self.sb_logstart, self.sb_logblocks)
                          if self.sb_logstart else 0)
        self.log_nblocks = self.sb_logblocks

    # -------------------------------------------------------------- helpers
    def _physical_block(self, fsblock: int, count: int = 1) -> int:
        """Convert an AG-encoded XFS fsblock to a linear image block."""
        if (isinstance(fsblock, bool) or not isinstance(fsblock, int) or
                isinstance(count, bool) or not isinstance(count, int) or
                fsblock < 0 or count <= 0):
            raise ValueError("invalid XFS filesystem block range")
        ag = fsblock >> self.sb_agblklog
        block = fsblock & ((1 << self.sb_agblklog) - 1)
        physical = ag * self.sb_agblocks + block
        if (count <= 0 or ag >= self.sb_agcount or
                block + count > self.sb_agblocks or
                physical + count > self.sb_dblocks):
            raise ValueError("XFS extent outside allocation group or filesystem")
        return physical

    def read_block(self, block_no: int, count: int = 1) -> bytes:
        if (isinstance(block_no, bool) or not isinstance(block_no, int) or
                isinstance(count, bool) or not isinstance(count, int) or
                block_no < 0 or count <= 0 or
                block_no + count > self.sb_dblocks):
            raise ValueError("XFS block read outside declared data area")
        return self.read_bytes(block_no * self.block_size,
                               count * self.block_size)

    def read_bytes(self, off: int, n: int) -> bytes:
        if (isinstance(off, bool) or not isinstance(off, int) or
                isinstance(n, bool) or not isinstance(n, int) or
                off < 0 or n < 0 or off + n > self.image_size):
            raise ValueError("XFS byte read outside declared data area")
        self.f.seek(off)
        raw = self.f.read(n)
        if len(raw) != n:
            raise ValueError("truncated XFS source read")
        return raw

    def _in_log_region(self, block_no: int, count: int = 1) -> bool:
        if not self.log_first or not self.log_nblocks or count <= 0:
            return False
        return (block_no < self.log_first + self.log_nblocks and
                block_no + count > self.log_first)

    # ------------------------------------------------------------- extents
    def _walk_extents(self, raw: bytes, base: int, fmt: int,
                      depth_level: int = -1, expected_owner=None) -> List[Tuple[int, int, int]]:
        """Walk the inode's four-byte bmdr root, then external BMAP nodes."""
        if fmt != XFS_DINODE_FMT_BTREE:
            return []
        end = base + raw[INO_FORKOFF] * 8 if raw[INO_FORKOFF] else len(raw)
        if not base + 4 <= end <= len(raw):
            raise ValueError("invalid XFS B-tree root fork bounds")
        level, count = struct.unpack_from(">HH", raw, base)
        capacity = (end - base - 4) // 16  # 8-byte key plus 8-byte pointer
        if not 1 <= level <= 64 or not 1 <= count <= capacity:
            raise ValueError("invalid XFS B-tree root level or count")
        keys = [_be64(raw, base + 4 + index * 8) for index in range(count)]
        if any(keys[index] >= keys[index + 1] for index in range(len(keys) - 1)):
            raise ValueError("XFS B-tree root keys are not strictly increasing")
        pointers = base + 4 + capacity * 8
        seen = set()
        sibling_blocks = {}
        result = []
        for index in range(count):
            pointer = _be64(raw, pointers + index * 8)
            child = self._read_bmbt_child(pointer, level - 1, seen,
                                          expected_owner, sibling_blocks)
            if child and min(item[0] for item in child) != keys[index]:
                raise ValueError("XFS B-tree root separator key does not match child")
            result += child
        nullfsblock = (1 << 64) - 1
        for tree_level, blocks in sibling_blocks.items():
            for index, (block, left, right) in enumerate(blocks):
                expected_left = blocks[index - 1][0] if index else nullfsblock
                expected_right = blocks[index + 1][0] if index + 1 < len(blocks) else nullfsblock
                if left != expected_left or right != expected_right:
                    raise ValueError("XFS B-tree sibling links are inconsistent")
        return result

    def _read_bmbt_child(self, pointer: int, level: int, seen: set,
                         expected_owner=None, sibling_blocks=None) -> List[Tuple[int, int, int]]:
        if not pointer or pointer in seen:
            raise ValueError("null, repeated or cyclic XFS B-tree pointer")
        seen.add(pointer)
        block = self._physical_block(pointer)
        if self._in_log_region(block):
            raise ValueError("XFS B-tree pointer overlaps internal log")
        return self._walk_bmbt_block(self.read_block(block), level, seen,
                                     expected_block=pointer, expected_owner=expected_owner,
                                     sibling_blocks=sibling_blocks)

    def _walk_bmbt_block(self, blk: bytes, expected_level=None, seen=None,
                         expected_block=None, expected_owner=None,
                         sibling_blocks=None) -> List[Tuple[int, int, int]]:
        if len(blk) != self.block_size:
            raise ValueError("truncated XFS B-tree block")
        magic = blk[:4]
        expected_magic = b"BMA3" if self.sb_version == 5 else b"BMAP"
        if magic != expected_magic:
            raise ValueError("invalid XFS B-tree block magic")
        # Long-pointer btree headers include siblings. CRC-enabled v5
        # headers additionally include block identity, owner and checksum.
        header = 72 if magic == b"BMA3" else 24
        if magic == b"BMA3":
            if not verify_xfs_crc32c(blk, 64):
                raise ValueError("XFS B-tree CRC32C checksum mismatch")
            recorded_block = _be64(blk, 24)
            recorded_uuid = bytes(blk[40:56])
            recorded_owner = _be64(blk, 56)
            if expected_block is not None and recorded_block != expected_block:
                raise ValueError("XFS B-tree block address identity mismatch")
            if recorded_uuid != self.sb_uuid:
                raise ValueError("XFS B-tree block UUID mismatch")
            if expected_owner is not None and recorded_owner != expected_owner:
                raise ValueError("XFS B-tree owner inode mismatch")
        level, count = struct.unpack_from(">HH", blk, 4)
        if expected_block is not None and sibling_blocks is not None:
            left_sibling, right_sibling = struct.unpack_from(">QQ", blk, 8)
            sibling_blocks.setdefault(level, []).append(
                (expected_block, left_sibling, right_sibling))
        capacity = (len(blk) - header) // 16
        if (not 0 <= level < 64 or not 1 <= count <= capacity or
                (expected_level is not None and level != expected_level)):
            raise ValueError("invalid XFS B-tree level or record count")
        if level == 0:
            result = []
            previous_end = 0
            for index in range(count):
                offset = header + index * 16
                logical, block, length, flag = decode_bmbt_rec(blk[offset:offset + 16])
                if not length:
                    raise ValueError("zero-length XFS B-tree extent")
                if logical < previous_end:
                    raise ValueError("XFS B-tree leaf extents overlap or are out of order")
                previous_end = logical + length
                if not flag:
                    result.append((logical, block, length))
            return result
        keys = [_be64(blk, header + index * 8) for index in range(count)]
        if any(keys[index] >= keys[index + 1] for index in range(len(keys) - 1)):
            raise ValueError("XFS B-tree internal keys are not strictly increasing")
        pointers = header + capacity * 8
        seen = seen if seen is not None else set()
        result = []
        for index in range(count):
            pointer = _be64(blk, pointers + index * 8)
            if pointer in (0, (1 << 64) - 1):
                raise ValueError("XFS B-tree contains an invalid child pointer")
            child_extents = self._read_bmbt_child(
                pointer, level - 1, seen, expected_owner, sibling_blocks)
            if child_extents and min(item[0] for item in child_extents) != keys[index]:
                raise ValueError("XFS B-tree separator key does not match child extent")
            result += child_extents
        return result

    def inode_extents(self, ino: XfsInode,
                      nextents: Optional[int] = None
                      ) -> List[Tuple[int, int, int]]:
        """Decode the data fork extent map of an inode."""
        n = nextents if nextents is not None else ino.nextents
        if ino.fmt == XFS_DINODE_FMT_EXTENTS:
            base = ino.fork_offset
            end = base + ino.forkoff * 8 if ino.forkoff else len(ino.raw)
            if not base <= end <= len(ino.raw) or n < 0 or n * 16 > end - base:
                raise ValueError("XFS extent count exceeds data fork")
            out: List[Tuple[int, int, int]] = []
            for i in range(n):
                off = base + i * 16
                if off + 16 > len(ino.raw):
                    break
                so, sb, bc, _fl = decode_bmbt_rec(ino.raw[off:off + 16])
                if not _fl:
                    out.append((so, sb, bc))
            return out
        if ino.fmt == XFS_DINODE_FMT_BTREE:
            return self._walk_extents(ino.raw, ino.fork_offset,
                                      XFS_DINODE_FMT_BTREE,
                                      expected_owner=ino.ino if ino.version >= 3 else None)
        return []

    # --------------------------------------------------------- file content
    def read_file_data(self, ino: XfsInode,
                       nextents: Optional[int] = None,
                       max_size: int = 8 * 1024 * 1024 * 1024) -> bytes:
        """Reconstruct file bytes from an extent map."""
        if _be16(ino.raw, 90) & 1:
            raise ValueError("XFS realtime data requires the separate realtime device")
        size = ino.size
        if size <= 0:
            return b""
        if size > max_size:
            raise ValueError("inode too large (%d bytes) for recovery" % size)
        bs = self.block_size
        data = bytearray(size)
        extents = sorted(self.inode_extents(ino, nextents),
                         key=lambda e: e[0])
        previous_end = 0
        for so, sb, bc in extents:
            if (isinstance(so, bool) or not isinstance(so, int) or
                    isinstance(sb, bool) or not isinstance(sb, int) or
                    isinstance(bc, bool) or not isinstance(bc, int) or
                    so < 0 or bc <= 0 or sb < 0 or
                    so + bc > (1 << 54)):
                raise ValueError("invalid XFS logical extent range")
            if so < previous_end:
                raise ValueError("overlapping XFS logical extents")
            previous_end = so + bc
            if so * bs >= size or sb == 0:
                continue
            physical = self._physical_block(sb, bc)
            if self._in_log_region(physical, bc):
                raise ValueError("XFS data extent overlaps internal log")
            start = so * bs
            if start >= size:
                continue
            want = min(bc * bs, size - start)
            raw = self.read_bytes(physical * bs, want)
            if len(raw) != want:
                raise ValueError("truncated XFS data extent")
            data[start:start + want] = raw
        return bytes(data)

    # ------------------------------------------------------------ inode scan
    def _scan_inodes_disk(self, progress: Optional[callable] = None
                          ) -> List[XfsInode]:
        """Brute-scan the data area at inode-size granularity for inode
        cores (IN magic + plausible fields).  The log region is skipped -
        inode copies living there are handled by scan_log()."""
        found: List[XfsInode] = []
        isz = self.sb_inodesize
        total = self.sb_dblocks
        nblocks = total
        step = isz
        pos = 0
        CH = 64 * 1024 * 1024
        blk_of = lambda off: off // self.block_size
        while pos < self.image_size:
            n = min(CH, self.image_size - pos)
            buf = self.read_bytes(pos, n)
            if not self._in_log_region(blk_of(pos), blk_of(pos + n - 1) + 1
                                       - blk_of(pos) + 0):
                # fast path: chunk fully outside the log
                self._scan_buf_inodes(buf, pos, isz, found)
            else:
                # scan per-inode so we can skip log blocks precisely
                for o in range(0, n, step):
                    bno = (pos + o) // self.block_size
                    if self._in_log_region(bno):
                        continue
                    raw = buf[o:o + isz]
                    if len(raw) < isz:
                        break
                    self._maybe_inode(raw, pos + o, found)
            if progress:
                progress(pos + n, self.image_size)
            pos += n
        return found

    def _scan_buf_inodes(self, buf: bytes, base: int, isz: int,
                         found: List[XfsInode]) -> None:
        for o in range(0, len(buf) - isz + 1, isz):
            raw = buf[o:o + isz]
            self._maybe_inode(raw, base + o, found)

    def _maybe_inode(self, raw: bytes, off: int, found: List[XfsInode]) -> None:
        try:
            validate_inode_candidate(raw, self.sb_inodesize)
        except (ValueError, struct.error, TypeError):
            return
        fmt = raw[INO_FORMAT]
        if fmt not in (XFS_DINODE_FMT_LOCAL, XFS_DINODE_FMT_EXTENTS,
                       XFS_DINODE_FMT_BTREE):
            return
        found.append(XfsInode(off, raw))

    # ------------------------------------------------------------- log mining
    def scan_log(self) -> List[XfsInode]:
        """Mine the XFS log for inode images with a live extent map.

        Every inode flush copies the full core + literal area into the
        log, so the log holds *historical* inode versions - including the
        last pre-deletion state (nlink>0, extents intact) of rm'd files.
        """
        if not self.log_first or not self.log_nblocks:
            return []
        raw = self.read_block(self.log_first, self.log_nblocks)
        isz = self.sb_inodesize
        found: List[XfsInode] = []
        for o in range(0, len(raw) - isz + 1, 8):
            if raw[o:o + 2] != b"IN":
                continue
            img = raw[o:o + isz]
            if len(img) != isz:
                break
            try:
                validate_inode_candidate(img, isz)
            except (ValueError, struct.error, TypeError):
                continue
            ver = img[INO_VERSION]
            fmt = img[INO_FORMAT]
            if ver != 3 or fmt not in (XFS_DINODE_FMT_EXTENTS, XFS_DINODE_FMT_BTREE):
                continue
            nlink = _be32(img, INO_NLINK)
            size = _be64(img, INO_SIZE)
            nextents = XfsInode(0, img).nextents
            if nlink == 0 or size == 0 or nextents == 0:
                continue
            found.append(XfsInode(self.log_first * self.block_size + o, img))
        # keep the last (most recent = highest offset) image per inode no
        latest: Dict[int, XfsInode] = {}
        for ino in found:
            latest[ino.ino] = ino        # scan is in ascending log order
        return list(latest.values())

    def scan_refcount_btrees(self, *, strict=False):
        """Validate every AG refcount tree on reflink-enabled v5 filesystems."""
        if not self.reflink_enabled:
            return {"enabled": False, "verified": True, "records": [], "errors": []}
        from linux_recovery.xfs_refcount import parse_agf, walk_refcount_tree
        records = []
        errors = []
        for agno in range(self.sb_agcount):
            ag_start = agno * self.sb_agblocks
            expected_length = min(self.sb_agblocks, self.sb_dblocks - ag_start)
            try:
                agf_offset = (ag_start + 1) * self.block_size
                agf_raw = self.read_bytes(agf_offset, self.sb_sectsize)
                agf = parse_agf(agf_raw, agno=agno, expected_uuid=self.sb_uuid,
                                sector_size=self.sb_sectsize,
                                expected_length=expected_length)
                if agf['levels'] == 0:
                    continue
                ag_records = walk_refcount_tree(
                    lambda group, block: self.read_block(
                        (group << self.sb_agblklog) | block),
                    root=agf['root'], levels=agf['levels'], agno=agno,
                    ag_length=expected_length, block_size=self.block_size,
                    expected_uuid=self.sb_uuid, ag_start_block=ag_start)
                records.extend(ag_records)
            except (ValueError, OSError) as exc:
                errors.append({"agno": agno, "reason": str(exc)})
                if strict:
                    raise
        return {"enabled": True, "verified": not errors,
                "records": records, "errors": errors,
                "allocation_groups_checked": self.sb_agcount}

    def shared_extent_ranges(self, ino: XfsInode, inventory=None):
        """Map an inode's physical extents to verified shared-refcount ranges."""
        inventory = inventory or self.scan_refcount_btrees()
        if not inventory.get('enabled') or not inventory.get('records'):
            return []
        by_ag = {}
        for record in inventory['records']:
            if record['refcount'] > 1 and not record['cow_staging']:
                by_ag.setdefault(record['agno'], []).append(record)
        output = []
        for logical, physical, count in self.inode_extents(ino):
            agno = physical >> self.sb_agblklog
            agbno = physical & ((1 << self.sb_agblklog) - 1)
            end = agbno + count
            for record in by_ag.get(agno, []):
                left = max(agbno, record['startblock'])
                right = min(end, record['startblock'] + record['blockcount'])
                if left < right:
                    output.append({"logical_block": logical + left - agbno,
                                   "agno": agno, "startblock": left,
                                   "blockcount": right - left,
                                   "refcount": record['refcount']})
        return output

    # ---------------------------------------------------------------- scan
    def scan(self, outdir: str, progress: Optional[callable] = None,
             report_path: Optional[str] = None) -> List[Dict[str, object]]:
        """Recover files into outdir.

        1. live regular files (mode!=0, nlink>0, size>0) from their
           on-disk extent fork  -> rec_<ino>.bin
        2. deleted files: log-mined pre-deletion inode images whose
           on-disk inode is freed/absent -> rec_log_<ino>.bin
        Returns result dicts in the same shape as Ext4Undelete.scan().
        """
        out = Path(outdir)
        out.mkdir(parents=True, exist_ok=True)
        results: List[Dict[str, object]] = []

        refcount_inventory = self.scan_refcount_btrees()
        disk = self._scan_inodes_disk()
        live = [i for i in disk if i.is_regular and i.nlink > 0
                and i.size > 0]
        freed = [i for i in disk if i.is_freed]
        freed_inos = {i.ino for i in freed} \
            if self.sb_version >= 3 else set()

        # honest reporting: freed inodes (mode/nlink cleared) cannot be
        # rebuilt from disk - xfs_ifree zeroed their extent fork; they are
        # listed so the operator knows what existed and what was lost
        for ino in freed:
            results.append({
                "inode": ino.ino or ino.offset,
                "size": 0,
                "mode": 0,
                "extent_based": False,
                "recovered": False,
                "output": "",
                "error": "freed on disk: extent fork zeroed by xfs_ifree; "
                         "data blocks carved separately if signature known",
                "source": "disk",
                "reflink_enabled": self.reflink_enabled,


        for ino in live:
            name = out / ("rec_%d.bin" % (ino.ino or ino.offset))
            try:
                data = self.read_file_data(ino)
                from disk_recovery.integrity import write_verified
                integrity = write_verified(name, data)
                ok, err = True, ""
            except Exception as e:  # noqa: BLE001 - keep scanning
                ok, err = False, str(e)
            results.append({
                "inode": ino.ino or ino.offset,
                "size": ino.size,
                "mode": ino.mode,
                "extent_based": ino.fmt == XFS_DINODE_FMT_EXTENTS,
                "recovered": ok,
                "output": str(name) if ok else "",
                "error": err,
                "source": "disk",
                **(integrity if ok else {}),
                "reflink_enabled": self.reflink_enabled,
"""XfsUndelete: scan an XFS filesystem image (or block device) and rebuild
file content - both live files (damaged-FS recovery) and recently deleted
files (rm) via the XFS log.

How XFS deletion works (and why recovery differs from ext4):
  `rm` unlinks the dirent and xfs_ifree() clears di_mode/di_nlink AND drops
  the extent map from the on-disk inode (fork zeroed, di_nextents -> 0).
  Unlike ext4, the block map is *gone* from the inode - so an inode scan
  alone cannot rebuild a deleted file.  The pre-deletion inode image
  (core + extent fork, copied verbatim on every inode flush) survives in
  the XFS log (sb_logstart..+sb_logblocks) until it wraps.  We therefore
  recover deleted files by mining the log for inode images whose on-disk
  counterpart is already freed, then reading their data blocks (still
  physically present, just marked free) from the filesystem.

Live files (mode!=0, nlink>0) are recovered straight from their on-disk
extent fork - the path used when a filesystem is damaged but the AGs and
inodes are intact.

All on-disk structures are big-endian.  Dependency-free parser.

Verified against real mkfs.xfs images (mount/rm/scan) in the test suite.
"""
from __future__ import annotations

import struct
from pathlib import Path
from typing import Dict, List, Optional, Tuple

XFS_SB_MAGIC = 0x58465342          # "XFSB"
XFS_INO_MAGIC = 0x494E             # "IN" - inode core magic
# format constants as observed on disk (root dir inline = 1, extent file = 2)
XFS_DINODE_FMT_DEV = 0
XFS_DINODE_FMT_LOCAL = 1
XFS_DINODE_FMT_EXTENTS = 2
XFS_DINODE_FMT_BTREE = 3

# XFS inode core field offsets - byte-calibrated against a real mkfs.xfs
# (crc=1) image, not against memory:
#   magic u16 @0, mode u16 @2, version u8 @4 (=3 on v5 fs), format u8 @5,
#   uid u32 @8, gid u32 @12, nlink u32 @16, atime/mtime/ctime 8B @32/40/48,
#   size u64 @56, nblocks u64 @64, extsize u32 @72, nextents u32 @76,
#   anextents u16 @80, forkoff u8 @82, aformat u8 @83, dmevmask @84,
#   gen @92;  v3 only: crtime @144, di_ino u64 @152, uuid @160..175.
INO_MODE = 2
INO_VERSION = 4
INO_FORMAT = 5
INO_UID = 8
INO_GID = 12
INO_NLINK = 16
INO_SIZE = 56
INO_NBLOCKS = 64
INO_NEXTENTS = 76
INO_FORKOFF = 82
# data fork offset in the literal area
FORK_OFF_V2 = 100
FORK_OFF_V3 = 176


def _be16(b: bytes, o: int) -> int:
    return struct.unpack_from(">H", b, o)[0]


def _be32(b: bytes, o: int) -> int:
    return struct.unpack_from(">I", b, o)[0]


def _be64(b: bytes, o: int) -> int:
    return struct.unpack_from(">Q", b, o)[0]


class XfsInode:
    """Parsed XFS inode core (fields we need only)."""

    __slots__ = ("offset", "ino", "mode", "version", "fmt", "uid", "gid",
                 "nlink", "size", "nextents", "forkoff", "gen", "raw")

    def __init__(self, offset: int, raw: bytes):
        self.offset = offset
        self.raw = raw
        self.mode = _be16(raw, INO_MODE)
        self.version = raw[INO_VERSION]        # u8
        self.fmt = raw[INO_FORMAT]             # u8
        self.uid = _be32(raw, INO_UID)
        self.gid = _be32(raw, INO_GID)
        self.nlink = _be32(raw, INO_NLINK)
        self.size = _be64(raw, INO_SIZE)
        self.nextents = (_be64(raw, 24) if self.version == 3 and
                         _be64(raw, 120) & (1 << 4) else
                         _be32(raw, INO_NEXTENTS))
        self.forkoff = raw[INO_FORKOFF]
        self.gen = _be32(raw, 92)
        if self.version >= 3:
            self.ino = _be64(raw, 152)
        else:
            # v2 inodes carry their number implicitly (offset/ag)
            self.ino = 0

    @property
    def is_regular(self) -> bool:
        return (self.mode & 0xF000) == 0x8000

    @property
    def is_dir(self) -> bool:
        return (self.mode & 0xF000) == 0x4000

    @property
    def is_freed(self) -> bool:
        return self.mode == 0 and self.nlink == 0

    @property
    def fork_offset(self) -> int:
        return FORK_OFF_V3 if self.version >= 3 else FORK_OFF_V2


def decode_bmbt_rec(rec: bytes) -> Tuple[int, int, int, int]:
    """Decode one 128-bit big-endian bmap extent record.
    Returns (startoff, startblock, blockcount, flag)."""
    l0, l1 = struct.unpack(">QQ", rec)
    flag = l0 >> 63
    startoff = (l0 >> 9) & ((1 << 54) - 1)
    startblock = ((l0 & 0x1FF) << 43) | (l1 >> 21)
    blockcount = l1 & 0x1FFFFF
    return startoff, startblock, blockcount, flag



def _crc32c(data: bytes) -> int:
    """Return the reflected Castagnoli CRC32C used by XFS metadata."""
    crc = 0xFFFFFFFF
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = (crc >> 1) ^ (0x82F63B78 if crc & 1 else 0)
    return crc ^ 0xFFFFFFFF


def verify_xfs_crc32c(raw: bytes, crc_offset: int) -> bool:
    """Verify a little-endian XFS CRC32C with its checksum field zeroed."""
    if (not isinstance(crc_offset, int) or isinstance(crc_offset, bool) or
            crc_offset < 0 or crc_offset + 4 > len(raw)):
        raise ValueError("invalid XFS checksum field offset")
    expected = struct.unpack_from("<I", raw, crc_offset)[0]
    checked = bytearray(raw)
    checked[crc_offset:crc_offset + 4] = bytes(4)
    return _crc32c(checked) == expected

XFS_SB_FEAT_RO_COMPAT_REFLINK = 1 << 2


def decode_superblock_features(sb: bytes) -> Dict[str, object]:
    """Decode v5 read-only-compatible features relevant to recovery."""
    if len(sb) < 224 or _be32(sb, 0) != XFS_SB_MAGIC:
        raise ValueError("invalid XFS superblock feature buffer")
    version = _be16(sb, 100) & 0x0F
    features = _be32(sb, 212) if version == 5 else 0
    return {
        "version": version,
        "features_ro_compat": features,
        "reflink_enabled": bool(features & XFS_SB_FEAT_RO_COMPAT_REFLINK),
        "refcount_btree_required": bool(features & XFS_SB_FEAT_RO_COMPAT_REFLINK),
        "refcount_btree_verified": False,
    }
def validate_inode_candidate(raw: bytes, inode_size: int, max_size: int = 1 << 40) -> None:
    """Validate an XFS inode core and inline fork before admitting a scan candidate."""
    if (not isinstance(raw, (bytes, bytearray)) or isinstance(inode_size, bool)
            or not isinstance(inode_size, int) or inode_size not in (256, 512, 1024, 2048)
            or len(raw) != inode_size):
        raise ValueError("invalid XFS inode buffer or declared inode size")
    if raw[:2] != b"IN":
        raise ValueError("invalid XFS inode magic")
    version = raw[INO_VERSION]
    if version not in (2, 3):
        raise ValueError("unsupported XFS inode version")
    fork_start = FORK_OFF_V3 if version == 3 else FORK_OFF_V2
    if inode_size < fork_start + 4:
        raise ValueError("XFS inode is too small for its data fork")
    fmt = raw[INO_FORMAT]
    if fmt not in (XFS_DINODE_FMT_DEV, XFS_DINODE_FMT_LOCAL,
                   XFS_DINODE_FMT_EXTENTS, XFS_DINODE_FMT_BTREE):
        raise ValueError("unsupported XFS inode fork format")
    mode = _be16(raw, INO_MODE)
    nlink = _be32(raw, INO_NLINK)
    if mode == 0:
        if nlink != 0:
            raise ValueError("freed XFS inode has nonzero link count")
    elif (mode & 0xF000) not in (0x1000, 0x2000, 0x4000, 0x6000, 0x8000, 0xA000, 0xC000):
        raise ValueError("invalid XFS inode file type")
    size = _be64(raw, INO_SIZE)
    if isinstance(max_size, bool) or not isinstance(max_size, int) or max_size < 0:
        raise ValueError("invalid XFS inode size limit")
    if size > max_size:
        raise ValueError("XFS inode size exceeds recovery limit")
    forkoff = raw[INO_FORKOFF]
    fork_bytes = inode_size - fork_start
    if forkoff and forkoff * 8 > fork_bytes:
        raise ValueError("XFS attribute fork offset exceeds inode bounds")
    data_bytes = forkoff * 8 if forkoff else fork_bytes
    nextents = (_be64(raw, 24) if version == 3 and (_be64(raw, 120) & (1 << 4))
                else _be32(raw, INO_NEXTENTS))
    if fmt == XFS_DINODE_FMT_EXTENTS and nextents * 16 > data_bytes:
        raise ValueError("XFS extent count exceeds inline data fork")
    if fmt == XFS_DINODE_FMT_BTREE:
        if data_bytes < 4:
            raise ValueError("XFS B-tree root exceeds inline data fork")
        level, count = struct.unpack_from(">HH", raw, fork_start)
        capacity = (data_bytes - 4) // 16
        if not 1 <= level <= 64 or not 1 <= count <= capacity:
            raise ValueError("invalid XFS inline B-tree root geometry")
    if fmt == XFS_DINODE_FMT_LOCAL and size > data_bytes:
        raise ValueError("XFS local data exceeds inline data fork")


class XfsUndelete:
    """Read-only XFS image scanner / recovery engine."""

    def __init__(self, image: str, *, offset: int = 0, length=None):
        self.path = image
        if length is None:
            if offset != 0:
                raise ValueError("partition offset requires length")
            self.f = open(image, "rb")
        else:
            from linux_recovery.partition_view import PartitionView
            self.f = PartitionView(image, offset, length)
        try:
            self._read_superblock()
        except Exception:
            self.f.close()
            raise

    # -- context manager (same usage style as Ext4Undelete) ---------------
    def __enter__(self) -> "XfsUndelete":
        return self

    def __exit__(self, *exc) -> None:
        self.f.close()

    def close(self) -> None:
        self.f.close()

    # ----------------------------------------------------------- superblock
    def _read_superblock(self) -> None:
        self.f.seek(0)
        sb = self.f.read(512)
        if len(sb) < 128 or _be32(sb, 0) != XFS_SB_MAGIC:
            raise ValueError("not an XFS filesystem (bad magic)")
        self.sb_blocksize = _be32(sb, 4)
        if (self.sb_blocksize < 512 or self.sb_blocksize > 65536 or
                self.sb_blocksize & (self.sb_blocksize - 1)):
            raise ValueError("invalid XFS filesystem block size")
        self.sb_dblocks = _be64(sb, 8)
        if self.sb_dblocks <= 0:
            raise ValueError("invalid XFS data block count")
        self.sb_logstart = _be64(sb, 48)
        self.sb_rootino = _be64(sb, 56)
        self.sb_uuid = bytes(sb[32:48])
        self.sb_agblocks = _be32(sb, 84)
        self.sb_agcount = _be32(sb, 88)
        self.sb_logblocks = _be32(sb, 96)
        self.sb_versionnum = _be16(sb, 100)
        self.sb_sectsize = _be16(sb, 102)
        self.sb_inodesize = _be16(sb, 104)
        self.sb_inopblock = _be16(sb, 106)
        self.sb_agblklog = sb[124]
        if (not self.sb_agblocks or not self.sb_agcount or
                self.sb_agblklog != (self.sb_agblocks - 1).bit_length() or
                (self.sb_agcount - 1) * self.sb_agblocks >= self.sb_dblocks or
                self.sb_agcount * self.sb_agblocks < self.sb_dblocks):
            raise ValueError("invalid XFS allocation group geometry")
        if (self.sb_sectsize < 512 or self.sb_sectsize > self.sb_blocksize or
                self.sb_sectsize & (self.sb_sectsize - 1) or
                self.sb_inodesize not in (256, 512, 1024, 2048) or
                self.sb_inodesize > self.sb_blocksize // 2 or
                self.sb_blocksize % self.sb_inodesize or
                self.sb_inopblock != self.sb_blocksize // self.sb_inodesize):
            raise ValueError("invalid XFS sector or inode size")
        self.sb_version = self.sb_versionnum & 0x0F
        feature_info = decode_superblock_features(sb)
        self.sb_features_ro_compat = feature_info['features_ro_compat']
        self.reflink_enabled = feature_info['reflink_enabled']
        if self.sb_version not in (4, 5):
            raise ValueError("unsupported XFS superblock version")
        if self.sb_version == 5 and self.sb_inodesize < 512:
            raise ValueError("XFS v5 inode size below 512 bytes is unsupported")
        self.block_size = self.sb_blocksize
        self.image_size = self.sb_dblocks * self.block_size
        self.f.seek(0, 2)
        self.source_size = self.f.tell()
        if self.source_size < self.image_size:
            raise ValueError("truncated XFS image: declared data area exceeds source")
        # log region (in fs blocks; sb_logstart==0 -> external device)
        self.log_first = (self._physical_block(self.sb_logstart, self.sb_logblocks)
                          if self.sb_logstart else 0)
        self.log_nblocks = self.sb_logblocks

    # -------------------------------------------------------------- helpers
    def _physical_block(self, fsblock: int, count: int = 1) -> int:
        """Convert an AG-encoded XFS fsblock to a linear image block."""
        if (isinstance(fsblock, bool) or not isinstance(fsblock, int) or
                isinstance(count, bool) or not isinstance(count, int) or
                fsblock < 0 or count <= 0):
            raise ValueError("invalid XFS filesystem block range")
        ag = fsblock >> self.sb_agblklog
        block = fsblock & ((1 << self.sb_agblklog) - 1)
        physical = ag * self.sb_agblocks + block
        if (count <= 0 or ag >= self.sb_agcount or
                block + count > self.sb_agblocks or
                physical + count > self.sb_dblocks):
            raise ValueError("XFS extent outside allocation group or filesystem")
        return physical

    def read_block(self, block_no: int, count: int = 1) -> bytes:
        if (isinstance(block_no, bool) or not isinstance(block_no, int) or
                isinstance(count, bool) or not isinstance(count, int) or
                block_no < 0 or count <= 0 or
                block_no + count > self.sb_dblocks):
            raise ValueError("XFS block read outside declared data area")
        return self.read_bytes(block_no * self.block_size,
                               count * self.block_size)

    def read_bytes(self, off: int, n: int) -> bytes:
        if (isinstance(off, bool) or not isinstance(off, int) or
                isinstance(n, bool) or not isinstance(n, int) or
                off < 0 or n < 0 or off + n > self.image_size):
            raise ValueError("XFS byte read outside declared data area")
        self.f.seek(off)
        raw = self.f.read(n)
        if len(raw) != n:
            raise ValueError("truncated XFS source read")
        return raw

    def _in_log_region(self, block_no: int, count: int = 1) -> bool:
        if not self.log_first or not self.log_nblocks or count <= 0:
            return False
        return (block_no < self.log_first + self.log_nblocks and
                block_no + count > self.log_first)

    # ------------------------------------------------------------- extents
    def _walk_extents(self, raw: bytes, base: int, fmt: int,
                      depth_level: int = -1, expected_owner=None) -> List[Tuple[int, int, int]]:
        """Walk the inode's four-byte bmdr root, then external BMAP nodes."""
        if fmt != XFS_DINODE_FMT_BTREE:
            return []
        end = base + raw[INO_FORKOFF] * 8 if raw[INO_FORKOFF] else len(raw)
        if not base + 4 <= end <= len(raw):
            raise ValueError("invalid XFS B-tree root fork bounds")
        level, count = struct.unpack_from(">HH", raw, base)
        capacity = (end - base - 4) // 16  # 8-byte key plus 8-byte pointer
        if not 1 <= level <= 64 or not 1 <= count <= capacity:
            raise ValueError("invalid XFS B-tree root level or count")
        keys = [_be64(raw, base + 4 + index * 8) for index in range(count)]
        if any(keys[index] >= keys[index + 1] for index in range(len(keys) - 1)):
            raise ValueError("XFS B-tree root keys are not strictly increasing")
        pointers = base + 4 + capacity * 8
        seen = set()
        sibling_blocks = {}
        result = []
        for index in range(count):
            pointer = _be64(raw, pointers + index * 8)
            child = self._read_bmbt_child(pointer, level - 1, seen,
                                          expected_owner, sibling_blocks)
            if child and min(item[0] for item in child) != keys[index]:
                raise ValueError("XFS B-tree root separator key does not match child")
            result += child
        nullfsblock = (1 << 64) - 1
        for tree_level, blocks in sibling_blocks.items():
            for index, (block, left, right) in enumerate(blocks):
                expected_left = blocks[index - 1][0] if index else nullfsblock
                expected_right = blocks[index + 1][0] if index + 1 < len(blocks) else nullfsblock
                if left != expected_left or right != expected_right:
                    raise ValueError("XFS B-tree sibling links are inconsistent")
        return result

    def _read_bmbt_child(self, pointer: int, level: int, seen: set,
                         expected_owner=None, sibling_blocks=None) -> List[Tuple[int, int, int]]:
        if not pointer or pointer in seen:
            raise ValueError("null, repeated or cyclic XFS B-tree pointer")
        seen.add(pointer)
        block = self._physical_block(pointer)
        if self._in_log_region(block):
            raise ValueError("XFS B-tree pointer overlaps internal log")
        return self._walk_bmbt_block(self.read_block(block), level, seen,
                                     expected_block=pointer, expected_owner=expected_owner,
                                     sibling_blocks=sibling_blocks)

    def _walk_bmbt_block(self, blk: bytes, expected_level=None, seen=None,
                         expected_block=None, expected_owner=None,
                         sibling_blocks=None) -> List[Tuple[int, int, int]]:
        if len(blk) != self.block_size:
            raise ValueError("truncated XFS B-tree block")
        magic = blk[:4]
        expected_magic = b"BMA3" if self.sb_version == 5 else b"BMAP"
        if magic != expected_magic:
            raise ValueError("invalid XFS B-tree block magic")
        # Long-pointer btree headers include siblings. CRC-enabled v5
        # headers additionally include block identity, owner and checksum.
        header = 72 if magic == b"BMA3" else 24
        if magic == b"BMA3":
            if not verify_xfs_crc32c(blk, 64):
                raise ValueError("XFS B-tree CRC32C checksum mismatch")
            recorded_block = _be64(blk, 24)
            recorded_uuid = bytes(blk[40:56])
            recorded_owner = _be64(blk, 56)
            if expected_block is not None and recorded_block != expected_block:
                raise ValueError("XFS B-tree block address identity mismatch")
            if recorded_uuid != self.sb_uuid:
                raise ValueError("XFS B-tree block UUID mismatch")
            if expected_owner is not None and recorded_owner != expected_owner:
                raise ValueError("XFS B-tree owner inode mismatch")
        level, count = struct.unpack_from(">HH", blk, 4)
        if expected_block is not None and sibling_blocks is not None:
            left_sibling, right_sibling = struct.unpack_from(">QQ", blk, 8)
            sibling_blocks.setdefault(level, []).append(
                (expected_block, left_sibling, right_sibling))
        capacity = (len(blk) - header) // 16
        if (not 0 <= level < 64 or not 1 <= count <= capacity or
                (expected_level is not None and level != expected_level)):
            raise ValueError("invalid XFS B-tree level or record count")
        if level == 0:
            result = []
            previous_end = 0
            for index in range(count):
                offset = header + index * 16
                logical, block, length, flag = decode_bmbt_rec(blk[offset:offset + 16])
                if not length:
                    raise ValueError("zero-length XFS B-tree extent")
                if logical < previous_end:
                    raise ValueError("XFS B-tree leaf extents overlap or are out of order")
                previous_end = logical + length
                if not flag:
                    result.append((logical, block, length))
            return result
        keys = [_be64(blk, header + index * 8) for index in range(count)]
        if any(keys[index] >= keys[index + 1] for index in range(len(keys) - 1)):
            raise ValueError("XFS B-tree internal keys are not strictly increasing")
        pointers = header + capacity * 8
        seen = seen if seen is not None else set()
        result = []
        for index in range(count):
            pointer = _be64(blk, pointers + index * 8)
            if pointer in (0, (1 << 64) - 1):
                raise ValueError("XFS B-tree contains an invalid child pointer")
            child_extents = self._read_bmbt_child(
                pointer, level - 1, seen, expected_owner, sibling_blocks)
            if child_extents and min(item[0] for item in child_extents) != keys[index]:
                raise ValueError("XFS B-tree separator key does not match child extent")
            result += child_extents
        return result

    def inode_extents(self, ino: XfsInode,
                      nextents: Optional[int] = None
                      ) -> List[Tuple[int, int, int]]:
        """Decode the data fork extent map of an inode."""
        n = nextents if nextents is not None else ino.nextents
        if ino.fmt == XFS_DINODE_FMT_EXTENTS:
            base = ino.fork_offset
            end = base + ino.forkoff * 8 if ino.forkoff else len(ino.raw)
            if not base <= end <= len(ino.raw) or n < 0 or n * 16 > end - base:
                raise ValueError("XFS extent count exceeds data fork")
            out: List[Tuple[int, int, int]] = []
            for i in range(n):
                off = base + i * 16
                if off + 16 > len(ino.raw):
                    break
                so, sb, bc, _fl = decode_bmbt_rec(ino.raw[off:off + 16])
                if not _fl:
                    out.append((so, sb, bc))
            return out
        if ino.fmt == XFS_DINODE_FMT_BTREE:
            return self._walk_extents(ino.raw, ino.fork_offset,
                                      XFS_DINODE_FMT_BTREE,
                                      expected_owner=ino.ino if ino.version >= 3 else None)
        return []

    # --------------------------------------------------------- file content
    def read_file_data(self, ino: XfsInode,
                       nextents: Optional[int] = None,
                       max_size: int = 8 * 1024 * 1024 * 1024) -> bytes:
        """Reconstruct file bytes from an extent map."""
        if _be16(ino.raw, 90) & 1:
            raise ValueError("XFS realtime data requires the separate realtime device")
        size = ino.size
        if size <= 0:
            return b""
        if size > max_size:
            raise ValueError("inode too large (%d bytes) for recovery" % size)
        bs = self.block_size
        data = bytearray(size)
        extents = sorted(self.inode_extents(ino, nextents),
                         key=lambda e: e[0])
        previous_end = 0
        for so, sb, bc in extents:
            if (isinstance(so, bool) or not isinstance(so, int) or
                    isinstance(sb, bool) or not isinstance(sb, int) or
                    isinstance(bc, bool) or not isinstance(bc, int) or
                    so < 0 or bc <= 0 or sb < 0 or
                    so + bc > (1 << 54)):
                raise ValueError("invalid XFS logical extent range")
            if so < previous_end:
                raise ValueError("overlapping XFS logical extents")
            previous_end = so + bc
            if so * bs >= size or sb == 0:
                continue
            physical = self._physical_block(sb, bc)
            if self._in_log_region(physical, bc):
                raise ValueError("XFS data extent overlaps internal log")
            start = so * bs
            if start >= size:
                continue
            want = min(bc * bs, size - start)
            raw = self.read_bytes(physical * bs, want)
            if len(raw) != want:
                raise ValueError("truncated XFS data extent")
            data[start:start + want] = raw
        return bytes(data)

    # ------------------------------------------------------------ inode scan
    def _scan_inodes_disk(self, progress: Optional[callable] = None
                          ) -> List[XfsInode]:
        """Brute-scan the data area at inode-size granularity for inode
        cores (IN magic + plausible fields).  The log region is skipped -
        inode copies living there are handled by scan_log()."""
        found: List[XfsInode] = []
        isz = self.sb_inodesize
        total = self.sb_dblocks
        nblocks = total
        step = isz
        pos = 0
        CH = 64 * 1024 * 1024
        blk_of = lambda off: off // self.block_size
        while pos < self.image_size:
            n = min(CH, self.image_size - pos)
            buf = self.read_bytes(pos, n)
            if not self._in_log_region(blk_of(pos), blk_of(pos + n - 1) + 1
                                       - blk_of(pos) + 0):
                # fast path: chunk fully outside the log
                self._scan_buf_inodes(buf, pos, isz, found)
            else:
                # scan per-inode so we can skip log blocks precisely
                for o in range(0, n, step):
                    bno = (pos + o) // self.block_size
                    if self._in_log_region(bno):
                        continue
                    raw = buf[o:o + isz]
                    if len(raw) < isz:
                        break
                    self._maybe_inode(raw, pos + o, found)
            if progress:
                progress(pos + n, self.image_size)
            pos += n
        return found

    def _scan_buf_inodes(self, buf: bytes, base: int, isz: int,
                         found: List[XfsInode]) -> None:
        for o in range(0, len(buf) - isz + 1, isz):
            raw = buf[o:o + isz]
            self._maybe_inode(raw, base + o, found)

    def _maybe_inode(self, raw: bytes, off: int, found: List[XfsInode]) -> None:
        try:
            validate_inode_candidate(raw, self.sb_inodesize)
        except (ValueError, struct.error, TypeError):
            return
        fmt = raw[INO_FORMAT]
        if fmt not in (XFS_DINODE_FMT_LOCAL, XFS_DINODE_FMT_EXTENTS,
                       XFS_DINODE_FMT_BTREE):
            return
        found.append(XfsInode(off, raw))

    # ------------------------------------------------------------- log mining
    def scan_log(self) -> List[XfsInode]:
        """Mine the XFS log for inode images with a live extent map.

        Every inode flush copies the full core + literal area into the
        log, so the log holds *historical* inode versions - including the
        last pre-deletion state (nlink>0, extents intact) of rm'd files.
        """
        if not self.log_first or not self.log_nblocks:
            return []
        raw = self.read_block(self.log_first, self.log_nblocks)
        isz = self.sb_inodesize
        found: List[XfsInode] = []
        for o in range(0, len(raw) - isz + 1, 8):
            if raw[o:o + 2] != b"IN":
                continue
            img = raw[o:o + isz]
            if len(img) != isz:
                break
            try:
                validate_inode_candidate(img, isz)
            except (ValueError, struct.error, TypeError):
                continue
            ver = img[INO_VERSION]
            fmt = img[INO_FORMAT]
            if ver != 3 or fmt not in (XFS_DINODE_FMT_EXTENTS, XFS_DINODE_FMT_BTREE):
                continue
            nlink = _be32(img, INO_NLINK)
            size = _be64(img, INO_SIZE)
            nextents = XfsInode(0, img).nextents
            if nlink == 0 or size == 0 or nextents == 0:
                continue
            found.append(XfsInode(self.log_first * self.block_size + o, img))
        # keep the last (most recent = highest offset) image per inode no
        latest: Dict[int, XfsInode] = {}
        for ino in found:
            latest[ino.ino] = ino        # scan is in ascending log order
        return list(latest.values())

    def scan_refcount_btrees(self, *, strict=False):
        """Validate every AG refcount tree on reflink-enabled v5 filesystems."""
        if not self.reflink_enabled:
            return {"enabled": False, "verified": True, "records": [], "errors": []}
        from linux_recovery.xfs_refcount import parse_agf, walk_refcount_tree
        records = []
        errors = []
        for agno in range(self.sb_agcount):
            ag_start = agno * self.sb_agblocks
            expected_length = min(self.sb_agblocks, self.sb_dblocks - ag_start)
            try:
                agf_offset = (ag_start + 1) * self.block_size
                agf_raw = self.read_bytes(agf_offset, self.sb_sectsize)
                agf = parse_agf(agf_raw, agno=agno, expected_uuid=self.sb_uuid,
                                sector_size=self.sb_sectsize,
                                expected_length=expected_length)
                if agf['levels'] == 0:
                    continue
                ag_records = walk_refcount_tree(
                    lambda group, block: self.read_block(
                        (group << self.sb_agblklog) | block),
                    root=agf['root'], levels=agf['levels'], agno=agno,
                    ag_length=expected_length, block_size=self.block_size,
                    expected_uuid=self.sb_uuid, ag_start_block=ag_start)
                records.extend(ag_records)
            except (ValueError, OSError) as exc:
                errors.append({"agno": agno, "reason": str(exc)})
                if strict:
                    raise
        return {"enabled": True, "verified": not errors,
                "records": records, "errors": errors,
                "allocation_groups_checked": self.sb_agcount}

    def shared_extent_ranges(self, ino: XfsInode, inventory=None):
        """Map an inode's physical extents to verified shared-refcount ranges."""
        inventory = inventory or self.scan_refcount_btrees()
        if not inventory.get('enabled') or not inventory.get('records'):
            return []
        by_ag = {}
        for record in inventory['records']:
            if record['refcount'] > 1 and not record['cow_staging']:
                by_ag.setdefault(record['agno'], []).append(record)
        output = []
        for logical, physical, count in self.inode_extents(ino):
            agno = physical >> self.sb_agblklog
            agbno = physical & ((1 << self.sb_agblklog) - 1)
            end = agbno + count
            for record in by_ag.get(agno, []):
                left = max(agbno, record['startblock'])
                right = min(end, record['startblock'] + record['blockcount'])
                if left < right:
                    output.append({"logical_block": logical + left - agbno,
                                   "agno": agno, "startblock": left,
                                   "blockcount": right - left,
                                   "refcount": record['refcount']})
        return output

    # ---------------------------------------------------------------- scan
    def scan(self, outdir: str, progress: Optional[callable] = None,
             report_path: Optional[str] = None) -> List[Dict[str, object]]:
        """Recover files into outdir.

        1. live regular files (mode!=0, nlink>0, size>0) from their
           on-disk extent fork  -> rec_<ino>.bin
        2. deleted files: log-mined pre-deletion inode images whose
           on-disk inode is freed/absent -> rec_log_<ino>.bin
        Returns result dicts in the same shape as Ext4Undelete.scan().
        """
        out = Path(outdir)
        out.mkdir(parents=True, exist_ok=True)
        results: List[Dict[str, object]] = []

        refcount_inventory = self.scan_refcount_btrees()
        disk = self._scan_inodes_disk()
        live = [i for i in disk if i.is_regular and i.nlink > 0
                and i.size > 0]
        freed = [i for i in disk if i.is_freed]
        freed_inos = {i.ino for i in freed} \
            if self.sb_version >= 3 else set()

        # honest reporting: freed inodes (mode/nlink cleared) cannot be
        # rebuilt from disk - xfs_ifree zeroed their extent fork; they are
        # listed so the operator knows what existed and what was lost
        for ino in freed:
            results.append({
                "inode": ino.ino or ino.offset,
                "size": 0,
                "mode": 0,
                "extent_based": False,
                "recovered": False,
                "output": "",
                "error": "freed on disk: extent fork zeroed by xfs_ifree; "
                         "data blocks carved separately if signature known",
                "source": "disk",
                "reflink_enabled": self.reflink_enabled,
"""XfsUndelete: scan an XFS filesystem image (or block device) and rebuild
file content - both live files (damaged-FS recovery) and recently deleted
files (rm) via the XFS log.

How XFS deletion works (and why recovery differs from ext4):
  `rm` unlinks the dirent and xfs_ifree() clears di_mode/di_nlink AND drops
  the extent map from the on-disk inode (fork zeroed, di_nextents -> 0).
  Unlike ext4, the block map is *gone* from the inode - so an inode scan
  alone cannot rebuild a deleted file.  The pre-deletion inode image
  (core + extent fork, copied verbatim on every inode flush) survives in
  the XFS log (sb_logstart..+sb_logblocks) until it wraps.  We therefore
  recover deleted files by mining the log for inode images whose on-disk
  counterpart is already freed, then reading their data blocks (still
  physically present, just marked free) from the filesystem.

Live files (mode!=0, nlink>0) are recovered straight from their on-disk
extent fork - the path used when a filesystem is damaged but the AGs and
inodes are intact.

All on-disk structures are big-endian.  Dependency-free parser.

Verified against real mkfs.xfs images (mount/rm/scan) in the test suite.
"""
from __future__ import annotations

import struct
from pathlib import Path
from typing import Dict, List, Optional, Tuple

XFS_SB_MAGIC = 0x58465342          # "XFSB"
XFS_INO_MAGIC = 0x494E             # "IN" - inode core magic
# format constants as observed on disk (root dir inline = 1, extent file = 2)
XFS_DINODE_FMT_DEV = 0
XFS_DINODE_FMT_LOCAL = 1
XFS_DINODE_FMT_EXTENTS = 2
XFS_DINODE_FMT_BTREE = 3

# XFS inode core field offsets - byte-calibrated against a real mkfs.xfs
# (crc=1) image, not against memory:
#   magic u16 @0, mode u16 @2, version u8 @4 (=3 on v5 fs), format u8 @5,
#   uid u32 @8, gid u32 @12, nlink u32 @16, atime/mtime/ctime 8B @32/40/48,
#   size u64 @56, nblocks u64 @64, extsize u32 @72, nextents u32 @76,
#   anextents u16 @80, forkoff u8 @82, aformat u8 @83, dmevmask @84,
#   gen @92;  v3 only: crtime @144, di_ino u64 @152, uuid @160..175.
INO_MODE = 2
INO_VERSION = 4
INO_FORMAT = 5
INO_UID = 8
INO_GID = 12
INO_NLINK = 16
INO_SIZE = 56
INO_NBLOCKS = 64
INO_NEXTENTS = 76
INO_FORKOFF = 82
# data fork offset in the literal area
FORK_OFF_V2 = 100
FORK_OFF_V3 = 176


def _be16(b: bytes, o: int) -> int:
    return struct.unpack_from(">H", b, o)[0]


def _be32(b: bytes, o: int) -> int:
    return struct.unpack_from(">I", b, o)[0]


def _be64(b: bytes, o: int) -> int:
    return struct.unpack_from(">Q", b, o)[0]


class XfsInode:
    """Parsed XFS inode core (fields we need only)."""

    __slots__ = ("offset", "ino", "mode", "version", "fmt", "uid", "gid",
                 "nlink", "size", "nextents", "forkoff", "gen", "raw")

    def __init__(self, offset: int, raw: bytes):
        self.offset = offset
        self.raw = raw
        self.mode = _be16(raw, INO_MODE)
        self.version = raw[INO_VERSION]        # u8
        self.fmt = raw[INO_FORMAT]             # u8
        self.uid = _be32(raw, INO_UID)
        self.gid = _be32(raw, INO_GID)
        self.nlink = _be32(raw, INO_NLINK)
        self.size = _be64(raw, INO_SIZE)
        self.nextents = (_be64(raw, 24) if self.version == 3 and
                         _be64(raw, 120) & (1 << 4) else
                         _be32(raw, INO_NEXTENTS))
        self.forkoff = raw[INO_FORKOFF]
        self.gen = _be32(raw, 92)
        if self.version >= 3:
            self.ino = _be64(raw, 152)
        else:
            # v2 inodes carry their number implicitly (offset/ag)
            self.ino = 0

    @property
    def is_regular(self) -> bool:
        return (self.mode & 0xF000) == 0x8000

    @property
    def is_dir(self) -> bool:
        return (self.mode & 0xF000) == 0x4000

    @property
    def is_freed(self) -> bool:
        return self.mode == 0 and self.nlink == 0

    @property
    def fork_offset(self) -> int:
        return FORK_OFF_V3 if self.version >= 3 else FORK_OFF_V2


def decode_bmbt_rec(rec: bytes) -> Tuple[int, int, int, int]:
    """Decode one 128-bit big-endian bmap extent record.
    Returns (startoff, startblock, blockcount, flag)."""
    l0, l1 = struct.unpack(">QQ", rec)
    flag = l0 >> 63
    startoff = (l0 >> 9) & ((1 << 54) - 1)
    startblock = ((l0 & 0x1FF) << 43) | (l1 >> 21)
    blockcount = l1 & 0x1FFFFF
    return startoff, startblock, blockcount, flag



def _crc32c(data: bytes) -> int:
    """Return the reflected Castagnoli CRC32C used by XFS metadata."""
    crc = 0xFFFFFFFF
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = (crc >> 1) ^ (0x82F63B78 if crc & 1 else 0)
    return crc ^ 0xFFFFFFFF


def verify_xfs_crc32c(raw: bytes, crc_offset: int) -> bool:
    """Verify a little-endian XFS CRC32C with its checksum field zeroed."""
    if (not isinstance(crc_offset, int) or isinstance(crc_offset, bool) or
            crc_offset < 0 or crc_offset + 4 > len(raw)):
        raise ValueError("invalid XFS checksum field offset")
    expected = struct.unpack_from("<I", raw, crc_offset)[0]
    checked = bytearray(raw)
    checked[crc_offset:crc_offset + 4] = bytes(4)
    return _crc32c(checked) == expected

XFS_SB_FEAT_RO_COMPAT_REFLINK = 1 << 2


def decode_superblock_features(sb: bytes) -> Dict[str, object]:
    """Decode v5 read-only-compatible features relevant to recovery."""
    if len(sb) < 224 or _be32(sb, 0) != XFS_SB_MAGIC:
        raise ValueError("invalid XFS superblock feature buffer")
    version = _be16(sb, 100) & 0x0F
    features = _be32(sb, 212) if version == 5 else 0
    return {
        "version": version,
        "features_ro_compat": features,
        "reflink_enabled": bool(features & XFS_SB_FEAT_RO_COMPAT_REFLINK),
        "refcount_btree_required": bool(features & XFS_SB_FEAT_RO_COMPAT_REFLINK),
        "refcount_btree_verified": False,
    }
def validate_inode_candidate(raw: bytes, inode_size: int, max_size: int = 1 << 40) -> None:
    """Validate an XFS inode core and inline fork before admitting a scan candidate."""
    if (not isinstance(raw, (bytes, bytearray)) or isinstance(inode_size, bool)
            or not isinstance(inode_size, int) or inode_size not in (256, 512, 1024, 2048)
            or len(raw) != inode_size):
        raise ValueError("invalid XFS inode buffer or declared inode size")
    if raw[:2] != b"IN":
        raise ValueError("invalid XFS inode magic")
    version = raw[INO_VERSION]
    if version not in (2, 3):
        raise ValueError("unsupported XFS inode version")
    fork_start = FORK_OFF_V3 if version == 3 else FORK_OFF_V2
    if inode_size < fork_start + 4:
        raise ValueError("XFS inode is too small for its data fork")
    fmt = raw[INO_FORMAT]
    if fmt not in (XFS_DINODE_FMT_DEV, XFS_DINODE_FMT_LOCAL,
                   XFS_DINODE_FMT_EXTENTS, XFS_DINODE_FMT_BTREE):
        raise ValueError("unsupported XFS inode fork format")
    mode = _be16(raw, INO_MODE)
    nlink = _be32(raw, INO_NLINK)
    if mode == 0:
        if nlink != 0:
            raise ValueError("freed XFS inode has nonzero link count")
    elif (mode & 0xF000) not in (0x1000, 0x2000, 0x4000, 0x6000, 0x8000, 0xA000, 0xC000):
        raise ValueError("invalid XFS inode file type")
    size = _be64(raw, INO_SIZE)
    if isinstance(max_size, bool) or not isinstance(max_size, int) or max_size < 0:
        raise ValueError("invalid XFS inode size limit")
    if size > max_size:
        raise ValueError("XFS inode size exceeds recovery limit")
    forkoff = raw[INO_FORKOFF]
    fork_bytes = inode_size - fork_start
    if forkoff and forkoff * 8 > fork_bytes:
        raise ValueError("XFS attribute fork offset exceeds inode bounds")
    data_bytes = forkoff * 8 if forkoff else fork_bytes
    nextents = (_be64(raw, 24) if version == 3 and (_be64(raw, 120) & (1 << 4))
                else _be32(raw, INO_NEXTENTS))
    if fmt == XFS_DINODE_FMT_EXTENTS and nextents * 16 > data_bytes:
        raise ValueError("XFS extent count exceeds inline data fork")
    if fmt == XFS_DINODE_FMT_BTREE:
        if data_bytes < 4:
            raise ValueError("XFS B-tree root exceeds inline data fork")
        level, count = struct.unpack_from(">HH", raw, fork_start)
        capacity = (data_bytes - 4) // 16
        if not 1 <= level <= 64 or not 1 <= count <= capacity:
            raise ValueError("invalid XFS inline B-tree root geometry")
    if fmt == XFS_DINODE_FMT_LOCAL and size > data_bytes:
        raise ValueError("XFS local data exceeds inline data fork")


class XfsUndelete:
    """Read-only XFS image scanner / recovery engine."""

    def __init__(self, image: str, *, offset: int = 0, length=None):
        self.path = image
        if length is None:
            if offset != 0:
                raise ValueError("partition offset requires length")
            self.f = open(image, "rb")
        else:
            from linux_recovery.partition_view import PartitionView
            self.f = PartitionView(image, offset, length)
        try:
            self._read_superblock()
        except Exception:
            self.f.close()
            raise

    # -- context manager (same usage style as Ext4Undelete) ---------------
    def __enter__(self) -> "XfsUndelete":
        return self

    def __exit__(self, *exc) -> None:
        self.f.close()

    def close(self) -> None:
        self.f.close()

    # ----------------------------------------------------------- superblock
    def _read_superblock(self) -> None:
        self.f.seek(0)
        sb = self.f.read(512)
        if len(sb) < 128 or _be32(sb, 0) != XFS_SB_MAGIC:
            raise ValueError("not an XFS filesystem (bad magic)")
        self.sb_blocksize = _be32(sb, 4)
        if (self.sb_blocksize < 512 or self.sb_blocksize > 65536 or
                self.sb_blocksize & (self.sb_blocksize - 1)):
            raise ValueError("invalid XFS filesystem block size")
        self.sb_dblocks = _be64(sb, 8)
        if self.sb_dblocks <= 0:
            raise ValueError("invalid XFS data block count")
        self.sb_logstart = _be64(sb, 48)
        self.sb_rootino = _be64(sb, 56)
        self.sb_uuid = bytes(sb[32:48])
        self.sb_agblocks = _be32(sb, 84)
        self.sb_agcount = _be32(sb, 88)
        self.sb_logblocks = _be32(sb, 96)
        self.sb_versionnum = _be16(sb, 100)
        self.sb_sectsize = _be16(sb, 102)
        self.sb_inodesize = _be16(sb, 104)
        self.sb_inopblock = _be16(sb, 106)
        self.sb_agblklog = sb[124]
        if (not self.sb_agblocks or not self.sb_agcount or
                self.sb_agblklog != (self.sb_agblocks - 1).bit_length() or
                (self.sb_agcount - 1) * self.sb_agblocks >= self.sb_dblocks or
                self.sb_agcount * self.sb_agblocks < self.sb_dblocks):
            raise ValueError("invalid XFS allocation group geometry")
        if (self.sb_sectsize < 512 or self.sb_sectsize > self.sb_blocksize or
                self.sb_sectsize & (self.sb_sectsize - 1) or
                self.sb_inodesize not in (256, 512, 1024, 2048) or
                self.sb_inodesize > self.sb_blocksize // 2 or
                self.sb_blocksize % self.sb_inodesize or
                self.sb_inopblock != self.sb_blocksize // self.sb_inodesize):
            raise ValueError("invalid XFS sector or inode size")
        self.sb_version = self.sb_versionnum & 0x0F
        feature_info = decode_superblock_features(sb)
        self.sb_features_ro_compat = feature_info['features_ro_compat']
        self.reflink_enabled = feature_info['reflink_enabled']
        if self.sb_version not in (4, 5):
            raise ValueError("unsupported XFS superblock version")
        if self.sb_version == 5 and self.sb_inodesize < 512:
            raise ValueError("XFS v5 inode size below 512 bytes is unsupported")
        self.block_size = self.sb_blocksize
        self.image_size = self.sb_dblocks * self.block_size
        self.f.seek(0, 2)
        self.source_size = self.f.tell()
        if self.source_size < self.image_size:
            raise ValueError("truncated XFS image: declared data area exceeds source")
        # log region (in fs blocks; sb_logstart==0 -> external device)
        self.log_first = (self._physical_block(self.sb_logstart, self.sb_logblocks)
                          if self.sb_logstart else 0)
        self.log_nblocks = self.sb_logblocks

    # -------------------------------------------------------------- helpers
    def _physical_block(self, fsblock: int, count: int = 1) -> int:
        """Convert an AG-encoded XFS fsblock to a linear image block."""
        if (isinstance(fsblock, bool) or not isinstance(fsblock, int) or
                isinstance(count, bool) or not isinstance(count, int) or
                fsblock < 0 or count <= 0):
            raise ValueError("invalid XFS filesystem block range")
        ag = fsblock >> self.sb_agblklog
        block = fsblock & ((1 << self.sb_agblklog) - 1)
        physical = ag * self.sb_agblocks + block
        if (count <= 0 or ag >= self.sb_agcount or
                block + count > self.sb_agblocks or
                physical + count > self.sb_dblocks):
            raise ValueError("XFS extent outside allocation group or filesystem")
        return physical

    def read_block(self, block_no: int, count: int = 1) -> bytes:
        if (isinstance(block_no, bool) or not isinstance(block_no, int) or
                isinstance(count, bool) or not isinstance(count, int) or
                block_no < 0 or count <= 0 or
                block_no + count > self.sb_dblocks):
            raise ValueError("XFS block read outside declared data area")
        return self.read_bytes(block_no * self.block_size,
                               count * self.block_size)

    def read_bytes(self, off: int, n: int) -> bytes:
        if (isinstance(off, bool) or not isinstance(off, int) or
                isinstance(n, bool) or not isinstance(n, int) or
                off < 0 or n < 0 or off + n > self.image_size):
            raise ValueError("XFS byte read outside declared data area")
        self.f.seek(off)
        raw = self.f.read(n)
        if len(raw) != n:
            raise ValueError("truncated XFS source read")
        return raw

    def _in_log_region(self, block_no: int, count: int = 1) -> bool:
        if not self.log_first or not self.log_nblocks or count <= 0:
            return False
        return (block_no < self.log_first + self.log_nblocks and
                block_no + count > self.log_first)

    # ------------------------------------------------------------- extents
    def _walk_extents(self, raw: bytes, base: int, fmt: int,
                      depth_level: int = -1, expected_owner=None) -> List[Tuple[int, int, int]]:
        """Walk the inode's four-byte bmdr root, then external BMAP nodes."""
        if fmt != XFS_DINODE_FMT_BTREE:
            return []
        end = base + raw[INO_FORKOFF] * 8 if raw[INO_FORKOFF] else len(raw)
        if not base + 4 <= end <= len(raw):
            raise ValueError("invalid XFS B-tree root fork bounds")
        level, count = struct.unpack_from(">HH", raw, base)
        capacity = (end - base - 4) // 16  # 8-byte key plus 8-byte pointer
        if not 1 <= level <= 64 or not 1 <= count <= capacity:
            raise ValueError("invalid XFS B-tree root level or count")
        keys = [_be64(raw, base + 4 + index * 8) for index in range(count)]
        if any(keys[index] >= keys[index + 1] for index in range(len(keys) - 1)):
            raise ValueError("XFS B-tree root keys are not strictly increasing")
        pointers = base + 4 + capacity * 8
        seen = set()
        sibling_blocks = {}
        result = []
        for index in range(count):
            pointer = _be64(raw, pointers + index * 8)
            child = self._read_bmbt_child(pointer, level - 1, seen,
                                          expected_owner, sibling_blocks)
            if child and min(item[0] for item in child) != keys[index]:
                raise ValueError("XFS B-tree root separator key does not match child")
            result += child
        nullfsblock = (1 << 64) - 1
        for tree_level, blocks in sibling_blocks.items():
            for index, (block, left, right) in enumerate(blocks):
                expected_left = blocks[index - 1][0] if index else nullfsblock
                expected_right = blocks[index + 1][0] if index + 1 < len(blocks) else nullfsblock
                if left != expected_left or right != expected_right:
                    raise ValueError("XFS B-tree sibling links are inconsistent")
        return result

    def _read_bmbt_child(self, pointer: int, level: int, seen: set,
                         expected_owner=None, sibling_blocks=None) -> List[Tuple[int, int, int]]:
        if not pointer or pointer in seen:
            raise ValueError("null, repeated or cyclic XFS B-tree pointer")
        seen.add(pointer)
        block = self._physical_block(pointer)
        if self._in_log_region(block):
            raise ValueError("XFS B-tree pointer overlaps internal log")
        return self._walk_bmbt_block(self.read_block(block), level, seen,
                                     expected_block=pointer, expected_owner=expected_owner,
                                     sibling_blocks=sibling_blocks)

    def _walk_bmbt_block(self, blk: bytes, expected_level=None, seen=None,
                         expected_block=None, expected_owner=None,
                         sibling_blocks=None) -> List[Tuple[int, int, int]]:
        if len(blk) != self.block_size:
            raise ValueError("truncated XFS B-tree block")
        magic = blk[:4]
        expected_magic = b"BMA3" if self.sb_version == 5 else b"BMAP"
        if magic != expected_magic:
            raise ValueError("invalid XFS B-tree block magic")
        # Long-pointer btree headers include siblings. CRC-enabled v5
        # headers additionally include block identity, owner and checksum.
        header = 72 if magic == b"BMA3" else 24
        if magic == b"BMA3":
            if not verify_xfs_crc32c(blk, 64):
                raise ValueError("XFS B-tree CRC32C checksum mismatch")
            recorded_block = _be64(blk, 24)
            recorded_uuid = bytes(blk[40:56])
            recorded_owner = _be64(blk, 56)
            if expected_block is not None and recorded_block != expected_block:
                raise ValueError("XFS B-tree block address identity mismatch")
            if recorded_uuid != self.sb_uuid:
                raise ValueError("XFS B-tree block UUID mismatch")
            if expected_owner is not None and recorded_owner != expected_owner:
                raise ValueError("XFS B-tree owner inode mismatch")
        level, count = struct.unpack_from(">HH", blk, 4)
        if expected_block is not None and sibling_blocks is not None:
            left_sibling, right_sibling = struct.unpack_from(">QQ", blk, 8)
            sibling_blocks.setdefault(level, []).append(
                (expected_block, left_sibling, right_sibling))
        capacity = (len(blk) - header) // 16
        if (not 0 <= level < 64 or not 1 <= count <= capacity or
                (expected_level is not None and level != expected_level)):
            raise ValueError("invalid XFS B-tree level or record count")
        if level == 0:
            result = []
            previous_end = 0
            for index in range(count):
                offset = header + index * 16
                logical, block, length, flag = decode_bmbt_rec(blk[offset:offset + 16])
                if not length:
                    raise ValueError("zero-length XFS B-tree extent")
                if logical < previous_end:
                    raise ValueError("XFS B-tree leaf extents overlap or are out of order")
                previous_end = logical + length
                if not flag:
                    result.append((logical, block, length))
            return result
        keys = [_be64(blk, header + index * 8) for index in range(count)]
        if any(keys[index] >= keys[index + 1] for index in range(len(keys) - 1)):
            raise ValueError("XFS B-tree internal keys are not strictly increasing")
        pointers = header + capacity * 8
        seen = seen if seen is not None else set()
        result = []
        for index in range(count):
            pointer = _be64(blk, pointers + index * 8)
            if pointer in (0, (1 << 64) - 1):
                raise ValueError("XFS B-tree contains an invalid child pointer")
            child_extents = self._read_bmbt_child(
                pointer, level - 1, seen, expected_owner, sibling_blocks)
            if child_extents and min(item[0] for item in child_extents) != keys[index]:
                raise ValueError("XFS B-tree separator key does not match child extent")
            result += child_extents
        return result

    def inode_extents(self, ino: XfsInode,
                      nextents: Optional[int] = None
                      ) -> List[Tuple[int, int, int]]:
        """Decode the data fork extent map of an inode."""
        n = nextents if nextents is not None else ino.nextents
        if ino.fmt == XFS_DINODE_FMT_EXTENTS:
            base = ino.fork_offset
            end = base + ino.forkoff * 8 if ino.forkoff else len(ino.raw)
            if not base <= end <= len(ino.raw) or n < 0 or n * 16 > end - base:
                raise ValueError("XFS extent count exceeds data fork")
            out: List[Tuple[int, int, int]] = []
            for i in range(n):
                off = base + i * 16
                if off + 16 > len(ino.raw):
                    break
                so, sb, bc, _fl = decode_bmbt_rec(ino.raw[off:off + 16])
                if not _fl:
                    out.append((so, sb, bc))
            return out
        if ino.fmt == XFS_DINODE_FMT_BTREE:
            return self._walk_extents(ino.raw, ino.fork_offset,
                                      XFS_DINODE_FMT_BTREE,
                                      expected_owner=ino.ino if ino.version >= 3 else None)
        return []

    # --------------------------------------------------------- file content
    def read_file_data(self, ino: XfsInode,
                       nextents: Optional[int] = None,
                       max_size: int = 8 * 1024 * 1024 * 1024) -> bytes:
        """Reconstruct file bytes from an extent map."""
        if _be16(ino.raw, 90) & 1:
            raise ValueError("XFS realtime data requires the separate realtime device")
        size = ino.size
        if size <= 0:
            return b""
        if size > max_size:
            raise ValueError("inode too large (%d bytes) for recovery" % size)
        bs = self.block_size
        data = bytearray(size)
        extents = sorted(self.inode_extents(ino, nextents),
                         key=lambda e: e[0])
        previous_end = 0
        for so, sb, bc in extents:
            if (isinstance(so, bool) or not isinstance(so, int) or
                    isinstance(sb, bool) or not isinstance(sb, int) or
                    isinstance(bc, bool) or not isinstance(bc, int) or
                    so < 0 or bc <= 0 or sb < 0 or
                    so + bc > (1 << 54)):
                raise ValueError("invalid XFS logical extent range")
            if so < previous_end:
                raise ValueError("overlapping XFS logical extents")
            previous_end = so + bc
            if so * bs >= size or sb == 0:
                continue
            physical = self._physical_block(sb, bc)
            if self._in_log_region(physical, bc):
                raise ValueError("XFS data extent overlaps internal log")
            start = so * bs
            if start >= size:
                continue
            want = min(bc * bs, size - start)
            raw = self.read_bytes(physical * bs, want)
            if len(raw) != want:
                raise ValueError("truncated XFS data extent")
            data[start:start + want] = raw
        return bytes(data)

    # ------------------------------------------------------------ inode scan
    def _scan_inodes_disk(self, progress: Optional[callable] = None
                          ) -> List[XfsInode]:
        """Brute-scan the data area at inode-size granularity for inode
        cores (IN magic + plausible fields).  The log region is skipped -
        inode copies living there are handled by scan_log()."""
        found: List[XfsInode] = []
        isz = self.sb_inodesize
        total = self.sb_dblocks
        nblocks = total
        step = isz
        pos = 0
        CH = 64 * 1024 * 1024
        blk_of = lambda off: off // self.block_size
        while pos < self.image_size:
            n = min(CH, self.image_size - pos)
            buf = self.read_bytes(pos, n)
            if not self._in_log_region(blk_of(pos), blk_of(pos + n - 1) + 1
                                       - blk_of(pos) + 0):
                # fast path: chunk fully outside the log
                self._scan_buf_inodes(buf, pos, isz, found)
            else:
                # scan per-inode so we can skip log blocks precisely
                for o in range(0, n, step):
                    bno = (pos + o) // self.block_size
                    if self._in_log_region(bno):
                        continue
                    raw = buf[o:o + isz]
                    if len(raw) < isz:
                        break
                    self._maybe_inode(raw, pos + o, found)
            if progress:
                progress(pos + n, self.image_size)
            pos += n
        return found

    def _scan_buf_inodes(self, buf: bytes, base: int, isz: int,
                         found: List[XfsInode]) -> None:
        for o in range(0, len(buf) - isz + 1, isz):
            raw = buf[o:o + isz]
            self._maybe_inode(raw, base + o, found)

    def _maybe_inode(self, raw: bytes, off: int, found: List[XfsInode]) -> None:
        try:
            validate_inode_candidate(raw, self.sb_inodesize)
        except (ValueError, struct.error, TypeError):
            return
        fmt = raw[INO_FORMAT]
        if fmt not in (XFS_DINODE_FMT_LOCAL, XFS_DINODE_FMT_EXTENTS,
                       XFS_DINODE_FMT_BTREE):
            return
        found.append(XfsInode(off, raw))

    # ------------------------------------------------------------- log mining
    def scan_log(self) -> List[XfsInode]:
        """Mine the XFS log for inode images with a live extent map.

        Every inode flush copies the full core + literal area into the
        log, so the log holds *historical* inode versions - including the
        last pre-deletion state (nlink>0, extents intact) of rm'd files.
        """
        if not self.log_first or not self.log_nblocks:
            return []
        raw = self.read_block(self.log_first, self.log_nblocks)
        isz = self.sb_inodesize
        found: List[XfsInode] = []
        for o in range(0, len(raw) - isz + 1, 8):
            if raw[o:o + 2] != b"IN":
                continue
            img = raw[o:o + isz]
            if len(img) != isz:
                break
            try:
                validate_inode_candidate(img, isz)
            except (ValueError, struct.error, TypeError):
                continue
            ver = img[INO_VERSION]
            fmt = img[INO_FORMAT]
            if ver != 3 or fmt not in (XFS_DINODE_FMT_EXTENTS, XFS_DINODE_FMT_BTREE):
                continue
            nlink = _be32(img, INO_NLINK)
            size = _be64(img, INO_SIZE)
            nextents = XfsInode(0, img).nextents
            if nlink == 0 or size == 0 or nextents == 0:
                continue
            found.append(XfsInode(self.log_first * self.block_size + o, img))
        # keep the last (most recent = highest offset) image per inode no
        latest: Dict[int, XfsInode] = {}
        for ino in found:
            latest[ino.ino] = ino        # scan is in ascending log order
        return list(latest.values())

    def scan_refcount_btrees(self, *, strict=False):
        """Validate every AG refcount tree on reflink-enabled v5 filesystems."""
        if not self.reflink_enabled:
            return {"enabled": False, "verified": True, "records": [], "errors": []}
        from linux_recovery.xfs_refcount import parse_agf, walk_refcount_tree
        records = []
        errors = []
        for agno in range(self.sb_agcount):
            ag_start = agno * self.sb_agblocks
            expected_length = min(self.sb_agblocks, self.sb_dblocks - ag_start)
            try:
                agf_offset = (ag_start + 1) * self.block_size
                agf_raw = self.read_bytes(agf_offset, self.sb_sectsize)
                agf = parse_agf(agf_raw, agno=agno, expected_uuid=self.sb_uuid,
                                sector_size=self.sb_sectsize,
                                expected_length=expected_length)
                if agf['levels'] == 0:
                    continue
                ag_records = walk_refcount_tree(
                    lambda group, block: self.read_block(
                        (group << self.sb_agblklog) | block),
                    root=agf['root'], levels=agf['levels'], agno=agno,
                    ag_length=expected_length, block_size=self.block_size,
                    expected_uuid=self.sb_uuid, ag_start_block=ag_start)
                records.extend(ag_records)
            except (ValueError, OSError) as exc:
                errors.append({"agno": agno, "reason": str(exc)})
                if strict:
                    raise
        return {"enabled": True, "verified": not errors,
                "records": records, "errors": errors,
                "allocation_groups_checked": self.sb_agcount}

    def shared_extent_ranges(self, ino: XfsInode, inventory=None):
        """Map an inode's physical extents to verified shared-refcount ranges."""
        inventory = inventory or self.scan_refcount_btrees()
        if not inventory.get('enabled') or not inventory.get('records'):
            return []
        by_ag = {}
        for record in inventory['records']:
            if record['refcount'] > 1 and not record['cow_staging']:
                by_ag.setdefault(record['agno'], []).append(record)
        output = []
        for logical, physical, count in self.inode_extents(ino):
            agno = physical >> self.sb_agblklog
            agbno = physical & ((1 << self.sb_agblklog) - 1)
            end = agbno + count
            for record in by_ag.get(agno, []):
                left = max(agbno, record['startblock'])
                right = min(end, record['startblock'] + record['blockcount'])
                if left < right:
                    output.append({"logical_block": logical + left - agbno,
                                   "agno": agno, "startblock": left,
                                   "blockcount": right - left,
                                   "refcount": record['refcount']})
        return output

    # ---------------------------------------------------------------- scan
    def scan(self, outdir: str, progress: Optional[callable] = None,
             report_path: Optional[str] = None) -> List[Dict[str, object]]:
        """Recover files into outdir.

        1. live regular files (mode!=0, nlink>0, size>0) from their
           on-disk extent fork  -> rec_<ino>.bin
        2. deleted files: log-mined pre-deletion inode images whose
           on-disk inode is freed/absent -> rec_log_<ino>.bin
        Returns result dicts in the same shape as Ext4Undelete.scan().
        """
        out = Path(outdir)
        out.mkdir(parents=True, exist_ok=True)
        results: List[Dict[str, object]] = []

        refcount_inventory = self.scan_refcount_btrees()
        disk = self._scan_inodes_disk()
        live = [i for i in disk if i.is_regular and i.nlink > 0
                and i.size > 0]
        freed = [i for i in disk if i.is_freed]
        freed_inos = {i.ino for i in freed} \
            if self.sb_version >= 3 else set()

        # honest reporting: freed inodes (mode/nlink cleared) cannot be
        # rebuilt from disk - xfs_ifree zeroed their extent fork; they are
        # listed so the operator knows what existed and what was lost
        for ino in freed:
            results.append({
                "inode": ino.ino or ino.offset,
                "size": 0,
                "mode": 0,
                "extent_based": False,
                "recovered": False,
                "output": "",
                "error": "freed on disk: extent fork zeroed by xfs_ifree; "
                         "data blocks carved separately if signature known",
                "source": "disk",
                "reflink_enabled": self.reflink_enabled,


        for ino in live:
            name = out / ("rec_%d.bin" % (ino.ino or ino.offset))
            try:
                data = self.read_file_data(ino)
                from disk_recovery.integrity import write_verified
                integrity = write_verified(name, data)
                ok, err = True, ""
            except Exception as e:  # noqa: BLE001 - keep scanning
                ok, err = False, str(e)
            results.append({
                "inode": ino.ino or ino.offset,
                "size": ino.size,
                "mode": ino.mode,
                "extent_based": ino.fmt == XFS_DINODE_FMT_EXTENTS,
                "recovered": ok,
                "output": str(name) if ok else "",
                "error": err,
                "source": "disk",
                **(integrity if ok else {}),
                "reflink_enabled": self.reflink_enabled,


        # deleted: log images whose current on-disk inode is freed
        log_inodes = self.scan_log()
        for lino in log_inodes:
            if lino.size <= 0 or lino.ino == 0:
                continue
            if lino.ino not in freed_inos:
                # still a live file -> already recovered from disk above
                continue
            name = out / ("rec_log_%d.bin" % lino.ino)
            try:
                data = self.read_file_data(lino)
                # freed extents may be zeroed/overwritten; a file whose
                # content came back all-zero carries no information
                if data and not all(c == 0 for c in data):
                    from disk_recovery.integrity import write_verified
                    integrity = write_verified(name, data)
                    ok, err = True, ""
                else:
                    ok, err = False, "data blocks overwritten/zeroed"
            except Exception as e:  # noqa: BLE001
                ok, err = False, str(e)
            results.append({
                "inode": lino.ino,
                "size": lino.size,
                "mode": lino.mode,
                "extent_based": True,
                "recovered": ok,
                "output": str(name) if ok else "",
                "error": err,
                "source": "log",
                **(integrity if ok else {}),
            })
        if report_path:
            from disk_recovery.recovery_report import build_recovery_report, write_recovery_report
            write_recovery_report(
                report_path,
                build_recovery_report("xfs", self.path, results,
                                      records_seen=len(disk) + len(log_inodes)))
        return results
