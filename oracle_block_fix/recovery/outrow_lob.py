"""Oracle BASICFILE out-of-row LOB reassembly from a datafile copy.

Real byte evidence (11.2.0.4, ora133, 2026-11-08, tablespace
``ORE_CAL_LOB_TS``, table ``ORE_CAL_LOB_OUT`` / data object 87983)::

    row 1  CL locator 005400010208800000020000000100000024d5e3  -> 'X' * 5000
    row 1  CB locator 005400010108000000010000000100000024d5e4  -> 0x59 * 5000
    row 2  CL locator 005400010208800000020000000100000024d5e5  -> 'Z' * 3000
    row 2  CB locator 005400010108000000010000000100000024d5e6  -> empty

The 20-byte out-of-row locator carries NO length and NO inline payload:
``00 54 00 01 [kind] [flags] ... [4-byte big-endian LOB id]``.  In-row
locators have flag bit 0x04 set and a 36-byte header, and are handled by
``core.rowdata.decode_inline_lob`` instead.

The payload lives in type-0x28 LOB data blocks::

    +0   kcbh (20 bytes, type=0x28)
    +20  u32 LOB segment data object id
    +30  u32 BE LOB id
    +44  u32 (native order) chunk ordinal, 0-based
    +48  rdba of the LOB segment header
    +56  payload, up to block_size - 4 (tailchk); 8132 bytes at 8K
    -4   tailchk

Trailing bytes of the last chunk are padding: ``00 20`` (UTF-16 BE space)
for CLOB, ``00`` for BLOB.  Padding MUST NOT be used to guess the length -
a real value may legitimately end in spaces or NULs.  The exact length comes
from the LOB index (type 0x06, ktbbhtyp=2).  Each index entry has a 4-byte
BE LOB id at offset ``p`` and, relative to it::

    p-31  u16 BE   bytes used in the last chunk (0 for an empty LOB)
    p-23  [u32 BE rdba]*  chunk addresses in logical order, zero-terminated

Total length = (chunk_count - 1) * chunk_bytes + last_chunk_bytes.  Every
rdba is cross-checked against a scanned 0x28 block and every chunk ordinal
against the on-disk ordinal; anything inconsistent returns ``None`` so the
caller keeps the hex fallback instead of emitting a fabricated value.

Scope: one datafile at a time.  LOBs whose chunks/index live in another file
of the same tablespace are not reassembled (hex fallback).  SecureFile LOBs
have a different layout and are not claimed here.
"""
from __future__ import annotations

import struct
from typing import Dict, List, Optional, Tuple

LOCATOR_PREFIX = b"\x00\x54\x00\x01"
INROW_FLAG = 0x04
CLOB_MARK = 0x02
BLOB_MARK = 0x01

_BLOCK_LOB_DATA = 0x28          # kcbh.type of a BASICFILE LOB data block
_BLOCK_INDEX = 0x06             # kcbh.type of a LOB index block
_KTBBH_INDEX = 0x02             # ktbbh.typ == 2 (index, not table)
_LOCATOR_ID_OFF = 16
_CHUNK_ID_OFF = 30
_CHUNK_SEQ_OFF = 44
_PAYLOAD_OFF = 56
_TAILCHK = 4
_IDX_LASTLEN_REL = -31
_IDX_RDBA_REL = -23


def is_outrow_locator(raw: bytes) -> bool:
    """True only for the 20-byte locator shape seen on the real 11g table."""
    return (len(raw) == 20 and raw[:4] == LOCATOR_PREFIX
            and not (raw[5] & INROW_FLAG))


def parse_locator(raw: bytes) -> Optional[Tuple[int, int]]:
    """Return ``(lob_id, kind_mark)`` for a real out-of-row locator."""
    if not is_outrow_locator(raw):
        return None
    # Offset 4 is the LOB kind (0x02 CLOB / 0x01 BLOB); offset 5 carries the
    # flags (0x0c in-row, 0x08 out-of-row).  Both are distinct from the
    # ``00 54 00 01`` fixed prefix at offsets 0..3.
    if raw[4] not in (CLOB_MARK, BLOB_MARK):
        return None
    return (int.from_bytes(raw[_LOCATOR_ID_OFF:_LOCATOR_ID_OFF + 4], "big"),
            raw[4])


class LobResolver:
    """Lazily index LOB data/index blocks of one BlockIO and resolve locators.

    Constructing the resolver is cheap: the full-file scan only runs when a
    column actually needs out-of-row reassembly.  Results are cached, so a
    whole-table unload pays for the scan once.
    """

    def __init__(self, io):
        self.io = io
        self._scanned = False
        self._chunks: Dict[int, List[Tuple[int, int, bytes]]] = {}
        self._index_blocks: List[bytes] = []
        self.last_error = ""

    # ------------------------------------------------------------------ scan
    @property
    def block_size(self) -> int:
        return int(getattr(self.io, "block_size", 0) or 0)

    @property
    def chunk_bytes(self) -> int:
        return self.block_size - _PAYLOAD_OFF - _TAILCHK

    def _scan(self) -> None:
        if self._scanned:
            return
        self._scanned = True
        if self.chunk_bytes <= 0:
            self.last_error = "unknown block size"
            return
        endian = getattr(self.io, "endian", ">")
        if endian not in ("<", ">"):
            endian = ">"
        for bno in range(2, self.io.num_blocks()):
            d = self.io.read_raw(bno)
            if len(d) < _PAYLOAD_OFF + _TAILCHK:
                continue
            if d[0] == _BLOCK_LOB_DATA:
                lob_id = int.from_bytes(
                    d[_CHUNK_ID_OFF:_CHUNK_ID_OFF + 4], "big")
                seq = struct.unpack_from(endian + "I", d, _CHUNK_SEQ_OFF)[0]
                rdba = struct.unpack_from(endian + "I", d, 4)[0]
                payload = d[_PAYLOAD_OFF:len(d) - _TAILCHK]
                self._chunks.setdefault(lob_id, []).append(
                    (seq, rdba, payload))
            elif d[0] == _BLOCK_INDEX and d[20] == _KTBBH_INDEX:
                self._index_blocks.append(d)

    # --------------------------------------------------------------- index
    def _index_entry(self, lob_id: int) -> Optional[Tuple[int, List[int]]]:
        """Return ``(last_chunk_bytes, [rdba...])`` for one LOB id."""
        pat = lob_id.to_bytes(4, "big")
        for d in self._index_blocks:
            p = d.find(pat)
            while p >= 0:
                if p >= -_IDX_LASTLEN_REL and p + 4 + 4 <= len(d):
                    last_len = struct.unpack_from(
                        ">H", d, p + _IDX_LASTLEN_REL)[0]
                    rdbas: List[int] = []
                    off = p + _IDX_RDBA_REL
                    while off + 4 <= len(d):
                        word = int.from_bytes(d[off:off + 4], "big")
                        if word == 0:
                            break
                        rdbas.append(word)
                        off += 4
                        if len(rdbas) > 4096:
                            return None
                    if last_len <= self.chunk_bytes and \
                            (rdbas or last_len == 0):
                        return last_len, rdbas
                p = d.find(pat, p + 1)
        return None

    # ------------------------------------------------------------- resolve
    def resolve(self, raw: bytes, kind: int = 0) -> Optional[bytes]:
        """Return exact LOB bytes for an out-of-row locator, else ``None``.

        ``kind`` (CLOB_MARK/BLOB_MARK) is optional; when supplied it must
        agree with the locator's own kind byte.  ``None`` means "not enough
        trustworthy on-disk evidence" and the caller must keep hex output.
        """
        parsed = parse_locator(raw)
        if parsed is None:
            self.last_error = "not a 20-byte out-of-row locator"
            return None
        lob_id, mark = parsed
        if kind and kind != mark:
            self.last_error = "locator kind disagrees with column type"
            return None
        self._scan()
        entry = self._index_entry(lob_id)
        if entry is None:
            self.last_error = "no LOB index entry for id 0x%08x" % lob_id
            return None
        last_len, rdbas = entry
        chunks = self._chunks.get(lob_id, [])
        if len(rdbas) != len(chunks):
            self.last_error = "index lists %d chunks, found %d blocks" % (
                len(rdbas), len(chunks))
            return None
        if not rdbas:
            return b"" if last_len == 0 else None
        by_rdba = {rdba: (seq, payload) for seq, rdba, payload in chunks}
        if len(by_rdba) != len(chunks) or any(r not in by_rdba
                                              for r in rdbas):
            self.last_error = "chunk rdba mismatch"
            return None
        ordered = [by_rdba[r] for r in rdbas]
        if [seq for seq, _ in ordered] != list(range(len(ordered))):
            self.last_error = "chunk ordinals are not contiguous"
            return None
        total = (len(ordered) - 1) * self.chunk_bytes + last_len
        data = b"".join(payload for _, payload in ordered)[:total]
        if len(data) != total:
            self.last_error = "chunk payload shorter than index length"
            return None
        self.last_error = ""
        return data
