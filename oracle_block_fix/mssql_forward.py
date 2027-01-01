"""Read-only forwarding candidate extraction for uncompressed SQL Server heaps.

python -m mssql_forward FILE_ID PAGE SLOT --layout SPEC --file ID PATH PAGE:SHA256 ...
For multiple pages per file use --file ID PATH PAGE:SHA256 (repeatable).
"""
import argparse
import hashlib
import json
import struct
from pathlib import Path

from mssql_heap import HEADER, PAGE, _repair, _slot_offsets, decode, layout, u16


def _restore_slot(data, slot, digest):
    """Reconstruct one torn slot from the record type and trusted page hash."""
    if len(data) != PAGE or data[:2] != b"\x01\x01":
        return None
    count = u16(data, 22)
    end = PAGE - count*2
    if not 0 <= slot < count <= (PAGE-HEADER)//9:
        return None
    limit = u16(data, 30) or end
    if not HEADER < limit <= end:
        return None
    buf = bytearray(data)
    for pos in range(HEADER, limit-6):
        if data[pos] not in (4, 0x32, 0x72):
            continue
        struct.pack_into("<H", buf, PAGE-2-2*slot, pos)
        if hashlib.sha256(buf).hexdigest() == digest:
            return bytes(buf), pos
    return None


def _restore_count(data, digest):
    """Use intact directory entries to bound the missing m_slotCnt."""
    free = u16(data, 30)
    if free and not HEADER < free <= PAGE-2:
        return None
    buf = bytearray(data)
    positions = set()
    for count in range(1, (PAGE-HEADER)//9 + 1):
        end = PAGE - count*2
        pos = u16(data, end)
        if free > end or not HEADER <= pos < (free or end) or pos in positions:
            break
        positions.add(pos)
        struct.pack_into("<H", buf, 22, count)
        if hashlib.sha256(buf).hexdigest() == digest:
            return bytes(buf), count
    return None


def _count_and_slot(data, slot, digest):
    """Bound joint directory reconstruction using the other intact slots."""
    free = u16(data, 30)
    if not HEADER < free <= PAGE-2 or not 0 <= slot < (PAGE-HEADER)//9:
        return None
    candidates = [p for p in range(HEADER, free-6) if data[p] in (4,50,114)]
    buf = bytearray(data)
    positions = set()
    budget = 1024
    for i in range(min((PAGE-free)//2, (PAGE-HEADER)//9)):
        if i != slot:
            pos = u16(data, PAGE-2-2*i)
            if not HEADER <= pos < free or pos in positions:
                break
            positions.add(pos)
        if i < slot:
            continue
        struct.pack_into("<H", buf, 22, i+1)
        for p in candidates:
            if p in positions:
                continue
            if not budget:
                return None
            budget -= 1
            struct.pack_into("<H", buf, PAGE-2-2*slot, p)
            if hashlib.sha256(buf).hexdigest() == digest:
                return bytes(buf), i+1, p
    return None


def _pointer_offset(data, slot, stub):
    """Locate the eight RID bytes identified by an intact row directory."""
    try:
        offsets, bound = _slot_offsets(data)
    except ValueError:
        return None
    if not 0 <= slot < len(offsets):
        return None
    pos = offsets[slot]
    if not HEADER <= pos <= bound-9:
        return None
    if stub:
        if data[pos] != 4:
            return None
        start = pos+1
    else:
        if data[pos:pos+2] not in (b"\x32\0", b"\x72\0"):
            return None
        fixed = pos + u16(data, pos+2)
        if not pos+4 <= fixed <= bound-4:
            return None
        directory = fixed + 2 + (u16(data, fixed)+7)//8
        if directory+2 > bound:
            return None
        count = u16(data, directory)
        last = directory + 2*count
        if not count or last+2 > bound:
            return None
        final = u16(data, last)
        start = pos + (final & 0x7fff) - 8
        if not final & 0x8000 or not last+4 <= start <= bound-8:
            return None
    return start


def _repair_pointer(data, slot, peer, digest, stub):
    start = _pointer_offset(data,slot,stub)
    if start is None:
        return None
    pointer = struct.pack("<IHH", peer[1], peer[0], peer[2])
    fixed = data[:start]+pointer+data[start+8:]
    if hashlib.sha256(fixed).hexdigest() == digest:
        return fixed, dict(method="forward_rid" if stub else "backlink_rid",
                           offset=start, original_pointer=data[start:start+8].hex())


def _repair_slot_pointer(data, slot, peer, digest, stub):
    """Use the other page to repair a torn slot and its RID together."""
    count = u16(data, 22)
    if not 0 <= slot < count <= (PAGE-HEADER)//9:
        return None
    bound = PAGE-2*count
    free = u16(data,30) or bound
    if not HEADER < free <= bound:
        return None
    buf = bytearray(data)
    kinds = (4,) if stub else (50,114)
    trials = 0
    for pos in range(HEADER, free-8):
        if data[pos] not in kinds:
            continue
        trials += 1
        if trials > 512:
            return None
        struct.pack_into("<H",buf,PAGE-2-2*slot,pos)
        result = _repair_pointer(bytes(buf),slot,peer,digest,stub)
        if result:
            fixed, info = result
            info.update(method=info["method"]+"_slot",slot=slot,slot_offset=pos)
            return fixed, info
    return None


def _read(files, hashes, rid, mirrors, repairs, *, peer=None, stub=False):
    fid, page, slot = rid
    if not 0 < fid <= 32767 or not 0 <= page < 0xffffffff or slot < 0:
        raise ValueError("invalid RID")
    if fid not in files or (fid, page) not in hashes:
        raise ValueError("unverified RID destination")
    parts = []
    copies = mirrors.get(fid, ())
    if len(copies) > 7:
        raise ValueError("too many mirrors")
    for i, path in enumerate([files[fid], *copies]):
        try:
            with Path(path).open("rb") as stream:
                stream.seek(page * PAGE)
                data = stream.read(PAGE)
        except OSError:
            continue
        if len(data) == PAGE and hashlib.sha256(data).hexdigest() == hashes[fid, page]:
            repairs.append(dict(file=fid, page=page, copy=i))
            break
        if len(data) == PAGE:
            # A reciprocal RID supplies physical identity even when the page
            # header was torn. Only the trusted complete-page hash can accept
            # either the identity correction alone or a slot repair as well.
            expected = struct.pack("<IH", page, fid)
            identity = data[32:38] != expected
            candidate = data[:32] + expected + data[38:] if identity else data
            if identity and hashlib.sha256(candidate).hexdigest() == hashes[fid, page]:
                repairs.append(dict(file=fid, page=page, copy=i,
                                    repair=dict(method="rid_identity", original=data[32:38].hex())))
                data = candidate
                break
            if peer is not None:
                repaired = _repair_pointer(candidate, slot, peer, hashes[fid,page], stub)
                if repaired:
                    original_identity = data[32:38].hex()
                    data, detail = repaired
                    if identity:
                        detail["original_identity"] = original_identity
                    repairs.append(dict(file=fid, page=page, copy=i, repair=detail))
                    break
            recovered = _restore_count(candidate, hashes[fid, page])
            if recovered:
                fixed, count = recovered
                detail = dict(method="rid_identity_count" if identity else "rid_count",
                              original_count=u16(data, 22), count=count)
                if identity:
                    detail["original"] = data[32:38].hex()
                repairs.append(dict(file=fid, page=page, copy=i, repair=detail))
                data = fixed
                break
            restored = _restore_slot(candidate, slot, hashes[fid, page])
            if restored:
                fixed, pos = restored
                detail = dict(method="rid_slot", slot=slot, offset=pos)
                if identity:
                    detail.update(method="rid_identity_slot", original=data[32:38].hex())
                repairs.append(dict(file=fid, page=page, copy=i, repair=detail))
                data = fixed
                break
            if peer is not None:
                restored = _repair_slot_pointer(candidate, slot, peer, hashes[fid,page], stub)
                if restored:
                    fixed, detail = restored
                    if identity:
                        detail["original_identity"] = data[32:38].hex()
                    repairs.append(dict(file=fid, page=page, copy=i, repair=detail))
                    data = fixed
                    break
            joint = _count_and_slot(candidate, slot, hashes[fid, page])
            if joint:
                fixed, count, pos = joint
                detail = dict(method="rid_count_slot", original_count=u16(data,22),
                              count=count, slot=slot, offset=pos)
                if identity:
                    detail["original_identity"] = data[32:38].hex()
                repairs.append(dict(file=fid, page=page, copy=i, repair=detail))
                data = fixed
                break
        if data:
            parts.append((i, 0, data))
    else:
        if len(parts) < 2:
            raise ValueError("page digest mismatch")
        data, detail = _repair(parts, hashes[fid, page], page, fid)
        if len(data) != PAGE or hashlib.sha256(data).hexdigest() != hashes[fid, page]:
            raise ValueError("reconstructed page digest mismatch")
        repairs.append(dict(file=fid, page=page, repair=detail))
    if (data[:2] != b"\x01\x01" or data[3] or
            struct.unpack_from("<IH", data, 32) != (page, fid)):
        raise ValueError("heap identity mismatch")
    offsets, end = _slot_offsets(data)
    free = u16(data, 30)
    if free:
        if not HEADER <= free <= end:
            raise ValueError("invalid free space")
        end = free
    if slot >= len(offsets):
        raise ValueError("missing slot")
    pos = offsets[slot]
    if not HEADER <= pos < end or offsets.count(pos) != 1:
        raise ValueError("invalid slot")
    limit = min((other for other in offsets if pos < other < end), default=end)
    return data[pos:limit], pos


def recover(files, hashes, source, fields, *, mirrors=None, opaque_complex=False,
            allow_short_layout=False, target_hint=None):
    """Require a reciprocal RID in the last complex variable field.

    Support the 10-byte backlink variant with or without a 14-byte version tag.
    Preserve the evidence separately from the normalized user column image.
    """
    repairs = []
    stub, origin = _read(files, hashes, source, mirrors or {}, repairs, peer=target_hint, stub=True)
    if len(stub) < 9 or stub[0] != 4:
        raise ValueError("expected forwarding stub")
    page, fid, slot = struct.unpack_from("<IHH", stub, 1)
    target = (fid, page, slot)
    if target == source:
        raise ValueError("self reference")
    row, offset = _read(files, hashes, target, mirrors or {}, repairs, peer=source)
    decoded = decode_forwarded(row,source,fields,opaque_complex=opaque_complex,
                               allow_short_layout=allow_short_layout)
    return dict(status="forwarded_candidate", pages=repairs, source=source, target=target,
                source_offset=origin, target_offset=offset, stub_hex=stub[:9].hex(),
                source_sha256=hashes[source[:2]], target_sha256=hashes[target[:2]], **decoded)


def decode_forwarded(row, source, fields, *, opaque_complex=False, allow_short_layout=False):
    """Validate a bounded target slot against its originating RID and decode user columns."""
    if len(row) < 7 or row[:2] not in (b"\x32\0", b"\x72\0"):
        raise ValueError("unsupported forwarded record")
    fixed = u16(row, 2)
    if fixed < 4 or fixed+2 > len(row):
        raise ValueError("forwarded layout mismatch")
    stored = u16(row, fixed)
    if not 0 < stored <= len(fields) or (stored != len(fields) and not allow_short_layout):
        raise ValueError("forwarded layout mismatch")
    count_at = fixed + 2 + (stored+7)//8
    if count_at+2 > len(row):
        raise ValueError("missing variable directory")
    count = u16(row, count_at)
    last = count_at + 2*count
    if not count or last+2 > len(row):
        raise ValueError("invalid variable directory")
    final = u16(row, last)
    end = final & 0x7fff
    start = (u16(row, last-2) & 0x7fff) if count > 1 else last+2
    if not final & 0x8000 or not last+2 <= start == end-10 or end > len(row):
        raise ValueError("unsupported backlink layout")
    if row[end-8:end] != struct.pack("<IHH", source[1], source[0], source[2]):
        raise ValueError("nonreciprocal forwarding RID")
    record_end = end + (14 if row[0] & 0x40 else 0)
    if record_end > len(row):
        raise ValueError("truncated forwarded version tag")
    # Removing the hidden directory entry moves all variable offsets by two.
    user = bytearray(row[:last] + row[last+2:start])
    user[0] = 0x30
    struct.pack_into("<H", user, count_at, count-1)
    for at in range(count_at+2, last, 2):
        entry = u16(row, at)
        stop = entry & 0x7fff
        if not last+2 <= stop <= start:
            raise ValueError("invalid user variable range")
        struct.pack_into("<H", user, at, (entry & 0x8000) | (stop-2))
    values, consumed = decode(bytes(user), fields, opaque_complex=opaque_complex,
                              allow_short_layout=allow_short_layout)
    if consumed != len(user):
        raise ValueError("unclaimed record bytes")
    return dict(values=values,record_hex=row[:record_end].hex(),
                version_tag=row[end:record_end].hex() if record_end > end else None,
                stored_columns=stored, warnings=[i+1 for i, v in enumerate(values)
                                                if isinstance(v, dict) and "warning" in v])


def discover(files, hashes, fields, *, mirrors=None, opaque_complex=False,
             allow_short_layout=False, max_trials=1024):
    """Find forwarding stubs or reverse RIDs from the supplied heap pages.

    Scanned offsets are hints only. Re-read both records through recover()
    before exposing values, including when either directory is torn.
    """
    if type(max_trials) is not int or not 1 <= max_trials <= 65536:
        raise ValueError("invalid RID search budget")
    mirrors = mirrors or {}
    attempted = set()
    emitted = set()
    for fid, number in sorted(hashes):
        if fid not in files or not 0 < fid <= 32767 or not 0 <= number < 0xffffffff:
            raise ValueError("invalid file or page")
        if len(mirrors.get(fid, ())) > 7:
            raise ValueError("too many mirrors")
        for path in [files[fid], *mirrors.get(fid, ())]:
            try:
                with Path(path).open("rb") as stream:
                    stream.seek(number * PAGE)
                    page = stream.read(PAGE)
            except OSError:
                continue
            if len(page) != PAGE or page[:2] != b"\x01\x01" or page[3]:
                continue
            # Physical file position is a hint even with a damaged identity.
            # recover() must authenticate both complete pages and both RIDs.
            damaged_id = struct.unpack_from("<IH", page, 32) != (number, fid)
            candidate = page[:32] + struct.pack("<IH", number, fid) + page[38:]
            if hashlib.sha256(candidate).hexdigest() != hashes[fid, number]:
                recovered = _restore_count(candidate, hashes[fid, number])
                if recovered:
                    page = recovered[0]
            try:
                offsets, end = _slot_offsets(page)
            except ValueError:
                # Still scan the bounded data region for a backlink. The
                # full-page digest must validate the inferred directory.
                offsets, end = [], PAGE
            end = u16(page, 30) or end
            if not HEADER <= end <= PAGE - 2*len(offsets):
                continue
            hints = []
            for slot, pos in enumerate(offsets):
                if HEADER <= pos <= end-9 and page[pos] == 4:
                    hints.append(((fid, number, slot), "stub", pos))
            # A lost source slot is discoverable via the target's hidden
            # backlink even if the target directory was damaged too.
            if not offsets or damaged_id or any(HEADER <= pos < end and page[pos] in (50, 114) for pos in offsets) or any(
                    pos < HEADER or pos >= end for pos in offsets):
                for pos in range(HEADER, end-7):
                    src_page, src_file, slot = struct.unpack_from("<IHH", page, pos)
                    if ((src_file, src_page) in hashes and slot < (PAGE-HEADER)//9
                            and (src_file, src_page) != (fid, number)):
                        hints.append(((src_file, src_page, slot), "backlink", pos))
            for source, kind, pos in hints:
                if source in emitted:
                    continue
                target_hint = None
                if kind == "backlink":
                    preceding = [(p,i) for i,p in enumerate(offsets) if HEADER <= p < pos]
                    if preceding:
                        start, index = max(preceding)
                        if page[start] in (50,114):
                            target_hint = (fid, number, index)
                if (source, target_hint) in attempted:
                    continue
                if len(attempted) >= max_trials:
                    raise ValueError("RID search budget exhausted")
                attempted.add((source,target_hint))
                try:
                    result = recover(files, hashes, source, fields, mirrors=mirrors,
                                     opaque_complex=opaque_complex,
                                     allow_short_layout=allow_short_layout, target_hint=target_hint)
                except (ValueError, OSError, struct.error):
                    continue
                hint = dict(kind=kind, file=fid, page=number, offset=pos)
                if damaged_id:
                    hint["damaged_identity"] = True
                emitted.add(source)
                result["hint"] = hint
                yield result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("rid", nargs="*", type=int)
    parser.add_argument("--discover", action="store_true",
                        help="enumerate verified reciprocal RIDs in supplied pages")
    parser.add_argument("--file", nargs=3, action="append", required=True)
    parser.add_argument("--layout", required=True)
    parser.add_argument("--mirror", nargs=2, action="append", default=[], metavar=("ID", "PATH"))
    parser.add_argument("--opaque-complex", action="store_true",
                        help="retain complex column bytes with a warning")
    parser.add_argument("--allow-short-layout", action="store_true",
                        help="mark trailing columns absent from older rows as not stored")
    args = parser.parse_args()
    files, hashes = {}, {}
    try:
        for fid, path, spec in args.file:
            fid = int(fid)
            page, digest = spec.split(":", 1)
            key = (fid, int(page))
            if files.setdefault(fid, path) != path or key in hashes:
                raise ValueError("conflicting file or duplicate page")
            hashes[key] = digest
        mirrors = {}
        for fid, path in args.mirror:
            mirrors.setdefault(int(fid), []).append(path)
        options = dict(mirrors=mirrors, opaque_complex=args.opaque_complex,
                       allow_short_layout=args.allow_short_layout)
        fields = layout(args.layout)
        if args.discover and not args.rid:
            print(json.dumps(list(discover(files, hashes, fields, **options))))
        elif not args.discover and len(args.rid) == 3:
            print(json.dumps(recover(files, hashes, tuple(args.rid), fields, **options)))
        else:
            parser.error("supply FILE_ID PAGE SLOT or --discover")
    except (ValueError, OSError, struct.error) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
