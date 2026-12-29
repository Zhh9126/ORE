"""Experimental little-endian UHeap physical record extraction.

Run python -m pgrec.ustore RELATION --directory-offset N --page 0.
Supply the byte offset of the first RowPtr from the producer's page dump.
No automatic format detection, UNDO reconstruction or visibility inference.
"""
import argparse
import hashlib
import json
import struct

BLOCK = 8192
HEADER = struct.Struct("<IBBHHB")


def extract(page, directory_offset, block=0, slot=None, sha256=None):
    """Return normal physical tuples and rejected slots for one relation block."""
    if len(page) != BLOCK or block < 0:
        raise ValueError("expected a complete 8 KiB block and nonnegative block number")
    digest = hashlib.sha256(page).hexdigest()
    if sha256 is not None and digest != sha256.lower():
        raise ValueError("page digest mismatch")
    lower, upper, special, version, _, count = struct.unpack_from("<6H", page, 12)
    if (version & 0xff00 != BLOCK or not 2 <= count <= 128 or
            not 52 + 16 * count <= directory_offset <= lower <= upper <= special <= BLOCK
            or directory_offset % 4 or lower % 4):
        raise ValueError("inconsistent UHeap geometry or TD count")
    size = (lower - directory_offset) // 4
    if slot is not None and not 1 <= slot <= size:
        raise ValueError("slot outside directory")
    base, multi = struct.unpack_from("<QQ", page, 32)
    errors = {}
    spans = []
    for index in range(1, size + 1):
        pos = directory_offset + 4 * (index - 1)
        word, = struct.unpack_from("<I", page, pos)
        offset, state, length = word & 32767, (word >> 15) & 3, word >> 17
        if state != 1:
            if word or slot == index:
                errors[index] = f"non-normal RowPtr state {state}"
        elif length < HEADER.size or offset < upper or offset + length > special:
            errors[index] = "invalid tuple extent"
        else:
            spans.append((offset, offset + length, index))

    # Check all pointers before filtering, including aliases of the requested row.
    farthest = owner = 0
    for start, end, index in sorted(spans):
        if start < farthest:
            errors[index] = errors[owner] = "overlapping tuple extents"
        if end > farthest:
            farthest, owner = end, index

    rows = []
    for start, end, index in spans:
        if index in errors or (slot is not None and index != slot):
            continue
        raw = page[start:end]
        xid, td, locker, flags, flags2, hoff = HEADER.unpack_from(raw)
        if td > count or not HEADER.size <= hoff <= len(raw):
            errors[index] = "invalid TD reference or header length"
            continue
        rows.append(dict(slot=index, file_offset=block * BLOCK + start,
                         length=len(raw), short_xid=xid, td_id=td,
                         locker_byte=locker, flags=flags, flags2=flags2,
                         hoff=hoff, payload_hex=raw[hoff:].hex(), tuple_hex=raw.hex(),
                         tuple_sha256=hashlib.sha256(raw).hexdigest()))
    return dict(block=block, page_sha256=digest, page_version=version,
                td_count=count, xid_base=base, multi_base=multi,
                directory_offset=directory_offset, slot_count=size,
                visibility="unknown", rows=rows,
                rejected=[dict(slot=i, reason=reason) for i, reason in sorted(errors.items())
                          if slot is None or i == slot])


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("relation")
    parser.add_argument("--directory-offset", required=True, type=int)
    parser.add_argument("--page", type=int, default=0)
    parser.add_argument("--slot", type=int)
    parser.add_argument("--sha256", help="expected digest of this block")
    args = parser.parse_args(argv)
    try:
        with open(args.relation, "rb") as source:
            source.seek(args.page * BLOCK)
            page = source.read(BLOCK)
        report = extract(page, args.directory_offset, args.page, args.slot, args.sha256)
    except (ValueError, OSError, OverflowError) as exc:
        parser.error(str(exc))
    print(json.dumps(report))
    return int(bool(report["rejected"]))


if __name__ == "__main__":
    raise SystemExit(main())
