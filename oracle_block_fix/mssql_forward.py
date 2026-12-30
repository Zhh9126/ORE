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


def _read(files, hashes, rid, mirrors, repairs):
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
        restored = _restore_slot(data, slot, hashes[fid, page])
        if restored:
            data, pos = restored
            repairs.append(dict(file=fid, page=page, copy=i,
                                repair=dict(method="rid_slot", slot=slot, offset=pos)))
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
            allow_short_layout=False):
    """Require a reciprocal RID in the last complex variable field.

    Support the 10-byte backlink variant with or without a 14-byte version tag.
    Preserve the evidence separately from the normalized user column image.
    """
    repairs = []
    stub, origin = _read(files, hashes, source, mirrors or {}, repairs)
    if len(stub) < 9 or stub[0] != 4:
        raise ValueError("expected forwarding stub")
    page, fid, slot = struct.unpack_from("<IHH", stub, 1)
    target = (fid, page, slot)
    if target == source:
        raise ValueError("self reference")
    row, offset = _read(files, hashes, target, mirrors or {}, repairs)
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
    return dict(status="forwarded_candidate", pages=repairs, source=source, target=target,
                source_offset=origin, target_offset=offset, values=values,
                stub_hex=stub[:9].hex(), record_hex=row[:record_end].hex(),
                version_tag=row[end:record_end].hex() if record_end > end else None,
                stored_columns=stored, warnings=[i+1 for i, v in enumerate(values)
                                                if isinstance(v, dict) and "warning" in v],
                source_sha256=hashes[source[:2]], target_sha256=hashes[target[:2]])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("rid", nargs=3, type=int)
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
        print(json.dumps(recover(files, hashes, tuple(args.rid), layout(args.layout),
                                 mirrors=mirrors, opaque_complex=args.opaque_complex,
                                 allow_short_layout=args.allow_short_layout)))
    except (ValueError, OSError, struct.error) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
