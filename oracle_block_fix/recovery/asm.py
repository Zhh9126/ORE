"""ASM read-only parsing (v1.2): disk header decode, AU-level scan and
AU carving - the offline datafile-locating aid.

ASM metadata blocks are ALWAYS big-endian regardless of platform.  The disk
header (kfdhdr) lives in block 0 (AU 0, offset 0) with kfbh.type == 1.

Scope note: full file-extent (file directory) walking is phase-3 work.  This
module locates and classifies content per allocation unit, decodes every
datafile header found inside the disk, and can carve consecutive AUs to a
file - which combines with `scandev`/`recoverdev` (block level) or
`recoverdev`-style rebuilds for offline extraction.
"""
from __future__ import annotations

import struct
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from core import constants as C
from core.header import DatafileHeader
from core.oracle import OracleBlock

# ---------------------------------------------------------------------------
# kfdhdr layout (absolute byte offsets in the 4096-byte disk header block)
# Values are unsigned big-endian.  Text fields are NUL-padded.
# ---------------------------------------------------------------------------
KFDH_OFFSETS: Dict[str, Tuple[int, int, str]] = {
    "blknum":  (0x00, 4, "u32"),   # = 0
    "type":    (0x04, 1, "u8"),    # = 1 KFBTYP_DISKHEAD
    "spare1":  (0x05, 1, "u8"),
    "spare2":  (0x06, 2, "u16"),
    "spare3":  (0x08, 4, "u32"),
    "version": (0x0C, 4, "u32"),   # metadata version 1..4
    "compat":  (0x10, 4, "u32"),   # e.g. 0x0B200000 / 0x0C100200
    "dsknum":  (0x14, 4, "u32"),   # disk number
    "grptyp":  (0x18, 4, "u32"),   # redundancy: 1 ext, 2 normal, 3 high
    "hdrsts":  (0x1C, 4, "u32"),   # header status (1 = member)
    "dskname": (0x20, 32, "str"),  # disk name
    "grpname": (0x40, 32, "str"),  # diskgroup name
    "fgname":  (0x60, 32, "str"),  # failgroup name
    "crestmp": (0x80, 8, "u64"),   # creation timestamp
    "mntstmp": (0x88, 8, "u64"),   # mount timestamp
    "secsize": (0x90, 4, "u32"),   # 512
    "blksize": (0x94, 4, "u32"),   # 4096
    "ausize":  (0x98, 4, "u32"),   # allocation unit size (1M / 4M typical)
    "mfact":   (0x9C, 4, "u32"),
    "dsksize": (0xA0, 4, "u32"),   # disk size in AUs
    "pmcnt":   (0xA4, 4, "u32"),   # partner count
    "fstlocn": (0xA8, 4, "u32"),   # free space table location
    "altlocn": (0xAC, 4, "u32"),   # allocation table location
    "freespc": (0xB0, 4, "u32"),   # free space in AUs
}

KFBTYP_NAMES: Dict[int, str] = {
    1: "DISKHEAD", 2: "FSTABLE", 3: "ALLOCTABLE", 4: "FILEDIR",
    5: "FILEDIR_IND", 6: "PST_META", 7: "PST_DATA", 8: "COD",
    9: "STALE_REGISTRY", 10: "PST_STATS", 11: "HEARTBEAT",
}

GRPTYP_NAMES = {1: "external", 2: "normal", 3: "high", 4: "flex"}

HDRSTS_NAMES = {0: "unknown", 1: "member", 2: "head", 3: "former",
                4: "conflict", 5: "cadidate", 6: "invalid"}

_AU_PLAUSIBLE = (2 ** 19, 2 ** 20, 2 ** 21, 2 ** 22, 2 ** 23, 2 ** 24,
                 2 ** 25, 2 ** 26)


def _txt(raw: bytes) -> str:
    return raw.split(b"\x00")[0].decode("latin-1", "replace")


class AsmDisk:
    """Parsed ASM disk header (block 0)."""

    def __init__(self, data: bytes, file_size: int = 0):
        self.data = data
        self.file_size = int(file_size)
        self.valid = False
        self.reason = ""
        self.fields: Dict[str, object] = {}
        if len(data) >= 0xB4:
            self.parse()
        else:
            self.reason = "disk header too small (%d bytes)" % len(data)

    def parse(self) -> None:
        f = self.fields
        for name, (off, size, kind) in KFDH_OFFSETS.items():
            if kind == "str":
                f[name] = _txt(self.data[off:off + size])
            else:
                f[name] = struct.unpack_from(">" + {"u8": "B", "u16": "H",
                                                    "u32": "I", "u64": "Q"}[kind],
                                             self.data, off)[0]
        if f["blknum"] != 0:
            self.reason = "not block 0 (blknum=%s)" % f["blknum"]
            return
        if f["type"] != 1:
            self.reason = "not a disk header (type=%s)" % f["type"]
            return
        if not (1 <= int(f["version"]) <= 4):
            self.reason = "implausible metadata version: %s" % f["version"]
            return
        if int(f["blksize"]) != 4096:
            self.reason = "implausible metadata block size: %s" % f["blksize"]
            return
        if int(f["ausize"]) not in _AU_PLAUSIBLE:
            self.reason = "implausible AU size: %s" % f["ausize"]
            return
        self.valid = True

    # ---------------------------------------------------------------- helpers
    @property
    def ausize(self) -> int:
        return int(self.fields.get("ausize", 0))

    def num_aus(self) -> int:
        """AU count: prefer the header's dsksize, fall back to file size."""
        if self.valid and int(self.fields.get("dsksize", 0)) > 0:
            return int(self.fields["dsksize"])
        if self.ausize:
            return self.file_size // self.ausize
        return 0

    def to_dict(self) -> Dict[str, object]:
        d = dict(self.fields)
        d["version_str"] = C.version_from_cvn(int(self.fields.get("compat", 0)))
        d["grptyp_str"] = GRPTYP_NAMES.get(int(self.fields.get("grptyp", 0)),
                                           "unknown")
        d["hdrsts_str"] = HDRSTS_NAMES.get(int(self.fields.get("hdrsts", 0)),
                                           "unknown")
        return d

    def format_info(self) -> str:
        f = self.fields
        d = self.to_dict()
        lines = [
            "ASM disk header (block 0):",
            "  dskname=%s grpname=%s fgname=%s dsknum=%s"
            % (f["dskname"], f["grpname"], f["fgname"], f["dsknum"]),
            "  version=%s compat=0x%08X (%s)"
            % (f["version"], f["compat"], d["version_str"]),
            "  grptyp=%s(%s) hdrsts=%s(%s)"
            % (f["grptyp"], d["grptyp_str"], f["hdrsts"], d["hdrsts_str"]),
            "  secsize=%s blksize=%s ausize=%s dsksize(AU)=%s freespc(AU)=%s"
            % (f["secsize"], f["blksize"], f["ausize"], f["dsksize"],
               f["freespc"]),
            "  fstlocn=%s altlocn=%s pmcnt=%s"
            % (f["fstlocn"], f["altlocn"], f["pmcnt"]),
        ]
        return "\n".join(lines)


class AsmScanner:
    """AU-level classification of an ASM disk / image (read-only)."""

    def __init__(self, maxau: int = 0):
        self.maxau = int(maxau or 0)

    # ------------------------------------------------------------------ disk
    @staticmethod
    def read_disk(path: str) -> Tuple[AsmDisk, object]:
        p = Path(path)
        if not p.exists():
            raise C.ObfIOError("Error: path not found: %s" % p)
        if not p.is_file():
            raise C.ObfIOError("Error: not a file: %s" % p)
        f = open(p, "rb")
        fsize = p.stat().st_size
        f.seek(0)
        hdr_data = f.read(4096)
        disk = AsmDisk(hdr_data, fsize)
        if not disk.valid:
            f.close()
            raise C.ObfIOError("Error: not a valid ASM disk header: %s"
                               % disk.reason)
        return disk, f

    # ------------------------------------------------------------------ scan
    def scan(self, path: str, output: str = "") -> Dict[str, object]:
        import csv as _csv
        disk, f = self.read_disk(path)
        try:
            ausize = disk.ausize
            num_au = disk.num_aus()
            if self.maxau and num_au > self.maxau:
                num_au = self.maxau
            meta_au = 0
            datafile_headers: List[Dict[str, object]] = []
            oracle_au = 0
            unknown_au = 0
            rows: List[List[object]] = []
            # read enough per AU to also probe datafile headers whose kcvfh
            # block sits at AU + block_size (up to 32K blocks -> 64K bytes)
            probe_len = min(max(C.BLOCK_SIZES) * 2, ausize)
            for au in range(num_au):
                f.seek(au * ausize)
                head = f.read(probe_len)
                kind = self._classify_au(head, au, ausize, datafile_headers)
                if kind.startswith("meta:"):
                    meta_au += 1
                elif kind == "datafile-header":
                    pass                      # recorded in datafile_headers
                elif kind == "oracle-data":
                    oracle_au += 1
                else:
                    unknown_au += 1
                rows.append([au, kind])
            result = {
                "disk": disk.to_dict(),
                "ausize": ausize,
                "aus_scanned": num_au,
                "metadata_aus": meta_au,
                "oracle_data_aus": oracle_au,
                "unknown_aus": unknown_au,
                "datafile_headers": datafile_headers,
            }
            if output:
                out = Path(output)
                out.parent.mkdir(parents=True, exist_ok=True)
                with open(out, "w", newline="", encoding="utf-8") as fh:
                    w = _csv.writer(fh)
                    w.writerow(["au", "kind"])
                    for r in rows:
                        w.writerow(r)
                result["csv"] = str(out)
            return result
        finally:
            f.close()

    def _classify_au(self, head: bytes, au: int, ausize: int,
                     datafile_headers: List[Dict[str, object]]) -> str:
        if len(head) < C.KCBH_SIZE:
            return "unknown"
        # 1) ASM metadata block (disk-wide linear block numbering)
        blknum = struct.unpack_from(">I", head, 0)[0]
        btype = head[4]
        blocks_per_au = ausize // 4096
        if (blknum == au * blocks_per_au and 1 <= btype <= 40
                and KFBTYP_NAMES.get(btype)):
            return "meta:%s" % KFBTYP_NAMES[btype]
        # 2) datafile header: kcvfh at au_start + block_size
        for bs in C.BLOCK_SIZES:
            if bs + 8 > len(head):
                continue
            acid = struct.unpack_from(">I", head, bs)[0]
            bsz = struct.unpack_from(">I", head, bs + 4)[0]
            if acid == 1 and bsz in C.BLOCK_SIZES:
                try:
                    ob = OracleBlock(head[bs:bs + bs], bs, ">")
                    hdr = DatafileHeader(ob)
                    if hdr.is_valid_header():
                        datafile_headers.append({
                            "au": au,
                            "dbname": hdr.dbnx,
                            "fno": hdr.fno,
                            "rfn": hdr.rfn,
                            "tsn": hdr.tsn,
                            "tsname": hdr.tnm,
                            "fsz_blocks": hdr.fsz,
                            "bsz": hdr.bsz,
                        })
                        return "datafile-header"
                except Exception:
                    continue
        # 3) generic oracle data block
        if head[1] in C.BLOCK_TYPES and head[1] != 0:
            return "oracle-data"
        return "unknown"

    # --------------------------------------------------------------- extract
    @staticmethod
    def extract(path: str, au_start: int, au_count: int,
                output: str) -> Dict[str, object]:
        """Carve consecutive AUs from an ASM disk/image into a flat file."""
        disk, f = AsmScanner.read_disk(path)
        try:
            ausize = disk.ausize
            num_au = disk.num_aus()
            if au_start < 0 or au_count <= 0 or au_start + au_count > num_au:
                raise C.ArgError(
                    "Error: AU range out of bounds (0..%d-1, requested "
                    "%d..%d)" % (num_au, au_start, au_start + au_count - 1))
            out = Path(output)
            out.parent.mkdir(parents=True, exist_ok=True)
            f.seek(au_start * ausize)
            remaining = au_count * ausize
            written = 0
            with open(out, "wb") as dst:
                while remaining > 0:
                    chunk = f.read(min(1024 * 1024, remaining))
                    if not chunk:
                        break
                    dst.write(chunk)
                    written += len(chunk)
                    remaining -= len(chunk)
            return {"output": str(out), "au_start": au_start,
                    "au_count": au_count, "bytes": written,
                    "ausize": ausize}
        finally:
            f.close()
