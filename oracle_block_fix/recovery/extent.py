"""ExtentScanner: segment-header (type 0x0d) extent-map parsing and
extent-based segment recovery - the truncate-recovery path.

A segment header block lists its extents as (length, dba) pairs.  The exact
map offset differs across versions / space management (MSSM vs ASSM), so the
parser self-validates candidate offsets and (len, dba) / (dba, len) pair
orders against the file's own dba range before accepting a layout, mirroring
the approach used by TableDataBlock.

Workflow (ODU-style truncate recovery):
  1. extent scan FILE       - locate segment headers + their extent maps
  2. extent list FILE SEGHD - print the extents of one segment
  3. unload segment FILE SEGHD=... - unload every row from every extent
    (blocks of a truncated segment usually still hold rows until reused)
"""
from __future__ import annotations

import csv
import struct
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from core import constants as C
from core.blockio import BlockIO

# candidate extent-map start offsets (absolute, after kcbh) and pair orders
#
# 280 is the real 11.2.0.4 offset, byte-calibrated against a live segment
# header dump ("PAGETABLE SEGMENT HEADER", Extent Map 0x01000090 length 8):
#   @264 number of extents, @272 object id, @280 extent map[0] {dba,len}
# The remaining values are the legacy MSSM/ASSM candidates kept for
# compatibility with older files and synthetic fixtures.
_MAP_STARTS = (280, 264, 288, 296, 272, 76, 72, 68, 64, 80, 60, 56, 84, 88, 92)
_PAIR_ORDERS = (("dba", "len"), ("len", "dba"))

_KTSPH_FIELDS = {
    "ext_num":  (20, 4),   # hwm extent number
    "ext_used": (24, 4),
    "lhb":      (28, 4),
    "seg_type": (32, 4),
    "spare":    (36, 4),
    "hwm_dba":  (40, 4),
}

# real 11g segment-header fields (byte-calibrated against the same dump:
# "Segment Type: 1 ... blksz: 8192", "Highwater:: 0x01000098")
_SEGH_REAL = {
    "seg_type": (208, 4),
    "hwm_dba":  (60,  4),
}

# real 11g segment-header fields (byte-calibrated, see _MAP_STARTS)
_KTEMH_FIELDS = {
    "ext_count": (264, 4),
    "obj_id":    (272, 4),
    "flag":      (276, 4),
}

# Oracle segment types (ktech), cross-checked against dba_segments on a live
# 11.2.0.4 database: header block 130/146/162 -> TABLE (1), 138/154 -> INDEX (2).
SEGMENT_TYPES = {
    0: "unused", 1: "table", 2: "index", 3: "cluster", 4: "rollback",
    5: "deferred rollback", 6: "temporary", 7: "lob", 8: "bootstrap",
}

# kcbh type values that carry a segment header + extent map.
# 0x23 (PAGETABLE SEGMENT HEADER) is what an 11.2.0.4 ASSM tablespace
# actually writes - confirmed via "alter system dump datafile 4 block 146"
# which reports "type: 0x23=PAGETABLE SEGMENT HEADER".  0x0D and friends are
# the legacy/community values kept for compatibility.
SEGMENT_HEADER_TYPES = (0x23, 0x04, 0x0D, 0x10, 0x15, 0x17)


class SegmentHeader:
    """Parsed segment header block (type 0x0d) with a self-validated extent map."""

    def __init__(self, data: bytes, block_size: int, endian: str = ">",
                 valid_files: Tuple[int, ...] = (), max_blocks: int = 0):
        self.data = data
        self.block_size = int(block_size)
        self.endian = endian if endian in ("<", ">") else ">"
        self.valid_files = tuple(valid_files)   # file numbers accepted in dba
        self.max_blocks = int(max_blocks)
        self.valid = False
        self.reason = ""
        self.rdba = 0
        self.block_no = 0
        self.ext_num = 0
        self.ext_used = 0
        self.seg_type = 0
        self.hwm_dba = 0
        self.obj_id = 0          # 11g ktemh object id (offset 272)
        self.ext_count = 0       # 11g ktemh extent count (offset 264)
        self.map_offset = 0
        self.pair_order = ""
        self.extents: List[Dict[str, int]] = []   # {ext, dba, file, block, length}

        if len(data) >= C.KCBH_SIZE and block_size > 0:
            self.parse()

    # ------------------------------------------------------------------ parse
    def _u16(self, off: int) -> int:
        return struct.unpack_from(self.endian + "H", self.data, off)[0]

    def _u32(self, off: int) -> int:
        return struct.unpack_from(self.endian + "I", self.data, off)[0]

    def parse(self) -> None:
        from core.oracle import OracleBlock
        try:
            ob = OracleBlock(self.data, self.block_size, self.endian)
        except C.ObfError as e:
            self.reason = str(e)
            return
        self.rdba = ob.rdba
        self.block_no = ob.rdba & 0x3FFFFF
        if ob.type not in SEGMENT_HEADER_TYPES:
            self.reason = "not a segment header (type=0x%02x)" % ob.type
            return
        if not self.valid_files:
            self.valid_files = (ob.rdba >> 22,)

        self.ext_num = self._u32(_KTSPH_FIELDS["ext_num"][0])
        self.ext_used = self._u32(_KTSPH_FIELDS["ext_used"][0])
        self.seg_type = self._u32(_KTSPH_FIELDS["seg_type"][0])
        self.hwm_dba = self._u32(_KTSPH_FIELDS["hwm_dba"][0])
        # real 11g segment header: object id lives at 272 (ktemh)
        self.obj_id = self._u32(_KTEMH_FIELDS["obj_id"][0])
        self.ext_count = self._u32(_KTEMH_FIELDS["ext_count"][0])
        if 0 < self.obj_id < 0xFFFFFFFF:
            # a real 11g header: take the calibrated segment type / HWM
            # instead of the legacy (Oracle-7 era) offsets
            self.seg_type = self._u32(_SEGH_REAL["seg_type"][0])
            self.hwm_dba = self._u32(_SEGH_REAL["hwm_dba"][0])

        best: Optional[Tuple[int, str, List[Dict[str, int]]]] = None
        for start in _MAP_STARTS:
            if start + 8 > len(self.data):
                continue
            for order in _PAIR_ORDERS:
                entries = self._try_map(start, order)
                if entries and (best is None or len(entries) > len(best[2])):
                    best = (start, order, entries)
        if best is None:
            self.reason = "no consistent extent map found"
            return
        self.map_offset, self.pair_order, self.extents = best
        self.valid = True

    def _dba_ok(self, dba: int) -> bool:
        fno, bno = dba >> 22, dba & 0x3FFFFF
        return (fno in self.valid_files and 0 <= bno <= self.max_blocks
                and dba != 0)

    def _try_map(self, start: int, order: Tuple[str, str]) -> List[Dict[str, int]]:
        """Consume consecutive 8-byte extent entries while they validate."""
        entries: List[Dict[str, int]] = []
        off = start
        max_entries = len(self.data) // 8
        while off + 8 <= len(self.data) and len(entries) < max_entries:
            a = self._u32(off)
            b = self._u32(off + 4)
            if order == ("len", "dba"):
                length, dba = a, b
            else:
                dba, length = a, b
            if not self._dba_ok(dba):
                break
            if not (1 <= length <= self.max_blocks):
                break
            if entries and dba <= entries[-1]["dba"]:
                break                      # dba must grow monotonically
            entries.append({
                "ext": len(entries),
                "dba": dba,
                "file": dba >> 22,
                "block": dba & 0x3FFFFF,
                "length": length,
            })
            off += 8
        return entries

    # ---------------------------------------------------------------- helpers
    def summary(self) -> str:
        if not self.valid:
            return "block %d: not a parsable segment header (%s)" % (
                self.block_no, self.reason)
        return ("block %d: segment type=%d(%s) ext_num=%d extents_found=%d "
                "map@0x%X %s hwm_dba=0x%08X"
                % (self.block_no, self.seg_type,
                   SEGMENT_TYPES.get(self.seg_type, "unknown"),
                   self.ext_num, len(self.extents), self.map_offset,
                   self.pair_order, self.hwm_dba))

    def extent_blocks(self) -> List[int]:
        """All block numbers covered by the extents, ascending, deduped."""
        bnos = set()
        for e in self.extents:
            for i in range(e["length"]):
                bnos.add(e["block"] + i)
        return sorted(b for b in bnos if 0 <= b < self.max_blocks)


class ExtentScanner:
    """Finds segment headers across a datafile and drives extent recovery."""

    def __init__(self, io: BlockIO):
        self.io = io

    # ------------------------------------------------------------------ scan
    def valid_files(self) -> Tuple[int, ...]:
        """File numbers accepted in extent dbas: relative fno + absolute fno."""
        files = set()
        try:
            from core.header import DatafileHeader
            hdr = DatafileHeader(self.io.read_block(1))
            if hdr.is_valid_header():
                files.add(hdr.rfn)
                files.add(hdr.fno)
        except Exception:
            pass
        return tuple(files) or (0,)

    def parse_segment(self, block_no: int) -> SegmentHeader:
        n = self.io.num_blocks()
        if block_no < 0 or block_no >= n:
            raise C.ObfIOError("Error: block %d out of range (0..%d)"
                               % (block_no, n - 1))
        raw = self.io.read_raw(block_no)
        return SegmentHeader(raw, self.io.block_size, self.io.endian,
                             valid_files=self.valid_files(),
                             max_blocks=n)

    def scan(self, output: str = "", start: int = 2,
             end: int = 0) -> Dict[str, object]:
        """Scan the file for parsable segment headers."""
        found: List[Dict[str, object]] = []
        valid_files = self.valid_files()
        n = self.io.num_blocks()
        if end <= 0 or end >= n:
            end = n - 1
        for bno in range(max(2, start), end + 1):
            raw = self.io.read_raw(bno)
            if raw[0] not in SEGMENT_HEADER_TYPES:   # kcbh type pre-filter
                continue
            sh = SegmentHeader(raw, self.io.block_size, self.io.endian,
                               valid_files=valid_files,
                               max_blocks=n)
            if sh.valid:
                found.append({
                    "blk": bno,
                    "seg_type": sh.seg_type,
                    "type_name": SEGMENT_TYPES.get(sh.seg_type, "unknown"),
                    "ext_num": sh.ext_num,
                    "extents": len(sh.extents),
                    "first_dba": "0x%08X" % sh.extents[0]["dba"] if sh.extents else "",
                    "blocks": sh.extent_blocks(),
                })
        if output:
            self._write_csv(Path(output), found)
        return {"segments": found, "count": len(found), "csv": output}

    # ---------------------------------------------------------------- output
    @staticmethod
    def _write_csv(out: Path, segments: List[Dict[str, object]]) -> None:
        out.parent.mkdir(parents=True, exist_ok=True)
        with open(out, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["blk", "seg_type", "type_name", "ext_num",
                        "extents", "first_dba", "block_count"])
            for s in segments:
                w.writerow([s["blk"], s["seg_type"], s["type_name"],
                            s["ext_num"], s["extents"], s["first_dba"],
                            len(s["blocks"])])
