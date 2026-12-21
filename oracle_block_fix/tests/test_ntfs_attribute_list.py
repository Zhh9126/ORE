import struct
import unittest

from windows_recovery.ntfs_mft import restore_fixups, recover_mft
from windows_recovery.ntfs_attribute_list import (
    AttributeListError, parse_attribute_list, resolve_attribute_list,
    resolve_nonresident_data_stream,
)


def make_record(number, sequence=3, base_ref=0, attrs=b""):
    raw = bytearray(1024)
    raw[:4] = b"FILE"
    struct.pack_into("<HH", raw, 4, 48, 3)
    struct.pack_into("<H", raw, 16, sequence)
    struct.pack_into("<HHII", raw, 20, 56, 1, 56 + len(attrs) + 4, 1024)
    struct.pack_into("<Q", raw, 32, base_ref)
    struct.pack_into("<I", raw, 44, number)
    raw[56:56 + len(attrs)] = attrs
    raw[56 + len(attrs):60 + len(attrs)] = b"\xff" * 4
    raw[48:50] = b"\xab\xcd"
    for index in (1, 2):
        end = index * 512
        raw[48 + index * 2:50 + index * 2] = raw[end - 2:end]
        raw[end - 2:end] = b"\xab\xcd"
    return bytes(raw)


def attr(kind=0x80, attr_id=7, lowest_vcn=0):
    data = bytearray(64)
    struct.pack_into("<IIBBHHH", data, 0, kind, 64, 1, 0, 0, 0, attr_id)
    struct.pack_into("<Q", data, 16, lowest_vcn)
    return bytes(data)


def list_entry(kind=0x80, number=12, sequence=4, attr_id=7, lowest_vcn=0, name=""):
    encoded = name.encode("utf-16-le")
    length = (26 + len(encoded) + 7) & ~7
    data = bytearray(length)
    struct.pack_into("<I H B B Q Q H", data, 0, kind, length,
                     len(name), 26 if name else 0, lowest_vcn,
                     (sequence << 48) | number, attr_id)
    data[26:26 + len(encoded)] = encoded
    return bytes(data)


def nonresident_list_attr(value, attr_id=6, lcn=6):
    encoded = b"\x11\x01" + bytes([lcn]) + b"\x00"
    raw = bytearray((72 + len(encoded) + 7) & ~7)
    struct.pack_into("<IIBBHHH", raw, 0, 0x20, len(raw), 1, 0, 0, 0, attr_id)
    struct.pack_into("<QQH", raw, 16, 0, 0, 72)
    struct.pack_into("<QQQ", raw, 40, 512, len(value), len(value))
    raw[72:72 + len(encoded)] = encoded
    return bytes(raw)


def base_with_raw_attribute_list(number, sequence, raw_list, attrs=b""):
    raw = bytearray(1024)
    raw[:4] = b"FILE"
    struct.pack_into("<HH", raw, 4, 48, 3)
    struct.pack_into("<H", raw, 16, sequence)
    all_attrs = attrs + raw_list + b"\xff" * 4
    struct.pack_into("<HHII", raw, 20, 56, 1, 56 + len(all_attrs), 1024)
    struct.pack_into("<I", raw, 44, number)
    raw[56:56 + len(all_attrs)] = all_attrs
    raw[48:50] = b"\\xab\\xcd"
    for index in (1, 2):
        end = index * 512
        raw[48 + index * 2:50 + index * 2] = raw[end - 2:end]
        raw[end - 2:end] = b"\\xab\\xcd"
    return bytes(raw)


class NtfsAttributeListTests(unittest.TestCase):
    def test_parse_reference_and_unicode_name(self):
        entries = parse_attribute_list(list_entry(name="数据流"))
        self.assertEqual(entries[0]["name"], "数据流")
        self.assertEqual(entries[0]["record_number"], 12)
        self.assertEqual(entries[0]["sequence_number"], 4)

    def test_resolve_matching_extension_record(self):
        base_ref = (2 << 48) | 5
        result = resolve_attribute_list(
            list_entry(number=12, sequence=4), base_record_number=5,
            base_sequence=2, extension_records={12: make_record(12, 4, base_ref, attr())})
        self.assertEqual(len(result["resolved"]), 1)
        self.assertTrue(result["resolved"][0]["verified"])
        self.assertFalse(result["export_authorized"])

    def test_missing_extension_record_is_reported(self):
        result = resolve_attribute_list(
            list_entry(), base_record_number=5, base_sequence=2,
            extension_records={})
        self.assertEqual(result["unresolved"][0]["reason"], "extension-record-missing")

    def test_wrong_base_reference_is_rejected(self):
        result = resolve_attribute_list(
            list_entry(), base_record_number=5, base_sequence=2,
            extension_records={12: make_record(12, 4, 999, attr())})
        self.assertEqual(result["unresolved"][0]["reason"], "base-reference-mismatch")

    def test_wrong_sequence_is_rejected(self):
        result = resolve_attribute_list(
            list_entry(sequence=4), base_record_number=5, base_sequence=2,
            extension_records={12: make_record(12, 9, (2 << 48) | 5, attr())})
        self.assertEqual(result["unresolved"][0]["reason"], "sequence-number-mismatch")

    def test_missing_referenced_attribute_is_reported(self):
        result = resolve_attribute_list(
            list_entry(), base_record_number=5, base_sequence=2,
            extension_records={12: make_record(12, 4, (2 << 48) | 5, attr(attr_id=8))})
        self.assertEqual(result["unresolved"][0]["reason"], "referenced-attribute-not-found")

    def test_malformed_lengths_and_names_are_rejected(self):
        bad = bytearray(list_entry())
        struct.pack_into("<H", bad, 4, 25)
        with self.assertRaises(AttributeListError):
            parse_attribute_list(bad)
        bad = bytearray(list_entry(name="x"))
        bad[7] = 250
        with self.assertRaises(AttributeListError):
            parse_attribute_list(bad)

    def test_truncated_entry_is_rejected(self):
        with self.assertRaises(AttributeListError):
            parse_attribute_list(b"\x20\x00")

    def test_base_record_reference_is_not_claimed_as_verified(self):
        result = resolve_attribute_list(
            list_entry(number=5, sequence=2), base_record_number=5,
            base_sequence=2, extension_records={})
        self.assertEqual(result["resolved"][0]["source"], "base-record")
        self.assertFalse(result["resolved"][0]["verified"])
        self.assertFalse(result["all_extension_references_verified"] is False)

    def test_bad_record_signature_is_unresolved(self):
        bad = bytearray(make_record(12, 4, (2 << 48) | 5, attr()))
        bad[:4] = b"NOPE"
        result = resolve_attribute_list(
            list_entry(), base_record_number=5, base_sequence=2,
            extension_records={12: bytes(bad)})
        self.assertEqual(result["unresolved"][0]["reason"], "invalid-extension-record")



def nonresident_data_attr(attr_id, lowest_vcn, run, highest_vcn, size=1024, flags=0):
    encoded = run + b"\x00"
    data = bytearray((72 + len(encoded) + 7) & ~7)
    struct.pack_into("<IIBBHHH", data, 0, 0x80, len(data), 1, 0, 0, 0, attr_id)
    struct.pack_into("<QQH", data, 16, lowest_vcn, highest_vcn, 72)
    struct.pack_into("<H", data, 12, flags)
    struct.pack_into("<QQQ", data, 40, size, size, size)
    data[72:72 + len(encoded)] = encoded
    return bytes(data)


def base_with_attribute_list(number, sequence, list_value, attrs=b""):
    raw = bytearray(1024)
    raw[:4] = b"FILE"
    struct.pack_into("<HH", raw, 4, 48, 3)
    struct.pack_into("<H", raw, 16, sequence)
    all_attrs = attrs + attribute(0x20, list_value) + b"\xff" * 4
    struct.pack_into("<HHII", raw, 20, 56, 1, 56 + len(all_attrs), 1024)
    struct.pack_into("<I", raw, 44, number)
    raw[56:56 + len(all_attrs)] = all_attrs
    raw[48:50] = b"\xab\xcd"
    for index in (1, 2):
        end = index * 512
        raw[48 + index * 2:50 + index * 2] = raw[end - 2:end]
        raw[end - 2:end] = b"\xab\xcd"
    return bytes(raw)


    def test_nonresident_attribute_list_reads_references_from_bounded_volume(self):
        import tempfile
        from pathlib import Path
        from windows_recovery.ntfs_nonresident import read_nonresident_value

        base_ref = (2 << 48) | 5
        data_attr = nonresident_data_attr(7, 0, b"\x11\\x01\\x04", 0)
        extension_attr = nonresident_data_attr(8, 1, b"\x11\\x01\\x05", 1)
        value = (list_entry(number=5, sequence=2, attr_id=7, lowest_vcn=0) +
                 list_entry(number=12, sequence=4, attr_id=8, lowest_vcn=1))
        base = base_with_raw_attribute_list(
            5, 2, nonresident_list_attr(value), data_attr)
        extension = make_record(12, 4, base_ref, extension_attr)
        with tempfile.TemporaryDirectory() as tmp:
            image = Path(tmp) / "ntfs.img"
            raw = bytearray(10 * 512)
            raw[6 * 512:6 * 512 + len(value)] = value
            image.write_bytes(raw)
            parsed_value = read_nonresident_value(
                image, nonresident_list_attr(value), cluster_size=512)
            self.assertEqual(parsed_value, value)
            result = resolve_nonresident_data_stream(
                base, extension_records={12: extension},
                attribute_list_value=parsed_value)
            self.assertEqual(result["resolved_data_segments"], 2)
            self.assertEqual(result["stream"]["runs"], [(0, 4, 1), (1, 5, 1)])

    def test_nonresident_attribute_list_read_limit_is_enforced(self):
        import tempfile
        from pathlib import Path
        from windows_recovery.ntfs_nonresident import read_nonresident_value
        value = b"A" * 32
        attr_raw = nonresident_list_attr(value)
        with tempfile.TemporaryDirectory() as tmp:
            image = Path(tmp) / "ntfs.img"
            image.write_bytes(bytes(10 * 512))
            with self.assertRaisesRegex(ValueError, "read limit"):
                read_nonresident_value(image, attr_raw, cluster_size=512,
                                       max_bytes=16)


    def test_full_volume_mft_recovery_uses_nonresident_attribute_list(self):
        import tempfile
        from pathlib import Path
        base_ref = (2 << 48) | 5
        value = (list_entry(number=5, sequence=2, attr_id=7, lowest_vcn=0) +
                 list_entry(number=12, sequence=4, attr_id=8, lowest_vcn=1))
        base_attr = nonresident_data_attr(7, 0, b'\\x11\\x01\\x04', 0, size=1024)
        ext_attr = nonresident_data_attr(8, 1, b'\\x11\\x01\\x05', 1, size=1024)
        base = base_with_raw_attribute_list(
            5, 2, nonresident_list_attr(value), base_attr)
        extension = make_record(12, 4, base_ref, ext_attr)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            image = bytearray(10 * 512)
            image[4 * 512:5 * 512] = b'A' * 512
            image[5 * 512:6 * 512] = b'B' * 512
            image[6 * 512:6 * 512 + len(value)] = value
            source = root / 'volume.img'
            source.write_bytes(image)
            results = recover_mft(
                None, root / 'out', record_size=1024, deleted_only=False,
                records=[base], volume_image=source, cluster_size=512,
                volume_length=len(image),
                extension_record_loader=lambda number: extension if number == 12 else None)
            self.assertTrue(results[0]['recovered'], results)
            self.assertEqual(Path(results[0]['output']).read_bytes(), b'A' * 512 + b'B' * 512)


class NtfsDataStreamResolutionTests(unittest.TestCase):
    def test_resolves_base_and_extension_data_extents(self):
        base_ref = (2 << 48) | 5
        base_attr = nonresident_data_attr(7, 0, b"\x11\x01\x04", 0)
        ext_attr = nonresident_data_attr(8, 1, b"\x11\x01\x05", 1)
        list_value = (list_entry(number=5, sequence=2, attr_id=7, lowest_vcn=0) +
                      list_entry(number=12, sequence=4, attr_id=8, lowest_vcn=1))
        base = base_with_attribute_list(5, 2, list_value, base_attr)
        extension = make_record(12, 4, base_ref, ext_attr)
        result = resolve_nonresident_data_stream(base, extension_records={12: extension})
        self.assertEqual(result["resolved_data_segments"], 2)
        self.assertEqual(result["stream"]["runs"], [(0, 4, 1), (1, 5, 1)])
        self.assertTrue(result["data_stream_ready"])
        self.assertFalse(result["export_authorized"])

    def test_unresolved_extension_prevents_stream_assembly(self):
        base_attr = nonresident_data_attr(7, 0, b"\x11\x01\x04", 0)
        list_value = (list_entry(number=5, sequence=2, attr_id=7, lowest_vcn=0) +
                      list_entry(number=12, sequence=4, attr_id=8, lowest_vcn=1))
        base = base_with_attribute_list(5, 2, list_value, base_attr)
        with self.assertRaisesRegex(AttributeListError, "unresolved"):
            resolve_nonresident_data_stream(base, extension_records={})

    def test_vcn_gap_prevents_stream_assembly(self):
        base_ref = (2 << 48) | 5
        base_attr = nonresident_data_attr(7, 0, b"\x11\x01\x04", 0)
        ext_attr = nonresident_data_attr(8, 2, b"\x11\x01\x05", 2)
        list_value = (list_entry(number=5, sequence=2, attr_id=7, lowest_vcn=0) +
                      list_entry(number=12, sequence=4, attr_id=8, lowest_vcn=2))
        base = base_with_attribute_list(5, 2, list_value, base_attr)
        extension = make_record(12, 4, base_ref, ext_attr)
        with self.assertRaisesRegex(AttributeListError, "VCN gap"):
            resolve_nonresident_data_stream(base, extension_records={12: extension})

    def test_mft_recovery_exports_merged_attribute_list_data_extents(self):
        import tempfile
        from pathlib import Path

        base_ref = (2 << 48) | 5
        base_attr = nonresident_data_attr(7, 0, b"\x11\x01\x04", 0, size=1536)
        ext_attr1 = nonresident_data_attr(8, 1, b"\x11\x01\x05", 1, size=1536)
        # Sparse VCN 2: mapping-pairs header has no LCN delta.
        ext_attr2 = nonresident_data_attr(9, 2, b"\x01\x01", 2,
                                          size=1536, flags=0x8000)
        list_value = (list_entry(number=5, sequence=2, attr_id=7, lowest_vcn=0) +
                      list_entry(number=12, sequence=4, attr_id=8, lowest_vcn=1) +
                      list_entry(number=13, sequence=5, attr_id=9, lowest_vcn=2))
        base = base_with_attribute_list(5, 2, list_value, base_attr)
        extension1 = make_record(12, 4, base_ref, ext_attr1)
        extension2 = make_record(13, 5, base_ref, ext_attr2)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "ntfs-volume.img"
            image = bytearray(8 * 512)
            image[4 * 512:5 * 512] = b"A" * 512
            image[5 * 512:6 * 512] = b"B" * 512
            source.write_bytes(image)

            result = recover_mft(
                None, root / "out", record_size=1024, deleted_only=False,
                records=[base], volume_image=source, cluster_size=512,
                volume_length=len(image),
                extension_record_loader=lambda number: {
                    12: extension1, 13: extension2}.get(number),
            )
            self.assertEqual(len(result), 1)
            self.assertTrue(result[0]["recovered"], result)
            self.assertEqual(Path(result[0]["output"]).read_bytes(),
                             b"A" * 512 + b"B" * 512 + bytes(512))
            self.assertEqual(result[0]["size"], 1536)
            self.assertEqual(result[0]["stream_metadata"]["segments"], 3)
            self.assertEqual(result[0]["stream_metadata"]["sparse_runs"], 1)
            self.assertEqual(len(result[0]["sha256"]), 64)


if __name__ == "__main__":
    unittest.main()
