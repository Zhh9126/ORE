"""RecoverDev: rebuild a datafile from a scan.json produced by scandev."""
from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Callable, Dict, List, Optional

from core import constants as C
from core.constants import LOG

ProgressFn = Optional[Callable[[int, int], None]]


def block_entropy(data: bytes) -> float:
    """Shannon entropy in bits/byte (0..8). Encrypted / compressed blocks
    sit close to 8; structured Oracle blocks stay well below."""
    if not data:
        return 0.0
    n = len(data)
    ent = 0.0
    for b in range(256):
        c = data.count(b)
        if c:
            p = c / n
            ent -= p * math.log2(p)
    return ent


class RecoverDev:
    """Reassembles a datafile from scan fragments, zero-filling gaps."""

    def __init__(self, scan_json: str, id: Optional[int] = None,
                 dbname: str = "", output: str = "",
                 skip_encrypted: bool = False, entropy_limit: float = 7.8):
        self.scan_json = Path(scan_json)
        self.id = id
        self.dbname = (dbname or "").upper()
        self.output = Path(output) if output else Path("recovered.dbf")
        self.skip_encrypted = bool(skip_encrypted)
        self.entropy_limit = float(entropy_limit)

    def rebuild(self, progress: ProgressFn = None) -> Dict[str, object]:
        if not self.scan_json.exists():
            raise C.ObfIOError("Error: scan.json not found: %s" % self.scan_json)
        with open(self.scan_json, "r", encoding="utf-8") as f:
            doc = json.load(f)

        params = doc.get("params", {})
        blksize = int(params.get("blksize", 8192))
        fragments: List[Dict[str, object]] = doc.get("fragments", [])

        if self.id is not None:
            # ID is naturally the *datafile* number (rfile), and one file is
            # usually recovered from several fragments scattered over the
            # device, so match on rfile first and merge all of its fragments.
            frags = [fr for fr in fragments if int(fr.get("rfile", -1)) == self.id]
            if not frags:      # fall back to the raw fragment id
                frags = [fr for fr in fragments
                         if int(fr.get("id", -1)) == self.id]
        elif self.dbname:
            frags = [fr for fr in fragments
                     if (fr.get("dbname") or "").upper() == self.dbname]
        else:
            frags = fragments

        if not frags:
            raise C.ObfIOError("Error: no fragments match id=%s dbname=%s"
                               % (self.id, self.dbname))

        max_bno = max(int(fr.get("end_bno", 0)) for fr in frags)
        size_blocks = max_bno + 1

        # the file header (kcvfh, block 1) captured by scandev: it is not a
        # classifiable data block, so without this the rebuilt file would
        # start with a zero block 1 and tools could no longer detect the
        # real block size.  Place it back when it matches the selection.
        headers = doc.get("file_headers") or []
        header = None
        if headers:
            for h in headers:
                if self.dbname and (h.get("dbname") or "").upper() \
                        != self.dbname:
                    continue
                if self.id is not None and self.id not in (
                        h.get("rfn"), h.get("fno")):
                    continue
                header = h
                break

        out_size = size_blocks * blksize

        self.output.parent.mkdir(parents=True, exist_ok=True)
        with open(self.output, "wb") as f:
            f.truncate(out_size)

        # map block_no -> (path, offset) ; first copy wins
        blockmap: Dict[int, tuple] = {}
        if header is not None and 1 not in blockmap:
            blockmap[1] = (str(header.get("path", "")),
                           int(header.get("offset", blksize)))
        for fr in frags:
            path = str(fr.get("path", ""))
            offset = int(fr.get("offset", 0))
            start = int(fr.get("start_bno", 0))
            end = int(fr.get("end_bno", 0))
            for i, bno in enumerate(range(start, end + 1)):
                if bno not in blockmap:
                    blockmap[bno] = (path, offset + i * blksize)

        recovered = 0
        missing = 0
        gaps = 0
        skipped_enc = 0
        n = size_blocks
        # keep one open handle per source file instead of reopening per block
        src_handles: Dict[str, object] = {}
        try:
            with open(self.output, "rb+") as f:
                for bno in range(n):
                    if bno in blockmap:
                        path, off = blockmap[bno]
                        fh = src_handles.get(path)
                        if fh is None:
                            try:
                                fh = open(path, "rb")
                            except OSError as e:
                                raise C.ObfIOError(
                                    "Error: cannot open source %s: %s"
                                    % (path, e))
                            src_handles[path] = fh
                        fh.seek(off)
                        data = fh.read(blksize)
                        if len(data) == blksize:
                            if (self.skip_encrypted
                                    and block_entropy(data) > self.entropy_limit):
                                # ransomware-style high-entropy block: leave
                                # it zero-filled instead of copying garbage
                                skipped_enc += 1
                                LOG.info("block %d skipped as encrypted "
                                         "(entropy %.2f)", bno,
                                         block_entropy(data))
                            else:
                                f.seek(bno * blksize)
                                f.write(data)
                                recovered += 1
                        else:
                            missing += 1
                    else:
                        gaps += 1  # left as zeros
                    if progress:
                        progress(bno, n)
        finally:
            for fh in src_handles.values():
                try:
                    fh.close()
                except Exception:
                    pass

        missing = size_blocks - recovered
        return {
            "output": str(self.output),
            "recovered_blocks": recovered,
            "missing": missing,
            "gaps_zero_filled": gaps,
            "header_restored": header is not None,
            "skipped_encrypted": skipped_enc,
            "entropy_limit": self.entropy_limit if self.skip_encrypted else 0,
            "size_kb": out_size // 1024,
            "blocks": size_blocks,
        }
