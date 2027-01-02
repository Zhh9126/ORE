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

from bisect import bisect_right
from collections import Counter
import struct
import hashlib
import zlib
from core.constants import ObfIOError
from core.oracle import OracleBlock
from typing import Dict, List, Optional, Tuple

LOCATOR_PREFIX = b"\x00\x54\x00\x01"
INROW_FLAG = 0x04
CLOB_MARK = 0x02
BLOB_MARK = 0x01

_MAX_SECURE_MAPS = 256
_MAX_SECURE_NODES = 4096
_MAX_SECURE_LOB_BYTES = 16 * 1024 * 1024
_SECURE_MAP_FIELDS = frozenset({
    "root", "nodes", "length", "sha256", "mine_missing", "mine_repair",
})


def _validate_secure_maps(maps):
    """Validate the external SecureFile evidence catalog before any scan.

    The catalog supplies ordering evidence; it is not itself proof of page
    contents. Every extent is still checked by _mapped_secure against its
    physical block digest and the whole-LOB digest.
    """
    if maps is None:
        return {}
    if not isinstance(maps, dict):
        raise ValueError("SecureFile maps must be an object")
    if len(maps) > _MAX_SECURE_MAPS:
        raise ValueError("SecureFile map count exceeds limit")
    validated = {}
    for locator_digest, spec in maps.items():
        if (not isinstance(locator_digest, str) or len(locator_digest) != 64
                or any(ch not in "0123456789abcdef" for ch in locator_digest)):
            raise ValueError("SecureFile map key must be a lowercase locator SHA-256")
        if not isinstance(spec, dict):
            raise ValueError("SecureFile map entry must be an object")
        unknown = set(spec) - _SECURE_MAP_FIELDS
        if unknown:
            raise ValueError("SecureFile map contains unsupported fields")
        if "length" in spec and (
                type(spec["length"]) is not int
                or not 0 < spec["length"] <= _MAX_SECURE_LOB_BYTES):
            raise ValueError("SecureFile logical length is outside the recovery limit")
        if "sha256" in spec:
            digest = spec["sha256"]
            if (not isinstance(digest, str) or len(digest) != 64
                    or any(ch not in "0123456789abcdef" for ch in digest)):
                raise ValueError("SecureFile map requires a lowercase whole-LOB SHA-256")
        if ("length" in spec) != ("sha256" in spec):
            raise ValueError("SecureFile length and whole-LOB digest must be supplied together")
        missing = spec.get("mine_missing", False)
        repair = spec.get("mine_repair", False)
        if type(missing) is not bool or type(repair) is not bool:
            raise ValueError("SecureFile mining flags must be booleans")
        if repair and not missing:
            raise ValueError("SecureFile mine_repair requires mine_missing")
        if "nodes" in spec:
            nodes = spec["nodes"]
            if not isinstance(nodes, dict) or len(nodes) > _MAX_SECURE_NODES:
                raise ValueError("SecureFile index nodes must be an object within the node limit")
            if any(not isinstance(name, str) or not name or len(name) > 128
                   for name in nodes):
                raise ValueError("SecureFile index node names must be 1-128 character strings")
        if "root" in spec and (
                not isinstance(spec["root"], str) or not spec["root"]
                or len(spec["root"]) > 128):
            raise ValueError("SecureFile root node name must be a 1-128 character string")
        validated[locator_digest] = spec
    return validated


_BLOCK_LOB_DATA = 0x28          # kcbh.type of a BASICFILE LOB data block
_SECURE_SIZES = (4096, 8192, 16384, 32768)
_BLOCK_INDEX = 0x06             # kcbh.type of a LOB index block
_KTBBH_INDEX = 0x02             # ktbbh.typ == 2 (BASICFILE index, not table)
_BLOCK_NGLOB_HASH = 0x3D
_BLOCK_NGLOB_SEGMENT = 0x3F
_BLOCK_NGLOB_EXTENT = 0x45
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


def _wrapper(data):
    if data[:2] in (b"\x1f", b"\x1f\x8b"):
        return "gzip"
    if data and data[0] <= 120 and data[0] & 15 == 8:
        if len(data) == 1 or (not data[1] & 32 and int.from_bytes(data[:2], "big") % 31 == 0):
            return "zlib"
    return None


def _securefile(raw):
    """Recognize only the v1 short, uncompressed BLOB INODE envelope."""
    if (len(raw) < 26 or raw[:4] != LOCATOR_PREFIX or raw[4:8] != bytes([1, 12, 0, 128])
            or raw[22] not in (0x40, 0x48) or raw[23] != 0x90):
        return None
    info = dict(storage="SecureFile", lob_id=raw[10:20].hex(), status="unresolved")
    n = int.from_bytes(raw[24:26], "big")
    if n + 26 != len(raw) or int.from_bytes(raw[20:22], "big") != n + 6:
        return dict(info, error="inconsistent_inode_length")
    inode = raw[26:]
    if raw[22] == 0x40:
        return dict(info, inode_hex=inode.hex(), error="out_of_line_inode")
    if len(inode) < 5 or inode[:2] != bytes([1, 0]) or inode[4] != 1:
        return dict(info, error="unsupported_inode")
    payload = inode[5:]
    if int.from_bytes(inode[2:4], "big") != len(payload):
        return dict(info, error="inconsistent_payload_length")
    return dict(info, status="inline_candidate", length=len(payload), hex=payload.hex(),
                sha256=hashlib.sha256(payload).hexdigest())


class LobResolver:
    """Lazily index LOB data/index blocks of one BlockIO and resolve locators.

    Constructing the resolver is cheap: the full-file scan only runs when a
    column actually needs out-of-row reassembly.  Results are cached, so a
    whole-table unload pays for the scan once.
    """

    def __init__(self, io, *, forensic=False, files=None, secure_maps=None):
        self.secure_maps = _validate_secure_maps(secure_maps)
        self.peers = {k: LobResolver(v, forensic=True) for k, v in (files or {}).items()}
        for ident, peer in self.peers.items():
            peer.expected_rfile = ident
        self.expected_rfile = None
        self.forensic = forensic
        self.unreadable = []
        self.io = io
        self._scanned = False
        self._inode_scanner = None
        self._secure_blocks = {}
        self._secure_extent_headers = []
        self._secure_segment_headers = []
        self._secure_hash_buckets = []
        self._secure_hash_bucket_issues = []
        self._chunks: Dict[int, List[Tuple[int, int, bytes, int]]] = {}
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
        self._fingerprints = {}
        self._chunks.clear()
        self._secure_blocks.clear()
        self._secure_extent_headers.clear()
        self._secure_segment_headers.clear()
        self._secure_hash_buckets.clear()
        self._secure_hash_bucket_issues.clear()
        self._index_blocks.clear()
        self.unreadable.clear()
        if self.chunk_bytes <= 0:
            self.last_error = "unknown block size"
            return
        endian = getattr(self.io, "endian", ">")
        if endian not in ("<", ">"):
            endian = ">"
        for bno in range(2, self.io.num_blocks()):
            try:
                d = self.io.read_raw(bno)
                if len(d) != self.block_size:
                    raise OSError("short LOB scan block")
            except (OSError, ObfIOError):
                if not self.forensic:
                    self._chunks.clear()
                    self._index_blocks.clear()
                    raise
                self.unreadable.append(bno)
                continue
            # SecureFile NGLOB metadata is distinct from BASICFILE LOBINDEX
            # blocks. The 0x45 extent-header layout is corroborated by public
            # Oracle block dumps: first data DBA/count at 20/24, object id at
            # 52, and a duplicate DBA/count pair at 64/68. Require both copies
            # and the physical block address to agree.
            if d[0] == _BLOCK_NGLOB_EXTENT and len(d) >= 72:
                rdba = struct.unpack_from(endian + "I", d, 4)[0]
                first = struct.unpack_from(endian + "I", d, 20)[0]
                count = struct.unpack_from(endian + "I", d, 24)[0]
                objid = struct.unpack_from(endian + "I", d, 52)[0]
                first_copy = struct.unpack_from(endian + "I", d, 64)[0]
                count_copy = struct.unpack_from(endian + "I", d, 68)[0]
                if (rdba and (rdba & 0x3fffff) == bno and first == first_copy
                        and count == count_copy and 0 < count <= 1_000_000
                        and objid and first >> 22 == rdba >> 22
                        and bno < (first & 0x3fffff) <= (1 << 22) - count):
                    self._secure_extent_headers.append(dict(
                        block=bno, rdba=rdba, first_rdba=first, block_count=count,
                        object_id=objid, file_id=rdba >> 22))
            elif d[0] == _BLOCK_NGLOB_SEGMENT:
                rdba = struct.unpack_from(endian + "I", d, 4)[0]
                if rdba and (rdba & 0x3fffff) == bno:
                    self._secure_segment_headers.append(dict(
                        block=bno, rdba=rdba, file_id=rdba >> 22))
            elif d[0] == _BLOCK_NGLOB_HASH:
                # A block-type byte alone is not sufficient evidence to use a
                # SecureFile allocator bucket. Validate its physical DBA and
                # KCBH tail/checksum before admitting it to the native catalog.
                try:
                    ob = OracleBlock(d, len(d), endian, layout="oracle")
                    rdba = ob.rdba
                    file_id = rdba >> 22
                    checks = dict(
                        rdba=ob.check_rdba(file_id, bno),
                        tailchk=ob.check_tailchk(),
                        checksum=ob.check_checksum(),
                        sequence=ob.seq != 0xff,
                    )
                except (ValueError, ObfIOError, struct.error) as exc:
                    rdba, file_id = 0, 0
                    checks = dict(error=str(exc))
                failed = [name for name, ok in checks.items() if ok is not True]
                if not failed:
                    self._secure_hash_buckets.append(dict(
                        block=bno, rdba=rdba, file_id=file_id,
                        tailchk_valid=True,
                        checksum_checked=bool(ob.flg & 0x04),
                        checksum_valid=(True if ob.flg & 0x04 else None),
                        checksum_status=("valid" if ob.flg & 0x04 else "not_present"),
                        block_sha256=hashlib.sha256(d).hexdigest()))
                else:
                    self._secure_hash_bucket_issues.append(dict(
                        block=bno, rdba=rdba, file_id=file_id,
                        failed_checks=failed))
                    self.unreadable.append(bno)
            if self.expected_rfile is not None and d[0] in (_BLOCK_LOB_DATA, _BLOCK_INDEX):
                if struct.unpack_from(endian+"I", d, 4)[0] != (self.expected_rfile << 22) + bno:
                    if d[0] == _BLOCK_LOB_DATA or d[20] in (_KTBBH_INDEX, 5):
                        self.unreadable.append(bno)
                    continue
            if (self.forensic and len(d) in _SECURE_SIZES and d[0] == 6 and d[20] == 5
                    and d[76:78] == bytes([32, 0])):
                # Short-rowid KDLICH, one ITL. Keep only physical references.
                lid = bytes(d[84:94])
                if any(lid):
                    self._secure_blocks.setdefault(lid, []).append(
                        (bno, hashlib.sha256(d).hexdigest()))
            if d[0] == _BLOCK_LOB_DATA:
                lob_id = int.from_bytes(
                    d[_CHUNK_ID_OFF:_CHUNK_ID_OFF + 4], "big")
                seq = struct.unpack_from(endian + "I", d, _CHUNK_SEQ_OFF)[0]
                rdba = struct.unpack_from(endian + "I", d, 4)[0]
                if self.forensic:
                    self._fingerprints[bno] = hashlib.sha256(d).digest()
                payload = b"" if self.forensic else d[_PAYLOAD_OFF:len(d) - _TAILCHK]
                self._chunks.setdefault(lob_id, []).append(
                    (seq, rdba, payload, bno))
            elif d[0] == _BLOCK_INDEX and d[20] == _KTBBH_INDEX:
                if self.forensic and d[15] & 4 and not OracleBlock(d, len(d), endian).check_checksum():
                    self.unreadable.append(bno)
                    continue
                self._index_blocks.append(d)
        self._scanned = True

    def discover_securefile_catalog(self, lob_id=None, *, _route_extents=None):
        """Discover native SecureFile segment/extent/hash-bucket metadata.

        SecureFiles do not use the BASICFILE per-LOB RDBA index format. This
        inventory starts at validated NGLOB 0x45 extent headers, checks the
        adjacent 0x3f segment-header candidate, enumerates 0x3d hash buckets
        in the metadata prefix, and correlates data ranges with 0x06 KDLICH
        pages. It reports physical evidence only; it never infers chunk order.
        """
        self._scan()
        wanted = bytes.fromhex(lob_id) if isinstance(lob_id, str) else lob_id
        if wanted is not None and (not isinstance(wanted, bytes) or len(wanted) != 10):
            raise ValueError("lob_id must be a 10-byte value or 20 hex characters")
        output = []
        for reader in [self, *self.peers.values()]:
            reader._scan()
            endian = getattr(reader.io, "endian", ">")
            if endian not in ("<", ">"):
                endian = ">"
            segments = {item["block"]: item for item in reader._secure_segment_headers}
            buckets = {item["block"]: item for item in reader._secure_hash_buckets}
            # Partition the declared ranges once per source. Blocks claimed by
            # two headers cannot establish native ownership for either extent.
            edges = {}
            for extent in reader._secure_extent_headers:
                start = extent["first_rdba"] & 0x3fffff
                counts = edges.setdefault(extent["file_id"], Counter())
                counts[start] += 1
                counts[start + extent["block_count"]] -= 1
            overlaps = {}
            for file_id, counts in edges.items():
                active = 0
                boundaries = overlaps[file_id] = []
                for number, change in sorted(counts.items()):
                    previous = active
                    active += change
                    if (previous > 1) != (active > 1):
                        boundaries.append(number)

            captured_blocks = reader.io.num_blocks()
            extent_blocks = [extent["block"] for extent in reader._secure_extent_headers]
            for index, extent in enumerate(reader._secure_extent_headers):
                file_id = extent["file_id"]
                if reader.expected_rfile is not None and file_id != reader.expected_rfile:
                    continue
                start = extent["first_rdba"] & 0x3fffff
                end = start + extent["block_count"]
                segment = segments.get(extent["block"] + 1)
                if segment is not None and segment["file_id"] != file_id:
                    segment = None
                prefix_start = extent["block"] + 2
                prefix_end = min(start, extent_blocks[index + 1]) if index + 1 < len(extent_blocks) else start
                bucket_blocks = [dict(bucket) for number, bucket in buckets.items()
                                 if prefix_start <= number < prefix_end and bucket["file_id"] == file_id]
                # Oracle SecureFile's initial extent uses two UFS buckets
                # followed by seven CFS size classes. Assign those roles only
                # when all nine validated blocks are physically contiguous
                # immediately after the segment header; otherwise retain
                # unclassified evidence and never infer a bucket ordinal.
                size_classes = (
                    (2048, 32768), (32768, 65536), (65536, 131072),
                    (131072, 262144), (262144, 524288),
                    (524288, 1048576), (1048576, 67108864),
                )
                expected_bucket_blocks = list(range(extent["block"] + 2,
                                                     extent["block"] + 11))
                canonical_bucket_layout = (
                    segment is not None
                    and [item["block"] for item in bucket_blocks] == expected_bucket_blocks
                    and all(item["file_id"] == file_id for item in bucket_blocks)
                )
                if canonical_bucket_layout:
                    for ordinal, bucket in enumerate(bucket_blocks):
                        if ordinal < 2:
                            bucket.update(role="ufs", ordinal=ordinal)
                        else:
                            minimum, maximum = size_classes[ordinal - 2]
                            bucket.update(role="cfs", ordinal=ordinal - 2,
                                          minimum_chunk_bytes=minimum,
                                          maximum_chunk_bytes=maximum)
                else:
                    for bucket in bucket_blocks:
                        bucket.update(role="unclassified")
                bucket_issues = [dict(issue) for issue in reader._secure_hash_bucket_issues
                                 if prefix_start <= issue["block"] < prefix_end]
                bucket_issues.extend(dict(block=number, rdba=bucket["rdba"],
                                          file_id=bucket["file_id"], failed_checks=["file_id"])
                                     for number, bucket in buckets.items()
                                     if prefix_start <= number < prefix_end and bucket["file_id"] != file_id)
                bucket_issues.sort(key=lambda issue: issue["block"])
                data_blocks, lob_ids, data_gaps = [], set(), []

                def gap(first, stop, reason):
                    if data_gaps and data_gaps[-1]["reason"] == reason and data_gaps[-1]["end_block"] == first:
                        data_gaps[-1]["end_block"] = stop
                    else:
                        data_gaps.append(dict(first_block=first, end_block=stop, reason=reason))

                for number in range(start, min(end, captured_blocks)):
                    if bisect_right(overlaps[file_id], number) % 2:
                        gap(number, number + 1, "overlapping_extents")
                        continue
                    try:
                        page = reader.io.read_raw(number)
                    except (OSError, ObfIOError, IndexError):
                        gap(number, number + 1, "unreadable_block")
                        continue
                    if len(page) != reader.block_size:
                        gap(number, number + 1, "short_block")
                        continue
                    if len(page) not in _SECURE_SIZES or page[0] != 0x06 or page[20] != 5 or page[76:78] != b"\x20\x00":
                        continue
                    rdba = struct.unpack_from(endian + "I", page, 4)[0]
                    if rdba != (file_id << 22) + number:
                        gap(number, number + 1, "data_address_mismatch")
                        continue
                    if page[15] & 4 and not OracleBlock(page, len(page), endian).check_checksum():
                        gap(number, number + 1, "data_checksum_mismatch")
                        continue
                    key = bytes(page[84:94])
                    if any(key):
                        lob_ids.add(key)
                        if wanted is None or key == wanted:
                            data_blocks.append(dict(block=number, rdba=rdba,
                                lob_id=key.hex(), block_sha256=hashlib.sha256(page).hexdigest()))
                if end > captured_blocks:
                    gap(max(start, captured_blocks), end, "outside_capture")
                candidate = dict(object_id=extent["object_id"], file_id=file_id,
                    mapped_file=reader.expected_rfile,
                    extent_header_block=extent["block"], extent_header_rdba=extent["rdba"],
                    segment_header=segment, hash_buckets=bucket_blocks,
                    hash_bucket_layout_status=("classified_initial_extent"
                        if canonical_bucket_layout else "incomplete_or_noncanonical"),
                    hash_bucket_issues=bucket_issues,
                    data_range=dict(first_block=start, block_count=extent["block_count"]),
                    lob_ids=sorted(value.hex() for value in lob_ids),
                    matching_data_blocks=data_blocks, data_gaps=data_gaps,
                    status=("candidate" if segment is not None and bucket_blocks
                            else "incomplete_metadata_chain"))
                if _route_extents is not None and bucket_blocks:
                    _route_extents.append(candidate)
                if wanted is None or data_blocks:
                    output.append(candidate)
        return dict(storage="SecureFile", discovery="native_nglob_catalog",
            logical_order_established=False, candidates=output,
            status=("discovered" if any(x["status"] == "candidate" for x in output)
                    else "unresolved"))

    # --------------------------------------------------------------- index
    def _index_entry(self, lob_id: int, blocks=None) -> Optional[Tuple[int, List[int]]]:
        """Return one unambiguous, bounded index entry for a LOB id.

        The RDBA vector belongs to the bytes immediately preceding the LOB id.
        Never scan past that key: doing so can consume unrelated index entries
        or block-tail bytes as chunk addresses.  All recovery modes apply the
        same structural checks; forensic mode additionally requires replicas
        of an entry to agree rather than trusting the first physical copy.
        """
        if type(lob_id) is not int or not 0 < lob_id <= 0xffffffff:
            return None
        pat = lob_id.to_bytes(4, "big")
        match = None
        source = self._index_blocks if blocks is None else blocks
        for d in source:
            if not isinstance(d, (bytes, bytearray, memoryview)):
                continue
            d = bytes(d)
            p = d.find(pat)
            while p >= 0:
                # Keep the length field, address vector, key and block tail
                # within the same physical index block.
                if p >= -_IDX_LASTLEN_REL and p + 8 <= len(d) - _TAILCHK:
                    last_len = struct.unpack_from(
                        ">H", d, p + _IDX_LASTLEN_REL)[0]
                    rdbas: List[int] = []
                    off = p + _IDX_RDBA_REL
                    terminated = False
                    while off + 4 <= p:
                        word = int.from_bytes(d[off:off + 4], "big")
                        if word == 0:
                            terminated = True
                            break
                        rdbas.append(word)
                        off += 4
                        if len(rdbas) > 4096:
                            return None
                    # An unterminated vector is ambiguous even if bytes after
                    # the key happen to contain a zero word.
                    if not terminated or len(set(rdbas)) != len(rdbas):
                        return None
                    # Zero length is reserved for an empty LOB. A non-empty
                    # address vector must have a real final payload length.
                    if rdbas:
                        if not 0 < last_len <= self.chunk_bytes:
                            return None
                    elif last_len != 0:
                        return None
                    candidate = (last_len, rdbas)
                    # Duplicate copies are acceptable only when byte-level
                    # logical ordering agrees. Never let scan order select a
                    # different LOB stream silently.
                    if match is not None and match != candidate:
                        return None
                    match = candidate
                p = d.find(pat, p + 1)
        return match

    def _secure_fragments(self, info):
        """Unordered physical observations, never infer a logical LOB order."""
        lid = bytes.fromhex(info["lob_id"])
        pieces = []
        remaining = 4 * 1024 * 1024
        for reader in [self, *self.peers.values()]:
            reader._scan()
            for bno, digest in reader._secure_blocks.get(lid, []):
                if len(pieces) >= 256:
                    info["scan_limited"] = True
                    break
                part = dict(block=bno, mapped_file=reader.expected_rfile, block_sha256=digest)
                pieces.append(part)
                try:
                    page = reader.io.read_raw(bno)
                except (OSError, ObfIOError):
                    part["gap"] = "read_error"
                    continue
                if len(page) != reader.block_size or len(page) not in _SECURE_SIZES or hashlib.sha256(page).hexdigest() != digest:
                    part["gap"] = "changed_block"
                    continue
                endian = reader.io.endian
                header = OracleBlock(page, len(page), endian)
                addr = header.rdba
                part.update(rdba=addr, file_id=addr >> 22, tail_ok=header.check_tailchk(),
                            checksum_checked=bool(header.flg & 4))
                if (not addr >> 22 or (addr & 0x3fffff) != bno or
                        struct.unpack_from(endian+"I", page, 72)[0] != addr or
                        (reader is self and addr >> 22 in self.peers)):
                    part["gap"] = "address_mismatch"
                    continue
                if header.flg & 4 and not header.check_checksum():
                    part["gap"] = "checksum"
                    continue
                if page[100] not in (0, 16) or any(page[101:124]):
                    part["gap"] = "unsupported_flags_or_hash"
                    continue
                used = struct.unpack_from(endian+"H", page, 124)[0]
                if not 0 < used <= len(page)-132 or any(page[126:128]):
                    part["gap"] = "invalid_high_water_mark"
                    continue
                payload = page[128:128+used]
                part.update(offset_in_block=128, block_size=len(page), length=used, stored_hex=payload.hex(),
                            stored_sha256=hashlib.sha256(payload).hexdigest())
                part["storage_flag"] = page[100]
                codec = _wrapper(payload)
                if codec and len(payload) > 1:
                    part["codec"] = codec
                    dec = zlib.decompressobj(31 if codec == "gzip" else 15)
                    try:
                        plain = dec.decompress(payload, remaining+1)
                    except zlib.error:
                        part["inflate"] = "invalid"
                        continue
                    if len(plain) > remaining:
                        part["inflate"] = "limit"
                    elif dec.eof and not dec.unused_data:
                        part.update(inflate="candidate", inflated_hex=plain.hex(),
                                    inflated_length=len(plain), inflated_sha256=hashlib.sha256(plain).hexdigest())
                        remaining -= len(plain)
                    else:
                        part["inflate"] = "trailing" if dec.eof else "incomplete"
        if not info.get("scan_limited"):
            self._pair_streams(info, pieces, remaining)
            held = sum(len(x["hex"]) // 2 for k in ("stream_candidates", "replica_candidates")
                       for x in info.get(k, []))
            held += sum(m["length"] for p in pieces for m in p.get("members", []))
            self._split_members(info, pieces, remaining - held)
        info.update(pieces=pieces, ordered=False)
        # Attach automatically discovered NGLOB metadata to the locator
        # report. Address matches remain untrusted until digest verification.
        route_extents = []
        try:
            info["native_catalog"] = self.discover_securefile_catalog(
                info.get("lob_id"), _route_extents=route_extents)
        except (ValueError, OSError, ObfIOError):
            route_extents.clear()
            info["native_catalog"] = dict(status="unresolved",
                                          discovery="native_nglob_catalog",
                                          logical_order_established=False,
                                          candidates=[])
        if any("stored_hex" in p for p in pieces):
            from recovery.securefile_routes import discover
            # A root extent can be metadata-only; its leaves can live in a
            # different file. Keep the public locator filter unchanged.
            matches = info["native_catalog"]["candidates"]
            objects = {c["object_id"] for c in matches}
            roots = [c for c in route_extents if not c["matching_data_blocks"]
                     and c["object_id"] in objects]
            info["bucket_word_evidence"] = discover(
                matches + roots, {self.expected_rfile: self, **self.peers}, pieces)
            info.pop("error", None)
            info["status"] = "physical_candidates"
        return info

    @staticmethod
    def _pair_streams(info, pieces, remaining):
        """Search short permutations without treating physical order as logical order."""
        blocks = {p["rdba"]: bytes.fromhex(p["stored_hex"]) for p in pieces
                  if "stored_hex" in p}
        matches = []
        trials = 0
        work = 32 << 20
        held = 0

        def extend(path, packed):
            nonlocal trials, work, held
            for addr, payload in blocks.items():
                if addr in path:
                    continue
                trials += 1
                if trials > 1024 or work <= 0:
                    raise OverflowError
                dec = zlib.decompressobj(47)
                try:
                    data = dec.decompress(packed + payload, min(work, remaining)+1)
                except zlib.error:
                    # Charge a conservative bound on failed expansion.
                    work -= min(remaining+1, 1032*(len(packed)+len(payload)))
                    continue
                work -= len(data)
                if len(data) > remaining or work < 0:
                    raise OverflowError
                route = path + (addr,)
                if not dec.eof:
                    if len(route) < 4:
                        extend(route, packed+payload)
                elif data and not dec.unused_data:
                    held += len(data)
                    if held > 8 << 20:
                        raise OverflowError
                    matches.append((route, data))

        try:
            for part in pieces:
                if "stored_hex" not in part:
                    continue
                addr = part["rdba"]
                payload = blocks[addr]
                if part.get("inflate") == "incomplete" or (len(payload) == 1 and _wrapper(payload)):
                    extend((addr,), payload)
        except OverflowError:
            info["pair_scan_limited"] = True
            matches.clear()  # untested alternatives can invalidate uniqueness

        from collections import Counter
        claims = Counter(a for path, _ in matches for a in path)
        ambiguous = set()
        for path, data in matches:
            if any(claims[a] > 1 for a in path):
                ambiguous.add(path[0])
                continue
            if len(data) > remaining:
                info["pair_scan_limited"] = True
                continue
            remaining -= len(data)
            info.setdefault("stream_candidates", []).append(dict(
                rdbas=list(path), codec=_wrapper(blocks[path[0]]), length=len(data),
                hex=data.hex(), sha256=hashlib.sha256(data).hexdigest()))
        if ambiguous:
            info["ambiguous_heads"] = sorted(ambiguous)
            for head in sorted(ambiguous):
                options = [(path, data) for path, data in matches if path[0] == head]
                if len(options) < 2 or any(data != options[0][1] for _, data in options):
                    continue
                data = options[0][1]
                if len(data) <= remaining:
                    remaining -= len(data)
                    info.setdefault("replica_candidates", []).append(dict(
                        paths=[list(path) for path, _ in options], hex=data.hex(),
                        sha256=hashlib.sha256(data).hexdigest()))

        # Independent checksum-terminated members, including those after damage.
        # Never concatenate separated members or count a block twice.
        budget = 16 << 20
        attempts = 0
        for part in pieces:
            if "stored_hex" not in part or part.get("inflate") == "candidate":
                continue
            addr = part["rdba"]
            if addr in claims:
                continue
            buf = blocks[addr]
            pos = 0
            while pos+2 <= len(buf):
                codec = _wrapper(buf[pos:pos+2])
                if not codec:
                    pos += 1
                    continue
                attempts += 1
                if attempts > 512 or budget <= 0 or not remaining:
                    info["member_scan_limited"] = True
                    return
                dec = zlib.decompressobj(47)
                cap = min(remaining, budget)
                try:
                    plain = dec.decompress(buf[pos:], cap+1)
                except zlib.error:
                    budget -= min(cap+1, 1032*(len(buf)-pos))
                    pos += 1
                    continue
                budget -= len(plain)
                if len(plain) > cap:
                    info["member_scan_limited"] = True
                    return
                if not dec.eof:
                    pos += 1
                    continue
                end = len(buf)-len(dec.unused_data)
                part.setdefault("members", []).append(dict(
                    offset_in_block=128+pos, stored_length=end-pos, codec=codec,
                    length=len(plain), hex=plain.hex(), sha256=hashlib.sha256(plain).hexdigest()))
                remaining -= len(plain)
                pos = end

    @staticmethod
    def _split_members(info, pieces, remaining):
        """Find wrapped streams starting/ending inside physical payloads.

        Keep alternative paths as witnesses only. No concatenation order is
        trusted until exact_mine verifies the requested logical digest.
        """
        blocks = {p["rdba"]: bytes.fromhex(p["stored_hex"]) for p in pieces
                  if "stored_hex" in p}
        work, trials = 32 << 20, 2048
        found = {}

        def feed(dec, buf):
            nonlocal work, trials
            cap = min(work, remaining)
            if trials <= 0 or cap <= 0:
                raise OverflowError
            trials -= 1
            try:
                plain = dec.decompress(buf, cap + 1)
            except zlib.error:
                work -= min(cap, 1032 * len(buf))
                return None
            work -= len(plain)
            if len(plain) > cap:
                info["split_scan_limited"] = True
                return None
            return plain

        def follow(dec, route, output, codec):
            nonlocal remaining
            for addr, buf in blocks.items():
                if any(a == addr for a, _, _ in route):
                    continue
                branch = dec.copy()
                chunk = feed(branch, buf)
                if chunk is None:
                    continue
                used = len(buf) - len(branch.unused_data)
                path = route + ((addr, 128, used),)
                if not branch.eof:
                    if len(path) < 4:
                        follow(branch, path, output + (chunk,), codec)
                    else:
                        info["split_scan_limited"] = True
                    continue
                if route[0][1] == 128 and not branch.unused_data:
                    continue  # handled by whole-block pairing
                if sum(map(len, output)) + len(chunk) > remaining:
                    info["split_scan_limited"] = True
                    continue
                data = b"".join(output + (chunk,))
                if not data:
                    continue
                if data not in found:
                    found[data] = dict(codec=codec, length=len(data), hex=data.hex(),
                                       sha256=hashlib.sha256(data).hexdigest(), paths=[])
                    remaining -= len(data)
                found[data]["paths"].append([
                    dict(rdba=a, offset_in_block=off, stored_length=n)
                    for a, off, n in path])

        if len(blocks) < 2:
            return
        try:
            for addr, buf in blocks.items():
                for pos in range(len(buf)):
                    codec = _wrapper(buf[pos:pos+2])
                    if not codec:
                        continue
                    dec = zlib.decompressobj(47)
                    plain = feed(dec, buf[pos:])
                    if plain is not None and not dec.eof:
                        follow(dec, ((addr, 128+pos, len(buf)-pos),), (plain,), codec)
        except OverflowError:
            info["split_scan_limited"] = True
        if found:
            info["split_member_candidates"] = list(found.values())

    def _mine_pool(self, lob_id, routes=None):
        """Build content candidates for one locator. No ordering by block number."""
        evidence = self._secure_fragments(dict(lob_id=lob_id))
        pool = {}
        tails = {}
        def add(encoded, kind, addresses, offset=None):
            data = bytes.fromhex(encoded)
            if data and data not in pool:
                pool[data] = dict(kind=kind, rdbas=addresses, offset_in_block=offset,
                                  length=len(data), tail_ok=all(tails[a] for a in addresses))

        for part in evidence["pieces"]:
            if "stored_hex" not in part:
                continue
            addr = part["rdba"]
            tails[addr] = part["tail_ok"]
            add(part["stored_hex"], "stored", [addr], 128)
            if "inflated_hex" in part:
                add(part["inflated_hex"], "inflated", [addr], 128)
            for member in part.get("members", []):
                add(member["hex"], "member", [addr], member["offset_in_block"])
        for stream in evidence.get("stream_candidates", []):
            add(stream["hex"], "stream", stream["rdbas"])
        for replica in evidence.get("replica_candidates", []):
            add(replica["hex"], "replica", replica["paths"][0])
        for item in evidence.get("split_member_candidates", []):
            data = bytes.fromhex(item["hex"])
            if data not in pool:
                path = item["paths"][0]
                add(item["hex"], "split_member", [p["rdba"] for p in path])
                pool[data]["ranges"] = path
        graph = evidence.get("bucket_word_evidence")
        if graph and routes is not None:
            from recovery.securefile_routes import candidates
            for value, source in candidates(graph, evidence["pieces"]):
                routes.setdefault((len(value), hashlib.sha256(value).hexdigest()), (value, source))
        return pool, bool(graph and graph["limited"]) or any(evidence.get(k) for k in
                         ("scan_limited","member_scan_limited","pair_scan_limited","split_scan_limited"))

    def _mapped_secure(self, spec, lob_id=None):
        """Follow an independently supplied index, never infer ordering from RDBA."""
        if not isinstance(spec, dict):
            raise ValueError("invalid mapping")
        enabled = spec.get("mine_missing", False)
        if type(enabled) is not bool:
            raise ValueError("invalid mining flag")
        repair = spec.get("mine_repair", False)
        if type(repair) is not bool or (repair and not enabled):
            raise ValueError("mine_repair requires mine_missing")
        if enabled and set(spec) - {"mine_repair"} == {"length", "sha256", "mine_missing"}:
            edge = dict(node="whole", length=spec["length"], sha256=spec["sha256"])
            spec = dict(spec, root="root", nodes={"root":dict(children=[edge])})
        nodes = spec["nodes"]
        size = spec["length"]
        if type(size) is not int or not 0 < size <= 16*1024*1024 or not isinstance(nodes, dict):
            raise ValueError("invalid logical size or nodes")
        def valid_digest(value):
            return (isinstance(value, str) and len(value) == 64
                    and all(c in "0123456789abcdef" for c in value))
        if not valid_digest(spec["sha256"]):
            raise ValueError("invalid whole digest")
        output = bytearray()
        active, cache = set(), {}
        trace = []
        visits = 0
        alias_trials = 64
        # A matching catalog digest nominates physical copies. Their decoded
        # bytes must still pass both the edge and whole-object checks.
        by_hash = {}
        for name, leaf in nodes.items():
            if isinstance(leaf, dict) and "children" not in leaf and valid_digest(leaf.get("sha256")):
                by_hash.setdefault(leaf["sha256"], []).append(name)

        pool = None
        routes = {}
        missing_claims = {}
        trials, work = 4096, 64 << 20
        limited = False

        outer_budget = 8192
        mixed_budget = 8192
        interleaved_budget = [16384]
        multi_budget = [16384]
        join_budget = 16 << 20
        def exact_mine(length, digest):
            nonlocal join_budget,multi_budget,mixed_budget,outer_budget
            nonlocal pool, trials, work, limited
            if not enabled or not valid_digest(digest):
                return None
            if pool is None:
                pool, limited = self._mine_pool(lob_id, routes)
            if (length, digest) in routes:
                data, source = routes[length, digest]
                return data, dict(mined_sources=[source], sha256=digest, tail_ok=source["tail_ok"])
            # Lost internal nodes can separate two intact subtrees. Their
            # physical order is unknown. Require an exact logical digest.
            by_size = {}
            for (size,_),entry in routes.items():
                if 0 < size < length:
                    by_size.setdefault(size,[]).append(entry)
            for size,left in by_size.items():
                right = by_size.get(length-size,())
                if not right:
                    continue
                for a,first in left:
                    for b,second in right:
                        if join_budget < length:
                            limited = True
                            break
                        join_budget -= max(length,4096)
                        if hashlib.sha256(a+b).hexdigest()==digest:
                            return a+b,dict(mined_sources=[first,second],sha256=digest,
                                            tail_ok=first["tail_ok"] and second["tail_ok"])
                    if join_budget < length:
                        break
                if join_budget < length:
                    break
            # Search longer chains independently of the two-route budget.
            # Match the final subtree by remaining size and bound all visits.
            def assemble(left,depth,path,budget,orphans=None):
                nonlocal limited
                groups = orphans if orphans and depth%2==0 else by_size
                choices = groups.get(left,()) if depth==1 else (
                    entry for group in groups.values() for entry in group)
                for entry in choices:
                    cost = max(1,(length+4095)//4096) if depth==1 else 1
                    if budget[0] < cost:
                        budget[0] = 0
                        limited = True
                        return None
                    budget[0] -= cost
                    size = len(entry[0])
                    if depth>1:
                        if size>=left:
                            continue
                        match = assemble(left-size,depth-1,path+[entry],budget,orphans)
                        if match:
                            return match
                    else:
                        parts = path+[entry]
                        data = b"".join(v for v,_ in parts)
                        if hashlib.sha256(data).hexdigest()==digest:
                            return data,dict(mined_sources=[s for _,s in parts],sha256=digest,
                                             tail_ok=all(s["tail_ok"] for _,s in parts))
            if by_size:
                for depth in range(3,7):
                    if depth*min(by_size)<=length<=depth*max(by_size):
                        match = assemble(length,depth,[],multi_budget)
                        if match:
                            return match
            from itertools import product
            # A detached leaf may have lost its parent entirely. Keep this
            # search separate so it cannot exhaust the subtree-only budget.
            if by_size and mixed_budget:
                isolated = {}
                for data,source in pool.items():
                    if len(data)<length:
                        isolated.setdefault(len(data),[]).append((data,source))
                for left_size,leaf_size in product(by_size,isolated):
                    mixed_budget -= 1
                    if mixed_budget<=0:
                        break
                    right = by_size.get(length-left_size-leaf_size)
                    if not right:
                        continue
                    for parts in product(by_size[left_size],isolated[leaf_size],right):
                        mixed_budget -= max(1,(length+4095)//4096)
                        if mixed_budget<0:
                            break
                        data = b"".join(v for v,_ in parts)
                        if hashlib.sha256(data).hexdigest()==digest:
                            return data,dict(mined_sources=[s for _,s in parts],sha256=digest,
                                             tail_ok=all(s["tail_ok"] for _,s in parts))
                if mixed_budget<=0:
                    limited = True
                    mixed_budget = 0
            # First or last leaf pointers may have vanished with the parent.
            # Use remaining length to select the second branch, never order
            # by the source file number. The digest covers both boundaries.
            if by_size and outer_budget:
                boundary = [(b"",None)]+[(v,s) for v,s in pool.items() if len(v)<length]
                for head,tail in product(boundary,repeat=2):
                    if not head[0] and not tail[0]:
                        continue
                    span = length-len(head[0])-len(tail[0])
                    for size,left in by_size.items():
                        outer_budget -= 1
                        if outer_budget<=0:
                            break
                        right = by_size.get(span-size)
                        if not right:
                            continue
                        for a,b in product(left,right):
                            outer_budget -= max(1,(length+4095)//4096)
                            if outer_budget<0:
                                break
                            parts = (head,a,b,tail)
                            data = b"".join(v for v,_ in parts)
                            if hashlib.sha256(data).hexdigest()==digest:
                                sources = [s for _,s in parts if s is not None]
                                return data,dict(mined_sources=sources,sha256=digest,
                                                 tail_ok=all(s["tail_ok"] for s in sources))
                    if outer_budget<=0:
                        limited = True
                        outer_budget = 0
                        break
            # Alternate intact branches with detached leaves. Only the
            # whole logical digest can confirm a proposed ordering.
            if by_size and pool and interleaved_budget[0]:
                orphans = {}
                for v,s in pool.items():
                    if len(v)<length:
                        orphans.setdefault(len(v),[]).append((v,s))
                if orphans:
                    for branches in range(3,6):
                        low = branches*min(by_size)+(branches-1)*min(orphans)
                        high = branches*max(by_size)+(branches-1)*max(orphans)
                        if low<=length<=high:
                            match = assemble(length,2*branches-1,[],interleaved_budget,orphans)
                            if match:
                                return match
            options = [p for p in pool if len(p) <= length]
            if not options:
                return None
            shortest, longest = min(map(len, options)), max(map(len, options))
            # Reuse is allowed for deduplicated LOBs. Only the trusted logical
            # digest can authorize it; source paths are witnesses, not an index.
            for depth in range(1, 7):
                if not shortest*depth <= length <= longest*depth:
                    continue
                for parts in product(options, repeat=depth):
                    if not trials:
                        limited = True
                        return None
                    trials -= 1
                    if sum(map(len, parts)) != length:
                        continue
                    if work < length:
                        limited = True
                        return None
                    work -= length
                    data = b"".join(parts)
                    if hashlib.sha256(data).hexdigest() == digest:
                        sources = [pool[p] for p in parts]
                        return data, dict(mined_sources=sources, sha256=digest,
                                          tail_ok=all(s["tail_ok"] for s in sources))
            if length >= 7*shortest:
                limited = True
            return None

        # Separate locator-wide limits keep the original exact search intact.
        repair_trials, repair_bytes = 8192, 64 << 20
        block_digest_trials = 8192

        def repair_extent_header(data, addr, endian, expected, *, search=True):
            nonlocal block_digest_trials
            page = bytearray(data)
            fields = ((0, b"\x06", "block_type"), (20, b"\x05", "segment_type"),
                      (76, b"\x20\x00", "chunk_signature"),
                      (4, struct.pack(endian+"I", addr), "rdba"),
                      (72, struct.pack(endian+"I", addr), "mirrored_rdba"))
            changed = []
            for offset, value, name in fields:
                if page[offset:offset+len(value)] != value:
                    page[offset:offset+len(value)] = value
                    changed.append(name)
            if changed and hashlib.sha256(page).hexdigest() == expected:
                return bytes(page), changed
            if not search:
                return None
            # Bound the full-page hashing work across all extents of the locator.
            # The original full-block digest authorizes the exact used length.
            old = struct.unpack_from(endian+"H", page, 124)[0]
            for used in range(1, len(page)-131):
                if used == old:
                    continue
                if not block_digest_trials:
                    raise ValueError("mapped block header search limit")
                block_digest_trials -= 1
                struct.pack_into(endian+"H", page, 124, used)
                if hashlib.sha256(page).hexdigest() == expected:
                    return bytes(page), [*changed, "high_water_mark"]
            raise ValueError("no digest match for mapped block header")

        def candidates(length):
            nonlocal limited
            from itertools import permutations, combinations
            stored = [p for p in pool if pool[p]["kind"] == "stored"]
            if len(stored) > 32:
                limited = True
                stored = stored[:32]
            full = [p for p in stored if len(p) == length]
            for p in stored:
                count, rem = divmod(length, len(p))
                if not rem and count > 1:
                    yield p*count, [p], dict(method="repeat", count=count)
            for a,b in permutations(stored, 2):
                overlap = len(a)+len(b)-length
                if 0 < overlap < min(len(a),len(b)) and a[-overlap:] == b[:overlap]:
                    yield a+b[overlap:], [a,b], dict(method="overlap", shared=overlap)
            for a,b,c in combinations(full, 3):
                x,y,z = (int.from_bytes(p,"little") for p in (a,b,c))
                voted = (x & y) | (x & z) | (y & z)
                yield voted.to_bytes(length,"little"), [a,b,c], dict(method="bit_vote")
            for a,b in combinations(full, 2):
                runs = []
                for pos,(x,y) in enumerate(zip(a,b)):
                    if x != y:
                        if runs and runs[-1][1] == pos:
                            runs[-1][1] += 1
                        else:
                            runs.append([pos,pos+1])
                            if len(runs) > 8:
                                limited = True
                                break
                else:
                    for mask in range(1,(1 << len(runs))-1):
                        data = bytearray(a)
                        spans = []
                        for bit,(lo,hi) in enumerate(runs):
                            if mask & (1 << bit):
                                data[lo:hi] = b[lo:hi]
                                spans.append([lo,hi])
                        yield bytes(data), [a,b], dict(method="runs", from_second=spans)
            for p in stored:
                # No wrapper or checksum here. Require a complete standalone
                # raw stream and authenticate the decoded bytes below.
                try:
                    dec = zlib.decompressobj(-15)
                    data = dec.decompress(p,length+1)
                except zlib.error:
                    data = b""
                if data and dec.eof and not dec.unused_data and len(data) == length:
                    yield data, [p], dict(method="deflate")
                else:
                    yield None, [], None
            for p in stored:
                for start in range(len(p)-length+1):
                    yield p[start:start+length], [p], dict(method="slice", start=start)

            # Keep the existing candidates first. Charge failed inflations
            # against the same locator-wide budget as successful attempts.
            def raw_stream(blob, members):
                output = bytearray()
                try:
                    for _ in range(members):
                        dec = zlib.decompressobj(-15)
                        part = dec.decompress(blob, length-len(output)+1)
                        if not part or not dec.eof or len(output)+len(part) > length:
                            return None
                        output.extend(part)
                        blob = dec.unused_data
                except zlib.error:
                    return None
                if not blob and len(output) == length:
                    return bytes(output)
                return None

            for p in stored:
                if (len(p) > 2 and p[0] & 15 == 8 and p[0] >> 4 <= 7
                        and not p[1] & 32 and int.from_bytes(p[:2], "big") % 31 == 0):
                    yield raw_stream(p[2:], 1), [p], dict(method="lost_adler")
                yield raw_stream(p, 2), [p], dict(method="raw_members", count=2)
            for p in full:
                for cut in range(512, length, 512):
                    yield p[cut:]+p[:cut], [p], dict(method="sector_rotate", cut=cut)
            for a, b in permutations(stored, 2):
                gap = length-len(a)-len(b)
                if 0 < gap <= 8192:
                    yield a+bytes(gap)+b, [a,b], dict(method="zero_gap", size=gap)
                yield raw_stream(a+b, 1), [a,b], dict(method="split_deflate")
            # A single inserted span can shift all subsequent bytes.
            for p in stored:
                excess = len(p)-length
                if excess > 0:
                    for cut in range(1, length):
                        yield (p[:cut]+p[cut+excess:], [p],
                               dict(method="remove_insert", start=cut, size=excess))
            # Complementary tears may meet inside one continuous mismatch
            # run, where the whole-run selector above has no split point.
            for a, b in permutations(full, 2):
                for cut in range(1, length):
                    yield a[:cut]+b[cut:], [a,b], dict(method="torn_join", cut=cut)

            # Try inexpensive layout corrections before per-byte searches.
            # Keep the previous search order and shared limits. The caller
            # authenticates every result, including streams missing checksums.
            for p in stored:
                if p.startswith(b"\x1f\x8b\x08\x00") and len(p) > 10:
                    yield raw_stream(p[10:], 1), [p], dict(method="gzip_no_footer")
                if len(p) > 4:
                    plain = raw_stream(p[:-4], 1)
                    if plain is not None and zlib.adler32(plain) != int.from_bytes(p[-4:], "big"):
                        plain = None
                    yield plain, [p], dict(method="zlib_no_header")
            for p in full:
                end = length & ~1
                swapped = bytearray(p)
                swapped[:end:2], swapped[1:end:2] = p[1:end:2], p[:end:2]
                yield bytes(swapped), [p], dict(method="word_swap", width=2)

                # Complete sectors only. Retain an unaligned final suffix.
                count = length // 512
                sectors = [p[i*512:(i+1)*512] for i in range(count)]
                suffix = p[count*512:]
                if count >= 3:
                    mid = (count+1)//2
                    merged = b"".join(sectors[i//2 + (i%2)*mid] for i in range(count))
                    yield merged+suffix, [p], dict(method="stripe_merge", width=512, lanes=2)
                for i,j in combinations(range(count), 2):
                    if sectors[i] == sectors[j]:
                        continue
                    parts = sectors.copy()
                    parts[i], parts[j] = parts[j], parts[i]
                    yield b"".join(parts)+suffix, [p], dict(method="sector_swap", sectors=[i,j])

            for p in stored:
                gap = length-len(p)
                if 0 < gap <= 8192:
                    for cut in range(len(p)+1):
                        if cut and p[cut-1] == 0:  # same output as preceding cut
                            continue
                        yield p[:cut]+bytes(gap)+p[cut:], [p], dict(
                            method="zero_hole", start=cut, size=gap)
            for p in full:
                changed = bytearray(p)
                for pos in range(length):
                    for bit in range(8):
                        changed[pos] = p[pos] ^ (1 << bit)
                        yield bytes(changed), [p], dict(method="single_bit", offset=pos, bit=bit)
                    changed[pos] = p[pos]

        def mine(length, digest):
            nonlocal repair_trials, repair_bytes, limited
            match = exact_mine(length, digest)
            if match or not repair or not valid_digest(digest) or not pool:
                return match
            search = candidates(length)
            while repair_trials and repair_bytes >= length:
                attempt = next(search, None)
                if attempt is None:
                    return None
                repair_trials -= 1
                repair_bytes -= length
                data, parts, detail = attempt
                if data is not None and hashlib.sha256(data).hexdigest() == digest:
                    sources = [pool[p] for p in parts]
                    return data, dict(mined_sources=sources, repair=detail, sha256=digest,
                                      tail_ok=all(s["tail_ok"] for s in sources))
            limited = True
            return None

        def find_alias(digest, span, exclude=None):
            nonlocal alias_trials, visits, limited
            for alias in by_hash.get(digest, []):
                visits += 1
                if visits > 4096:
                    raise ValueError("index traversal limit")
                if alias == exclude or nodes[alias].get("length", span) != span:
                    continue
                if alias not in cache:
                    if not alias_trials:
                        limited = True
                        continue
                    alias_trials -= 1
                try:
                    data, detail, _ = load_leaf(alias, nodes[alias], span, recover=False)
                except (KeyError, TypeError, ValueError):
                    continue
                if data is not None and len(data) == span:
                    return alias, data, detail
            return None

        def load_leaf(key, node, bound, *, recover=True):
            if not valid_digest(node["sha256"]):
                raise ValueError("invalid chunk digest")
            declared = node.get("length", bound)
            if "length" in node and (type(declared) is not int or not 0 < declared <= size):
                raise ValueError("invalid chunk length")
            if key not in cache and "zero" in node:
                if (node["zero"] is not True or not declared
                        or set(node) - {"zero", "length", "sha256"}):
                    raise ValueError("invalid zero extent")
                payload = bytes(declared)
                if hashlib.sha256(payload).hexdigest() != node["sha256"]:
                    raise ValueError("zero extent digest mismatch")
                cache[key] = payload, dict(zero=True, sha256=node["sha256"], tail_ok=True)
            if key not in cache:
                replicas = node.get("replicas", [])
                if not isinstance(replicas, list) or len(replicas) > 8:
                    raise ValueError("invalid replica list")
                primary = node.get("blocks")
                if primary is None and not replicas and not (recover and declared):
                    raise ValueError("no chunk blocks or replicas")
                failures = []
                for copy, replica in enumerate([primary, *replicas]):
                    if not copy and primary is None:
                        failures.append("primary extent map unavailable")
                        continue
                    try:
                        encoding = node
                        blocks = replica
                        if copy and isinstance(replica, dict):
                            if (set(replica) - {"codec", "blocks", "dictionary_hex", "members",
                                                "decoded_offset", "decoded_length", "packed_overlap",
                                                "packed_mode", "stripe_bytes"}
                                    or "codec" not in replica or "blocks" not in replica):
                                raise ValueError("invalid replica encoding")
                            encoding = dict(replica, sha256=node["sha256"])
                            blocks = replica["blocks"]
                        payload, sources = decode(encoding, blocks, declared or size-len(output))
                    except (KeyError, TypeError, ValueError, OSError, ObfIOError, zlib.error) as exc:
                        failures.append(str(exc))
                        continue
                    if declared and len(payload) != declared:
                        raise ValueError("chunk length conflict")
                    cache[key] = payload, dict(sources=sources, selected_copy=copy,
                                               tail_ok=all(s["tail_ok"] for s in sources),
                                               sha256=node["sha256"], failures=failures)
                    break
                else:
                    if not declared:
                        raise ValueError(failures[0])
                    match = None
                    if recover:
                        alias = find_alias(node["sha256"], declared, key)
                        if alias:
                            match = alias[1], dict(alias[2], catalog_alias=alias[0])
                        else:
                            match = mine(declared, node["sha256"])
                    if match:
                        match[1]["failures"] = failures
                        cache[key] = match
                    else:
                        gap = dict(gap=failures[0], failures=failures)
                        if not recover:
                            return None, gap, declared
                        cache[key] = None, gap
            payload, detail = cache[key]
            return payload, detail, declared

        def visit(key, bound=None):
            nonlocal visits
            visits += 1
            if (not isinstance(key, str) or key in active or visits > 4096
                    or len(active) >= 32 or key not in nodes):
                raise ValueError("invalid index traversal")
            node = nodes[key]
            if not isinstance(node, dict):
                raise ValueError("invalid index node")
            if "children" in node:
                if set(node) - {"children","relative"} or not isinstance(node["children"], list) or not node["children"]:
                    raise ValueError("invalid child list")
                active.add(key)
                base = len(output)
                relative = node.get("relative", False)
                if type(relative) is not bool:
                    raise ValueError("invalid index origin")
                children = []
                # Each repetition is a separate bounded reference to the same
                # verified chunk/subtree. Offsets advance by the logical span.
                for edge in node["children"]:
                    count = edge.get("repeat", 1) if isinstance(edge, dict) else 1
                    if type(count) is not int or not 1 <= count <= 4096-len(children):
                        raise ValueError("invalid repetition count")
                    if not isinstance(edge, dict):
                        children.append(edge)
                        continue
                    infer_span = ("length" not in edge and count == 1
                                  and "offset" in edge and valid_digest(edge.get("sha256")))
                    if not infer_span and (type(edge.get("length")) is not int or edge["length"] <= 0):
                        raise ValueError("invalid edge length")
                    if type(edge.get("offset", 0)) is not int or edge.get("offset", 0) < 0:
                        raise ValueError("invalid edge offset")
                    for i in range(count):
                        child = edge.copy()
                        if "offset" in edge:
                            child["offset"] += (base if relative else 0) + i*edge.get("length", 0)
                        children.append(child)
                # Only absolute, explicitly positioned siblings can be reordered.
                positioned = all(isinstance(c, dict) and type(c.get("offset")) is int
                                 for c in children)
                if positioned:
                    children = sorted(children, key=lambda c: c["offset"])
                end = base + bound if bound is not None else size if key == spec["root"] else None
                for index, child in enumerate(children):
                    if (isinstance(child, dict) and "offset" in child
                            and len(output) < child["offset"] <= (end if end is not None else size)):
                        hole = child["offset"] - len(output)
                        trace.append(dict(node=key, offset=len(output), length=hole,
                                          gap="unmapped_index_range"))
                        output.extend(bytes(hole))
                    if not isinstance(child, dict):
                        # The next positioned sibling can bound a sequential
                        # child even when its own extent or length is damaged.
                        successor = children[index+1] if index+1 < len(children) else None
                        boundary = (successor.get("offset") if isinstance(successor, dict)
                                    else end if index+1 == len(children) else None)
                        if boundary is not None and len(output) < boundary <= (end or size):
                            span = boundary-len(output)
                            if isinstance(child, str) and child not in nodes:
                                visits += 1
                                if visits > 4096:
                                    raise ValueError("index traversal limit")
                                trace.append(dict(node=child, parent=key, offset=len(output),
                                                  length=span, gap="missing_index_subtree"))
                                output.extend(bytes(span))
                            else:
                                visit(child, span)
                        else:
                            visit(child)
                        continue
                    # A bounded edge can describe an unavailable subtree.
                    target = child.get("node")
                    span = child.get("length")
                    begin = len(output)
                    if span is None:
                        successor = children[index+1] if index+1 < len(children) else None
                        next_offset = (successor.get("offset") if isinstance(successor, dict)
                                       else end if index+1 == len(children) else None)
                        if next_offset is not None and (end is None or next_offset <= end):
                            span = next_offset - begin
                    if (not isinstance(target, str) or type(span) is not int
                            or span <= 0 or begin + span > (end if end is not None else size)
                            or type(child.get("offset", begin)) is not int
                            or child.get("offset", begin) != begin):
                        raise ValueError("invalid subtree extent")
                    if target not in nodes and valid_digest(child.get("sha256")):
                        # Duplicate catalog entries can describe different
                        # physical copies of the same authenticated bytes.
                        alias = find_alias(child["sha256"], span)
                        if alias:
                            target = alias[0]
                    if target not in nodes:
                        visits += 1
                        if visits > 4096:
                            raise ValueError("index traversal limit")
                        if enabled:
                            claim = (span, child.get("sha256"))
                            if missing_claims.setdefault(target, claim) != claim:
                                raise ValueError("conflicting missing node references")
                        match = cache.get(target)
                        match = match or mine(span, child.get("sha256"))
                        if match:
                            cache[target] = match
                            output.extend(match[0])
                            trace.append(dict(node=target, parent=key, offset=begin,
                                              length=span, **match[1]))
                        else:
                            trace.append(dict(node=target, parent=key, offset=begin,
                                              length=span, gap="missing_index_subtree"))
                            output.extend(bytes(span))
                    else:
                        first_piece = len(trace)
                        expected = child.get("sha256")
                        if "sha256" in child and not valid_digest(expected):
                            raise ValueError("invalid subtree digest")
                        ancestors = active.copy()
                        traversal_error = None
                        try:
                            visit(target, span)
                            if len(output) != begin + span:
                                raise ValueError("subtree extent mismatch")
                        except (ValueError, KeyError, TypeError) as exc:
                            if expected is None or visits > 4096:
                                raise
                            active.intersection_update(ancestors)
                            traversal_error = str(exc)
                            for part in trace[first_piece:]:
                                if part.get("gap") and cache.get(part["node"], (None,))[0] is None:
                                    cache.pop(part["node"], None)
                            del output[begin:]
                            del trace[first_piece:]
                        if traversal_error is None and target != child["node"]:
                            trace[-1]["substitute_for"] = child["node"]
                        if expected is not None:
                            child_gaps = [p for p in trace[first_piece:] if "gap" in p]
                            edge_matches = (traversal_error is None
                                            and all(p["gap"] == "unmapped_index_range"
                                                    and not p.get("zero_conflicts_with_edge")
                                                    for p in child_gaps)
                                            and hashlib.sha256(output[begin:]).hexdigest() == expected)
                            if edge_matches:
                                for part in child_gaps:
                                    part.pop("gap")
                                    part.update(zero=True, verified_by="edge_sha256")
                            else:
                                alias = find_alias(expected, span, target)
                                match = ((alias[1], dict(alias[2], catalog_alias=alias[0]))
                                         if alias else mine(span, expected))
                                if match is None:
                                    if child_gaps:
                                        for part in child_gaps:
                                            if part["gap"] == "unmapped_index_range":
                                                part["zero_conflicts_with_edge"] = True
                                        continue
                                    gap = dict(node=target, parent=key, offset=begin, length=span,
                                               gap="subtree_digest_mismatch")
                                    if traversal_error is not None:
                                        gap.update(gap="invalid_index_subtree", error=traversal_error)
                                    output[begin:] = bytes(span)
                                    trace[first_piece:] = [gap]
                                    continue
                                output[begin:] = match[0]
                                trace[first_piece:] = [dict(
                                    node=target, parent=key, offset=begin, length=span,
                                    **({"catalog_subtree": True} if alias else {"mined_subtree": True}),
                                    **match[1])]
                # Only explicitly positioned children establish a sparse
                # range. Sequential short lists remain ambiguous.
                if positioned and end is not None and len(output) < end:
                    trace.append(dict(node=key, offset=len(output), length=end-len(output),
                                      gap="unmapped_index_range"))
                    output.extend(bytes(end-len(output)))
                active.remove(key)
                return
            payload, detail, declared = load_leaf(key, node, bound)
            if payload is None and not declared:
                raise ValueError("unknown missing chunk size")
            if declared and payload is not None and len(payload) != declared:
                raise ValueError("cached chunk length conflict")
            length = declared or len(payload)
            if len(output)+length > size:
                raise ValueError("mapped data exceeds LOB")
            trace.append(dict(node=key, offset=len(output), length=length, **detail))
            # Placeholders only track offsets. Never export them as recovered bytes.
            output.extend(payload if payload is not None else bytes(length))

        def read_extent(item):
            if not isinstance(item, dict):
                raise ValueError("invalid extent")

            addr = item["rdba"]
            if type(addr) is not int or not 0x400000 <= addr <= 0xffffffff:
                raise ValueError("invalid mapped address")
            expected = item["block_sha256"]
            if not valid_digest(expected):
                raise ValueError("invalid mapped block digest")
            physical_file = item.get("physical_file", addr >> 22)
            if ("physical_file" in item and
                    (not repair or type(physical_file) is not int or physical_file not in self.peers)):
                raise ValueError("unknown mapped physical file")
            io = self.peers.get(physical_file, self).io
            logical_block = addr & 0x3fffff
            physical_block = item.get("physical_block", logical_block)
            if (("physical_block" in item or "physical_file" in item) and
                    (not repair or type(physical_block) is not int
                     or not 2 <= physical_block < io.num_blocks())):
                raise ValueError("invalid mapped physical block")
            primary_fallback = False
            fallback_allowed = (io is not self.io
                                and "physical_file" not in item and "physical_block" not in item)
            try:
                data = io.read_raw(physical_block)
            except (OSError, ObfIOError, IndexError):
                if not fallback_allowed:
                    raise
                data = b""
            digest_matches = len(data) == io.block_size and len(data) in _SECURE_SIZES and hashlib.sha256(data).hexdigest() == expected
            alternative = b""
            if fallback_allowed and not digest_matches:
                try:
                    alternative = self.io.read_raw(physical_block)
                except (OSError, ObfIOError, IndexError):
                    alternative = b""
                if len(alternative) == self.block_size and len(alternative) in _SECURE_SIZES and hashlib.sha256(alternative).hexdigest() == expected:
                    data, io = alternative, self.io
                    primary_fallback = True
                    digest_matches = True
            changed = []
            if not digest_matches:
                if not repair:
                    raise ValueError("mapped block identity mismatch")
                # Try cheap field reconstruction on both captures before
                # spending the locator-wide budget on a damaged used length.
                choices = [(data, io)]
                if fallback_allowed:
                    choices.append((alternative, self.io))
                choices = [(raw, capture) for raw, capture in choices if len(raw) == capture.block_size and len(raw) in _SECURE_SIZES]
                if not choices:
                    raise ValueError("mapped block identity mismatch")
                for raw, capture in choices:
                    result = repair_extent_header(raw, addr, capture.endian, expected, search=False)
                    if result is not None:
                        data, changed = result
                        primary_fallback = capture is self.io and fallback_allowed
                        io = capture
                        break
                else:
                    raw, capture = choices[0]
                    data, changed = repair_extent_header(raw, addr, capture.endian, expected)
                    primary_fallback = capture is self.io and fallback_allowed
                    io = capture
            if (data[0] != 6 or data[20] != 5
                    or data[76:78] != bytes([32,0]) or data[100] not in (0,16)):
                raise ValueError("mapped block identity mismatch")
            header = OracleBlock(data, len(data), io.endian)
            if (header.rdba != addr or struct.unpack_from(io.endian+"I",data,72)[0] != addr
                    or (header.flg & 4 and not header.check_checksum())):
                raise ValueError("mapped address or checksum mismatch")
            used = struct.unpack_from(io.endian+"H", data, 124)[0]
            if not 0 < used <= len(data)-132:
                raise ValueError("invalid high water mark")
            start = item.get("payload_offset", 0)
            length = item.get("payload_length", used-start) if type(start) is int else None
            if (type(start) is not int or type(length) is not int or start < 0
                    or length <= 0 or start+length > used):
                raise ValueError("invalid payload range")
            source = dict(
                rdba=addr, tail_ok=header.check_tailchk(), block_sha256=expected,
                payload_offset=start, payload_length=length)
            if changed:
                source["repaired_header_fields"] = changed
            if physical_block != logical_block:
                source["physical_block"] = physical_block
            if "physical_file" in item:
                source["physical_file"] = physical_file
            if primary_fallback:
                source["source_file"] = "primary"
            return data[128+start:128+start+length], source

        def decode(node, blocks, limit):
            codec = node["codec"]
            if not isinstance(blocks, list) or not 1 <= len(blocks) <= 256:
                raise ValueError("unsupported compression map")
            if not all(isinstance(b, dict) for b in blocks):
                raise ValueError("invalid extent")
            positioned = any("packed_offset" in b for b in blocks)
            allow_overlap = node.get("packed_overlap", False)
            mode = node.get("packed_mode", "concat")
            stripe = node.get("stripe_bytes")
            if (mode not in ("concat", "xor", "stripe")
                    or (mode != "concat" and (positioned or allow_overlap or not 2 <= len(blocks) <= 16))
                    or (mode == "stripe" and (type(stripe) is not int or not 1 <= stripe <= 8192))
                    or (mode != "stripe" and "stripe_bytes" in node)):
                raise ValueError("invalid packed layout")
            if type(allow_overlap) is not bool or (allow_overlap and not positioned):
                raise ValueError("packed overlap requires explicit offsets")
            if positioned:
                if any(type(b.get("packed_offset")) is not int for b in blocks):
                    raise ValueError("incomplete packed offsets")
                blocks = sorted(blocks, key=lambda b: b["packed_offset"])

            # Physical validity does not imply the right version. Retry a
            # bounded number of combinations against the logical digest.
            from itertools import combinations, islice, product
            options = []
            for item in blocks:
                copies = item.get("copies", [])
                if not isinstance(copies, list) or len(copies) > 8:
                    raise ValueError("invalid extent copies")
                available = []
                for index, candidate in enumerate([item, *copies]):
                    try:
                        data, source = read_extent(candidate)
                    except (KeyError, TypeError, IndexError, ValueError, OSError, ObfIOError) as exc:
                        if not available and index == len(copies):
                            raise ValueError("extent unavailable: %s" % exc) from exc
                        continue
                    source["extent_copy"] = index
                    available.append((data, source))
                options.append(available)
            error = "no matching extent combination"
            def selections():
                # Keep the established first 16 candidates. Then try
                # synchronized replica ranks and independent replacements,
                # which can sit very late in a Cartesian traversal.
                counts = [len(extent) for extent in options]
                tried = set()
                for indexes in islice(product(*(range(n) for n in counts)), 16):
                    tried.add(indexes)
                    yield [extent[i] for extent, i in zip(options, indexes)]
                def alternatives():
                    for rank in range(1, min(counts)):
                        yield (rank,)*len(options)
                    for rank in range(1, max(counts)):
                        for i, count in enumerate(counts):
                            if rank < count:
                                yield (0,)*i+(rank,)+(0,)*(len(options)-i-1)
                for indexes in islice((item for item in alternatives() if item not in tried), 16):
                    tried.add(indexes)
                    yield [extent[i] for extent, i in zip(options, indexes)]
                # Some copies have independent damage in two earlier extents.
                # Try pairs in logical order with first available alternates.
                retryable = [i for i, count in enumerate(counts) if count > 1]
                trials = 0
                for first, second in combinations(retryable, 2):
                    indexes = tuple(int(i in (first, second)) for i in range(len(options)))
                    if indexes in tried:
                        continue
                    yield [extent[i] for extent, i in zip(options, indexes)]
                    trials += 1
                    if trials == 16:
                        break

            for selection in selections():
                if mode != "concat":
                    payloads, sources = zip(*selection)
                    length = len(payloads[0])
                    if any(len(d) != length for d in payloads):
                        error = "packed donor lengths differ"
                        continue
                    if mode == "xor":
                        value = 0
                        for data in payloads:
                            value ^= int.from_bytes(data, "little")
                        packed = value.to_bytes(length, "little")
                    elif length % stripe:
                        error = "packed stripe lane is incomplete"
                        continue
                    else:
                        packed = b"".join(data[i:i+stripe] for i in range(0, length, stripe)
                                          for data in payloads)
                    try:
                        return unpack(node, codec, packed, limit), list(sources)
                    except (ValueError, zlib.error) as exc:
                        error = str(exc)
                        continue
                packed = bytearray()
                sources = []
                for item, (data, source) in zip(blocks, selection):
                    if positioned:
                        offset = item["packed_offset"]
                        overlap = min(len(packed)-offset, len(data))
                        if (offset < 0 or overlap < 0 or
                                (overlap and (not allow_overlap or
                                 packed[offset:offset+overlap] != data[:overlap]))):
                            error = "packed extent gap or conflicting overlap"
                            break
                        data = data[overlap:]
                    sources.append(source)
                    packed.extend(data)
                else:
                    try:
                        return unpack(node, codec, packed, limit), sources
                    except (ValueError, zlib.error) as exc:
                        error = str(exc)
            raise ValueError(error)

        def unpack(node, codec, packed, limit):
            windows = {"zlib": 15, "gzip": 31, "deflate": -15}
            if codec != "raw" and codec not in windows:
                raise ValueError("unsupported compression map")
            options = {}
            if "dictionary_hex" in node:
                value = node["dictionary_hex"]
                if (codec not in ("zlib", "deflate") or not isinstance(value, str)
                        or not 0 < len(value) <= 65536):
                    raise ValueError("invalid compression dictionary")
                options["zdict"] = bytes.fromhex(value)
                if len(options["zdict"]) * 2 != len(value):
                    raise ValueError("invalid dictionary encoding")
            members = node.get("members", 1)
            if type(members) is not int or not 1 <= members <= 256 or (codec == "raw" and members != 1):
                raise ValueError("invalid compression member count")
            sliced = "decoded_offset" in node or "decoded_length" in node
            if codec in windows:
                # Require the exact member count, including when extracting
                # just one logical range from a shared compressed container.
                ceiling = 16*1024*1024 if sliced else limit
                decoded = bytearray()
                for _ in range(members):
                    decoder = zlib.decompressobj(windows[codec], **options)
                    decoded.extend(decoder.decompress(packed, ceiling-len(decoded)+1))
                    if not decoder.eof or len(decoded) > ceiling:
                        raise ValueError("incomplete or excess compressed data")
                    packed = decoder.unused_data
                if packed:
                    raise ValueError("unexpected trailing compressed data")
                packed = decoded
            if sliced:
                start, length = node.get("decoded_offset", 0), node.get("decoded_length")
                if (type(start) is not int or type(length) is not int or start < 0
                        or not 0 < length <= limit or start+length > len(packed)):
                    raise ValueError("invalid decoded range")
                packed = packed[start:start+length]
            if not packed or hashlib.sha256(packed).hexdigest() != node["sha256"]:
                raise ValueError("logical chunk digest mismatch")
            return bytes(packed)

        root = spec["root"]
        if isinstance(root, str) and root not in nodes:
            alias = find_alias(spec["sha256"], size)
            match = ((alias[1], dict(alias[2], catalog_alias=alias[0]))
                     if alias else mine(size, spec["sha256"]))
            if not match:
                raise ValueError("missing root and no verified donor")
            output.extend(match[0])
            trace.append(dict(node=root, offset=0, length=size,
                              **({"catalog_subtree": True} if alias else {"mined_subtree": True}),
                              **match[1]))
        else:
            visit(root, size)
        gaps = [p for p in trace if "gap" in p]
        if (len(output) == size and gaps
                and all(p["gap"] == "unmapped_index_range" and not p.get("zero_conflicts_with_edge")
                        for p in gaps)
                and hashlib.sha256(output).hexdigest() == spec["sha256"]):
            for part in gaps:
                part.pop("gap")
                part.update(zero=True, verified_by="whole_lob_sha256")
            gaps = []
        if len(output) == size and gaps:
            emitted = {part["node"] for part in trace if "gap" not in part}
            chunks = {key: data.hex() for key, (data, _) in cache.items()
                      if key in emitted and data is not None}
            recovered = sum(p["length"] for p in trace if "gap" not in p)
            for part in trace:
                if part.get("mined_subtree") or part.get("catalog_subtree"):
                    start = part["offset"]
                    part["hex"] = output[start:start+part["length"]].hex()
            return dict(status="partial" if recovered else "unresolved", ordered=True,
                        length=size, pieces=trace, chunks=chunks, mining_limited=limited,
                        recovered_bytes=recovered)
        if len(output) != size or hashlib.sha256(output).hexdigest() != spec["sha256"]:
            raise ValueError("whole LOB mismatch")
        return dict(status="mapped_verified", ordered=True, hex=output.hex(),
                    length=size, sha256=spec["sha256"], trace=trace, unique_chunks=len(cache))

    def fragments(self, raw: bytes):
        """Forensic evidence only. Never concatenate across missing bytes."""
        if not self.forensic:
            raise ValueError("forensic mode required")
        secure = _securefile(raw)
        if secure is not None:
            if secure.get("error") == "out_of_line_inode":
                key = hashlib.sha256(raw).hexdigest()
                secure["locator_sha256"] = key
                spec = self.secure_maps.get(key)
                # Explicit node maps retain priority. A direct run never
                # substitutes for a rejected user-supplied index.
                if spec is None or self._direct_spec(spec):
                    try:
                        result = self._direct_inode(secure, spec)
                    except (ValueError, OSError, ObfIOError, IndexError, struct.error) as exc:
                        secure["inode_error"] = str(exc)
                    else:
                        secure.pop("error", None)
                        return dict(secure, **result)
                if key in self.secure_maps:
                    try:
                        mapped = self._mapped_secure(self.secure_maps[key], secure["lob_id"])
                        if mapped["status"] == "unresolved" and self.secure_maps[key].get("mine_missing"):
                            self._secure_fragments(secure)
                            mapped["physical_pieces"] = secure.pop("pieces", [])
                        secure.update(mapped)
                        secure.pop("error", None)
                    except (ValueError, KeyError, TypeError, OSError, ObfIOError, zlib.error) as exc:
                        # Preserve physical evidence separately from the failed logical order.
                        self._secure_fragments(secure)
                        secure["status"] = "unresolved"
                        secure["error"] = "map rejected: %s" % exc
                    return secure
                return self._secure_fragments(secure)
            return secure
        parsed = parse_locator(raw)
        if not parsed or not parsed[0]:
            return None
        lob_id, mark = parsed
        self._scan()
        result = dict(lob_id=lob_id, kind=mark, pieces=[], status="unresolved")
        indexes = list(self._index_blocks)
        for file_id, peer in self.peers.items():
            peer._scan()
            indexes.extend(peer._index_blocks)
        entry = self._index_entry(lob_id, indexes)
        if entry is None:
            return result
        last, addresses = entry
        if addresses and not last:
            return result
        if not addresses and any(r._chunks.get(lob_id) for r in [self, *self.peers.values()]):
            return dict(result, error="empty_index_with_chunks")
        digest = hashlib.sha256()
        by_address = {}
        for file_id, reader in [(None, self), *self.peers.items()]:
            for seq, addr, _, number in reader._chunks.get(lob_id, []):
                if file_id is not None and addr >> 22 != file_id:
                    continue
                if self.peers and (addr & 0x3fffff) != number:
                    continue
                if file_id is None and addr >> 22 in self.peers:
                    continue
                by_address.setdefault(addr, []).append((seq, number, reader.io, reader._fingerprints[number]))
        result["length"] = max(0, len(addresses)-1) * self.chunk_bytes + last
        result["status"] = "indexed"
        for i, addr in enumerate(addresses):
            length = last if i == len(addresses)-1 else self.chunk_bytes
            part = dict(offset=i*self.chunk_bytes, length=length, rdba=addr)
            result["pieces"].append(part)
            hits = by_address.get(addr, [])
            if len(hits) != 1 or hits[0][0] != i:
                part["gap"] = "missing" if not hits else "ambiguous_or_wrong_sequence"
            else:
                _, number, reader, fingerprint = hits[0]
                part.update(block=number, file_id=addr >> 22)
                try:
                    data = reader.read_raw(number)
                except (OSError, ObfIOError):
                    data = b""
                endian = reader.endian
                if (len(data) != self.block_size or data[0] != _BLOCK_LOB_DATA
                        or data[30:34] != raw[16:20]
                        or struct.unpack_from(endian+"I", data, 4)[0] != addr
                        or struct.unpack_from(endian+"I", data, 44)[0] != i):
                    part["gap"] = "unreadable_or_changed"
                elif hashlib.sha256(data).digest() != fingerprint:
                    part["gap"] = "changed_block"
                elif data[15] & 4 and not OracleBlock(data, len(data), endian).check_checksum():
                    part["gap"] = "checksum"
                else:
                    payload = data[_PAYLOAD_OFF:_PAYLOAD_OFF+length]
                    digest.update(payload)
                    part["tail_ok"] = OracleBlock(data, len(data), endian).check_tailchk()
                    part.update(hex=payload.hex(), sha256=hashlib.sha256(payload).hexdigest(),
                                checksum_checked=bool(data[15] & 4))
            if "gap" in part:
                result["status"] = "partial"
        if result["status"] == "indexed":
            result["sha256"] = digest.hexdigest()
        return result

    # ------------------------------------------------------------- resolve
    @staticmethod
    def _direct_spec(spec):
        return (set(spec) == {"length", "sha256"} or
                (spec.get("mine_missing") and set(spec) == {"mine_missing", "length", "sha256"}))

    def _direct_inode(self, secure, spec):
        from recovery.securefile_inode import bucket_runs, counted_runs, is_counted, packed_runs, read_runs
        lid = bytes.fromhex(secure["lob_id"])
        inode = bytes.fromhex(secure["inode_hex"])
        def reader(fid):
            return self.peers.get(fid,self).io
        if spec and is_counted(inode):
            result = read_runs(lid,counted_runs(inode,reader),reader,spec["sha256"],
                               logical_length=spec["length"])
            result["ordering_source"] = "counted_inode_candidate"
            return result
        try:
            runs = packed_runs(inode)
        except ValueError:
            if not spec or not spec.get("mine_missing"):
                raise
        else:
            if len(runs) > 1 and not spec:
                raise ValueError("packed INODE needs independent whole-value evidence")
            result = read_runs(lid,runs,reader,spec["sha256"] if spec else None,
                               logical_length=spec["length"] if spec else None)
            result["ordering_source"] = "short_inode" if len(runs)==1 else "packed_candidate"
            return result

        # A missing locator run may be recovered from a catalog root whose
        # terminal links are all short INODEs. Never promote bare address hits.
        scanner = self
        if not self.forensic:
            if self._inode_scanner is None:
                self._inode_scanner = LobResolver(self.io, forensic=True,
                    files={fid: peer.io for fid, peer in self.peers.items()})
            scanner = self._inode_scanner
        evidence = scanner._secure_fragments(dict(lob_id=lid.hex()))
        graph = evidence.get("bucket_word_evidence",{})
        if graph.get("changed") or graph.get("limited") or evidence.get("scan_limited"):
            raise ValueError("unstable or incomplete bucket scan")
        remaining = 8192
        output_budget = 128 << 20
        paths = []
        for route, runs in bucket_runs(graph):
            paths.append((route,runs))
            remaining -= sum(r.blocks for r in runs)
            output_budget -= spec["length"]
            if remaining < 0 or output_budget < 0:
                break
            try:
                result = read_runs(lid,runs,reader,spec["sha256"],logical_length=spec["length"])
            except (OSError, ValueError, ObfIOError, IndexError):
                continue
            result.update(ordering_source="bucket_inode_candidate",
                          inode_root=route["root"], inode_edges=route["edges"])
            return result
        # A lost internal link can split a tree into independent roots.
        # Preserve their real edges and never invent the lost pointer.
        if 2 <= len(paths) <= 12 and not graph.get("cycles"):
            match = None
            from itertools import permutations
            # Limit search before issuing block reads. Keep each complete
            # subtree atomic and preserve its internal physical slot order.
            attempts = 0
            probes = 0
            for width in range(2,min(len(paths),5)+1):
                for group in permutations(paths,width):
                    probes += 1
                    if probes > 2048:
                        raise ValueError("excessive split INODE combinations")
                    if len({r["object_id"] for r,_ in group}) != 1:
                        continue
                    if len({r["root"] for r,_ in group}) != width:
                        continue
                    seen,joined,edges,roots = set(),[],[],[]
                    base = 0
                    for route,vector in group:
                        nodes = set(route["leaves"]) | {e[0] for e in route["edges"]}
                        if seen.intersection(nodes):
                            break
                        seen.update(nodes)
                        roots.append(route["root"])
                        edges.extend(route["edges"])
                        joined.extend(r._replace(offset=r.offset+base) for r in vector)
                        base += sum(r.length for r in vector)
                    if len(roots) != width:
                        continue
                    attempts += 1
                    remaining -= sum(r.blocks for r in joined)
                    output_budget -= spec["length"]
                    if attempts > 512 or remaining < 0 or output_budget < 0:
                        raise ValueError("incomplete split INODE search")
                    try:
                        result = read_runs(lid,joined,reader,spec["sha256"],logical_length=spec["length"])
                    except (OSError, ValueError, ObfIOError, IndexError):
                        continue
                    if match is not None:
                        raise ValueError("ambiguous split INODE order")
                    result.update(ordering_source="joined_inode_candidates",
                                  inode_roots=roots,inode_edges=edges)
                    match = result
            if match is not None:
                return match
        raise ValueError("no digest-confirmed INODE path")

    def resolve(self, raw: bytes, kind: int = 0) -> Optional[bytes]:
        """Return exact LOB bytes for an out-of-row locator, else ``None``.

        ``kind`` (CLOB_MARK/BLOB_MARK) is optional; when supplied it must
        agree with the locator's own kind byte.  ``None`` means "not enough
        trustworthy on-disk evidence" and the caller must keep hex output.
        """
        if self.forensic:
            raise ValueError("use fragments for forensic evidence")
        if kind in (0, BLOB_MARK) and 26 <= len(raw) <= 26+4096*12 and self.secure_maps:
            secure = _securefile(raw)
            spec = self.secure_maps.get(hashlib.sha256(raw).hexdigest())
            if (secure and secure.get("error") == "out_of_line_inode"
                    and spec and self._direct_spec(spec)):
                try:
                    result = self._direct_inode(secure, spec)
                except (ValueError, OSError, ObfIOError, IndexError, struct.error) as exc:
                    self.last_error = str(exc)
                    return None
                self.last_error = ""
                return bytes.fromhex(result["hex"])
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
        by_rdba = {rdba: (seq, payload) for seq, rdba, payload, _ in chunks}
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
