"""Read-only SQL Server uncompressed rowstore evidence, given a physical layout."""
import argparse
import hashlib
import json
import re
import struct
from collections import Counter

PAGE = 8192
HEADER = 96


def layout(spec):
    fields = []
    for item in spec.split(","):
        if item in ("var", "nvarchar"):
            width = 0
        elif item in ("i32", "i64"):
            width = int(item[1:]) // 8
        elif re.fullmatch(r"raw:[1-9][0-9]{0,3}", item):
            width = int(item[4:])
        else:
            raise ValueError("unsupported_field")
        fields.append((item, width))
    if len(fields) > 1024 or sum(w for _, w in fields) > 8056:
        raise ValueError("layout_too_large")
    return fields


def u16(data, pos):
    if pos + 2 > len(data):
        raise ValueError("short_field")
    return struct.unpack_from("<H", data, pos)[0]


def decode(data, fields):
    if len(data) < 4 or data[0] not in (0x10, 0x30) or data[1]:
        raise ValueError("unsupported_record")
    fixed = u16(data, 2)
    if fixed != 4 + sum(w for _, w in fields) or u16(data, fixed) != len(fields):
        raise ValueError("layout_mismatch")
    bitmap = fixed + 2
    cursor = bitmap + (len(fields) + 7) // 8
    if cursor > len(data):
        raise ValueError("short_bitmap")
    ends = []
    if data[0] & 0x20:
        n = u16(data, cursor)
        if n > sum(w == 0 for _, w in fields):
            raise ValueError("unexpected_variable_count")
        cursor += 2
        ends = [u16(data, cursor + 2*i) for i in range(n)]
        cursor += 2*n
    pos = 4
    variable = 0
    values = []
    for i, (kind, width) in enumerate(fields):
        null = bool(data[bitmap + i//8] & (1 << (i % 8)))
        if width:
            raw = data[pos:pos+width]
            pos += width
        else:
            if variable >= len(ends) and not null:
                raise ValueError("missing_variable")
            end = ends[variable] if variable < len(ends) else cursor
            variable += 1
            if end & 0x8000:
                raise ValueError("complex_variable")
            if not cursor <= end <= len(data) or (null and end != cursor):
                raise ValueError("bad_variable_range")
            raw = data[cursor:end]
            cursor = end
        if null:
            values.append(None)
        elif kind in ("i32", "i64"):
            values.append(int.from_bytes(raw, "little", signed=True))
        elif kind == "nvarchar":
            try:
                values.append(raw.decode("utf-16-le"))
            except UnicodeDecodeError:
                values.append(dict(hex=raw.hex(), warning="invalid_utf16"))
        else:
            values.append(raw.hex())
    return values, cursor


def inspect_page(data, number, file_id, fields):
    if len(data) != PAGE:
        raise ValueError("short_page")
    if data[:2] != b"\x01\x01" or data[3]:
        raise ValueError("unsupported_page")
    if struct.unpack_from("<IH", data, 32) != (number, file_id):
        raise ValueError("identity_mismatch")
    count = u16(data, 22)
    boundary = PAGE - count*2
    if boundary < HEADER or count > (PAGE-HEADER)//9:
        raise ValueError("invalid_slot_count")
    offsets = [u16(data, PAGE-2*i-2) for i in range(count)]
    counts = Counter(offsets)
    valid = sorted(off for off in counts if HEADER <= off < boundary)
    limits = dict(zip(valid, valid[1:] + [boundary]))
    report = dict(page=number, file_id=file_id, page_sha256=hashlib.sha256(data).hexdigest(),
                  integrity="unchecked", rows=[], rejected=[])
    for slot, off in enumerate(offsets):
        try:
            if off not in limits:
                raise ValueError("slot_outside_page_body")
            if counts[off] != 1:
                raise ValueError("duplicate_slot")
            values, length = decode(data[off:limits[off]], fields)
            report["rows"].append(dict(slot=slot, offset=off, length=length,
                                       file_offset=number*PAGE + off, values=values,
                                       raw=data[off:off+length].hex()))
        except ValueError as exc:
            report["rejected"].append(dict(slot=slot, offset=off, error=str(exc)))
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file")
    parser.add_argument("pages", nargs="+", type=int)
    parser.add_argument("--file-id", required=True, type=int)
    parser.add_argument("--layout", required=True, help="physical order, e.g. i32,nvarchar,var,raw:8")
    args = parser.parse_args()
    if not 1 <= args.file_id <= 32767:
        parser.error("invalid file id")
    try:
        fields = layout(args.layout)
    except ValueError as exc:
        parser.error(str(exc))
    failed = False
    with open(args.file, "rb", buffering=0) as source:
        for page in args.pages:
            try:
                if not 0 <= page < 2**32:
                    raise ValueError("invalid_page_number")
                source.seek(page*PAGE)
                report = inspect_page(source.read(PAGE), page, args.file_id, fields)
                failed |= bool(report["rejected"])
            except (OSError, ValueError) as exc:
                failed = True
                report = dict(page=page, file_id=args.file_id, error=str(exc))
            print(json.dumps(report))
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
