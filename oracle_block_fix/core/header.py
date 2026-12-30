"""DatafileHeader: parsing / modifying the kcvfh file header (block 1)."""
from __future__ import annotations

import struct
from typing import Dict

from core import constants as C
from core.oracle import OracleBlock


class DatafileHeader:
    """Parsed kcvfh fields of block 1 of an Oracle datafile."""

    def __init__(self, block: OracleBlock, layout: str = ""):
        self.block = block
        self.endian = block.endian if block is not None else ">"
        # kcvfh layout: "oracle" (real datafile header, byte-calibrated) or
        # "legacy" (v1.x OS/synthetic header).  Defaults to the block's own
        # layout so every existing call site keeps working.
        self.layout = (layout or getattr(block, "layout", "") or "legacy")
        if self.layout not in ("oracle", "legacy"):
            self.layout = "legacy"
        self.table = C.kcvfh_offsets(self.layout)
        # parsed values, one attribute per layout-table key
        self.acid = 0
        self.bsz = 0
        self.csq = 0
        self.typ = 0
        self.fno = 0
        self.cks = 0
        self.cvn = 0
        self.dbi = 0
        self.swv = 0
        self.dbnx = ""
        self.rdb = 0
        self.fsz = 0
        self.rfn = 0
        self.tsn = 0
        self.tnm = ""
        self.ccc = 0
        self.cpc = 0
        self.rts = 0
        self.crt = 0
        self.prc = 0
        self.rlc = 0
        self.rls = 0
        self.sta = 0
        self.crs = 0
        self.csc = 0
        self.thr = 0
        self.cpc_time = 0
        if block is not None:
            self.parse()

    # ------------------------------------------------------------------ parse
    def parse(self) -> None:
        """Parse every kcvfh field from block 1 data."""
        data = self.block.data
        for name, (off, size, kind) in self.table.items():
            if kind == "u8":
                value = struct.unpack_from(self.endian + "B", data, off)[0]
            elif kind == "u16":
                value = struct.unpack_from(self.endian + "H", data, off)[0]
            elif kind == "u32":
                value = struct.unpack_from(self.endian + "I", data, off)[0]
            elif kind == "u64":
                value = struct.unpack_from(self.endian + "Q", data, off)[0]
            elif kind == "str":
                value = data[off:off + size].split(b"\x00")[0].decode("latin-1", "replace")
            else:  # pragma: no cover - defensive
                value = 0
            setattr(self, name, value)
        if self.layout == "oracle" and "rdba" in self.table:
            # the real kcvfh has no absolute-file-number field at a calibrated
            # offset; the file number is carried by the rdba itself.
            self.fno = (self.rdba >> 22) & 0x3FF

    # ------------------------------------------------------------ validation
    def is_valid_header(self) -> bool:
        """True when block 1 looks like a real datafile header."""
        if self.layout == "oracle":
            actual_size = getattr(self.block, "block_size", 0)
            rfile = (self.rdba >> 22) & 0x3FF
            return (self.typ == C.KCBH_TYPE_FILE_HEADER
                    and actual_size in C.BLOCK_SIZES
                    and self.bsz == actual_size
                    and self.frmt == C.frmt_for_block_size(actual_size)
                    and 1 <= rfile <= 1023
                    and (self.rdba & 0x3FFFFF) == 1)
        return (self.acid == 1
                and self.bsz in C.BLOCK_SIZES
                and self.fno >= 0
                and self.fno < 65536)

    def type_description(self) -> str:
        return C.BLOCK_TYPES.get(self.block.type, "unknown") if self.block else "unknown"

    # ---------------------------------------------------------------- modify
    def set_field(self, field: str, value) -> None:
        """Set a single kcvfh field in-place (writes into block.data) and
        recompute the block checksum.  Field may be a canonical name or alias."""
        resolved = C.resolve_modify_field(field, self.layout)
        if resolved is None:
            raise C.ArgError("Error: unknown field: %s" % field)
        canon, off, size, kind = resolved
        if kind == "str":
            self.block.set_str(off, str(value), size)
        else:
            fmt = {"u8": "B", "u16": "H", "u32": "I", "u64": "Q"}[kind]
            raw = struct.pack(self.endian + fmt, C.parse_int(value))
            self.block.data = self.block.data[:off] + raw + self.block.data[off + size:]
        self.block.fix_checksum()
        # refresh all parsed attributes (canonical names map onto kcvfh names)
        self.parse()

    def set_u64_field(self, name: str, value: int) -> None:
        """Set a u64 kcvfh field by canonical name (used by SCN commands)."""
        off, size, kind = self.table[name]
        if kind != "u64":
            raise C.ArgError("Error: %s is not a u64 field" % name)
        self.block.set_u64(off, int(value) & 0xFFFFFFFFFFFFFFFF)
        self.block.fix_checksum()
        self.parse()

    # ------------------------------------------------------------------ dict
    def to_dict(self) -> Dict[str, object]:
        """All parsed fields as a plain dict (plus formatted time for crt)."""
        d: Dict[str, object] = {}
        for name in self.table:
            d[name] = getattr(self, name)
        d["layout"] = self.layout
        d["crt_str"] = C.oracle_time_str(self.crt)
        d["cpc_time_str"] = C.oracle_time_str(self.cpc_time)
        return d

    def format_info(self) -> str:
        """Multi-line human readable header description (info command)."""
        if self.layout == "oracle":
            return self._format_info_oracle()
        return self._format_info_legacy()

    def _format_info_oracle(self) -> str:
        """Readable dump for a real Oracle datafile header (only the fields
        that were byte-calibrated are shown; uncalibrated ones would just be
        noise)."""
        rdba = getattr(self, "rdba", 0)
        return "\n".join([
            "datafile header (block 1) [oracle layout, %s-endian]:"
            % ("little" if self.endian == "<" else "big"),
            "  type=0x%02X(%s)  frmt=0x%02X  seq=%d  flg=0x%02X  chkval=0x%04X"
            % (self.typ, C.BLOCK_TYPES.get(self.typ, "unknown"), self.frmt,
               self.seq, self.flg, self.cks),
            "  rdba=0x%08X  rfile=%d  block=%d"
            % (rdba, (rdba >> 22) & 0x3FF, rdba & 0x3FFFFF),
            "  blk_size=%d  blocks=%d  fno=%d  rfn=%d  ts#=%d"
            % (self.bsz, self.fsz, self.fno, self.rfn, self.tsn),
            "  dbname=%s  dbid=%d  tsname=%s"
            % (self.dbnx, self.dbi, self.tnm),
            "  creation scn=%d  resetlogs scn=%d  checkpoint scn=%d"
            % (self.crs, self.rls, self.csc),
        ])

    def _format_info_legacy(self) -> str:
        lines = [
            "datafile header (block 1):",
            "  acid=0x%04X  bsz=%d  csq=%d  fsz=%d  typ=0x%02x  fno=%d"
            % (self.acid, self.bsz, self.csq, self.fsz, self.typ, self.fno),
            "  cks=0x%08X  cvn=0x%08X  dbi=0x%08X  swv=0x%08X  dbnx=%s"
            % (self.cks, self.cvn, self.dbi, self.swv, self.dbnx),
            "  rdb=0x%08X  rfn=%d  tsn=%d  tnm=%s"
            % (self.rdb, self.rfn, self.tsn, self.tnm),
            "  ccc=%d  cpc=%d  rts=%d  crt=%s  prc=%d"
            % (self.ccc, self.cpc, self.rts, C.oracle_time_str(self.crt), self.prc),
            "  rlc=%d  rls=%d  sta=0x%08X  crs=%d  csc=%d  thr=%d  cpc_time=%s"
            % (self.rlc, self.rls, self.sta, self.crs, self.csc, self.thr,
               C.oracle_time_str(self.cpc_time)),
        ]
        return "\n".join(lines)
