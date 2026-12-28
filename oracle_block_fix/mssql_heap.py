"""Read-only SQL Server uncompressed rowstore evidence, given a physical layout."""
import argparse
import os
import tempfile
from contextlib import ExitStack
from pathlib import Path
import hashlib
import json
import re
import struct
import math
import uuid
from datetime import date
from collections import Counter

PAGE = 8192
HEADER = 96


_CODECS = {"cp936", "cp950", "cp932", "cp949", "cp1252", "cp1250", "cp1251", "cp1253", "cp1254", "cp1255", "cp1256", "cp1257", "cp1258", "utf8"}
_WIDTHS = {"datetime":8, "smalldatetime":4, "smallmoney":4, "money":8,
           "u8":1, "i16":2, "i32":4, "i64":8, "date":3, "uuid":16,
           "uniqueidentifier":16, "real":4, "float64":8}


_SPATIAL_NAMES = ("Point", "LineString", "Polygon", "MultiPoint", "MultiLineString",
                  "MultiPolygon", "GeometryCollection")


def _spatial(kind, raw):
    """Read inline SQL Server spatial v1. Preserve Z/M without projecting SRIDs."""
    pos = 0

    def read(fmt):
        nonlocal pos
        values = struct.unpack_from("<"+fmt, raw, pos)
        pos += struct.calcsize("<"+fmt)
        return values

    def require(ok):
        if not ok:
            raise ValueError("invalid spatial layout")

    srid, version, flags = read("iBB")
    compact = flags & 24
    require(version == 1 and flags < 32 and compact != 24 and flags & 4)
    count = {8:1, 16:2}[compact] if compact else read("I")[0]
    require(count <= (len(raw)-pos)//16)
    points = []
    for _ in range(count):
        x, y = read("dd")
        require(math.isfinite(x) and math.isfinite(y))
        if kind == "geography":
            # SQL Server stores latitude first. Export longitude first.
            require(-90 <= x <= 90 and -180 <= y <= 180)
            x, y = y, x
        points.append([x, y])
    axes = "XY"
    for flag, axis in ((1, "Z"), (2, "M")):
        if flags & flag:
            axes += axis
            for point in points:
                value, = read("d")
                require(not math.isinf(value))
                point.append(None if math.isnan(value) else value)

    if compact:
        root = 1 if compact == 8 else 2
        coords = points[0] if root == 1 else points
    else:
        n, = read("I")
        if not count:
            require(n == 0 and read("I")[0] == 1)
            parent, first, root = read("iiB")
            require(parent == first == -1 and 1 <= root <= len(_SPATIAL_NAMES)
                    and pos == len(raw))
            empty = {"geometries" if root == 7 else "coordinates": []}
            return dict(type=_SPATIAL_NAMES[root-1], srid=srid, axes=axes, **empty)
        require(0 < n <= count)
        figures = [read("BI") for _ in range(n)]
        require(figures[0][1] == 0)
        paths = []
        for i, (attr, start) in enumerate(figures):
            stop = figures[i+1][1] if i+1 < n else count
            require(start < stop <= count)
            paths.append(points[start:stop])
        total, = read("I")
        require(1 <= total <= n+1)
        shapes = [read("iiB") for _ in range(total)]
        parent, first, root = shapes[0]
        require(parent == -1 and first == 0 and 1 <= root <= 6)
        if root <= 3:
            require(total == 1)
            children = shapes
        else:
            children = shapes[1:]
            require(children and children[0][1] == 0)
            require(all(p == 0 and t == root-3 for p, _, t in children))
        objects = []
        for i, (_, start, typ) in enumerate(children):
            stop = children[i+1][1] if i+1 < len(children) else n
            require(0 <= start < stop <= n)
            if typ == 3:
                for j in range(start, stop):
                    require(figures[j][0] == (2 if j == start else 0))
                    require(len(paths[j]) >= 4 and paths[j][0][:2] == paths[j][-1][:2])
                objects.append(paths[start:stop])
            else:
                require(stop == start+1 and figures[start][0] == 1)
                path = paths[start]
                require(len(path) == 1 if typ == 1 else len(path) >= 2)
                objects.append(path[0] if typ == 1 else path)
        coords = objects if root > 3 else objects[0]
    require(pos == len(raw))
    return dict(type=_SPATIAL_NAMES[root-1], srid=srid, axes=axes, coordinates=coords)


def _value(kind, raw):
    """Decode only explicitly declared physical types, never infer collation."""
    if kind in ("geometry", "geography"):
        try:
            return _spatial(kind, raw)
        except (ValueError, struct.error):
            return dict(hex=raw.hex(), warning="invalid_or_unsupported_"+kind)
    if kind.startswith("bit:"):
        return bool(raw[0] & (1 << int(kind[-1])))
    if kind in ("smallmoney", "money"):
        amount = int.from_bytes(raw, "little", signed=True)
        units, fraction = divmod(abs(amount), 10000)
        return ("-" if amount < 0 else "") + f"{units}.{fraction:04d}"
    if kind in ("datetime", "smalldatetime"):
        if kind == "datetime":
            days, ticks = struct.unpack("<iI", raw)
            if ticks >= 86400*300:
                return dict(hex=raw.hex(), warning="invalid_datetime")
            # SQL Server displays 1/300-second ticks rounded to milliseconds.
            seconds, remainder = divmod(ticks, 300)
            suffix = ".%03d" % ((remainder*10+1)//3)
        else:
            days, minutes = struct.unpack("<HH", raw)
            if minutes >= 1440:
                return dict(hex=raw.hex(), warning="invalid_smalldatetime")
            seconds, suffix = minutes*60, ""
        ordinal = date(1900,1,1).toordinal()+days
        if not date(1753,1,1).toordinal() <= ordinal <= date.max.toordinal():
            return dict(hex=raw.hex(), warning="invalid_datetime")
        return (date.fromordinal(ordinal).isoformat() +
                f"T{seconds//3600:02}:{seconds//60%60:02}:{seconds%60:02}" + suffix)
    if kind.startswith("datetimeoffset:"):
        # The datetime2 payload is UTC. Shift whole minutes only so that
        # scale 7 never passes through Python's microsecond representation.
        offset = int.from_bytes(raw[-2:], "little", signed=True)
        scale = int(kind[-1])
        ticks = int.from_bytes(raw[:-5], "little")
        day_ticks = 86400 * 10**scale
        ordinal = int.from_bytes(raw[-5:-2], "little")+1
        if abs(offset) > 840 or ticks >= day_ticks or ordinal > date.max.toordinal():
            return dict(hex=raw.hex(), warning="invalid_datetimeoffset")
        delta, local = divmod(ticks + offset*60*10**scale, day_ticks)
        if not 1 <= ordinal+delta <= date.max.toordinal():
            return dict(hex=raw.hex(), warning="invalid_datetimeoffset")
        clock = _value("time:"+kind[-1], local.to_bytes(len(raw)-5, "little"))
        return (date.fromordinal(ordinal+delta).isoformat() + "T" + clock
                + ("-" if offset < 0 else "+")
                + f"{abs(offset)//60:02}:{abs(offset)%60:02}")
    if kind.startswith(("varchar:", "nvarchar:", "varbinary:")):
        parts = kind.split(":")
        if parts[1].isdigit():
            limit = int(parts[1]) * (2 if parts[0] == "nvarchar" else 1)
            if len(raw) > limit:
                return dict(hex=raw.hex(), warning="variable_field_exceeds_declared_width")
    if kind.startswith(("char:", "varchar:")):
        codec = kind.rsplit(":",1)[1]
        try:
            return raw.decode(codec, "strict")
        except UnicodeDecodeError:
            return dict(hex=raw.hex(), warning="invalid_"+codec)
    if kind in ("i16", "i32", "i64", "u8"):
        return int.from_bytes(raw, "little", signed=kind != "u8")
    if kind in ("uniqueidentifier", "uuid"):
        return str(uuid.UUID(bytes_le=bytes(raw)))
    if kind in ("real", "float64"):
        value = struct.unpack("<f" if kind == "real" else "<d", raw)[0]
        if math.isfinite(value):
            return value
        return dict(hex=raw.hex(), warning="nonfinite_float")
    if kind.startswith("decimal:"):
        _, precision, scale = kind.split(":")
        magnitude = int.from_bytes(raw[1:], "little")
        if raw[0] not in (0, 1) or magnitude >= 10**int(precision):
            return dict(hex=raw.hex(), warning="invalid_decimal")
        scale = int(scale)
        digits = str(magnitude).zfill(scale+1)
        if scale:
            digits = digits[:-scale]+"."+digits[-scale:]
        return ("-" if raw[0] == 0 and magnitude else "") + digits
    if kind == "date" or kind.startswith(("time:", "datetime2:")):
        parts = []
        if kind != "date":
            scale = int(kind.split(":")[1])
            width = 3 + (scale >= 3) + (scale >= 5)
            seconds, frac = divmod(int.from_bytes(raw[:width], "little"), 10**scale)
            if seconds >= 86400:
                return dict(hex=raw.hex(), warning="invalid_time")
            clock = f"{seconds//3600:02}:{seconds//60%60:02}:{seconds%60:02}"
            parts.append(clock + (f".{frac:0{scale}d}" if scale else ""))
        if not kind.startswith("time:"):
            ordinal = int.from_bytes(raw[-3:], "little")+1
            if ordinal > date.max.toordinal():
                return dict(hex=raw.hex(), warning="invalid_date")
            parts.insert(0, date.fromordinal(ordinal).isoformat())
        return "T".join(parts)
    if kind in ("utf8", "nvarchar") or kind.startswith(("nchar:", "nvarchar:")):
        try:
            return raw.decode("utf-8" if kind == "utf8" else "utf-16-le")
        except UnicodeDecodeError:
            return dict(hex=raw.hex(), warning="invalid_utf8" if kind == "utf8" else "invalid_utf16")
    return raw.hex()


def layout(spec):
    fields = []
    bit = 0
    for item in spec.split(","):
        # Consecutive physical BIT columns share one byte per eight
        # logical columns. Each still has an independent NULL flag.
        if item == "bit":
            fields.append((f"bit:{bit}", int(bit == 0)))
            bit = (bit+1) % 8
            continue
        bit = 0
        if item in ("var", "nvarchar", "utf8", "geometry", "geography"):
            width = 0
        elif re.fullmatch(r"(nvarchar|varbinary):[1-9][0-9]{0,3}", item):
            kind, limit = item.split(":")
            if int(limit) > (4000 if kind == "nvarchar" else 8000):
                raise ValueError("invalid_variable_width")
            width = 0
        elif re.fullmatch(r"(char:[1-9][0-9]{0,3}|varchar(?::[1-9][0-9]{0,3})?):[a-z0-9]+", item):
            if item.rsplit(":",1)[1] not in _CODECS:
                raise ValueError("unsupported_code_page")
            width = int(item.split(":")[1]) if item.startswith("char:") else 0
            if item.count(":") == 2 and int(item.split(":")[1]) > 8000:
                raise ValueError("invalid_char_width")
        elif item in _WIDTHS:
            width = _WIDTHS[item]
        elif re.fullmatch(r"nchar:[1-9][0-9]{0,3}", item):
            width = 2*int(item.split(":")[1])
            if width > 8000:
                raise ValueError("invalid_nchar_width")
        elif re.fullmatch(r"(time|datetime2|datetimeoffset):[0-7]", item):
            scale = int(item[-1])
            width = 3 + (scale >= 3) + (scale >= 5)
            width += {"time":0, "datetime2":3, "datetimeoffset":5}[item.split(":")[0]]
        elif re.fullmatch(r"decimal:[0-9]{1,2}:[0-9]{1,2}", item):
            precision, scale = map(int, item.split(":")[1:])
            if not 0 <= scale <= precision <= 38 or not precision:
                raise ValueError("invalid_decimal_layout")
            width = 5 + 4*sum(precision > threshold for threshold in (9,19,28))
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


def _variable(kind, width):
    return width == 0 and not kind.startswith("bit:")


def _fixed_bytes(data, pos, width):
    return data[pos:pos+width] if width else data[pos-1:pos]


def decode(data, fields, *, evidence=None, ghosts=False, opaque_complex=False,
           allow_short_layout=False):
    if len(data) < 4:
        raise ValueError("unsupported_record")
    status = data[0] & ~0x40
    if ghosts and status in (0x1c, 0x3c):
        status &= ~12
    if status not in (0x10, 0x30) or data[1]:
        raise ValueError("unsupported_record")
    fixed = u16(data, 2)
    stored = u16(data, fixed)
    absent = 0
    if allow_short_layout and 0 < stored < len(fields):
        absent = len(fields)-stored
        fields = fields[:stored]
    if fixed != 4 + sum(w for _, w in fields) or u16(data, fixed) != len(fields):
        raise ValueError("layout_mismatch")
    bitmap = fixed + 2
    cursor = bitmap + (len(fields) + 7) // 8
    if cursor > len(data):
        raise ValueError("short_bitmap")
    version_bytes = 14 if data[0] & 0x40 else 0
    payload_end = len(data)-version_bytes
    if cursor > payload_end:
        raise ValueError("short_version_tag")
    # Fixed fields remain addressable even when the variable directory is torn.
    if evidence is not None:
        pos = 4
        for i, (kind, width) in enumerate(fields):
            if _variable(kind, width):
                continue
            raw = _fixed_bytes(data, pos, width)
            pos += width
            evidence[str(i+1)] = None if data[bitmap+i//8] & (1 << (i%8)) else _value(kind, raw)
    ends = []
    if data[0] & 0x20:
        if cursor+2 > payload_end:
            raise ValueError("short_variable_count")
        n = u16(data, cursor)
        if n > sum(_variable(k,w) for k,w in fields):
            raise ValueError("unexpected_variable_count")
        cursor += 2
        if cursor + 2*n > payload_end:
            raise ValueError("short_variable_directory")
        ends = [u16(data, cursor + 2*i) for i in range(n)]
        cursor += 2*n
        # A corrupt end offset compromises both adjoining values. A later
        # pair of intact boundaries can still delimit an independent suffix.
        if evidence is not None:
            variables = [(i, kind) for i,(kind,w) in enumerate(fields) if _variable(kind,w)]
            bounds = [end & 0x7fff if opaque_complex else end for end in ends]
            suffix = {}
            for j in range(n-1, -1, -1):
                i, kind = variables[j]
                start = bounds[j-1] if j else cursor
                end = bounds[j]
                null = bool(data[bitmap+i//8] & (1 << (i%8)))
                complex_field = bool(ends[j] & 0x8000)
                if not cursor <= start <= end <= payload_end or (null and (start != end or complex_field)):
                    break
                raw = data[start:end]
                if complex_field:
                    suffix[str(i+1)] = dict(hex=raw.hex(), warning="opaque_complex")
                else:
                    suffix[str(i+1)] = None if null else _value(kind, raw)
            if suffix and j > 0:
                # Stop the forward walk at the first invalid interval. Never
                # reuse bytes already claimed by an intact prefix.
                prefix_end = cursor
                for k in range(j):
                    i = variables[k][0]
                    null = bool(data[bitmap+i//8] & (1 << (i%8)))
                    if (not prefix_end <= bounds[k] <= payload_end
                            or (null and (bounds[k] != prefix_end or ends[k] & 0x8000))):
                        break
                    prefix_end = bounds[k]
                if bounds[j] >= prefix_end:
                    evidence.update(suffix)
    pos = 4
    variable = 0
    values = []
    for i, (kind, width) in enumerate(fields):
        null = bool(data[bitmap + i//8] & (1 << (i % 8)))
        complex_field = False
        if not _variable(kind, width):
            raw = _fixed_bytes(data, pos, width)
            pos += width
        else:
            if variable >= len(ends) and not null:
                raise ValueError("missing_variable")
            end = ends[variable] if variable < len(ends) else cursor
            variable += 1
            if end & 0x8000:
                if not opaque_complex or null:
                    raise ValueError("complex_variable")
                complex_field = True
                end &= 0x7fff
            if not cursor <= end <= len(data) or (null and end != cursor):
                raise ValueError("bad_variable_range")
            if end > payload_end:
                raise ValueError("short_version_tag")
            raw = data[cursor:end]
            cursor = end
        if complex_field:
            values.append(dict(hex=raw.hex(), warning="opaque_complex"))
        else:
            values.append(None if null else _value(kind, raw))
        if evidence is not None and _variable(kind, width):
            evidence[str(i+1)] = values[-1]
    values.extend(dict(warning="not_stored") for _ in range(absent))
    return values, cursor + version_bytes


def _slot_offsets(data):
    count = u16(data, 22)
    boundary = PAGE - count*2
    if boundary < HEADER or count > (PAGE-HEADER)//9:
        raise ValueError("invalid_slot_count")
    return [u16(data, PAGE-2*i-2) for i in range(count)], boundary


def inspect_page(data, number, file_id, fields, *, ghosts=False, opaque_complex=False,
                 allow_short_layout=False, slots=None):
    if len(data) != PAGE:
        raise ValueError("short_page")
    if data[:2] != b"\x01\x01" or data[3]:
        raise ValueError("unsupported_page")
    if struct.unpack_from("<IH", data, 32) != (number, file_id):
        raise ValueError("identity_mismatch")
    offsets, boundary = _slot_offsets(data)
    free_data = u16(data, 30)
    if free_data:
        if not HEADER <= free_data <= boundary:
            raise ValueError("invalid_free_data")
        boundary = free_data
    counts = Counter(offsets)
    valid = sorted(off for off in counts if HEADER <= off < boundary)
    limits = dict(zip(valid, valid[1:] + [boundary]))
    report = dict(page=number, file_id=file_id, page_sha256=hashlib.sha256(data).hexdigest(),
                  integrity="unchecked", rows=[], rejected=[])
    if slots:
        report["rejected"].extend(dict(slot=slot, error="slot_missing")
                                  for slot in sorted(slots) if slot >= len(offsets))
    for slot, off in enumerate(offsets):
        if slots and slot not in slots:
            continue
        evidence = {}
        try:
            if off not in limits:
                raise ValueError("slot_outside_page_body")
            if counts[off] != 1:
                raise ValueError("duplicate_slot")
            values, length = decode(data[off:limits[off]], fields, evidence=evidence,
                                    ghosts=ghosts, opaque_complex=opaque_complex,
                                    allow_short_layout=allow_short_layout)
            raw = data[off:off+length]
            report["rows"].append(dict(slot=slot, offset=off, length=length,
                                       file_offset=number*PAGE + off, values=values,
                                       raw=raw.hex(), row_sha256=hashlib.sha256(raw).hexdigest()))
            if data[off] & 0x40:
                report["rows"][-1]["version_tag"] = data[off+length-14:off+length].hex()
            if data[off] & 14 == 12:
                report["rows"][-1]["ghost"] = True
        except ValueError as exc:
            rejection = dict(slot=slot, offset=off, error=str(exc))
            if evidence:
                span = data[off:limits[off]]
                rejection.update(partial_columns=evidence, candidate=True,
                                 candidate_span=[off, limits[off]],
                                 candidate_sha256=hashlib.sha256(span).hexdigest())
                if data[off] & 14 == 12:
                    rejection["ghost"] = True
            report["rejected"].append(rejection)
    report["warnings"] = [dict(slot=row["slot"], column=i, warning=v["warning"])
                          for row in report["rows"] for i,v in enumerate(row["values"],1)
                          if isinstance(v,dict) and "warning" in v]
    report["incomplete"] = bool(report["warnings"] or report["rejected"])
    return report


def _pages(args, slots):
    ranges = []
    for token in args.pages:
        if not re.fullmatch(r"[0-9]+(:[0-9]+)?",token):
            raise ValueError("invalid_page_range")
        left, sep, right = token.partition(":")
        start = int(left)
        stop = int(right) if sep else start+1
        if not 0 <= start < stop <= 2**32:
            raise ValueError("invalid_page_range")
        ranges.append(range(start, stop))
    pending = {}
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
                if any(entry.get(k) for k in ("error", "incomplete", "rejected", "warnings", "export_error")):
                    if any(n in pages for pages in ranges):
                        continue
                    selection = slots
                    if not selection and "requested_slots" in entry:
                        requested = entry["requested_slots"]
                        if (not isinstance(requested, list) or not requested or any(
                                type(slot) is not int or not 0 <= slot < (PAGE-HEADER)//9
                                for slot in requested)):
                            raise ValueError("invalid_retry_slot_selection")
                        selection = set(requested)
                    if args.retry_affected_slots and not slots and not (
                            entry.get("error") or entry.get("export_error")):
                        affected = set()
                        for key in ("rejected", "warnings"):
                            records = entry.get(key, [])
                            if not isinstance(records, list):
                                raise ValueError("invalid_retry_slot_evidence")
                            for record in records:
                                slot = record.get("slot") if isinstance(record, dict) else None
                                if type(slot) is not int or not 0 <= slot < (PAGE-HEADER)//9:
                                    raise ValueError("invalid_retry_slot_evidence")
                                affected.add(slot)
                        if affected and selection and not affected <= selection:
                            raise ValueError("retry_slot_evidence_outside_selection")
                        selection = affected or selection
                    if n in pending:
                        previous = pending[n]
                        selection = previous | selection if previous and selection else set()
                    pending[n] = selection
    def requests():
        seen = set()
        for pages in ranges:
            for n in pages:
                if n not in seen:
                    seen.add(n)
                    yield n, slots
        yield from pending.items()

    return requests()


def _normalized_page_header(raw, identity=None):
    header = b"\x01\x01" + raw[2:3] + b"\x00"
    if identity is None:
        return header + raw[4:]
    return header + raw[4:32] + identity + raw[38:]


def _repair(parts, digest, number, file_id):
    """Combine independent reads only when the trusted full-page hash agrees."""
    from itertools import product
    full = [(idx, data) for idx, start, data in parts if len(data) == PAGE]
    if len(full) >= 3:
        vote = bytearray()
        for column in zip(*(data for _, data in full)):
            value, count = Counter(column).most_common(1)[0]
            if count * 2 <= len(full):
                break
            vote.append(value)
        if len(vote) == PAGE and hashlib.sha256(vote).hexdigest() == digest:
            return vote, dict(method="vote", inputs=[idx for idx, _ in full])

    if len(full) == 3:
        # Different bits of the same byte may be damaged in each replica.
        a, b, c = (int.from_bytes(data, "little") for _, data in full)
        voted = ((a & b) | (a & c) | (b & c)).to_bytes(PAGE, "little")
        if hashlib.sha256(voted).hexdigest() == digest:
            return voted, dict(method="bit_vote", inputs=[idx for idx, _ in full])
    elif len(full) > 3:
        vote = bytearray()
        for column in zip(*(data for _, data in full)):
            if all(value == column[0] for value in column):
                vote.append(column[0])
                continue
            value = 0
            for bit in (1 << i for i in range(8)):
                ones = sum(bool(item & bit) for item in column)
                if ones * 2 == len(full):
                    break
                if ones * 2 > len(full):
                    value |= bit
            else:
                vote.append(value)
                continue
            break
        if len(vote) == PAGE and hashlib.sha256(vote).hexdigest() == digest:
            return vote, dict(method="bit_vote", inputs=[idx for idx, _ in full])

    cuts = set(range(0, PAGE+1, 512))
    for _, start, data in parts:
        cuts.update((start, start+len(data)))
    cuts = sorted(cuts)
    options = []
    missing = 0
    for lo, hi in zip(cuts, cuts[1:]):
        choices = {}
        for idx, start, data in parts:
            if start <= lo and hi <= start+len(data):
                choices.setdefault(data[lo-start:hi-start], idx)
        if not choices:
            missing += hi-lo
            choices[bytes(hi-lo)] = None
        options.append(list(choices.items()))
    identity = struct.pack("<IH", number, file_id)
    header_covered = any(start == 0 and len(data) >= 38 for _, start, data in parts)
    for trial, selection in enumerate(product(*options), 1):
        if trial > 4096:
            raise ValueError("repair_search_limit")
        candidate = b"".join(data for data, _ in selection)
        matches = hashlib.sha256(candidate).hexdigest() == digest
        repaired_header = ""
        if not matches and not missing:
            if candidate[32:38] != identity and len({idx for _, idx in selection}) > 1:
                patched = candidate[:32]+identity+candidate[38:]
                if hashlib.sha256(patched).hexdigest() == digest and not any(
                        raw == candidate for _, raw in full):
                    candidate = patched
                    repaired_header = "_identity"
        if not (matches or repaired_header) and len({idx for _, idx in selection if idx is not None}) > 1:
            if candidate[:2] != b"\x01\x01" or candidate[3]:
                same_identity = candidate[32:38] == identity
                if (same_identity and not candidate[3]) or (header_covered and (same_identity or not missing)):
                    patched = _normalized_page_header(candidate, None if same_identity else identity)
                    if hashlib.sha256(patched).hexdigest() == digest and not any(
                            raw == candidate for _, raw in full):
                        repaired_header = ("_page_header_identity" if not same_identity else
                                           "_page_header" if candidate[3] else "_page_kind")
                        candidate = patched
        if matches or repaired_header:
            spans = []
            for lo, hi, (_, idx) in zip(cuts, cuts[1:], selection):
                if spans and spans[-1]["copy"] == idx:
                    spans[-1]["stop"] = hi
                else:
                    spans.append(dict(copy=idx, start=lo, stop=hi))
            if missing:
                method = "zero_fill" if all(len(c) == 1 for c in options) else "sparse_slices"
                return candidate, dict(method=method+repaired_header, missing_bytes=missing, spans=spans,
                                       inputs=list(dict.fromkeys(idx for idx, _, _ in parts)), trials=trial)
            method = "sectors" if len(full) == len(parts) else "slices"
            return candidate, dict(method=method+repaired_header,
                                   spans=spans, trials=trial)
    if missing:
        raise ValueError("uncovered_page_range")
    if len(full) == 2:
        # Two torn copies may both be wrong within one 512-byte sector.
        # Only splice at equal-byte boundaries. At most 254 new candidates.
        (first, left), (second, right) = full
        runs = []
        for pos, (a, b) in enumerate(zip(left, right)):
            if a != b:
                if runs and runs[-1][1] == pos:
                    runs[-1][1] += 1
                else:
                    runs.append([pos, pos+1])
                    if len(runs) > 8:
                        break
        else:
            for mask in range(1, (1 << len(runs))-1):
                candidate = bytearray(left)
                patches = []
                for bit, (lo, hi) in enumerate(runs):
                    if mask & (1 << bit):
                        candidate[lo:hi] = right[lo:hi]
                        patches.append([lo, hi])
                if hashlib.sha256(candidate).hexdigest() == digest:
                    return candidate, dict(method="runs", inputs=[first, second],
                                           ranges_from_second=patches)
    if len(full) >= 3:
        runs = []
        for pos, column in enumerate(zip(*(data for _, data in full))):
            if not all(value == column[0] for value in column):
                if runs and runs[-1][1] == pos:
                    runs[-1][1] += 1
                else:
                    runs.append([pos, pos+1])
                    if len(runs) > 8:
                        break
        else:
            variants = [list({data[lo:hi]: idx for idx, data in full}.items()) for lo, hi in runs]
            candidate = bytearray(full[0][1])
            from itertools import islice
            for selection in islice(product(*variants), 256):
                spans = []
                for (lo, hi), (data, idx) in zip(runs, selection):
                    candidate[lo:hi] = data
                    spans.append(dict(copy=idx, start=lo, stop=hi))
                if hashlib.sha256(candidate).hexdigest() == digest:
                    return candidate, dict(method="multi_copy_runs", spans=spans)
    if len(full) == 1:
        idx, raw = full[0]
        sectors = [raw[i:i+512] for i in range(0, PAGE, 512)]
        for shift in range(1, len(sectors)):
            candidate = raw[shift*512:] + raw[:shift*512]
            if hashlib.sha256(candidate).hexdigest() == digest:
                return candidate, dict(method="rotate", inputs=[idx], left_sectors=shift)
        for a in range(len(sectors)):
            for b in range(a+1, len(sectors)):
                if sectors[a] == sectors[b]:
                    continue
                sectors[a], sectors[b] = sectors[b], sectors[a]
                candidate = b"".join(sectors)
                if hashlib.sha256(candidate).hexdigest() == digest:
                    return candidate, dict(method="swap", inputs=[idx], sectors=[a,b])
                sectors[a], sectors[b] = sectors[b], sectors[a]
    raise ValueError("digest_mismatch")


def _index_carve(stream, file_id, hashes):
    """Scan even across buffer boundaries. A signature alone never admits a page."""
    from itertools import chain
    found = {}
    exact = set()
    identity_budget = 8192
    kind_budget = 8192
    compound_budget = 8192
    file_budget = 8192
    targets = {int(key): value.lower() for key, value in hashes.items()
               if re.fullmatch(r"0|[1-9][0-9]{0,9}", key) and int(key) < 2**32
               and isinstance(value, str) and re.fullmatch("[0-9a-fA-F]{64}", value)}
    file_bytes = struct.pack("<H", file_id)

    def remember(number, offset, *, verified=False):
        offsets = found.setdefault(number, [])
        if verified:
            found[number] = [offset, *(old for old in offsets if old != offset)][:4]
        elif offset not in offsets and len(offsets) < 4:
            offsets.append(offset)

    def has_heap_directory(data, pos):
        count = u16(data, pos+22)
        return (0 < count <= (PAGE-HEADER)//9
                and HEADER <= u16(data, pos+PAGE-2) < PAGE-2*count)

    carry = b""
    while True:
        origin = stream.tell() - len(carry)
        chunk = stream.read(65536)
        if not chunk:
            # The carry contains the only possible short fragment at EOF.
            pos = carry.find(b"\x01\x01")
            while 0 <= pos <= len(carry) - HEADER:
                number, fid = struct.unpack_from("<IH", carry, pos+32)
                if fid == file_id and number in targets and number not in exact:
                    remember(number, origin+pos)
                pos = carry.find(b"\x01\x01", pos+1)
            anchor = carry.find(file_bytes, 36)
            while 0 <= anchor <= len(carry) - HEADER + 36:
                pos = anchor - 36
                number, = struct.unpack_from("<I", carry, pos+32)
                if (number in targets and number not in exact
                        and carry[pos:pos+2] != b"\x01\x01"):
                    remember(number, origin+pos)
                anchor = carry.find(file_bytes, anchor+1)
            return found
        data = carry + chunk
        pos = data.find(b"\x01\x01")
        while 0 <= pos <= len(data)-PAGE:
            number, fid = struct.unpack_from("<IH", data, pos+32)
            raw = data[pos:pos+PAGE]
            if fid == file_id and number in targets and number not in exact:
                if hashlib.sha256(raw).hexdigest() == targets[number]:
                    found[number] = [origin+pos]
                    exact.add(number)
                    if len(exact) == len(targets):
                        return found
                    pos = data.find(b"\x01\x01", pos+1)
                    continue
                if not raw[3]:
                    remember(number, origin+pos)
                elif hashlib.sha256(raw[:3] + b"\x00" + raw[4:]).hexdigest() == targets[number]:
                    remember(number, origin+pos, verified=True)
            if ((not raw[3] and u16(raw, 22) and identity_budget)
                    or (raw[3] and compound_budget and has_heap_directory(data, pos))):
                # Try the captured page number first, then other requested
                # pages, even when the captured number belongs to the manifest.
                for expected in chain((number,), targets):
                    if expected not in targets or expected in exact or (expected == number and fid == file_id):
                        continue
                    identity = struct.pack("<I", expected) + file_bytes
                    if raw[3]:
                        compound_budget -= 1
                        patched = _normalized_page_header(raw, identity)
                    else:
                        identity_budget -= 1
                        patched = raw[:32] + identity + raw[38:]
                    if hashlib.sha256(patched).hexdigest() == targets[expected]:
                        remember(expected, origin+pos, verified=True)
                        break
                    if not (compound_budget if raw[3] else identity_budget):
                        break
            pos = data.find(b"\x01\x01", pos+1)
        # File/page identity anchors the search even if neither signature byte survived.
        anchor = data.find(file_bytes, 36) if kind_budget or compound_budget else -1
        while anchor >= 0 and anchor - 36 <= len(data)-PAGE and (kind_budget or compound_budget):
            pos = anchor - 36
            if data[pos:pos+2] != b"\x01\x01":
                number, = struct.unpack_from("<I", data, pos+32)
                if kind_budget and number in targets and number not in exact:
                    kind_budget -= 1
                    patched = _normalized_page_header(data[pos:pos+PAGE])
                    if hashlib.sha256(patched).hexdigest() == targets[number]:
                        remember(number, origin+pos, verified=True)
                        anchor = data.find(file_bytes, anchor+1)
                        continue
                if compound_budget and has_heap_directory(data, pos):
                    raw = data[pos:pos+PAGE]
                    for expected, digest in targets.items():
                        if expected == number or expected in exact:
                            continue
                        compound_budget -= 1
                        patched = _normalized_page_header(raw, struct.pack("<IH", expected, file_id))
                        if hashlib.sha256(patched).hexdigest() == digest:
                            remember(expected, origin+pos, verified=True)
                            break
                        if not compound_budget:
                            break
            anchor = data.find(file_bytes, anchor+1)
        # Header version and page number can survive even when type and file ID do not.
        pos = data.find(b"\x01") if file_budget else -1
        while 0 <= pos <= len(data)-PAGE and file_budget:
            if data[pos+1] != 1:
                number, fid = struct.unpack_from("<IH", data, pos+32)
                if (number in targets and number not in exact and fid != file_id
                        and has_heap_directory(data, pos)):
                    file_budget -= 1
                    patched = _normalized_page_header(data[pos:pos+PAGE], struct.pack("<IH", number, file_id))
                    if hashlib.sha256(patched).hexdigest() == targets[number]:
                        remember(number, origin+pos, verified=True)
            pos = data.find(b"\x01", pos+1)
        carry = data[-(PAGE-1):]


def _sources(stack, args, hashes):
    specs = [(path, 0, False) for path in [args.file, *args.mirror]]
    for offset, path in args.slice:
        if not re.fullmatch("[0-9]{1,14}", offset) or int(offset) >= PAGE * 2**32:
            raise ValueError("invalid_slice_offset")
        specs.append((path, int(offset), False))
    specs.extend((path, 0, True) for path in args.carve)
    if len(specs) > 32:
        raise ValueError("too_many_sources")
    for path, base, carve in specs:
        try:
            stream = stack.enter_context(open(path, "rb", buffering=0))
            locations = _index_carve(stream, args.file_id, hashes) if carve else None
        except OSError:
            yield None, base, None
        else:
            yield stream, base, locations


def _structural_candidates(raw, number, file_id, fields):
    """Yield in-memory alternatives only for authentication by full-page hash."""
    from itertools import islice, permutations

    def patch(pos, fmt, *args):
        data = bytearray(raw)
        struct.pack_into("<"+fmt, data, pos, *args)
        return data

    if raw[:2] != b"\x01\x01":
        # This entry point only reads version-1, type-1 data pages.
        yield "page_kind", patch(0, "BB", 1, 1)
    if raw[3]:
        candidate = patch(3, "B", 0)
        candidate[:2] = b"\x01\x01"
        yield "page_header", candidate
    if struct.unpack_from("<IH", raw, 32) != (number, file_id):
        yield "identity", patch(32,"IH",number,file_id)
    identity = struct.unpack_from("<IH", raw, 32)
    if (raw[:2] != b"\x01\x01" or raw[3]) and identity != (number, file_id):
        candidate = patch(32, "IH", number, file_id)
        candidate[:2], candidate[3] = b"\x01\x01", 0
        yield "page_header_identity", candidate
    fixed = 4 + sum(width for _,width in fields)
    variables = [i for i,(kind,width) in enumerate(fields) if _variable(kind,width)]
    bitmap = fixed+2
    cursor = bitmap+(len(fields)+7)//8
    count = u16(raw,22)
    max_slots = (PAGE-HEADER)//9
    # An intact directory can outlive the count field. Only use entries
    # pointing to recognizable uncompressed rows with the supplied layout.
    def plausible(pos, limit):
        return (HEADER <= pos and pos+cursor <= limit and
                raw[pos] & ~0x40 in (0x10,0x30,0x1c,0x3c) and not raw[pos+1]
                and u16(raw,pos+2) == fixed and u16(raw,pos+fixed) == len(fields))

    offsets = set()
    for i in range(1,max_slots+1):
        pos = u16(raw,PAGE-2*i)
        if not plausible(pos,PAGE-2*i) or pos in offsets:
            break
        offsets.add(pos)
    if offsets and len(offsets) != count:
        yield "slot_count", patch(22,"H",len(offsets))
    if not 1 <= count <= max_slots:
        return
    boundary = PAGE-2*count
    slots = [u16(raw,PAGE-2*i-2) for i in range(count)]
    counts = Counter(slots)
    lost = [i for i,pos in enumerate(slots)
            if counts[pos] != 1 or not HEADER <= pos <= boundary-cursor]
    # A bad slot can still point inside the data area. Try relocating it
    # separately from a damaged row header at the original location.
    suspect = [i for i,pos in enumerate(slots) if not plausible(pos,boundary)]
    if not lost and 1 <= len(suspect) <= 6:
        lost = suspect
    if lost:
        if len(lost) > 6:
            return
        kept = {pos for i,pos in enumerate(slots) if i not in lost}
        found = []
        for pos in range(HEADER,boundary-cursor+1):
            if pos in kept or not plausible(pos,boundary):
                continue
            try:
                decode(raw[pos:boundary],fields,ghosts=True,opaque_complex=True)
            except ValueError:
                continue
            found.append(pos)
        # Physical row order need not agree with slot order.
        for choice in islice(permutations(found,len(lost)),720):
            data = bytearray(raw)
            for index,pos in zip(lost,choice):
                struct.pack_into("<H",data,PAGE-2*index-2,pos)
            yield "directory", data
        if any(not HEADER <= pos <= boundary-cursor for pos in slots):
            return

    ordered = sorted(slots)
    layout_page = bytearray(raw)
    null_page = bytearray(raw)
    occupied_null_page = bytearray(raw)
    intervals = []
    count_candidates = []
    status_candidates = []
    compound_status_candidates = []
    for pos,limit in zip(ordered,ordered[1:]+[boundary]):
        if pos+cursor > limit:
            continue
        struct.pack_into("<H",layout_page,pos+2,fixed)
        struct.pack_into("<H",layout_page,pos+fixed,len(fields))
        if not plausible(pos,limit):
            if u16(raw,pos+2) == fixed and u16(raw,pos+fixed) == len(fields):
                # Fixed layout and an intact slot independently locate
                # the two status bytes, including ghost/version flags.
                status_candidates.append(pos)
            elif raw[pos] & ~0x40 not in (0x10, 0x30, 0x1c, 0x3c) or raw[pos+1]:
                compound_status_candidates.append(pos)
            continue
        n = 0
        if raw[pos] & 0x20:
            if pos+cursor+2 > limit:
                continue
            n = u16(raw,pos+cursor)
            start = cursor+2+2*n
            stop = limit-pos-(14 if raw[pos] & 0x40 else 0)
            count_candidates.append((pos, n, stop))
            if n > len(variables) or start > stop:
                continue
            ends = [u16(raw,pos+cursor+2+2*j) & 0x7fff for j in range(n)]
            for j,end in enumerate(ends):
                lo = ends[j-1] if j else start
                hi = ends[j+1] if j+1<n else stop
                address = pos+cursor+2+2*j
                if start <= lo <= hi <= stop:
                    intervals.append((address, lo, hi, end, u16(raw, address) & 0x8000))
                    if lo < end <= hi:
                        index = variables[j]
                        occupied_null_page[pos+bitmap+index//8] &= ~(1 << (index%8))
        # Omitted variable suffix columns must be NULL. Never infer NULL
        # solely from an empty value with a stored end offset.
        for index in variables[n:]:
            null_page[pos+bitmap+index//8] |= 1 << (index%8)
    if layout_page != raw:
        yield "row_layout", layout_page
    if null_page != raw:
        yield "null_bitmap", null_page
    intervals.sort(key=lambda item: item[2]-item[1])
    for address, lo, hi, stored, flags in intervals:
        if not lo <= stored <= hi:
            for end in range(lo, hi+1):
                yield "variable_end", patch(address, "H", flags | end)
    if occupied_null_page != raw:
        yield "occupied_null_bitmap", occupied_null_page
    for pos in status_candidates:
        for kind in (0x10, 0x30, 0x1c, 0x3c):
            for version in (0, 0x40):
                yield "row_status", patch(pos, "BB", kind | version, 0)
    for pos in islice(compound_status_candidates, 16):
        for kind in (0x10, 0x30, 0x1c, 0x3c):
            for version in (0, 0x40):
                candidate = patch(pos, "BBH", kind | version, 0, fixed)
                struct.pack_into("<H", candidate, pos+fixed, len(fields))
                yield "row_status_layout", candidate
    for pos, stored, stop in count_candidates:
        needed = max((j+1 for j, index in enumerate(variables)
                      if not raw[pos+bitmap+index//8] & (1 << (index%8))), default=0)
        directory = cursor+2
        maximum = min(len(variables), (stop-directory)//2)
        if maximum < needed:
            continue
        if needed == 0 and stored != 0:
            yield "variable_count", patch(pos+cursor, "H", 0)
        if not maximum:
            continue
        first = u16(raw, pos+directory) & 0x7fff
        previous = directory
        for count_guess in range(1, maximum+1):
            end = u16(raw, pos+directory+2*(count_guess-1)) & 0x7fff
            if not previous <= end <= stop or first < directory+2*count_guess:
                break
            previous = end
            if count_guess >= needed and count_guess != stored:
                yield "variable_count", patch(pos+cursor, "H", count_guess)
    # A torn end can remain monotone and silently move bytes between two
    # values, so probe splits only after the structural errors above.
    for address, lo, hi, stored, flags in intervals:
        if lo <= stored <= hi:
            for end in range(lo, hi+1):
                if end != stored:
                    yield "variable_split", patch(address, "H", flags | end)


def _metadata_candidates(raw, number, file_id, fields):
    """Try slot and row metadata which can look valid after corruption."""
    from itertools import islice

    if (raw[:2] != b"\x01\x01" or raw[3]
            or struct.unpack_from("<IH", raw, 32) != (number, file_id)):
        return
    try:
        offsets, boundary = _slot_offsets(raw)
    except ValueError:
        return
    if len(set(offsets)) != len(offsets) or any(not HEADER <= off < boundary for off in offsets):
        return

    ordered = sorted(offsets)
    rows = list(zip(ordered, ordered[1:]+[boundary]))
    bitmap_bytes = []
    variable_ends = []
    statuses = []
    occupied = []
    for pos, stop in rows:
        data = raw[pos:stop]
        if len(data) < 7 or data[0] & ~0x40 not in (0x10, 0x30, 0x1c, 0x3c) or data[1]:
            continue
        fixed = u16(data, 2)
        if not 4 <= fixed <= len(data)-3:
            continue
        stored = u16(data, fixed)
        if not 1 <= stored <= len(fields) or fixed != 4+sum(w for _, w in fields[:stored]):
            continue
        bitmap = fixed+2
        directory = bitmap+(stored+7)//8
        if directory > len(data):
            continue
        statuses.append(pos)
        bitmap_bytes.extend((pos+bitmap+i, min(8, stored-8*i))
                            for i in range((stored+7)//8))
        if data[0] & 0x20 and directory+2 <= len(data):
            count = u16(data, directory)
            if (count <= sum(_variable(k, w) for k, w in fields[:stored])
                    and directory+2+2*count <= len(data)):
                variable_ends.extend(pos+directory+2+2*i for i in range(count))
        try:
            _, length = decode(data, fields, ghosts=True, opaque_complex=True,
                               allow_short_layout=True)
        except ValueError:
            continue
        occupied.append((pos, length))

    def patch(offset, fmt, *values):
        candidate = bytearray(raw)
        struct.pack_into("<"+fmt, candidate, offset, *values)
        return candidate

    if len(occupied) == len(rows):
        # Allocation metadata is inferred only when each slot's extent is known.
        free_data = max((pos+length for pos, length in occupied), default=HEADER)
        free_count = boundary-HEADER-sum(length for _, length in occupied)
        old_count, old_data = struct.unpack_from("<HH", raw, 28)
        if old_data != free_data:
            yield "free_data", patch(30, "H", free_data)
        if old_count != free_count:
            yield "free_count", patch(28, "H", free_count)
        if old_count != free_count and old_data != free_data:
            yield "free_space", patch(28, "HH", free_count, free_data)

    # Separate quotas keep each kind of evidence available on a dense page.
    splits = ((i, i+gap) for gap in range(1, len(offsets))
              for i in range(len(offsets)-gap))
    for left, right in islice(splits, 512):
        candidate = patch(PAGE-2*left-2, "H", offsets[right])
        struct.pack_into("<H", candidate, PAGE-2*right-2, offsets[left])
        yield "slot_transposition", candidate
    for off in islice(statuses, 128):
        for flag in (0x40, 0x20, 0x0c):
            yield "row_status_flag", patch(off, "B", raw[off] ^ flag)
    for off in islice(variable_ends, 256):
        yield "variable_storage_flag", patch(off, "H", u16(raw, off) ^ 0x8000)
    bits = ((off, bit) for off, count in bitmap_bytes for bit in range(count))
    for off, bit in islice(bits, 256):
        yield "row_null_flag", patch(off, "B", raw[off] ^ (1 << bit))


def _layout_candidates(parts):
    """Try physical rearrangements before interpreting damaged row offsets."""
    from itertools import permutations
    full = [(idx, data) for idx, start, data in parts if not start and len(data) == PAGE]
    for idx, data in full:
        work = bytearray(PAGE)
        work[::2], work[1::2] = data[:PAGE//2], data[PAGE//2:]
        yield bytes(work), dict(method="byte_lanes", inputs=[idx])
        work[::2], work[1::2] = data[1::2], data[::2]
        yield bytes(work), dict(method="word_swap", inputs=[idx])
        for lane in range(4):
            work[lane::4] = data[3-lane::4]
        yield bytes(work), dict(method="dword_swap", inputs=[idx])
        for lane in range(4):
            work[lane::4] = data[lane*(PAGE//4):(lane+1)*(PAGE//4)]
        yield bytes(work), dict(method="four_byte_lanes", inputs=[idx])

        sectors = [data[i:i+512] for i in range(0, PAGE, 512)]
        if len(full) > 1:
            for shift in range(1, len(sectors)):
                yield data[shift*512:]+data[:shift*512], dict(method="rotate", inputs=[idx], left_sectors=shift)
        yield b"".join(reversed(sectors)), dict(method="reverse_sectors", inputs=[idx])
        yield b"".join(sectors[i ^ 1] for i in range(len(sectors))), dict(
            method="adjacent_sectors", inputs=[idx])
        half = len(sectors)//2
        for parity in (0, 1):
            merged = sectors.copy()
            merged[parity::2] = sectors[:half]
            merged[1-parity::2] = sectors[half:]
            yield b"".join(merged), dict(method="stripe_merge", inputs=[idx], first_lane=parity)
        for i, sector in enumerate(sectors):
            if any(sector):
                start = i*512
                yield (data[:start]+bytes(512)+data[start+512:],
                       dict(method="zero_sector", inputs=[idx], sector=i))

    # The seam can be inside the overlap of two truncated fragments.
    for (a, start, left), (b, origin, right) in permutations(parts, 2):
        if start or not origin or origin + len(right) != PAGE or origin >= len(left):
            continue
        for cut in range(origin + 1, len(left)):
            if left[cut-1] != right[cut-1-origin]:
                yield left[:cut]+right[cut-origin:], dict(method="slice_seam", inputs=[a,b], cut=cut)

    # A continuous disagreement can hide a seam inside one sector.
    # Enumerate only distinct prefix/suffix combinations.
    for (a, left), (b, right) in permutations(full, 2):
        if left == right:
            continue
        for cut in range(1, PAGE):
            if left[cut-1] != right[cut-1]:
                yield left[:cut]+right[cut:], dict(method="torn_join", inputs=[a,b], cut=cut)


def _page_locations(sources, page, attempts):
    for index, (stream, base, locations) in enumerate(sources):
        if stream is None:
            attempts.append(dict(copy=index, error="source_unavailable"))
            continue
        if locations is not None:
            offsets = locations.get(page, ())
            if not offsets:
                attempts.append(dict(copy=index, error="page_not_found"))
            for offset in offsets:
                yield index, stream, 0, offset, True
            continue
        start = max(0, base-page*PAGE)
        if start >= PAGE:
            attempts.append(dict(copy=index, error="outside_slice"))
            continue
        yield index, stream, start, max(0, page*PAGE-base), False


def _sector_moves(full):
    for index, raw in full:
        sectors = [raw[i:i+512] for i in range(0, PAGE, 512)]
        for source, sector in enumerate(sectors):
            remaining = sectors[:source]+sectors[source+1:]
            for dest in range(len(sectors)):
                if dest != source:
                    yield index, source, dest, b"".join(remaining[:dest]+[sector]+remaining[dest:])


def _compound_layout_candidates(full, number, file_id):
    """Propose capture layouts for independently authenticated heap pages."""
    identity = struct.pack("<IH", number, file_id)
    for index, raw in full:
        fixed = bytearray(PAGE)
        fixed[1::2], fixed[::2] = raw[:PAGE//2], raw[PAGE//2:]
        yield fixed, dict(method="odd_first_byte_lanes", inputs=[index])

        sectors = [raw[i:i+512] for i in range(0, PAGE, 512)]
        width = len(sectors)//4
        yield b"".join(sectors[lane*width+i] for i in range(width) for lane in range(4)), dict(
            method="four_sector_stripes", inputs=[index])

        fixed[::2], fixed[1::2] = raw[1::2], raw[::2]
        for cut in range(512, PAGE, 512):
            if fixed[cut:cut+2] == b"\x01\x01" and fixed[cut+32:cut+38] == identity:
                yield fixed[cut:]+fixed[:cut], dict(
                    method="word_swap_sector_rotation", inputs=[index], left_bytes=cut)

        wrapped = raw+raw[:len(identity)-1]
        pos = wrapped.find(identity)
        while pos >= 0:
            cut = (pos-32) % PAGE
            if cut % 512 and wrapped[cut:cut+2] == b"\x01\x01":
                yield raw[cut:]+raw[:cut], dict(method="byte_rotation", inputs=[index], left_bytes=cut)
            pos = wrapped.find(identity, pos+1)


def _overlapping_slice_candidates(parts, *, complete_prefix=False):
    """Mix separated disagreement runs inside two complementary captures."""
    from itertools import islice, permutations, product

    pairs = ((left, right) for left, right in permutations(parts, 2)
             if left[1] == 0 and 0 < right[1] < len(left[2])
             and (len(left[2]) == PAGE) == complete_prefix
             and right[1] + len(right[2]) == PAGE)
    for (a, _, left), (b, origin, right) in islice(pairs, 64):
        runs = []
        for pos in range(origin, len(left)):
            if left[pos] != right[pos-origin]:
                if runs and pos == runs[-1][1]:
                    runs[-1][1] += 1
                else:
                    runs.append([pos, pos+1])
                    if len(runs) > 8:
                        break
        if not 2 <= len(runs) <= 8:
            continue
        base = left + right[len(left)-origin:]
        for choices in product((False, True), repeat=len(runs)):
            if all(choices) or not any(choices):
                continue
            candidate = bytearray(base)
            patches = [interval for interval, take in zip(runs, choices) if take]
            for lo, hi in patches:
                candidate[lo:hi] = right[lo-origin:hi-origin]
            yield candidate, dict(method="slice_runs", inputs=[a, b], ranges_from_second=patches)


def _sector_swaps(full):
    from itertools import combinations

    for index, raw in full:
        sectors = [raw[i:i+512] for i in range(0, PAGE, 512)]
        for a, b in combinations(range(len(sectors)), 2):
            if sectors[a] != sectors[b]:
                candidate = sectors.copy()
                candidate[a], candidate[b] = sectors[b], sectors[a]
                yield index, a, b, b"".join(candidate)


def _read_page(sources, page, digest, attempts, file_id, fields):
    parts = []
    for index, stream, start, offset, carved in _page_locations(sources, page, attempts):
        try:
            stream.seek(offset)
            data = stream.read(PAGE-start)
        except OSError:
            attempts.append(dict(copy=index, error="io_error"))
            continue
        if len(data) == PAGE and (digest is None or hashlib.sha256(data).hexdigest() == digest):
            detail = dict(method="carve", source_offset=offset) if carved else None
            return data, index, detail
        attempts.append(dict(copy=index, error="short_page" if len(data) < PAGE else "digest_mismatch",
                             source_offset=offset, page_offset=start, length=len(data)))
        if data and digest is not None:
            parts.append((index, start, data))
    if not parts:
        raise ValueError(attempts[-1]["error"])
    try:
        data, detail = _repair(parts, digest, page, file_id)
    except ValueError:
        # Independent hash budgets keep physical and structural alternatives available.
        from itertools import islice
        for trial, (candidate, detail) in enumerate(islice(_layout_candidates(parts), 2048), 1):
            if hashlib.sha256(candidate).hexdigest() == digest:
                detail["trials"] = trial
                return candidate, None, detail
        for trial, (candidate, detail) in enumerate(islice(_overlapping_slice_candidates(parts), 256), 1):
            if hashlib.sha256(candidate).hexdigest() == digest:
                detail["trials"] = trial
                return candidate, None, detail
        # Existing recovery candidates retain their budget and precedence.
        limit_reached = False
        full = [(idx, raw) for idx, start, raw in parts if not start and len(raw) == PAGE]
        for search in (_compound_layout_candidates(full, page, file_id),
                       _overlapping_slice_candidates(parts, complete_prefix=True)):
            for trial, (candidate, detail) in enumerate(islice(search, 256), 1):
                if hashlib.sha256(candidate).hexdigest() == digest:
                    detail["trials"] = trial
                    return candidate, None, detail
        for generator, limit in ((_structural_candidates, 1024), (_metadata_candidates, 2048)):
            candidates = ((idx, method, candidate) for idx, raw in full
                          for method, candidate in generator(raw, page, file_id, fields))
            for trials, (idx, method, candidate) in enumerate(candidates, 1):
                if trials > limit:
                    limit_reached = True
                    break
                if hashlib.sha256(candidate).hexdigest() == digest:
                    return candidate, None, dict(method=method, inputs=[idx], trials=trials)
        for trial, (idx, src, dst, candidate) in enumerate(islice(_sector_moves(full), 1024), 1):
            if hashlib.sha256(candidate).hexdigest() == digest:
                return candidate, None, dict(method="sector_move", inputs=[idx],
                                             sector=src, destination=dst, trials=trial)
        if len(full) > 1:
            for trial, (idx, a, b, candidate) in enumerate(islice(_sector_swaps(full), 1024), 1):
                if hashlib.sha256(candidate).hexdigest() == digest:
                    return candidate, None, dict(method="swap", inputs=[idx], sectors=[a, b], trials=trial)
        if limit_reached:
            raise ValueError("structural_search_limit")
        raise
    return data, None, detail


def _unique_manifest_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate_manifest_key")
        result[key] = value
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file")
    parser.add_argument("pages", nargs="*", help="page number or half-open start:stop")
    parser.add_argument("--file-id", required=True, type=int)
    parser.add_argument("--layout", required=True, help="physical order: bit (consecutive packed group),u8,i16,i32,i64,date,datetime,smalldatetime,time:S,datetime2:S,datetimeoffset:S,money,smallmoney,char:N:CODEC,varchar:CODEC or varchar:N:CODEC (CODEC: cp936/cp950/cp932/cp949/cp1250-1258/utf8),decimal:P:S,uuid,real,float64,nchar:N,nvarchar or nvarchar:N,varbinary:N,utf8,geometry,geography (inline spatial v1),var,raw:N")
    parser.add_argument("--ghosts", action="store_true", help="include marked ghost data records as evidence")
    parser.add_argument("--opaque-complex", action="store_true", help="keep complex variable bytes opaque and decode neighbors")
    parser.add_argument("--allow-short-layout", action="store_true", help="accept older physical prefixes with absent trailing columns")
    parser.add_argument("--strict",action="store_true",help="fail on invalid values as well as rejected rows")
    parser.add_argument("--slot", type=int, action="append", default=[],
                        help="recover only this zero-based slot on each selected page, repeatable")
    parser.add_argument("--summary",action="store_true")
    parser.add_argument("--retry",help="retry failed or incomplete pages from previous JSONL")
    parser.add_argument("--retry-affected-slots", action="store_true",
                        help="within --retry, select slots reported as rejected or warned")
    parser.add_argument("--mirror",action="append",default=[],help="same-snapshot MDF/NDF copy")
    parser.add_argument("--slice", nargs=2, action="append", default=[], metavar=("OFFSET","PATH"),
                        help="raw fragment at decimal byte offset in the original file")
    parser.add_argument("--carve", action="append", default=[],
                        help="scan displaced heap pages by identity, including damaged candidates for hash-verified repair")
    parser.add_argument("--export-pages", type=Path,
                        help="new directory for hash-verified, identity-checked physical pages")
    parser.add_argument("--hashes",help="trusted JSON with file_id and pages mapping decimal page to SHA-256; enables bounded heap structure repair")
    args = parser.parse_intermixed_args()
    if not 1 <= args.file_id <= 32767 or not (args.pages or args.retry):
        parser.error("expected valid file id and pages or --retry")
    if any(not 0 <= slot < (PAGE-HEADER)//9 for slot in args.slot):
        parser.error("invalid slot number")
    if args.retry_affected_slots and not args.retry:
        parser.error("--retry-affected-slots requires --retry")
    slots = set(args.slot)
    if (args.mirror or args.slice or args.carve or args.export_pages) and not args.hashes:
        parser.error("alternate sources and page export require --hashes")
    hashes = None
    totals = dict(pages=0, rows=0, partial_rows=0, rejected=0, warnings=0, fallback=0, errors=0)
    failed = False
    try:
        fields = layout(args.layout)
        if args.hashes:
            with open(args.hashes,encoding="utf-8") as f:
                spec = json.load(f, object_pairs_hook=_unique_manifest_keys)
            if (not isinstance(spec,dict) or type(spec.get("file_id")) is not int
                    or spec["file_id"] != args.file_id or not isinstance(spec.get("pages"),dict)):
                raise ValueError("invalid_manifest")
            hashes = spec["pages"]
        requests = _pages(args, slots)
        with ExitStack() as stack:
            sources = list(_sources(stack, args, hashes))
            if args.export_pages:
                args.export_pages.mkdir(mode=0o700)
            for page, page_slots in requests:
                totals["pages"] += 1
                attempts = []
                try:
                    if hashes is not None:
                        digest = hashes.get(str(page))
                        if not isinstance(digest,str) or not re.fullmatch("[0-9a-fA-F]{64}",digest):
                            raise ValueError("missing_or_invalid_digest")
                    data, index, detail = _read_page(
                        sources, page, digest.lower() if hashes is not None else None, attempts, args.file_id, fields)
                    report = inspect_page(data,page,args.file_id,fields, ghosts=args.ghosts,
                                          opaque_complex=args.opaque_complex,
                                          allow_short_layout=args.allow_short_layout, slots=page_slots)
                    if args.ghosts:
                        totals["ghosts"] = totals.get("ghosts",0) + sum(
                            bool(row.get("ghost")) for row in report["rows"])
                    if detail:
                        report["repair"] = detail
                    report["selected_copy"] = index
                    if hashes is not None:
                        report["integrity"] = "sha256_matched"
                    if args.export_pages:
                        # Export the authenticated physical image even if the
                        # caller's layout cannot decode every row.
                        dest = args.export_pages / f"{args.file_id}-{page}.page"
                        try:
                            with tempfile.NamedTemporaryFile(dir=args.export_pages) as out:
                                out.write(data)
                                out.flush()
                                os.link(out.name, dest)
                        except OSError as exc:
                            report.update(export_error=str(exc), incomplete=True)
                            totals["errors"] += 1
                            failed = True
                        else:
                            report["exported_page"] = str(dest)
                    totals["fallback"] += int(index != 0)
                    for k in ("rows","warnings","rejected"):
                        totals[k] += len(report[k])
                    totals["partial_rows"] += sum("partial_columns" in r for r in report["rejected"])
                    failed |= bool(report["rejected"] or (args.strict and report["warnings"]))
                except (OSError,ValueError) as exc:
                    failed = True
                    totals["errors"] += 1
                    report = dict(page=page,file_id=args.file_id,error=str(exc),incomplete=True)
                if page_slots:
                    report["requested_slots"] = sorted(page_slots)
                print(json.dumps(dict(report,layout=args.layout,attempts=attempts)))
    except (OSError,ValueError) as exc:
        parser.error(str(exc))
    if args.summary:
        print(json.dumps(dict(summary=totals)))
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
