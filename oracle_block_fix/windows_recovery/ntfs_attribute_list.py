"""Conservative NTFS ATTRIBUTE_LIST parsing and extension-record resolution.

Resident and bounded nonresident ATTRIBUTE_LIST values are handled when source-volume geometry is supplied.
No compression/encryption, deleted-cluster reuse or arbitrary directory index reconstruction is performed.
"""
import struct

from .ntfs_mft import NtfsError, restore_fixups


class AttributeListError(NtfsError):
    """Malformed or unsupported NTFS ATTRIBUTE_LIST data."""


def parse_attribute_list(value, *, max_entries=100000):
    """Parse a resident ATTRIBUTE_LIST value into validated references."""
    if not isinstance(value, (bytes, bytearray, memoryview)):
        raise AttributeListError("ATTRIBUTE_LIST value must be bytes-like")
    if not isinstance(max_entries, int) or isinstance(max_entries, bool) or max_entries < 0:
        raise AttributeListError("max_entries must be a non-negative integer")
    data = memoryview(value)
    entries, offset = [], 0
    while offset < len(data):
        if len(data) - offset < 26:
            if all(byte == 0 for byte in data[offset:]):
                break
            raise AttributeListError("truncated ATTRIBUTE_LIST entry header")
        kind = struct.unpack_from("<I", data, offset)[0]
        if kind == 0xFFFFFFFF:
            if any(data[offset:]):
                raise AttributeListError("non-zero bytes after ATTRIBUTE_LIST terminator")
            break
        length = struct.unpack_from("<H", data, offset + 4)[0]
        name_length, name_offset = struct.unpack_from("<BB", data, offset + 6)
        lowest_vcn = struct.unpack_from("<Q", data, offset + 8)[0]
        file_ref = struct.unpack_from("<Q", data, offset + 16)[0]
        attr_id = struct.unpack_from("<H", data, offset + 24)[0]
        if length < 26 or length % 8 or offset + length > len(data):
            raise AttributeListError("invalid ATTRIBUTE_LIST entry length")
        if name_length and (
                name_offset < 26 or name_offset % 2 or
                name_offset + name_length * 2 > length):
            raise AttributeListError("invalid ATTRIBUTE_LIST name bounds or alignment")
        if len(entries) >= max_entries:
            raise AttributeListError("ATTRIBUTE_LIST entry count exceeds configured limit")
        raw_name = bytes(data[offset + name_offset:offset + name_offset + name_length * 2]) if name_length else b""
        try:
            name = raw_name.decode("utf-16-le")
        except UnicodeDecodeError as exc:
            raise AttributeListError("invalid ATTRIBUTE_LIST UTF-16 name") from exc
        entries.append({
            "type": kind, "length": length, "name": name,
            "lowest_vcn": lowest_vcn, "record_number": file_ref & 0x0000FFFFFFFFFFFF,
            "sequence_number": file_ref >> 48, "file_reference": file_ref,
            "attribute_id": attr_id,
        })
        offset += length
    return entries


def _record_attributes(raw):
    record = restore_fixups(raw)
    first, used = struct.unpack_from("<H", record, 20)[0], struct.unpack_from("<I", record, 24)[0]
    allocated = struct.unpack_from("<I", record, 28)[0]
    usa_offset, usa_count = struct.unpack_from("<HH", record, 4)
    if (allocated != len(record) or not 48 <= first <= used <= allocated or
            first % 8 or usa_offset + usa_count * 2 > first):
        raise AttributeListError("invalid extension FILE record bounds")
    attrs, offset = [], first
    while offset + 4 <= used:
        kind = struct.unpack_from("<I", record, offset)[0]
        if kind == 0xFFFFFFFF:
            if any(record[offset + 4:used]):
                raise AttributeListError("non-zero bytes after extension attribute terminator")
            return record, attrs
        if offset + 16 > used:
            raise AttributeListError("truncated extension attribute header")
        length = struct.unpack_from("<I", record, offset + 4)[0]
        form, name_length = struct.unpack_from("<BB", record, offset + 8)
        name_offset = struct.unpack_from("<H", record, offset + 10)[0]
        if form not in (0, 1) or length < (64 if form else 24) or length % 8 or offset + length > used:
            raise AttributeListError("invalid extension attribute bounds or form")
        if name_length and (name_offset < (64 if form else 24) or
                            name_offset % 2 or name_offset + name_length * 2 > length):
            raise AttributeListError("invalid extension attribute name bounds or alignment")
        if not name_length and name_offset:
            raise AttributeListError("extension attribute has name offset without a name")
        raw_name = record[offset + name_offset:offset + name_offset + name_length * 2] if name_length else b""
        try:
            name = raw_name.decode("utf-16-le")
        except UnicodeDecodeError as exc:
            raise AttributeListError("invalid extension attribute UTF-16 name") from exc
        attr_id = struct.unpack_from("<H", record, offset + 14)[0]
        lowest_vcn = struct.unpack_from("<Q", record, offset + 16)[0] if form else 0
        attrs.append({"type": kind, "attribute_id": attr_id, "name": name,
                      "lowest_vcn": lowest_vcn, "offset": offset,
                      "length": length, "nonresident": bool(form),
                      "raw": bytes(record[offset:offset + length])})
        offset += length
    raise AttributeListError("extension record missing attribute terminator")


def resolve_attribute_list(value, *, base_record_number, base_sequence,
                           extension_records):
    """Resolve list references against an explicit {record_number: raw MFT} map.

    Every extension record must point back to the requested base record with
    the expected sequence number, and contain the referenced type/id/VCN.
    Missing or stale records remain unresolved and never authorize export.
    """
    if not isinstance(base_record_number, int) or isinstance(base_record_number, bool) or not 0 <= base_record_number < (1 << 48):
        raise AttributeListError("invalid base record number")
    if not isinstance(base_sequence, int) or isinstance(base_sequence, bool) or not 0 <= base_sequence <= 0xFFFF:
        raise AttributeListError("invalid base sequence number")
    if not isinstance(extension_records, dict):
        raise AttributeListError("extension_records must map record numbers to raw FILE records")
    if len(extension_records) > 100000:
        raise AttributeListError("extension record count exceeds configured limit")
    for key in extension_records:
        if (isinstance(key, bool) or not isinstance(key, int) or
                not 0 <= key < (1 << 48)):
            raise AttributeListError("extension record map contains an invalid record number")
    entries = parse_attribute_list(value)
    resolved, unresolved = [], []
    expected_base_ref = (base_sequence << 48) | base_record_number
    seen_references = set()
    for entry in entries:
        identity = (entry["type"], entry["name"], entry["lowest_vcn"],
                    entry["file_reference"], entry["attribute_id"])
        if identity in seen_references:
            unresolved.append(dict(entry, reason="duplicate-attribute-list-reference"))
            continue
        seen_references.add(identity)
        number = entry["record_number"]
        if number == base_record_number:
            if entry["sequence_number"] != base_sequence:
                unresolved.append(dict(entry, reason="base-sequence-number-mismatch"))
            else:
                resolved.append(dict(entry, source="base-record", verified=False,
                                     note="base record bytes are supplied separately"))
            continue
        raw = extension_records.get(number)
        if raw is None:
            unresolved.append(dict(entry, reason="extension-record-missing"))
            continue
        try:
            record, attrs = _record_attributes(raw)
        except (NtfsError, AttributeListError) as exc:
            unresolved.append(dict(entry, reason="invalid-extension-record", detail=str(exc)))
            continue
        base_ref = struct.unpack_from("<Q", record, 32)[0]
        sequence = struct.unpack_from("<H", record, 16)[0]
        record_number = struct.unpack_from("<I", record, 44)[0] if len(record) >= 48 else number
        if base_ref != expected_base_ref:
            unresolved.append(dict(entry, reason="base-reference-mismatch"))
            continue
        if sequence != entry["sequence_number"]:
            unresolved.append(dict(entry, reason="sequence-number-mismatch"))
            continue
        if record_number not in (0, number):
            unresolved.append(dict(entry, reason="record-number-mismatch"))
            continue
        match = next((attr for attr in attrs
                      if attr["type"] == entry["type"]
                      and attr["attribute_id"] == entry["attribute_id"]
                      and attr["name"] == entry["name"]
                      and attr["lowest_vcn"] == entry["lowest_vcn"]), None)
        if match is None:
            unresolved.append(dict(entry, reason="referenced-attribute-not-found"))
            continue
        resolved.append(dict(entry, source="extension-record", verified=True,
                             extension_attribute=match))
    return {
        "format": "ntfs-attribute-list-resolution-v1",
        "entries_total": len(entries), "resolved": resolved,
        "unresolved": unresolved,
        "all_extension_references_verified": not unresolved and all(
            item.get("verified", item.get("source") == "base-record")
            for item in resolved),
        "export_authorized": False,
        "limits": {"max_entries": 100000, "max_extension_records": 100000},
        "limitations": [
            "Only resident ATTRIBUTE_LIST values are parsed.",
            "The caller must provide a trustworthy base record number and sequence.",
            "Base-record attribute references are inventoried but not revalidated here.",
            "Resolved extension references do not imply complete stream reconstruction.",
            "Compressed, encrypted, sparse semantics and directory/index reconstruction are not handled.",
        ],
    }


def resolve_nonresident_data_stream(base_record, *, extension_records, attribute_list_value=None):
    """Assemble unnamed nonresident DATA extents from base and extension FILE records."""
    if not isinstance(base_record, (bytes, bytearray, memoryview)):
        raise AttributeListError("base_record must be a raw FILE record")
    record, base_attrs = _record_attributes(bytes(base_record))
    if struct.unpack_from("<Q", record, 32)[0]:
        raise AttributeListError("base FILE record unexpectedly has a base reference")
    base_sequence = struct.unpack_from("<H", record, 16)[0]
    base_number = struct.unpack_from("<I", record, 44)[0]
    list_attrs = [item for item in base_attrs if item["type"] == 0x20]
    if len(list_attrs) > 1:
        raise AttributeListError("multiple ATTRIBUTE_LIST attributes are ambiguous")
    selected = []
    if not list_attrs:
        selected = [item for item in base_attrs
                    if item["type"] == 0x80 and item["name"] == ""]
    else:
        list_attr = list_attrs[0]
        if list_attr["nonresident"]:
            if not isinstance(attribute_list_value, (bytes, bytearray, memoryview)):
                raise AttributeListError("nonresident ATTRIBUTE_LIST requires bounded source-volume decoding")
            value = bytes(attribute_list_value)
        else:
            value_length, value_offset = struct.unpack_from(
                "<IH", record, list_attr["offset"] + 16)
            if value_offset < 24 or value_offset + value_length > list_attr["length"]:
                raise AttributeListError("invalid resident ATTRIBUTE_LIST value bounds")
            value = record[list_attr["offset"] + value_offset:
                           list_attr["offset"] + value_offset + value_length]
        entries = parse_attribute_list(value)
        resolution = resolve_attribute_list(
            value, base_record_number=base_number, base_sequence=base_sequence,
            extension_records=extension_records)
        unresolved_data = [
            item for item in resolution["unresolved"]
            if item["type"] == 0x80 and item["name"] == ""]
        if unresolved_data:
            reasons = sorted({item["reason"] for item in unresolved_data})
            raise AttributeListError(
                "unnamed DATA ATTRIBUTE_LIST references unresolved: " + ",".join(reasons))
        for entry in entries:
            if entry["type"] != 0x80 or entry["name"] != "":
                continue
            if entry["record_number"] == base_number:
                if entry["sequence_number"] != base_sequence:
                    raise AttributeListError("base DATA reference sequence mismatch")
                source_attrs = base_attrs
            else:
                source_raw = extension_records.get(entry["record_number"])
                if source_raw is None:
                    raise AttributeListError("referenced DATA extension record missing")
                _, source_attrs = _record_attributes(source_raw)
            match = next((item for item in source_attrs
                          if item["type"] == 0x80
                          and item["attribute_id"] == entry["attribute_id"]
                          and item["name"] == entry["name"]
                          and item["lowest_vcn"] == entry["lowest_vcn"]), None)
            if match is None:
                raise AttributeListError("referenced unnamed DATA extent not found")
            selected.append(match)
    if not selected:
        raise AttributeListError("no unnamed nonresident DATA extents were resolved")
    if any(not item["nonresident"] for item in selected):
        raise AttributeListError("resident and nonresident unnamed DATA extents cannot be mixed")
    from .ntfs_nonresident import merge_nonresident_attributes
    try:
        stream = merge_nonresident_attributes([item["raw"] for item in selected])
    except ValueError as exc:
        raise AttributeListError(str(exc)) from exc
    return {
        "base_record_number": base_number,
        "base_sequence": base_sequence,
        "stream": stream,
        "resolved_data_segments": len(selected),
        "data_stream_ready": True,
        "export_authorized": False,
        "limitations": [
            "Extension MFT records must be supplied by the caller.",
            "Nonresident ATTRIBUTE_LIST values require bounded source-volume decoding.",
            "NTFS boot-sector geometry and partition identity are not verified here.",
            "Compressed, encrypted, named streams and deleted-cluster reuse are not handled.",
        ],
    }
