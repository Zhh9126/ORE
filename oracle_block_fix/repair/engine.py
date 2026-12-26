"""RepairEngine: block analysis and bad-block repair (tailchk/checksum/rdba)."""
from __future__ import annotations

import struct
from typing import Callable, Dict, List, Optional

from core import constants as C
from core.blockio import BlockIO
from core.header import DatafileHeader
from core.oracle import OracleBlock

ProgressFn = Optional[Callable[[int, int], None]]


def _ask_confirm(block_no: int) -> str:
    """Prompt for confirmation, tolerating a non-interactive stdin.

    Piping/redirecting stdin (cron, CI, scripts) makes input() raise EOFError,
    which used to surface as a raw traceback.  Treat it as a refusal instead
    so the caller gets the documented exit code 3.
    """
    try:
        return input("Confirm repair block %d? (Y/YES to proceed): " % block_no)
    except EOFError:
        return "N"


class RepairEngine:
    """Analyzes and repairs data blocks."""

    def __init__(self, io: BlockIO, interactive: bool = True):
        self.io = io
        self.interactive = interactive
        self._rfile: Optional[int] = None

    # ------------------------------------------------------------------ rfile
    def _get_rfile(self) -> int:
        """Relative file number from block 1 (used for rdba validation)."""
        if self._rfile is None:
            try:
                hdr = DatafileHeader(self.io.read_block(1))
                self._rfile = hdr.rfn if hdr.is_valid_header() else 1
            except Exception:
                self._rfile = 1
        return self._rfile

    # --------------------------------------------------------------- analyze
    def analyze_block(self, block_no: int) -> Dict[str, object]:
        """Analyze a single block and report tailchk / checksum / rdba status."""
        ob = self.io.read_block(block_no)
        rfile = self._get_rfile()
        tail_ok = ob.check_tailchk()
        chk_ok = ob.check_checksum()
        # Block 1 is the datafile header: in this tool's coordinate system the
        # kcvfh kccfhbsz field shares offset 4 with kcbh.rdba, so the rdba
        # check is meaningless for the header block.
        rdba_ok = True
        # Block 1 is the datafile header (kccfhbsz shares offset 4 with rdba);
        # an unformatted block (type 0 / ALLOCATED) has no valid rdba either.
        # Oracle's own dbv does not report rdba mismatches for unused blocks -
        # a healthy 8K datafile legitimately contains hundreds of them, and
        # flagging every one made dbv useless on real files.
        if block_no != 1 and ob.type != 0:
            rdba_ok = ob.check_rdba(rfile, block_no)
        # "Soft corrupt" (dbv terminology) means the block parses but its
        # contents are logically inconsistent.  Oracle flags such blocks with
        # seq = 0xFF; a block whose format byte disagrees with the file block
        # size is structurally broken too.  An unformatted block (type 0) or a
        # block type this tool simply does not name yet is NOT corruption -
        # a healthy 8K ASSM datafile legitimately contains hundreds of unused
        # blocks, and reporting them as corrupt made dbv useless on real files.
        soft = (ob.seq == 0xFF)
        if not soft and ob.type != 0:
            soft = ob.frmt != C.frmt_for_block_size(ob.block_size)
        return {
            "soft": soft,
            "block": block_no,
            "type": ob.type,
            "type_name": C.BLOCK_TYPES.get(ob.type, "unknown"),
            "rdba_val": ob.rdba,
            "scn": ob.scn(),
            "seq": ob.seq,
            "flg": ob.flg,
            "chkval": ob.chkval,
            "tailchk": ("OK" if tail_ok else
                        "ERR(exp 0x%08X, got 0x%08X)"
                        % (ob.tailchk_value(), ob.tailchk_actual())),
            "checksum": ("OK" if chk_ok else
                         "ERR(exp 0x%04X, got 0x%04X)"
                         % (ob.compute_checksum(), ob.chkval)),
            "rdba": ("OK" if rdba_ok else
                     "ERR(exp 0x%08X, got 0x%08X)"
                     % (ob.expected_rdba(rfile, block_no), ob.rdba)),
            "ok": tail_ok and chk_ok and rdba_ok,
        }

    def analyze_file(self, progress: ProgressFn = None) -> List[Dict[str, object]]:
        """Analyze every data block (blocks 0 and 1 are OS/file headers)."""
        results: List[Dict[str, object]] = []
        n = self.io.num_blocks()
        for i in range(2, n):
            try:
                results.append(self.analyze_block(i))
            except Exception as e:  # never let one bad block abort the scan
                results.append({"block": i, "error": str(e), "ok": False})
            if progress:
                progress(i, n)
        return results

    # ------------------------------------------------------------------ scan
    def scan_all(self, progress: ProgressFn = None) -> Dict[str, int]:
        """Full-file health check -> dbv style counters.

        Blocks 0 (OS header) and 1 (file header) are excluded: in this tool's
        coordinate system block 1's kcvfh acid field shares offsets with the
        kcbh frmt/type bytes, so it is not a regular data block.
        """
        stats = {"tailchk": 0, "checksum": 0, "rdba": 0, "soft": 0}
        n = self.io.num_blocks()
        for i in range(2, n):
            try:
                a = self.analyze_block(i)
            except Exception:
                stats["soft"] += 1
                continue
            if a["tailchk"] != "OK":
                stats["tailchk"] += 1
            if a["checksum"] != "OK":
                stats["checksum"] += 1
            if a["rdba"] != "OK":
                stats["rdba"] += 1
            if a.get("soft"):
                stats["soft"] += 1
            if progress:
                progress(i, n)
        return stats

    # ------------------------------------------------------------------- fix
    def _repair_triple(self, block_no: int) -> OracleBlock:
        """Read a block, fix rdba + tailchk + checksum in memory, return it.

        Order matters: the checksum must be recomputed LAST so it covers the
        rdba and tailchk changes too.
        """
        ob = self.io.read_block(block_no)
        rfile = self._get_rfile()
        ob.fix_rdba(rfile, block_no)
        ob.fix_tailchk()
        ob.fix_checksum()
        return ob

    def fix_block(self, block_no: int, auto_confirm: bool = False) -> Dict[str, object]:
        """Repair one damaged block.

        Flow: read -> analyze -> if damaged: FORCE check -> backup original ->
        interactive confirm (Y/YES) -> fix triple -> write -> before/after dict.
        """
        before = self.analyze_block(block_no)
        if before["ok"]:
            return {"block": block_no, "status": "OK",
                    "before": before, "after": before}

        self.io.check_write_permission()
        original = self.io.read_raw(block_no)
        bak = self.io.backup_block(block_no, original)

        if self.interactive and not auto_confirm:
            answer = _ask_confirm(block_no)
            if answer.strip().upper() not in ("Y", "YES"):
                raise C.ProtectionError("Repair cancelled by user.")

        ob = self._repair_triple(block_no)
        self.io.write_block(block_no, ob.data, backup=False)
        after = self.analyze_block(block_no)
        return {"block": block_no, "status": "FIXED", "backup": bak,
                "before": before, "after": after}

    def fix_blkscn(self, block_no: int) -> Dict[str, object]:
        """Fix a block whose SCN is lower than the file checkpoint SCN (CSC)."""
        hdr = DatafileHeader(self.io.read_block(1))
        csc = hdr.csc
        ob = self.io.read_block(block_no)
        before_scn = ob.scn()
        if before_scn >= csc:
            return {"block": block_no, "status": "OK", "scn": before_scn,
                    "note": "blkscn >= blkcsc, no repair required."}

        self.io.check_write_permission()
        bak = self.io.backup_block(block_no, ob.data)

        if self.interactive:
            answer = _ask_confirm(block_no)
            if answer.strip().upper() not in ("Y", "YES"):
                raise C.ProtectionError("Repair cancelled by user.")

        bas = csc & 0xFFFFFFFF
        wrp = (csc >> 32) & 0xFFFF
        ob.data = ob.data[:8] + struct.pack(self.io.endian + "I", bas) + ob.data[12:]
        ob.data = ob.data[:12] + struct.pack(self.io.endian + "H", wrp) + ob.data[14:]
        ob.fix_checksum()
        ob.parse()  # re-read kcbh so ob.scn() reports the new bas/wrp, not stale ones
        self.io.write_block(block_no, ob.data, backup=False)
        return {"block": block_no, "status": "FIXED",
                "before": before_scn, "after": ob.scn(), "backup": bak,
                "note": "blkscn < blkcsc, SCN repair required."}
