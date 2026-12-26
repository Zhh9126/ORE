"""BlockScanner: disk/mirror scan, block classification, copy dedup and
gap analysis.  Produces scan.json + copies.tsv + dups.tsv.
"""
from __future__ import annotations

import datetime
import hashlib
import json
import os
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from core import constants as C
from core.constants import LOG
from core.header import DatafileHeader
from core.oracle import OracleBlock

TSV_HEADER = "# rfile frag start_bno end_bno blocks offset rdba_start dbname tablespace"


class BlockScanner:
    """Scans raw devices/images and classifies Oracle data blocks."""

    #: block-size candidates for auto-detection (most common first)
    BLKSIZE_CANDIDATES = (8192, 4096, 16384, 2048, 32768)

    def __init__(self, endian: str = ">", blksize: int = 8192, maxblk: int = 0,
                 minblks: int = 0, ausize: int = 0, tail: bool = True):
        self.endian = endian if endian in ("<", ">") else ">"
        self.blksize = int(blksize or 0)     # 0 = auto-detect per path
        self.maxblk = int(maxblk or 0)
        self.minblks = int(minblks or 0)
        self.ausize = int(ausize or 0)
        self.tail = bool(tail)

    # ------------------------------------------------------------- classify
    def _detect_blksize(self, f) -> int:
        """Guess the block size by validating kcvfh at offset = candidate.

        The file header lives at byte offset ``blksize`` (block 1), so the
        candidate that yields a self-consistent header IS the block size.
        """
        for cand in self.BLKSIZE_CANDIDATES:
            try:
                f.seek(cand)
                data = f.read(cand)
                if len(data) < cand:
                    continue
                ob = OracleBlock(data, cand, self.endian)
                hdr = DatafileHeader(ob)
                if hdr.is_valid_header():
                    return cand
            except Exception:
                continue
        return 0

    def _read_file_header(self, f) -> Optional[Dict[str, object]]:
        """Parse block 1 (kcvfh) - the datafile header.

        Block 1 cannot be classified as a regular data block in this tool's
        coordinate system (kcvfh acid shares offsets with the kcbh type byte),
        but it IS the file header: capturing it lets recoverdev rebuild a
        datafile that carries its own header (and therefore its real block
        size) instead of a header-less block pile.
        """
        try:
            f.seek(self.blksize)
            data = f.read(self.blksize)
            if len(data) < self.blksize:
                return None
            ob = OracleBlock(data, self.blksize, self.endian)
            hdr = DatafileHeader(ob)
            if not hdr.is_valid_header():
                return None
            return {
                "path": "",             # filled by the caller
                "offset": self.blksize,
                "blksize": hdr.bsz or self.blksize,
                "dbname": hdr.dbnx,
                "tablespace": hdr.tnm,
                "rfn": hdr.rfn,
                "fno": hdr.fno,
                "fsz": hdr.fsz,
            }
        except Exception:
            return None

    def _read_path_header(self, f) -> Optional[tuple]:
        """dbname/tablespace tuple for block annotation."""
        hdr = self._read_file_header(f)
        if hdr:
            return (hdr["dbname"], hdr["tablespace"])
        return None

    def _classify_block(self, data: bytes, offset: int,
                        path_hdr: Optional[tuple] = None,
                        path: str = "") -> Optional[Dict[str, object]]:
        """Return block metadata if the bytes look like a usable Oracle block."""
        if len(data) < C.KCBH_SIZE:
            return None
        try:
            ob = OracleBlock(data, self.blksize, self.endian)
        except Exception:
            return None
        if ob.type not in C.BLOCK_TYPES or ob.type == 0:
            return None
        if ob.rdba == 0 and ob.bas == 0 and ob.seq == 0:
            return None
        if self.tail and not ob.check_tailchk():
            return None
        tail_ok = ob.check_tailchk()
        chk_ok = ob.check_checksum()
        block_no = ob.rdba & 0x3FFFFF
        rfile = ob.rdba >> 22
        score = int(tail_ok) + int(chk_ok) + int(block_no > 0)
        dbname = ""
        tablespace = ""
        if path_hdr is not None:
            dbname, tablespace = path_hdr
        return {
            "rfile": rfile,
            "block_no": block_no,
            "rdba": ob.rdba,
            "type": ob.type,
            "tail_ok": tail_ok,
            "chk_ok": chk_ok,
            "scn": ob.scn(),
            "score": score,
            "dbname": dbname,
            "tablespace": tablespace,
            "offset": offset,
            "path": path,
            "hash": hashlib.md5(data).hexdigest(),
        }

    # ----------------------------------------------------------------- scan
    def scan(self, paths: List[str], output: str = "") -> Dict[str, object]:
        """Scan every path and produce scan.json + copies.tsv + dups.tsv."""
        stats: Dict[str, object] = {
            "dup_blocks": 0, "copies": 0, "rejected": 0, "contentdiff": 0,
            "blocks_scanned": 0, "classified": 0,
        }
        blocks: Dict[Tuple[int, int], List[Dict[str, object]]] = {}
        file_headers: List[Dict[str, object]] = []
        for path in paths:
            p = Path(path)
            if not p.exists():
                raise C.ObfIOError("Error: path not found: %s" % p)
            if not p.is_file():
                raise C.ObfIOError("Error: not a file: %s" % p)
            if not self.blksize:
                # BLKSIZE=0: auto-detect from the file header of this path
                with open(p, "rb") as f:
                    detected = self._detect_blksize(f)
                if detected:
                    LOG.info("blksize auto-detected: %d (%s)", detected, p)
                    self.blksize = detected
                else:
                    self.blksize = 8192       # last resort default
            fsize = p.stat().st_size
            n = fsize // self.blksize
            if self.maxblk and n > self.maxblk:
                n = self.maxblk
            with open(p, "rb") as f:
                path_hdr = self._read_path_header(f)
                fh_info = self._read_file_header(f)
                if fh_info:
                    fh_info["path"] = str(p)
                    file_headers.append(fh_info)
                for bno in range(n):
                    f.seek(bno * self.blksize)
                    data = f.read(self.blksize)
                    if len(data) < C.KCBH_SIZE:
                        continue
                    stats["blocks_scanned"] = stats["blocks_scanned"] + 1
                    info = self._classify_block(data, bno * self.blksize,
                                                path_hdr=path_hdr,
                                                path=str(p))
                    if info is None:
                        continue
                    stats["classified"] = stats["classified"] + 1
                    key = (info["rfile"], info["block_no"])
                    blocks.setdefault(key, []).append(info)

        dup_blocks, copies, rejected, contentdiff = self._dedup(blocks)
        stats["dup_blocks"] = dup_blocks
        stats["copies"] = copies
        stats["rejected"] = rejected
        stats["contentdiff"] = contentdiff

        # rebuild fragments from surviving (chosen) blocks
        survivors: List[Dict[str, object]] = []
        for key in sorted(blocks):
            chosen = self._pick_best(blocks[key])
            if chosen is not None:
                survivors.append(chosen)
        survivors.sort(key=lambda x: (x["rfile"], x["block_no"]))

        fragments = self._build_fragments(survivors)
        stats["fragments"] = len(fragments)
        gap_filled, never_formatted = self._gap_fill(survivors)
        stats["gap_filled"] = gap_filled
        stats["never_formatted"] = never_formatted

        out_path = Path(output) if output else Path("scan.json")
        self._write_outputs(out_path, fragments, survivors, stats, paths,
                            file_headers)
        return stats

    # ---------------------------------------------------------------- dedup
    def _pick_best(self, copies: List[Dict[str, object]]) -> Optional[Dict[str, object]]:
        """Pick the best copy by (score, scn) - higher is better."""
        if not copies:
            return None
        return max(copies, key=lambda c: (c["score"], c["scn"]))

    def _dedup(self, blocks: Dict[Tuple[int, int], List[Dict[str, object]]]
               ) -> Tuple[int, int, int, int]:
        """Count duplicated blocks / extra copies / rejected / contentdiff."""
        dup_blocks = 0
        copies = 0
        rejected = 0
        contentdiff = 0
        for key, entries in blocks.items():
            if len(entries) <= 1:
                continue
            dup_blocks += 1
            copies += len(entries) - 1
            best = self._pick_best(entries)
            for e in entries:
                if e is not best:
                    rejected += 1
            hashes = {e["hash"] for e in entries}
            if len(hashes) > 1:
                contentdiff += 1
        return dup_blocks, copies, rejected, contentdiff

    # ------------------------------------------------------------- fragments
    def _build_fragments(self, survivors: List[Dict[str, object]]) -> List[Dict[str, object]]:
        fragments: List[Dict[str, object]] = []
        per_rfile: Dict[int, List[Dict[str, object]]] = {}
        for s in survivors:
            per_rfile.setdefault(s["rfile"], []).append(s)
        for rfile, items in sorted(per_rfile.items()):
            cur = None
            frag_index = 0
            for item in items:
                bno = item["block_no"]
                if cur is not None and bno == cur["end_bno"] + 1:
                    cur["end_bno"] = bno
                    cur["blocks"] += 1
                    continue
                if cur is not None:
                    if self.minblks and cur["blocks"] < self.minblks:
                        cur = None
                        continue
                    fragments.append(cur)
                cur = {
                    "id": frag_index,
                    "rfile": rfile,
                    "frag": len(fragments),
                    "start_bno": bno,
                    "end_bno": bno,
                    "blocks": 1,
                    "offset": item["offset"],
                    "rdba_start": item["rdba"],
                    "dbname": item["dbname"],
                    "tablespace": item["tablespace"],
                    "path": item.get("path", ""),
                }
                frag_index += 1
            if cur is not None:
                if not (self.minblks and cur["blocks"] < self.minblks):
                    fragments.append(cur)
        return fragments

    def _gap_fill(self, survivors: List[Dict[str, object]]) -> Tuple[int, int]:
        """Count gaps between consecutive blocks of the same rfile, and
        blocks that were never formatted (rfile=0 / not present)."""
        gap_filled = 0
        never_formatted = 0
        per_rfile: Dict[int, List[int]] = {}
        for s in survivors:
            per_rfile.setdefault(s["rfile"], []).append(s["block_no"])
        for rfile, bnoses in per_rfile.items():
            bnoses.sort()
            for a, b in zip(bnoses, bnoses[1:]):
                gap_filled += max(0, b - a - 1)
        for rfile, bnoses in per_rfile.items():
            first = min(bnoses)
            if first > 1:
                never_formatted += max(0, first - 1)
        return gap_filled, never_formatted

    # ---------------------------------------------------------------- output
    def _write_outputs(self, out_path: Path, fragments: List[Dict[str, object]],
                       survivors: List[Dict[str, object]],
                       stats: Dict[str, object], paths: List[str],
                       file_headers: Optional[List[Dict[str, object]]] = None
                       ) -> None:
        doc = {
            "generated": "# Generated by oracleKcvfhWeb scandev",
            "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "params": {
                "endian": self.endian,
                "blksize": self.blksize,
                "maxblk": self.maxblk,
                "minblks": self.minblks,
                "ausize": self.ausize,
                "tail": self.tail,
            },
            "paths": [str(p) for p in paths],
            "file_headers": file_headers or [],
            "fragments": fragments,
            "blocks": [
                {
                    "rfile": s["rfile"],
                    "block_no": s["block_no"],
                    "rdba": s["rdba"],
                    "offset": s["offset"],
                    "dbname": s["dbname"],
                    "tablespace": s["tablespace"],
                    "score": s["score"],
                }
                for s in survivors
            ],
            "stats": stats,
        }
        out_path.parent.mkdir(parents=True, exist_ok=True)
        with open(out_path, "w", encoding="utf-8") as f:
            json.dump(doc, f, indent=2)

        copies_path = out_path.with_name(out_path.stem + "_copies.tsv")
        with open(copies_path, "w", encoding="utf-8") as f:
            f.write(TSV_HEADER + "\n")
            for fr in fragments:
                f.write("%d %d %d %d %d %d 0x%08X %s %s\n" % (
                    fr["rfile"], fr["frag"], fr["start_bno"], fr["end_bno"],
                    fr["blocks"], fr["offset"], fr["rdba_start"],
                    fr["dbname"], fr["tablespace"]))

        dups_path = out_path.with_name(out_path.stem + "_dups.tsv")
        with open(dups_path, "w", encoding="utf-8") as f:
            f.write("# Duplicate blocks (multi-disk copies; best copy scored by chkval/tail/SCN)\n")
            f.write(TSV_HEADER + "\n")
            seen: Dict[Tuple[int, int], int] = {}
            for s in survivors:
                key = (s["rfile"], s["block_no"])
                seen[key] = seen.get(key, 0) + 1
                f.write("%d %d %d %d 1 %d 0x%08X %s %s\n" % (
                    s["rfile"], seen[key] - 1, s["block_no"], s["block_no"],
                    s["offset"], s["rdba"], s["dbname"], s["tablespace"]))
