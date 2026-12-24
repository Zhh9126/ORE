"""Read-only SQL Server uncompressed rowstore evidence, given a physical layout."""
import argparse
from contextlib import ExitStack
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


def decode(data, fields, *, evidence=None):
    if len(data) < 4 or data[0] not in (0x10, 0x30) or data[1]:
        raise ValueError("unsupported_record")
    fixed = u16(data, 2)
    if fixed != 4 + sum(w for _, w in fields) or u16(data, fixed) != len(fields):
        raise ValueError("layout_mismatch")
    bitmap = fixed + 2
    cursor = bitmap + (len(fields) + 7) // 8
    if cursor > len(data):
        raise ValueError("short_bitmap")
    # Fixed fields remain addressable even when the variable directory is torn.
    if evidence is not None:
        pos = 4
        for i, (kind, width) in enumerate(fields):
            if not width:
                continue
            raw = data[pos:pos+width]
            pos += width
            value = int.from_bytes(raw, "little", signed=True) if kind in ("i32","i64") else raw.hex()
            evidence[str(i+1)] = None if data[bitmap+i//8] & (1 << (i%8)) else value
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
        if evidence is not None and not width:
            evidence[str(i+1)] = values[-1]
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
        evidence = {}
        try:
            if off not in limits:
                raise ValueError("slot_outside_page_body")
            if counts[off] != 1:
                raise ValueError("duplicate_slot")
            values, length = decode(data[off:limits[off]], fields, evidence=evidence)
            report["rows"].append(dict(slot=slot, offset=off, length=length,
                                       file_offset=number*PAGE + off, values=values,
                                       raw=data[off:off+length].hex()))
        except ValueError as exc:
            rejection = dict(slot=slot, offset=off, error=str(exc))
            if evidence:
                rejection.update(partial_columns=evidence, candidate=True)
            report["rejected"].append(rejection)
    report["warnings"] = [dict(slot=row["slot"], column=i, warning=v["warning"])
                          for row in report["rows"] for i,v in enumerate(row["values"],1)
                          if isinstance(v,dict) and "warning" in v]
    report["incomplete"] = bool(report["warnings"] or report["rejected"])
    return report


def _pages(args):
    seen = set()
    for token in args.pages:
        if not re.fullmatch(r"[0-9]+(:[0-9]+)?",token):
            raise ValueError("invalid_page_range")
        left, sep, right = token.partition(":")
        start = int(left)
        stop = int(right) if sep else start+1
        if not 0 <= start < stop <= 2**32:
            raise ValueError("invalid_page_range")
        for n in range(start, stop):
            if n not in seen:
                seen.add(n)
                yield n
    if args.retry:
        with open(args.retry, encoding="utf-8") as prior:
            for line in prior:
                entry = json.loads(line)
                if not isinstance(entry, dict):
                    raise ValueError("invalid_retry_record")
                if "summary" in entry:
                    continue
                n = entry.get("page")
                if (entry.get("file_id") != args.file_id or entry.get("layout") != args.layout
                        or type(n) is not int or not 0 <= n < 2**32):
                    raise ValueError("retry_identity_mismatch")
                if n not in seen and any(entry.get(k) for k in ("error","incomplete","rejected","warnings")):
                    seen.add(n)
                    yield n


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file")
    parser.add_argument("pages", nargs="*", help="page number or half-open start:stop")
    parser.add_argument("--file-id", required=True, type=int)
    parser.add_argument("--layout", required=True, help="physical order, e.g. i32,nvarchar,var,raw:8")
    parser.add_argument("--strict",action="store_true",help="fail on invalid text as well as rejected rows")
    parser.add_argument("--summary",action="store_true")
    parser.add_argument("--retry",help="retry failed or incomplete pages from previous JSONL")
    parser.add_argument("--mirror",action="append",default=[],help="same-snapshot MDF/NDF copy")
    parser.add_argument("--hashes",help="trusted JSON with file_id and pages mapping decimal page to SHA-256")
    args = parser.parse_args()
    if not 1 <= args.file_id <= 32767 or not (args.pages or args.retry):
        parser.error("expected valid file id and pages or --retry")
    if args.mirror and not args.hashes:
        parser.error("--mirror requires --hashes")
    hashes = None
    totals = dict(pages=0, rows=0, partial_rows=0, rejected=0, warnings=0, fallback=0, errors=0)
    failed = False
    try:
        fields = layout(args.layout)
        if args.hashes:
            with open(args.hashes,encoding="utf-8") as f:
                spec = json.load(f)
            if (not isinstance(spec,dict) or type(spec.get("file_id")) is not int
                    or spec["file_id"] != args.file_id or not isinstance(spec.get("pages"),dict)):
                raise ValueError("invalid_manifest")
            hashes = spec["pages"]
        with ExitStack() as stack:
            sources = [stack.enter_context(open(p,"rb",buffering=0)) for p in [args.file,*args.mirror]]
            for page in _pages(args):
                totals["pages"] += 1
                attempts = []
                try:
                    if hashes is not None:
                        digest = hashes.get(str(page))
                        if not isinstance(digest,str) or not re.fullmatch("[0-9a-fA-F]{64}",digest):
                            raise ValueError("missing_or_invalid_digest")
                    for index, source in enumerate(sources):
                        try:
                            source.seek(page*PAGE)
                            data = source.read(PAGE)
                        except OSError:
                            reason = "io_error"
                        else:
                            if len(data) != PAGE:
                                reason = "short_page"
                            elif hashes is not None and hashlib.sha256(data).hexdigest() != digest.lower():
                                reason = "digest_mismatch"
                            else:
                                break
                        attempts.append(dict(copy=index,error=reason))
                    else:
                        raise ValueError(attempts[-1]["error"])
                    report = inspect_page(data,page,args.file_id,fields)
                    report["selected_copy"] = index
                    if hashes is not None:
                        report["integrity"] = "sha256_matched"
                    totals["fallback"] += int(index != 0)
                    for k in ("rows","warnings","rejected"):
                        totals[k] += len(report[k])
                    totals["partial_rows"] += sum("partial_columns" in r for r in report["rejected"])
                    failed |= bool(report["rejected"] or (args.strict and report["warnings"]))
                except (OSError,ValueError) as exc:
                    failed = True
                    totals["errors"] += 1
                    report = dict(page=page,file_id=args.file_id,error=str(exc),incomplete=True)
                print(json.dumps(dict(report,layout=args.layout,attempts=attempts)))
    except (OSError,ValueError) as exc:
        parser.error(str(exc))
    if args.summary:
        print(json.dumps(dict(summary=totals)))
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
