"""Read a bounded openGauss Ustore UNDO segment capture, without a JSON dump.

Experimental little-endian packed header and block layout. Optional fields
vary with the build. A trusted full previous-tuple digest is required to
resolve payload placement. Only digest-confirmed in-place candidates are returned. Visibility is unknown.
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


def _deltas(data, short, current):
    """Probe compact old headers with optional explicit t_hoff.

    Copy unchanged bytes from the new *body* only. The previous null bitmap
    and header extension are part of the saved header, never the new header.
    Lengths are physical bytes, including any physical padding.
    """
    if not 11 <= len(current) <= PAGE or not 11 <= current[10] <= len(current):
        return
    body = current[current[10]:]
    for skip in (0, 1):
        if len(data) < skip+8:
            continue
        hoff = data[skip+6]
        pos = skip + hoff - 4
        if hoff < 11 or pos >= len(data) or (skip and data[0] != hoff):
            continue
        flags = data[pos]
        if flags & ~3:
            continue
        header = short + data[skip:pos]
        pos += 1
        sizes = []
        for bit in (1,2):
            if flags & bit:
                if pos+2 > len(data):
                    break
                n, = struct.unpack_from("<H",data,pos)
                if not n:
                    break
                pos += 2
                sizes.append(n)
            else:
                sizes.append(0)
        if len(sizes) != 2 or sum(sizes) > len(body):
            continue
        prefix,suffix = sizes
        if hoff + prefix + suffix + len(data)-pos > PAGE:
            continue
        old = header + body[:prefix] + data[pos:] + body[len(body)-suffix:]
        yield ("inplace_delta",old,dict(prefix_bytes=prefix,suffix_bytes=suffix,
               saved_bytes=len(data)-pos,explicit_hoff=bool(skip)))


def _payload(reader, ptr, expected, base, current, *, repair=False):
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
        original = size
        # Only retry after all intact layouts failed. Never alter record
        # links, transaction identity or payload bytes to obtain a match.
        masks = (1 << bit for bit in range(16)) if repair else (0,)
        for mask in masks:
            size = original ^ mask
            correction = dict(original=original, corrected=size, offset=start) if mask else None
            if not 7 <= size <= PAGE:
                continue
            for extra in (0, 4, 8, 12, 16):
                offset = start + 2 + extra
                try:
                    record = reader.read(ptr,offset+size)
                except ValueError:
                    continue
                data = record[offset:]
                options = [("full", data, None)]
                if extra >= 8 and size <= PAGE-4:
                    old, = struct.unpack_from("<Q",record,start+2)
                    if 3 <= old-base < 1 << 32:
                        short = struct.pack("<I",old-base)
                        options.append(("old_xid",short+data,None))
                        options.extend(_deltas(data,short,current))
                for mode, raw, delta in options:
                    if hashlib.sha256(raw).hexdigest() == expected:
                        key = offset,mode,prev,size,bool(delta and delta["explicit_hoff"])
                        matches[key] = raw,delta,correction
    if not matches and not repair:
        return _payload(reader,ptr,expected,base,current,repair=True)
    if len(matches) != 1:
        raise ValueError("missing, conflicting or unverified UNDO image")
    ((offset,mode,_,_,_),(raw,delta,correction)), = matches.items()
    return raw, offset, mode, delta, correction


def from_segments(report, segments, *, slot, reloid, relfilenode, sha256, page_header, older=(), td_page=None):
    from .ustore import _td_links, recover_before_image
    if page_header == "auto":
        # Bounded aligned candidates. Require a unique verified tuple below.
        page_header = list(range(0,128,8))
    if isinstance(page_header,(list,tuple)):
        # Pick a capture-specific continuation layout only when the entire
        # requested history verifies under exactly one supplied profile.
        if (not 2 <= len(page_header) <= 16 or
                any(type(h) is not int or not 0 <= h <= 512 for h in page_header)
                or len(set(page_header)) != len(page_header)):
            raise ValueError("invalid continuation header candidates")
        match = None
        for h in page_header:
            try:
                candidate = from_segments(report,segments,slot=slot,reloid=reloid,
                    relfilenode=relfilenode,sha256=sha256,page_header=h,older=older,td_page=td_page)
            except ValueError:
                continue
            if match is not None:
                raise ValueError("ambiguous UNDO continuation header")
            match = candidate
        if match is None:
            raise ValueError("no verified UNDO continuation header")
        match["tested_page_headers"] = list(page_header)
        return match
    if td_page is not None:
        if (len(td_page) != PAGE or hashlib.sha256(td_page).hexdigest() != report["page_sha256"]
                or "td_offset" not in report or report["td_offset"] < 52
                or report["td_offset"]+16*report["td_count"] > report["directory_offset"]):
            raise ValueError("unverified transaction descriptor page")
    if not isinstance(older,(list,tuple)) or len(older)>63 or any(
            not isinstance(d,str) or not re.fullmatch("[0-9a-fA-F]{64}",d) for d in older):
        raise ValueError("invalid older UNDO digests")
    digests = [sha256,*older]
    if not re.fullmatch("[0-9a-fA-F]{64}",sha256) or not slot:
        raise ValueError("slot and trusted previous tuple SHA-256 required")
    reader = SegmentReader(segments,page_header)
    row = next((r for r in report["rows"] if r["slot"] == slot),None)
    if not row or row.get("td_link") != "candidate":
        raise ValueError("missing verified TD candidate")
    ptr = int(row["undo_candidate_hex"],16)
    xid = report["xid_base"]+row["short_xid"]
    current = bytes.fromhex(row["tuple_hex"])
    if (not 11 <= len(current) <= PAGE or row.get("length") != len(current)
            or current[10] != row["hoff"] or int.from_bytes(current[:4],"little") != row["short_xid"]
            or hashlib.sha256(current).hexdigest() != row.get("tuple_sha256")):
        raise ValueError("inconsistent current tuple evidence")
    head = ptr
    context = report
    visited_xids = {xid}
    traversed = 0
    path, seen, versions = [], set(), []
    while ptr and len(seen) < 4096:
        if ptr in seen or ptr == (1<<64)-1:
            raise ValueError("cyclic or invalid UNDO record pointer")
        seen.add(ptr)
        tx,cid,oid,node,kind,flags,prev,block,pos = FIXED.unpack(reader.read(ptr,FIXED.size))
        if ((tx,oid,node,block) != (xid,reloid,relfilenode,report["block"])
                or not 1 <= pos <= report["slot_count"]):
            raise ValueError("foreign UNDO transaction, relation, block or slot")
        path.append(f"{ptr:016x}")
        if pos == slot:
            digest = digests[len(versions)].lower()
            raw,offset,mode,delta,correction = _payload(reader,ptr,digest,report["xid_base"],current)
            prior = recover_before_image(context,raw,pointer=head,xid=xid,block=block,
                                         slot=slot,sha256=digest)
            prior.update(td_head_hex=path[0],undo_pointer_hex=path[-1],undo_path=path.copy(),
                         reloid=reloid,relfilenode=node)
            prior.update(source="undo_segment_candidate", zone=ptr>>44,page_header=page_header,
                         undo_page=(ptr>>13)&0x7fffffff, undo_offset=ptr&8191,
                         command_id=cid,utype=kind,uinfo=flags,
                         payload_offset=offset,image_mode=mode)
            if correction is not None:
                prior["length_repair"] = correction
            if delta is not None:
                prior['delta'] = delta
            if td_page is not None:
                prior.update(source_td=row["td_id"],transaction_hops=traversed)
            versions.append(prior)
            if len(versions) == len(digests):
                if older:
                    versions[0]["older_versions"] = versions[1:]
                return versions[0]
            current = raw
            previous_xid = prior["short_xid"] + report["xid_base"]
            if previous_xid != xid:
                if td_page is None:
                    raise ValueError("cannot follow blkprev across transaction boundary")
                if previous_xid in visited_xids:
                    raise ValueError("cyclic transaction descriptor history")
                # Never carry the newer transaction's blkprev into the old one.
                # Rebind only through the exact TD retained in the verified image.
                row = dict(slot=slot,td_id=prior["td_id"],short_xid=prior["short_xid"])
                _td_links(td_page,report["td_offset"],report["td_count"],[row],
                          report["xid_base"],block)
                if row.get("td_link") != "candidate":
                    raise ValueError("missing or reused prior transaction descriptor")
                xid = previous_xid
                visited_xids.add(xid)
                head = ptr = int(row["undo_candidate_hex"],16)
                context = dict(report,rows=[row])
                traversed += 1
                path = []
                continue
        ptr = prev
    raise ValueError("missing UNDO slot or chain limit exceeded")
