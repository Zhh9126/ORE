"""OracleBlock: single Oracle data block parsing and the core algorithms.

Pure data + algorithms (no IO) so it can be unit tested without touching the
filesystem.  All multi-byte fields are read/written with an explicit endian.
"""
from __future__ import annotations

import struct
from typing import Optional

from core import constants as C


class OracleBlock:
    """A parsed Oracle data block (kcbh header + tailchk + checksum)."""

    def __init__(self, data: bytes, block_size: int, endian: str = ">",
                 layout: str = "legacy"):
        if len(data) < C.KCBH_SIZE:
            raise C.ObfIOError("block data too short (%d bytes)" % len(data))
        if block_size <= 0:
            raise C.ObfIOError("invalid block size %d" % block_size)
        self.data = data
        self.block_size = int(block_size)
        self.endian = endian if endian in ("<", ">") else ">"
        # kcvfh layout: "oracle" (real datafile header) or "legacy"
        self.layout = layout if layout in ("oracle", "legacy") else "legacy"
        self.frmt = 0
        self.type = 0
        self.filler = 0
        self.rdba = 0
        self.bas = 0
        self.wrp = 0
        self.seq = 0
        self.flg = 0
        self.chkval = 0
        self.spare = 0
        self.parse()

    # ------------------------------------------------------------------ parse
    def parse(self) -> None:
        """Parse the 20-byte kcbh header (kcbh.h order: type@0, frmt@1)."""
        (self.type, self.frmt, self.filler, self.rdba, self.bas,
         self.wrp, self.seq, self.flg, self.chkval, self.spare) = \
            struct.unpack_from(self.endian + C.KCBH_FMT, self.data, 0)

    # ------------------------------------------------------------------- SCN
    def scn(self) -> int:
        """64-bit SCN = (wrp << 32) | bas."""
        return ((self.wrp & 0xFFFF) << 32) | (self.bas & 0xFFFFFFFF)

    # ---------------------------------------------------------------- tailchk
    def tailchk_value(self) -> int:
        """Computed tailchk (DSI401 ch.4): lower 2 bytes of SCN base + block
        type + seq, i.e. (bas_low16 << 16) | (type << 8) | seq.

        Verified against real dumps: scn 0x0000.ee3f, type 0x06, seq 0x01 ->
        tail 0xee3f0601; scn 0x000ec539, type 0x06, seq 0x02 -> 0xc5390602.
        A seq of 0xFF marks a corrupt block.
        """
        return (((self.bas & 0xFFFF) << 16) | ((self.type & 0xFF) << 8)
                | (self.seq & 0xFF)) & 0xFFFFFFFF

    def tailchk_actual(self) -> int:
        """Tailchk stored in the last 4 bytes of the block."""
        return struct.unpack(self.endian + "I", self.data[-4:])[0]

    def check_tailchk(self) -> bool:
        return self.tailchk_actual() == self.tailchk_value()

    def fix_tailchk(self) -> None:
        """Rewrite the last 4 bytes with the computed tailchk value."""
        self.data = self.data[:-4] + struct.pack(self.endian + "I", self.tailchk_value())

    # --------------------------------------------------------------- checksum
    def compute_checksum(self) -> int:
        """Oracle block checksum (kcbh.chkval).

        The real algorithm - reverse-engineered and verified against 367
        checksummed blocks of a live 11.2.0.4 datafile (367/367 exact match)
        - is an **XOR** of every 2-byte word of the block, each word read in
        the file's own byte order, with the chkval field (offset 16-17)
        treated as zero while summing.  The previous v1.x "sum of big-endian
        2-byte units" reported 0/607 matches on real files.
        """
        data = bytearray(self.data)
        data[16:18] = b"\x00\x00"
        fmt = self.endian + "H"
        acc = 0
        for off in range(0, len(data) - 1, 2):
            acc ^= struct.unpack_from(fmt, data, off)[0]
        return acc & 0xFFFF

    def _is_kcvfh_block(self) -> bool:
        """True when kcbh-level checksum logic must be skipped for this block.

        * legacy layout: block 1 starts with the kcvfh magic (acid==1, stored
          in file endian); its seq/flg bytes are kcvfh.fno and its checksum
          lives in kcvfh.cks.
        * oracle layout: a real datafile header is an ordinary kcbh block
          (type 0x0B) whose chkval at offset 16 is verified like any other
          block, so the kcbh logic *does* apply.
        """
        if self.layout == "oracle":
            return False
        return struct.unpack_from(self.endian + "I", self.data, 0)[0] == 1

    def check_checksum(self) -> bool:
        """Checksum is only stored when kcbh.flg has KCBHFCKV (0x04) set
        (DSI401: 'ChkVal: optional check value'); blocks without the flag
        carry no checksum and are treated as passing."""
        if self._is_kcvfh_block():
            return True
        if not (self.flg & C.KCBHF_CKV):
            return True
        return self.chkval == self.compute_checksum()

    def fix_checksum(self) -> None:
        """Recompute the checksum, write it into offset 16-17 and set the
        KCBHFCKV flag so readers know a checksum is stored.  The flag byte
        (offset 15) participates in the checksum sum, so it must be updated
        BEFORE computing.  kcvfh blocks (datafile headers) are skipped."""
        if self._is_kcvfh_block():
            return
        # flag byte (offset 15) participates in the sum: set CKV FIRST
        flg = self.flg | C.KCBHF_CKV
        self.flg = flg
        self.data = self.data[:15] + struct.pack(self.endian + "B", flg) \
            + self.data[16:]
        val = self.compute_checksum()
        self.chkval = val
        self.data = self.data[:16] + struct.pack(self.endian + "H", val) \
            + self.data[18:]

    # ------------------------------------------------------------------- rdba
    def expected_rdba(self, rfile: int, block_no: Optional[int] = None) -> int:
        """Expected RDBA for this file/block: (rfile << 22) | block."""
        if block_no is None:
            block_no = self.rdba & 0x3FFFFF
        return (int(rfile) << 22) | int(block_no)

    def check_rdba(self, rfile: int, block_no: int) -> bool:
        return self.rdba == self.expected_rdba(rfile, block_no)

    def fix_rdba(self, rfile: int, block_no: int) -> None:
        """Rewrite the rdba field with the expected value."""
        val = self.expected_rdba(rfile, block_no)
        self.rdba = val
        self.data = self.data[:4] + struct.pack(self.endian + "I", val) + self.data[8:]

    # ---------------------------------------------------------- field helpers
    def get_u8(self, offset: int) -> int:
        return struct.unpack_from(self.endian + "B", self.data, offset)[0]

    def get_u16(self, offset: int) -> int:
        return struct.unpack_from(self.endian + "H", self.data, offset)[0]

    def get_u32(self, offset: int) -> int:
        return struct.unpack_from(self.endian + "I", self.data, offset)[0]

    def get_u64(self, offset: int) -> int:
        return struct.unpack_from(self.endian + "Q", self.data, offset)[0]

    def set_u8(self, offset: int, value: int) -> None:
        self.data = self.data[:offset] + struct.pack(self.endian + "B", int(value)) + self.data[offset + 1:]
        self.parse()

    def set_u16(self, offset: int, value: int) -> None:
        self.data = self.data[:offset] + struct.pack(self.endian + "H", int(value)) + self.data[offset + 2:]
        self.parse()

    def set_u32(self, offset: int, value: int) -> None:
        self.data = self.data[:offset] + struct.pack(self.endian + "I", int(value)) + self.data[offset + 4:]
        self.parse()

    def set_u64(self, offset: int, value: int) -> None:
        self.data = self.data[:offset] + struct.pack(self.endian + "Q", int(value)) + self.data[offset + 8:]
        self.parse()

    def set_str(self, offset: int, value: str, size: int) -> None:
        raw = str(value).encode("latin-1", "replace")[:size]
        raw = raw + b"\x00" * (size - len(raw))
        self.data = self.data[:offset] + raw + self.data[offset + size:]
        self.parse()

    def summary(self) -> str:
        return ("blk type=0x%02x(%s) rdba=0x%08X scn=%d seq=%d flg=0x%02x chkval=0x%04X"
                % (self.type, C.BLOCK_TYPES.get(self.type, "unknown"), self.rdba,
                   self.scn(), self.seq, self.flg, self.chkval))
