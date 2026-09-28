"""Ext4Undelete: scan an ext2/3/4 filesystem image (or block device) for
unlinked-but-not-yet-overwritten inodes and rebuild their file content.

How ext4 deletion works (and why this is possible):
  rm unlinks the directory entry, drops i_links_count to 0 and stamps
  i_dtime.  The inode's i_block pointers and i_size are left intact and the
  data blocks are only *marked free* in the block bitmap - the bytes stay on
  disk until reused.  So a recently deleted file can be reconstructed purely
  from the on-disk inode + its (extent / indirect) block map.

This is a from-scratch, dependency-free parser.  It does NOT require
extundelete/debugfs and works directly on an image file (the recommended
workflow is: freeze the disk read-only, dd an image, then scan the image).

Verified against real mkfs.ext4 images (mount/rm/scan) in the test suite.
"""
from __future__ import annotations

import os
import struct
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

# inode.i_flags bit - when set, i_block holds an extent tree instead of
# the classic 15-pointer (12 direct + 3 indirect) layout.
EXT4_EXTENTS_FL = 0x80000
# magic stored in ext4_extent_header.eh_magic
EXTENT_MAGIC = 0xF30A


class Inode:
    """A parsed ext4 inode (only the fields we need)."""

    __slots__ = ("number", "mode", "size", "links_count", "dtime",
                 "i_flags", "i_blocks", "i_block", "uid", "gid")

    def __init__(self, number: int, mode: int, size: int, links_count: int,
                 dtime: int, i_flags: int, i_blocks: int, i_block: bytes,
                 uid: int = 0, gid: int = 0):
        self.number = number
        self.mode = mode
        self.size = size
        self.links_count = links_count
        self.dtime = dtime
        self.i_flags = i_flags
        self.i_blocks = i_blocks          # 512-byte sectors
        self.i_block = i_block            # 60 raw bytes
        self.uid = uid
        self.gid = gid

    @property
    def is_regular(self) -> bool:
        return (self.mode & 0xF000) == 0x8000

    @property
    def is_dir(self) -> bool:
        return (self.mode & 0xF000) == 0x4000

    @property
    def extent_based(self) -> bool:
        return bool(self.i_flags & EXT4_EXTENTS_FL)


def _u16(b: bytes, o: int) -> int:
    return struct.unpack_from("<H", b, o)[0]


def _u32(b: bytes, o: int) -> int:
    return struct.unpack_from("<I", b, o)[0]


class Ext4Undelete:
    """Read-only ext4 image scanner / undelete engine."""

    def __init__(self, image: str):
        self.path = image
        self.f = open(image, "rb")
        try:
            self._read_superblock()
        except Exception:
            self.f.close()
            raise

    # ----------------------------------------------------------- superblock
    def _read_superblock(self) -> None:
        self.f.seek(1024)
        sb = self.f.read(1024)
        if len(sb) < 1024:
            raise ValueError("file too small to be an ext filesystem")
        # ext magic is at offset 56
        if _u16(sb, 56) != 0xEF53:
            raise ValueError("not an ext2/3/4 filesystem (bad magic)")
        self.s_inodes_count = _u32(sb, 0)
        self.s_blocks_count = _u32(sb, 4)
        self.s_first_data_block = _u32(sb, 20)
        self.s_log_block_size = _u32(sb, 24)
        self.s_blocks_per_group = _u32(sb, 32)
        self.s_inodes_per_group = _u32(sb, 40)
        self.s_inode_size = _u16(sb, 88) or 128
        self.feat_incompat = _u32(sb, 96)
        self.feat_ro_compat = _u32(sb, 100)
        self.s_desc_size = _u16(sb, 254)

        self.block_size = 1024 << self.s_log_block_size
        self.inodes_per_group = self.s_inodes_per_group
        self.inodes_count = self.s_inodes_count
        self.feat_extents = bool(self.feat_incompat & 0x40)
        # 64bit / gdt_csum enable the 64-byte group descriptor
        self.big_desc = bool(self.feat_ro_compat & 0x30)
        self.desc_size = self.s_desc_size if self.big_desc else 32
        # group descriptor table starts right after the superblock block
        self.gdt_block = self.s_first_data_block + 1
        self.groups = (self.inodes_count + self.inodes_per_group - 1) \
            // self.inodes_per_group

    # -------------------------------------------------------------- helpers
    def read_block(self, block_no: int, count: int = 1) -> bytes:
        self.f.seek(block_no * self.block_size)
        return self.f.read(self.block_size * count)

    def _group_descriptor(self, g: int) -> Dict[str, int]:
        off = self.gdt_block * self.block_size + g * self.desc_size
        self.f.seek(off)
        d = self.f.read(self.desc_size)
        bmp_lo = _u32(d, 0)
        imp_lo = _u32(d, 4)
        itb_lo = _u32(d, 8)
        if self.big_desc and self.desc_size >= 64:
            bmp_hi = _u16(d, 32)
            imp_hi = _u16(d, 36)
            itb_hi = _u16(d, 40)
        else:
            bmp_hi = imp_hi = itb_hi = 0
        return {
            "block_bitmap": (bmp_hi << 32) | bmp_lo,
            "inode_bitmap": (imp_hi << 32) | imp_lo,
            "inode_table": (itb_hi << 32) | itb_lo,
        }

    def read_inode(self, n: int) -> Inode:
        """Read and parse inode number n (1-based)."""
        if n < 1 or n > self.inodes_count:
            raise IndexError("inode %d out of range" % n)
        g = (n - 1) // self.inodes_per_group
        local = (n - 1) % self.inodes_per_group
        gd = self._group_descriptor(g)
        off = gd["inode_table"] * self.block_size + local * self.s_inode_size
        self.f.seek(off)
        raw = self.f.read(self.s_inode_size)
        mode = _u16(raw, 0)
        uid = _u16(raw, 2)
        size_lo = _u32(raw, 4)
        dtime = _u32(raw, 20)
        gid = _u16(raw, 24)
        links = _u16(raw, 26)
        i_blocks = _u32(raw, 28)
        i_flags = _u32(raw, 32)
        i_block = raw[40:100]
        size_high = _u32(raw, 108)
        size = (size_high << 32) | size_lo
        return Inode(n, mode, size, links, dtime, i_flags, i_blocks,
                     i_block, uid, gid)

    # ----------------------------------------------------------- extents
    def _walk_extents(self, buf: bytes) -> List[Tuple[int, int, int, bool]]:
        """Return list of (logical_block, length_blocks, physical_block,
        initialized) by walking an extent header + entries (recursing into
        internal nodes)."""
        magic, entries, _max, depth, _gen = struct.unpack_from("<HHHHI", buf, 0)
        if magic != EXTENT_MAGIC:
            raise ValueError("bad extent magic 0x%04X" % magic)
        out: List[Tuple[int, int, int, bool]] = []
        if depth == 0:
            for i in range(entries):
                base = 12 + i * 12
                ee_block, ee_len, ee_hi, ee_lo = struct.unpack_from(
                    "<IHHI", buf, base)
                init = True
                if ee_len & 0x8000:
                    init = False
                    ee_len &= 0x7FFF
                phys = (ee_hi << 32) | ee_lo
                out.append((ee_block, ee_len, phys, init))
            return out
        # internal node: each entry points to a child extent block
        for i in range(entries):
            base = 12 + i * 12
            _ei_block, ei_lo, ei_hi, _unused = struct.unpack_from(
                "<IIHH", buf, base)
            child = (ei_hi << 32) | ei_lo
            out += self._walk_extents(self.read_block(child))
        return out

    def _indirect_blocks(self, inode: Inode) -> List[Tuple[int, int]]:
        """Return list of (logical_block, physical_block) from the classic
        12 direct + 3 indirect pointer layout (non-extent inodes)."""
        bs = self.block_size
        ptrs = bs // 4
        result: List[Tuple[int, int]] = []
        ib = inode.i_block

        def walk(block_no: int, level: int, logical_first: int) -> None:
            buf = self.read_block(block_no)
            for i in range(ptrs):
                entry = _u32(buf, i * 4)
                if entry == 0:
                    continue
                logical = logical_first + i * (ptrs ** (level - 1))
                if level == 1:
                    result.append((logical, entry))
                else:
                    walk(entry, level - 1, logical)

        for i in range(12):
            e = _u32(ib, i * 4)
            if e:
                result.append((i, e))
        si = _u32(ib, 12 * 4)
        if si:
            walk(si, 1, 12)
        di = _u32(ib, 13 * 4)
        if di:
            walk(di, 2, 12 + ptrs)
        ti = _u32(ib, 14 * 4)
        if ti:
            walk(ti, 3, 12 + ptrs + ptrs * ptrs)
        return result

    # ----------------------------------------------------- file rebuild
    def read_file_data(self, inode: Inode,
                       max_size: int = 4 * 1024 * 1024 * 1024) -> bytes:
        """Reconstruct the bytes of a file from its inode block map."""
        if inode.size <= 0:
            return b""
        if inode.size > max_size:
            raise ValueError("inode %d too large (%d bytes) for recovery"
                             % (inode.number, inode.size))
        bs = self.block_size
        data = bytearray(inode.size)
        if inode.extent_based:
            extents = sorted(self._walk_extents(inode.i_block),
                             key=lambda e: e[0])
            for logical, length, phys, init in extents:
                if length <= 0 or phys == 0:
                    continue
                start = logical * bs
                if start >= inode.size:
                    continue
                want = min(length * bs, inode.size - start)
                if init:
                    raw = self.read_block(phys, length)
                    data[start:start + want] = raw[:want]
                # uninitialized extents are zero-filled (already zero)
        else:
            for logical, phys in sorted(self._indirect_blocks(inode),
                                        key=lambda p: p[0]):
                start = logical * bs
                if start >= inode.size:
                    continue
                want = min(bs, inode.size - start)
                raw = self.read_block(phys)
                data[start:start + want] = raw[:want]
        return bytes(data)

    # ------------------------------------------------------- directory scan
    # The deletion signal that is *always* present on disk after rm/debugfs rm
    # is: the directory entry is gone while the inode (+ its block map) is still
    # fully intact.  Kernel behaviour varies a lot across kernels / mount
    # states (i_links_count may not even reach 0 on disk before eviction, and
    # the inode-bitmap bit may still be set), so we walk the whole directory
    # tree and treat regular inodes that carry data blocks but are no longer
    # referenced by any parsed directory as deleted candidates.
    def _dirents_in_block(self, blk: bytes) -> List[Tuple[int, int, str, int]]:
        """Parse linear ext4 dirents from one directory data block.
        Returns (inode, file_type, name, rec_len).  Stops on anything that is
        not plain dirent data (htree index block / checksum tail / free space).
        """
        out: List[Tuple[int, int, str, int]] = []
        off = 0
        n = len(blk)
        while off + 8 <= n:
            ino, reclen, nlen, ftype = struct.unpack_from("<IHBB", blk, off)
            if ino == 0:
                break
            if reclen < 8 or off + reclen > n or nlen > reclen - 8 or nlen > 255:
                break
            name = blk[off + 8:off + 8 + nlen]
            try:
                name = name.decode("utf-8")
            except UnicodeDecodeError:
                break
            out.append((ino, ftype, name, reclen))
            off += reclen
        return out

    def _is_dx_root(self, blk: bytes, entries) -> bool:
        """True when this directory block is an htree dx_root ('.' '..' each
        rec_len 12, followed by a plausible dx_root_info header)."""
        if len(entries) < 2 or entries[0][2] != "." or entries[1][2] != "..":
            return False
        if entries[0][3] != 12 or entries[1][3] != 12:
            return False
        if len(blk) < 32:
            return False
        reserved = _u32(blk, 24)
        hash_ver = blk[28]
        info_len = blk[29]
        indirect = blk[30]
        return (reserved == 0 and hash_ver <= 3
                and info_len in (8, 12) and indirect <= 2)

    def _read_inode_blocks(self, ino: Inode) -> List[int]:
        """Physical block numbers that make up an inode's data (no content)."""
        out: List[int] = []
        try:
            if ino.extent_based:
                for _logical, length, phys, init in self._walk_extents(ino.i_block):
                    if not init:
                        continue
                    for k in range(length):
                        out.append(phys + k)
            else:
                for _logical, phys in self._indirect_blocks(ino):
                    out.append(phys)
        except ValueError:
            pass
        return out

    def _referenced_inodes(self) -> Tuple[set, bool]:
        """Walk directories from the root; return (referenced_inode_set,
        complete).  complete=False when an htree (indexed) directory was found
        whose leaves we cannot enumerate without dx parsing -> callers must then
        fall back to strong signals (i_links_count==0)."""
        referenced = {2}
        complete = True
        seen: set = set()
        stack = [2]
        while stack:
            dn = stack.pop()
            if dn in seen:
                continue
            seen.add(dn)
            try:
                ino = self.read_inode(dn)
            except (IndexError, OSError):
                complete = False
                continue
            if not ino.is_dir or ino.size <= 0:
                continue
            for phys in self._read_inode_blocks(ino):
                try:
                    blk = self.read_block(phys)
                except OSError:
                    complete = False
                    continue
                entries = self._dirents_in_block(blk)
                if self._is_dx_root(blk, entries):
                    complete = False
                    continue
                for (ino_n, ftype, name, _reclen) in entries:
                    if name in (".", "..") or ino_n <= 0:
                        continue
                    try:
                        tgt = self.read_inode(ino_n)
                    except (IndexError, OSError):
                        continue
                    if tgt.mode == 0:
                        continue
                    referenced.add(ino_n)
                    if tgt.is_dir and ino_n not in seen:
                        stack.append(ino_n)
        return referenced, complete

    # ------------------------------------------------------------- scan
    def find_unlinked_inodes(self, regular_only: bool = True
                             ) -> List[Inode]:
        """Regular inodes that carry a non-empty block map but are no longer
        referenced by any directory entry on disk (i.e. recently deleted but
        not yet overwritten).

        Primary signal: absent from the directory tree.  When a directory
        could not be parsed completely (htree), fall back to the classic strong
        signal i_links_count == 0 (kernel truncation/eviction already applied).
        """
        referenced, complete = self._referenced_inodes()
        found: List[Inode] = []
        for n in range(1, self.inodes_count + 1):
            try:
                ino = self.read_inode(n)
            except (IndexError, OSError):
                continue
            # skip ext4 reserved inodes (1..10) - the journal / resize inodes
            # are regular files but are system-owned and never deleted
            if ino.number <= 10 or ino.mode == 0 or ino.size <= 0 \
                    or ino.i_blocks <= 0:
                continue
            if regular_only and not ino.is_regular:
                continue
            if complete and ino.number not in referenced:
                found.append(ino)
            elif ino.links_count == 0 and ino.size > 0:
                # legacy strong signal (kernel-free deletion model)
                found.append(ino)
        return found

    def scan(self, outdir: str, regular_only: bool = True,
             progress: Optional[callable] = None) -> List[Dict[str, object]]:
        """Recover unlinked regular files into outdir; each is named
        `rec_<inode>.bin`.  Returns a list of result dicts.

        Note: the original name is lost once the directory entry is removed;
        recovering it requires journal parsing (out of scope here).
        """
        out = Path(outdir)
        out.mkdir(parents=True, exist_ok=True)
        results: List[Dict[str, object]] = []
        inodes = self.find_unlinked_inodes(regular_only=regular_only)
        for i, ino in enumerate(inodes):
            name = out / ("rec_%d.bin" % ino.number)
            try:
                data = self.read_file_data(ino)
                name.write_bytes(data)
                ok = True
                err = ""
            except Exception as e:  # noqa: BLE001 - keep scanning others
                err = str(e)
                ok = False
            results.append({
                "inode": ino.number,
                "size": ino.size,
                "mode": ino.mode,
                "extent_based": ino.extent_based,
                "recovered": ok,
                "output": str(name) if ok else "",
                "error": err,
            })
            if progress:
                progress(i + 1, len(inodes))
        return results

    # ----------------------------------------------------- JBD2 journal
    # After a real kernel `rm`, ext4 evicts the inode and truncates it
    # (i_size -> 0, i_block -> 0) on disk.  The ONLY place the pre-deletion
    # inode (with its block map) survives is the JBD2 journal, which keeps
    # committed copies of metadata blocks until they wrap.  This recovers
    # deleted files by pulling the last good (links>0, size>0) copy of each
    # deleted inode's table block out of the journal, then reading the data
    # blocks (still physically present, just freed) from the main fs.
    JBD2_MAGIC = 0xC03B3998
    JFS_DESCRIPTOR = 1
    JFS_COMMIT = 2
    JFS_REVOKE = 4
    # JBD2 superblock (journal_superblock_t) field offsets - byte-calibrated
    # against fs/jbd2/journal.h.  The previous code read s_blocksize at @12
    # (actually s_maxlen), s_maxlen at @16 (actually s_first) and s_first at
    # @20 (actually s_sequence) - every field off by 4 bytes, which made the
    # journal walk land on the wrong blocks and is why the journal test was
    # marked @expectedFailure.
    JBD2_SB_BLOCKSIZE = 8
    JBD2_SB_MAXLEN = 12
    JBD2_SB_FIRST = 16
    JBD2_SB_FEATURE_INCOMPAT = 36
    JBD2_FEATURE_INCOMPAT_64BIT = 0x4   # set -> v2 12-byte tags, else v1 8-byte
    JBD2_FLAG_LAST = 0x1
    JBD2_FLAG_ESCAPE = 0x2
    JBD2_FLAG_SAME_UUID = 0x4
    JBD2_FLAG_DELETED = 0x8
    JFS_SUPERBLOCK = 3
    JFS_REVOKE = 4

    def _journal_inum(self):
        self.f.seek(1024)
        sb = self.f.read(1024)
        jnum = _u32(sb, 224)          # s_journal_inum
        return jnum if jnum else None

    def _journal_phys_list(self):
        jnum = self._journal_inum()
        if not jnum:
            return None
        try:
            ji = self.read_inode(jnum)
        except (IndexError, OSError):
            return None
        extents = self._walk_extents(ji.i_block)
        if not extents:
            return None
        phys = {}
        for logical, length, p, _init in extents:
            for k in range(length):
                phys[logical + k] = p + k
        if not phys:
            return None
        return [phys.get(i) for i in range(max(phys) + 1)]

    def _inode_table_block_set(self):
        s = set()
        per = self.block_size // self.s_inode_size
        blocks = (self.inodes_per_group + per - 1) // per
        for g in range(self.groups):
            gd = self._group_descriptor(g)
            itb = gd["inode_table"]
            for b in range(blocks):
                s.add(itb + b)
        return s

    def _parse_desc_tags(self, buf, tag_size, tag_off=12):
        """Parse descriptor block tags starting at ``tag_off``.

        A descriptor block is ``journal_header_t`` (12B) optionally followed by
        a 16-byte UUID (when the preceding commit did not set SAME_UUID), then
        the tag array.  We try both 12 and 28 and keep whichever yields tags
        whose block numbers land inside the filesystem."""
        tags = []
        n = len(buf)
        off = tag_off
        while off + tag_size <= n and tag_size >= 8:
            low, flags = struct.unpack_from(">II", buf, off)
            if tag_size >= 12:
                high = struct.unpack_from(">I", buf, off + 8)[0]
            else:
                high = 0
            blocknr = (high << 32) | low
            tags.append((blocknr, flags))
            if flags & self.JBD2_FLAG_LAST:
                break
            off += tag_size
        return tags

    def _detect_tag_size(self, phys_list, it_blocks, s_first, s_maxlen):
        """Determine the descriptor tag size (8 for v1, 12 for v2 64-bit).

        Primary path: read ``JBD2_FEATURE_INCOMPAT_64BIT`` straight from the
        JBD2 superblock - deterministic and correct.  The old heuristic that
        counted inode-table-block matches was unreliable and is kept only as a
        fallback for images whose JBD2 superblock is damaged."""
        try:
            jsb = self.read_block(phys_list[0])
            if struct.unpack_from(">I", jsb, 0)[0] == self.JBD2_MAGIC:
                feat = struct.unpack_from(">I", jsb, self.JBD2_SB_FEATURE_INCOMPAT)[0]
                return 12 if (feat & self.JBD2_FEATURE_INCOMPAT_64BIT) else 8
        except Exception:
            pass
        # fallback heuristic (legacy)
        best = None
        best_cnt = 0
        for ts in (8, 12):
            cnt = 0
            pending = []
            for jb in range(s_maxlen):
                idx = (s_first + jb) % s_maxlen
                if idx >= len(phys_list) or phys_list[idx] is None:
                    continue
                content = self.read_block(phys_list[idx])
                if struct.unpack_from(">I", content, 0)[0] != self.JBD2_MAGIC:
                    if pending:
                        pending.pop(0)
                    continue
                btype = struct.unpack_from(">I", content, 4)[0]
                if btype == self.JFS_DESCRIPTOR:
                    pending = self._parse_desc_tags(content, ts)
                    for bn, _f in pending:
                        if bn in it_blocks:
                            cnt += 1
                elif btype == self.JFS_COMMIT:
                    pending = []
            if cnt > best_cnt:
                best_cnt = cnt
                best = ts
        return best

    def _parse_journal(self):
        phys_list = self._journal_phys_list()
        if not phys_list:
            return None
        jsb = self.read_block(phys_list[0])
        if struct.unpack_from(">I", jsb, 0)[0] != self.JBD2_MAGIC:
            return None
        # JBD2 superblock fields (journal_superblock_t) - the old code read
        # every field 4 bytes too high (s_blocksize@12 instead of @8 ...),
        # which made the whole journal walk land on wrong blocks.
        js_blocksize = struct.unpack_from(">I", jsb, self.JBD2_SB_BLOCKSIZE)[0]
        s_maxlen = struct.unpack_from(">I", jsb, self.JBD2_SB_MAXLEN)[0]
        s_first = struct.unpack_from(">I", jsb, self.JBD2_SB_FIRST)[0]
        if not s_maxlen:
            return None
        it_blocks = self._inode_table_block_set()
        tag_size = self._detect_tag_size(phys_list, it_blocks, s_first, s_maxlen)
        if tag_size is None:
            tag_size = 8
        del it_blocks
        journal_blocks = {}     # fs_block -> [content, ...] (all versions)
        pending = []
        for jb in range(s_maxlen):
            idx = (s_first + jb) % s_maxlen
            if idx >= len(phys_list) or phys_list[idx] is None:
                continue
            content = self.read_block(phys_list[idx])
            if struct.unpack_from(">I", content, 0)[0] != self.JBD2_MAGIC:
                # this is a data block described by the preceding descriptor
                if pending:
                    blocknr, flags = pending.pop(0)
                    if (not (flags & self.JBD2_FLAG_DELETED) and blocknr):
                        # JBD2_FLAG_ESCAPE: the data block's first 4 bytes
                        # collided with JBD2_MAGIC, so the journal stored it
                        # XORed with 0xFFFFFFFF to avoid a false header match.
                        # Undo the XOR so the recovered bytes are correct.
                        if flags & self.JBD2_FLAG_ESCAPE:
                            content = self._xor_escape(content)
                        journal_blocks.setdefault(blocknr, []).append(content)
                continue
            btype = struct.unpack_from(">I", content, 4)[0]
            if btype == self.JFS_DESCRIPTOR:
                pending = self._parse_desc_tags(content, tag_size)
            elif btype == self.JFS_COMMIT:
                pending = []
        return journal_blocks

    @staticmethod
    def _xor_escape(content: bytes) -> bytes:
        """Undo the JBD2 ESCAPE XOR (applied to the first 4 bytes only)."""
        if len(content) < 4:
            return content
        head = struct.unpack_from(">I", content, 0)[0] ^ 0xFFFFFFFF
        return struct.pack(">I", head) + content[4:]

    def _parse_inode_bytes(self, buf, number, local_idx):
        off = local_idx * self.s_inode_size
        raw = buf[off:off + self.s_inode_size]
        if len(raw) < self.s_inode_size:
            return None
        mode = _u16(raw, 0)
        uid = _u16(raw, 2)
        size_lo = _u32(raw, 4)
        dtime = _u32(raw, 20)
        gid = _u16(raw, 24)
        links = _u16(raw, 26)
        i_blocks = _u32(raw, 28)
        i_flags = _u32(raw, 32)
        i_block = raw[40:100]
        size_high = _u32(raw, 108)
        size = (size_high << 32) | size_lo
        return Inode(number, mode, size, links, dtime, i_flags, i_blocks,
                     i_block, uid, gid)

    def find_deleted_inodes(self, regular_only: bool = True) -> List[Inode]:
        """All inodes with i_links_count == 0 (the truncated-on-delete ones
        that journal recovery targets).  Unlike find_unlinked_inodes this does
        NOT require size > 0, because a kernel-evicted inode has size 0."""
        found: List[Inode] = []
        for n in range(1, self.inodes_count + 1):
            try:
                ino = self.read_inode(n)
            except (IndexError, OSError):
                continue
            if ino.number <= 10 or ino.links_count != 0:
                continue
            if regular_only and not ino.is_regular:
                continue
            found.append(ino)
        return found

    def _journal_payload_blocks(self) -> List[bytes]:
        """Every fs-metadata block recorded between descriptor and commit
        blocks in the JBD2 journal, in ring order.  Layout-agnostic: it does
        NOT rely on decoding the descriptor tags (whose size varies between
        kernels/features), we just treat every non-magic ring slot that follows
        a descriptor as journaled fs content."""
        phys_list = self._journal_phys_list()
        if not phys_list:
            return []
        jsb = self.read_block(phys_list[0])
        if struct.unpack_from(">I", jsb, 0)[0] != self.JBD2_MAGIC:
            return []
        maxlen = struct.unpack_from(">I", jsb, 16)[0]
        first = struct.unpack_from(">I", jsb, 20)[0]
        payload: List[bytes] = []
        in_payload = False
        for jb in range(maxlen):
            idx = (first + jb) % maxlen
            if idx >= len(phys_list) or phys_list[idx] is None:
                continue
            content = self.read_block(phys_list[idx])
            if struct.unpack_from(">I", content, 0)[0] == self.JBD2_MAGIC:
                btype = struct.unpack_from(">I", content, 4)[0]
                in_payload = (btype == self.JFS_DESCRIPTOR)
                continue
            if in_payload:
                payload.append(content)
        return payload

    def _carve_deleted_inodes(self, payload_blocks: List[bytes]
                              ) -> List[Inode]:
        """Scan journal payload blocks for recoverable inode copies.

        We do not know the original fs block / inode number without tag
        decoding, so numbers are synthetic; only the *content* matters for
        rebuilding the file.

        The recoverable copy is the **pre-deletion** one: after a real ``rm``
        the kernel writes the inode back with ``i_links_count == 0`` *and*
        ``i_size == 0`` / an empty block map, so requiring ``i_links_count == 0``
        (the old filter) discarded exactly the copies we want.  We now accept
        any regular inode copy with a non-empty block map and then keep only
        those whose data blocks are still free - a live file's journal copy
        points at blocks that are still allocated, which also filters out
        blocks that merely *look* like inodes.
        """
        per = self.block_size // self.s_inode_size
        out: List[Inode] = []
        for blk in payload_blocks:
            variants = [blk]
            # JBD2_FLAG_ESCAPE stores data XORed with all-ones
            if struct.unpack_from(">I", blk, 0)[0] == self.JBD2_MAGIC:
                variants.append(bytes(b ^ 0xFF for b in blk))
            block_hits = 0
            for variant in variants:
                for slot in range(per):
                    ino = self._parse_inode_bytes(variant, -1, slot)
                    if (ino and ino.is_regular and ino.size > 0
                            and ino.i_blocks > 0
                            and self._inode_points_at_free_blocks(ino)):
                        out.append(ino)
                        block_hits += 1
                if block_hits:
                    break
        return out

    def _inode_points_at_free_blocks(self, inode: Inode) -> bool:
        """True when the inode's first data block is free in the block bitmap.

        A deleted file's blocks are exactly the free ones, so this both accepts
        real pre-deletion copies and rejects live files (whose journal copies
        point at allocated blocks) plus mis-parsed blocks whose "extents" point
        into still-used metadata such as the journal itself.
        """
        if not inode.extent_based:
            return False
        try:
            from .carve import Ext4FreeMap
            fm = getattr(self, "_free_map", None)
            if fm is None:
                fm = self._free_map = Ext4FreeMap(self)
            exts = self._walk_extents(inode.i_block)
        except Exception:  # noqa: BLE001
            return False
        for _logical, length, phys, _init in exts:
            if length > 0 and phys != 0:
                return fm.is_free(phys)
        return False

    def scan_journal(self, outdir: str, regular_only: bool = True,
                     progress: Optional[callable] = None) -> List[Dict[str, object]]:
        """Recover files deleted by a real kernel `rm`.

        Strategy (robust across kernel/mount behaviours):
          1. Main-fs scan: regular inodes whose data blocks are intact but whose
             directory entry is gone are recovered straight off the image - this
             covers the common prompt-response case where eviction/truncation
             has not been checkpointed yet (i_size and the block map survive).
          2. For inodes the kernel already truncated (i_links_count == 0,
             size == 0 on disk) the pre-deletion inode is pulled out of the
             JBD2 journal if a copy is still recorded there.
          3. Fallback: carve any deleted-but-intact inode copy out of the
             journal payload content (no descriptor decoding required).
        """
        out = Path(outdir)
        out.mkdir(parents=True, exist_ok=True)
        results: List[Dict[str, object]] = []
        seen_md5: set = set()

        def _emit(data: bytes, name: str, source: str,
                  ino_number: int = 0, size: int = 0) -> bool:
            if not data:
                return False
            m = __import__("hashlib").md5(data).hexdigest()
            if m in seen_md5:
                return False
            seen_md5.add(m)
            p = out / name
            p.write_bytes(data)
            results.append({
                "inode": ino_number,
                "size": size or len(data),
                "recovered": True,
                "output": str(p),
                "error": "",
                "source": source,
            })
            return True

        # 1) intact unlinked files found on the main filesystem
        for ino in self.find_unlinked_inodes(regular_only=regular_only):
            try:
                data = self.read_file_data(ino)
                _emit(data, "jrec_%d.bin" % ino.number, "main", ino.number,
                      ino.size)
            except Exception as e:  # noqa: BLE001
                results.append({
                    "inode": ino.number, "size": ino.size, "recovered": False,
                    "output": "", "error": str(e), "source": "main",
                })

        # 2) truncated on-disk inodes -> look up pre-delete copy in the journal
        per_block = self.block_size // self.s_inode_size
        journal_blocks = self._parse_journal()
        truncated = [i for i in self.find_deleted_inodes(regular_only)
                     if i.size <= 0 and not any(r.get("inode") == i.number
                                                and r["recovered"]
                                                for r in results)]
        for ino in truncated:
            if journal_blocks is None:
                break
            g = (ino.number - 1) // self.inodes_per_group
            local = (ino.number - 1) % self.inodes_per_group
            gd = self._group_descriptor(g)
            b = gd["inode_table"] + local // per_block
            local_idx = local % per_block
            copies = journal_blocks.get(b)
            if not copies:
                continue
            best = None
            for c in copies:
                cand = self._parse_inode_bytes(c, ino.number, local_idx)
                if (cand and cand.links_count > 0 and cand.size > 0
                        and (best is None or cand.size > best.size)):
                    best = cand
            if best is None:
                continue
            try:
                data = self.read_file_data(best)
                _emit(data, "jrec_%d.bin" % ino.number, "journal",
                      ino.number, best.size)
            except Exception as e:  # noqa: BLE001
                results.append({
                    "inode": ino.number, "size": best.size, "recovered": False,
                    "output": "", "error": str(e), "source": "journal",
                })

        # 3) layout-agnostic carve of deleted inode copies from journal payload
        payload = self._journal_payload_blocks()
        if payload:
            for k, ino in enumerate(self._carve_deleted_inodes(payload)):
                try:
                    data = self.read_file_data(ino)
                    _emit(data, "jcarv_%04d.bin" % k, "carve", 0, ino.size)
                except Exception:  # noqa: BLE001
                    pass
        return results

    # ------------------------------------------------------------- carving
    def carve(self, outdir: str, types: Optional[Sequence[str]] = None,
              min_confidence: float = 0.0,
              progress: Optional[callable] = None,
              include_used: bool = False) -> List[Dict[str, object]]:
        """Recover deleted files *by content*, without any inode.

        Needed when the kernel already evicted the inode on delete (i_size and
        the block map are zeroed on disk) - the data blocks are still there,
        only nothing points at them.  The carver uses this filesystem's block
        bitmaps, so live files are skipped and free/used transitions bound each
        carved run.  ``include_used=True`` also searches blocks that are still
        marked in use.  See :mod:`linux_recovery.carve`.
        """
        from .carve import ContentCarver

        with ContentCarver(self.path, fs=self) as c:
            return c.scan(outdir, types=types, min_confidence=min_confidence,
                          progress=progress, include_used=include_used)

    def close(self) -> None:
        if self.f:
            self.f.close()
            self.f = None  # type: ignore

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()
