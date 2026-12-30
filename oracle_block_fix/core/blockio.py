"""BlockIO: the single place that touches datafiles.

All block-level reads/writes go through this class.  It enforces the FORCE
protection rule and automatic backups, so every other layer stays safe by
construction.  Large files are accessed block-by-block with per-block
seek/read - the whole file is never loaded into memory.
"""
from __future__ import annotations

import os
import struct
import time
from pathlib import Path
from typing import Optional, Tuple

from core import constants as C
from core.constants import LOG
from core.oracle import OracleBlock

_COPY_MARKERS = (".copy", ".bak", ".orig")


class BlockIO:
    """Unified block-level file access with FORCE protection and backups."""

    def __init__(self, path, block_size: int = 0, endian: str = ">",
                 force: bool = False, bakdir: Optional[str] = None,
                 layout: str = ""):
        self.path = Path(path)
        self.block_size = int(block_size or 0)
        self.endian = endian if endian in ("<", ">") else ">"
        self.force = bool(force)
        self.bakdir = Path(bakdir) if bakdir else (self.path.parent / "bakblk")
        self.fh = None          # type: Optional[object]
        self._wrote = False
        # kcvfh layout: "oracle" (real datafile header) or "legacy" (OS/synthetic
        # header).  Detected on open(); "" means "not probed yet".
        self.layout = layout if layout in ("oracle", "legacy") else ""
        self._probe_cache = None    # type: Optional[Tuple[int, str, str]]
        self._configured_block_size = self.block_size
        self._configured_layout = self.layout
        self._configured_endian = self.endian

    # ---------------------------------------------------------------- open
    def open(self, unbuffered: bool = False, *, read_only: bool = False) -> "BlockIO":
        """Open the datafile.  unbuffered=True bypasses Python's read buffer
        so interactive sessions (bbed) always see the latest on-disk state,
        even when another handle/process modifies the file concurrently."""
        if not self.path.exists():
            raise C.ObfIOError("Error: file not found: %s" % self.path)
        if not self.path.is_file():
            raise C.ObfIOError("Error: not a regular file: %s" % self.path)
        try:
            self.fh = open(self.path, "rb" if read_only else "rb+",
                           buffering=0 if unbuffered else -1)
        except OSError as e:
            raise C.ObfIOError("Error: cannot open file %s: %s" % (self.path, e))
        self._probe_cache = None
        self.block_size = self._configured_block_size
        self.layout = self._configured_layout
        self.endian = self._configured_endian
        if self.block_size == 0:
            self.block_size = self.detect_block_size()
        if self.block_size <= 0:
            self.block_size = 4096
        if not self.layout:
            self.layout = self.detect_layout()
        self.endian = self.detect_endian()
        return self

    def close(self) -> None:
        if self.fh is not None:
            try:
                self.fh.close()
            except Exception:
                pass
            self.fh = None

    def __enter__(self) -> "BlockIO":
        return self.open()

    def __exit__(self, *exc) -> None:
        self.close()

    # -------------------------------------------------------------- probing
    def _read_at(self, offset: int, size: int) -> bytes:
        """Raw read at an absolute file offset; returns b'' on any error."""
        try:
            self.fh.seek(offset)
            return self.fh.read(size)
        except (OSError, ValueError):
            return b""

    def probe(self) -> Tuple[int, str, str]:
        """Determine (block_size, endian, layout) once and cache the result.

        Two coordinate systems are recognised:

        * "oracle" - a real Oracle datafile header at offset bs: kcbh type
          0x0B with an rdba whose block part is 1 and rfile in 1..1023,
          cross-checked against block 2 (block part 2, same rfile).  The
          block-2 cross-check is what resolves the endianness, since a
          block-1 rdba such as 01 00 00 01 is endian-ambiguous.
        * "legacy" - the v1.x synthetic / OS header: a 4-byte acid magic
          (0x0001) followed by a plausible block size.
        """
        if self._probe_cache is not None:
            return self._probe_cache
        self._probe_cache = self._probe()
        return self._probe_cache

    def _probe(self) -> Tuple[int, str, str]:
        fsize = os.fstat(self.fh.fileno()).st_size
        cands = ([self.block_size] if self.block_size > 0
                 else list(C.BLOCK_SIZES))

        # ---- pass 1: real Oracle datafile header (kcbh type 0x0B @ block 1)
        for bs in cands:
            # The real kcvfh block-size field is at byte 48 (not the legacy
            # offset 4). Read through it before accepting a candidate size.
            if bs <= 0 or fsize < bs + 52:
                continue
            h1 = self._read_at(bs, 52)
            if (len(h1) < 52 or h1[0] != C.KCBH_TYPE_FILE_HEADER
                    or h1[1] != C.frmt_for_block_size(bs)):
                continue
            for endian in ("<", ">"):
                rdba1 = struct.unpack_from(endian + "I", h1, 4)[0]
                bsz = struct.unpack_from(endian + "I", h1, 48)[0]
                if bsz != bs or (rdba1 & 0x3FFFFF) != 1:
                    continue
                rfile1 = rdba1 >> 22
                if not (1 <= rfile1 <= 1023):
                    continue
                h2 = self._read_at(2 * bs, 32)
                if len(h2) == 32:
                    rdba2 = struct.unpack_from(endian + "I", h2, 4)[0]
                    if rdba2 == 0 or ((rdba2 & 0x3FFFFF) == 2
                                      and (rdba2 >> 22) == rfile1):
                        return bs, endian, "oracle"
                else:
                    # A missing block 2 is acceptable only after the block-1
                    # format byte, kcvfh block size and RDBA all agree.
                    return bs, endian, "oracle"

        # ---- pass 2: legacy OS-header / synthetic fixture (acid == 1)
        for bs in cands:
            if bs <= 0 or fsize < bs + 8:
                continue
            h = self._read_at(bs, 8)
            if len(h) < 8:
                continue
            for endian in ("<", ">"):
                acid = struct.unpack_from(endian + "I", h, 0)[0]
                bsz = struct.unpack_from(endian + "I", h, 4)[0]
                if acid == 1 and bsz in C.BLOCK_SIZES:
                    return bs, endian, "legacy"

        fallback = cands[0] if cands and cands[0] > 0 else 4096
        return fallback, self.endian, "legacy"

    def detect_block_size(self) -> int:
        """Detect the block size (see probe()).  Falls back to 4096."""
        return self.probe()[0]

    def detect_layout(self) -> str:
        """Detect the kcvfh layout: 'oracle' for real datafiles,
        'legacy' for OS-header / synthetic files."""
        return self.probe()[2]

    def detect_endian(self) -> str:
        """Detect the file endianness ('<' little, '>' big).

        Real datafiles are resolved through the block-2 rdba cross-check in
        probe(); legacy headers through the acid/bsz pair.  When neither
        gives a usable answer the platform default is kept.
        """
        return self.probe()[1]

    def num_blocks(self) -> int:
        if self.block_size <= 0:
            return 0
        return os.fstat(self.fh.fileno()).st_size // self.block_size

    # ---------------------------------------------------------------- reads
    def read_raw(self, block_no: int) -> bytes:
        n = self.num_blocks()
        if block_no < 0 or block_no >= n:
            raise C.ObfIOError("Error: block %d out of range (0..%d)"
                               % (block_no, n - 1))
        off = block_no * self.block_size
        self.fh.seek(off)
        data = self.fh.read(self.block_size)
        if len(data) < self.block_size:
            raise C.ObfIOError("Error: short read at block %d" % block_no)
        return data

    def read_block(self, block_no: int) -> OracleBlock:
        return OracleBlock(self.read_raw(block_no), self.block_size,
                           self.endian, self.layout or "legacy")

    # --------------------------------------------------------------- writes
    def check_write_permission(self) -> None:
        """Refuse to modify an original datafile unless FORCE or a copy."""
        if self.force:
            return
        if self._is_copy():
            return
        raise C.ProtectionError(
            "Refusing to modify an original datafile. Use a copy or add FORCE.")

    def _is_copy(self) -> bool:
        name = self.path.name.lower()
        if ".copy" in name:
            return True
        if name.endswith((".bak", ".orig")):
            return True
        parent = self.path.parent.name.lower()
        if parent in ("bakblk", "backup", "bak"):
            return True
        return False

    def backup_block(self, block_no: int, data: bytes) -> str:
        """Write the block to bakdir as '{basename}_blk{no}_{timestamp}.bin'."""
        self.bakdir.mkdir(parents=True, exist_ok=True)
        ts = int(time.time())
        base = "%s_blk%d_%d" % (self.path.stem, block_no, ts)
        dest = self.bakdir / (base + ".bin")
        i = 1
        while True:
            try:
                f = open(dest, "xb")
            except FileExistsError:
                dest = self.bakdir / ("%s_%d.bin" % (base, i))
                i += 1
                continue
            with f:
                f.write(data)
                f.flush()
                os.fsync(f.fileno())
            return str(dest)

    def _before_write(self) -> None:
        pass

    def write_block(self, block_no: int, data: bytes, backup: bool = True) -> None:
        """Write one block.  FORCE check + automatic backup happen here unless
        the caller explicitly opts out (backup=False) after backing up the
        original bytes itself."""
        self.check_write_permission()
        if len(data) != self.block_size:
            raise C.ArgError("Error: data size %d != block size %d"
                             % (len(data), self.block_size))
        original = self.read_raw(block_no)  # validate bounds even without backup
        if backup:
            self.backup_block(block_no, original)
        off = block_no * self.block_size
        self.fh.seek(off)
        if self.fh.write(data) != len(data):
            raise C.ObfIOError("Error: short write at block %d" % block_no)
        self.fh.flush()
        os.fsync(self.fh.fileno())
        self._wrote = True
        LOG.info("%s: wrote block %d (%d bytes, backup=%s)",
                 self.path.name, block_no, len(data), bool(backup))

    # ------------------------------------------------------------- raw file
    def file_size(self) -> int:
        return os.fstat(self.fh.fileno()).st_size
