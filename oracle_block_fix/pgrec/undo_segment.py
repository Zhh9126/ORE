"""Read a bounded openGauss Ustore UNDO segment capture, without a JSON dump.

Experimental little-endian packed header and block layout. Optional fields
vary with the build. A trusted full previous-tuple digest is required to
resolve payload placement. Never infer visibility or undo delta semantics.
"""
import hashlib
import os
import re
import struct

PAGE = 8192
# UndoRecordHeader and UndoRecordBlock without C struct tail padding.
FIXED = struct.Struct("<QIIIBBQIH")


class SegmentReader:
    def __init__(self, segments, page_header):
        self.ranges = {}
        if not 1 <= len(segments) <= 128 or not 0 <= page_header <= 512:
            raise ValueError("invalid UNDO segment count or page header")
        self.header = page_header
        for zone, first, stream in segments:
            length = os.fstat(stream.fileno()).st_size
            end = first + length // PAGE
            if (not 0 <= zone < 1 << 20 or not 0 <= first < end <= 1 << 31
                    or length % PAGE):
                raise ValueError("invalid UNDO segment address or truncated page")
            group = self.ranges.setdefault(zone, [])
            if any(first < hi and lo < end for lo, hi, other in group):
                raise ValueError("overlapping UNDO captures")
            group.append((first, end, stream))

    def read(self, ptr, size):
        zone, addr = divmod(ptr, 1 << 44)
        page, off = divmod(addr, PAGE)
        if off < self.header or not 0 < size <= PAGE + 80:
            raise ValueError("invalid UNDO record offset or size")
        result = bytearray()
        while len(result) < size:
            for first, end, stream in self.ranges.get(zone, ()):
                if first <= page < end:
                    break
            else:
                raise ValueError("missing UNDO page or segment")
            n = min(size-len(result), PAGE-off)
            stream.seek((page-first)*PAGE + off)
            piece = stream.read(n)
            if len(piece) != n:
                raise ValueError("short UNDO read")
            result.extend(piece)
            page += 1
            off = self.header
        return bytes(result)


def _payload(reader, ptr, expected, base):
    # Try optional prevurp (8), uint16 payload length, optional oldxactid
    # (8), partition and tablespace (4 each). Unknown field combinations
    # are candidates only. Never accept a parse on header plausibility alone.
    matches = {}
    for prev in (0, 8):
        start = FIXED.size + prev
        try:
            size = struct.unpack_from("<H", reader.read(ptr,start+2),start)[0]
        except ValueError:
            continue
        if not 7 <= size <= PAGE:
            continue
        for extra in (0, 4, 8, 12, 16):
            offset = start + 2 + extra
            try:
                record = reader.read(ptr,offset+size)
            except ValueError:
                continue
            data = record[offset:]
            options = [("full", data)]
            if extra >= 8 and size <= PAGE-4:
                old, = struct.unpack_from("<Q",record,start+2)
                if 3 <= old-base < 1 << 32:
                    options.append(("old_xid",struct.pack("<I",old-base)+data))
            for mode, raw in options:
                if hashlib.sha256(raw).hexdigest() == expected:
                    matches[offset,mode] = raw
    if len(matches) != 1:
        raise ValueError("missing, conflicting or unverified UNDO full image")
    ((offset,mode),raw), = matches.items()
    return raw, offset, mode


def from_segments(report, segments, *, slot, reloid, relfilenode, sha256, page_header):
    from .ustore import recover_from_chain
    if not re.fullmatch("[0-9a-fA-F]{64}",sha256) or not slot:
        raise ValueError("slot and trusted previous tuple SHA-256 required")
    reader = SegmentReader(segments,page_header)
    row = next((r for r in report["rows"] if r["slot"] == slot),None)
    if not row or row.get("td_link") != "candidate":
        raise ValueError("missing verified TD candidate")
    ptr = int(row["undo_candidate_hex"],16)
    xid = report["xid_base"]+row["short_xid"]
    records, seen = [], set()
    while ptr and len(records) < 4096:
        if ptr in seen or ptr == (1<<64)-1:
            raise ValueError("cyclic or invalid UNDO record pointer")
        seen.add(ptr)
        tx,cid,oid,node,kind,flags,prev,block,pos = FIXED.unpack(reader.read(ptr,FIXED.size))
        if ((tx,oid,node,block) != (xid,reloid,relfilenode,report["block"])
                or not 1 <= pos <= report["slot_count"]):
            raise ValueError("foreign UNDO transaction, relation, block or slot")
        record = dict(undoptr=ptr, xactid=tx, reloid=oid, relfilenode=node,
                      blockno=block, uoffset=pos, blkprev=prev)
        records.append(record)
        if pos == slot:
            raw,offset,mode = _payload(reader,ptr,sha256.lower(),report["xid_base"])
            record.update(tuple_hex=raw.hex(),tuple_sha256=sha256)
            prior = recover_from_chain(report,records,slot=slot,reloid=oid,relfilenode=node)
            prior.update(source="undo_segment_candidate", zone=ptr>>44,
                         undo_page=(ptr>>13)&0x7fffffff, undo_offset=ptr&8191,
                         command_id=cid,utype=kind,uinfo=flags,
                         payload_offset=offset,image_mode=mode)
            return prior
        ptr = prev
    raise ValueError("missing UNDO slot or chain limit exceeded")
