import struct
import unittest

from windows_recovery.ntfs_attribute_list import (
    AttributeListError, parse_attribute_list, resolve_attribute_list,
    _record_attributes,
)
from test_ntfs_attribute_list import list_entry


class NtfsAttributeListBoundsTests(unittest.TestCase):
    def test_rejects_odd_utf16_name_offset(self):
        raw = bytearray(list_entry(name="x"))
        raw[7] = 27
        with self.assertRaisesRegex(AttributeListError, "alignment"):
            parse_attribute_list(raw)

    def test_rejects_nonzero_bytes_after_terminator(self):
        raw = bytearray(32)
        struct.pack_into("<I", raw, 0, 0xFFFFFFFF)
        raw[26] = 1
        with self.assertRaisesRegex(AttributeListError, "after"):
            parse_attribute_list(raw)

    def test_accepts_zero_padding_after_terminator(self):
        raw = bytearray(32)
        struct.pack_into("<I", raw, 0, 0xFFFFFFFF)
        self.assertEqual(parse_attribute_list(raw), [])

    def test_entry_count_limit_is_enforced(self):
        raw = list_entry(number=12) + list_entry(number=13)
        with self.assertRaisesRegex(AttributeListError, "entry count"):
            parse_attribute_list(raw, max_entries=1)

    def test_rejects_boolean_entry_limit(self):
        with self.assertRaisesRegex(AttributeListError, "max_entries"):
            parse_attribute_list(list_entry(), max_entries=True)

    def test_duplicate_reference_is_not_resolved_twice(self):
        entry = list_entry(number=12, sequence=4)
        result = resolve_attribute_list(
            entry + entry, base_record_number=5, base_sequence=2,
            extension_records={})
        self.assertEqual(len(result["unresolved"]), 1)
        self.assertEqual(result["unresolved"][0]["reason"],
                         "duplicate-attribute-list-reference")

    def test_base_record_sequence_must_match(self):
        result = resolve_attribute_list(
            list_entry(number=5, sequence=9), base_record_number=5,
            base_sequence=2, extension_records={})
        self.assertEqual(result["unresolved"][0]["reason"],
                         "base-sequence-number-mismatch")
        self.assertEqual(result["resolved"], [])

    def test_extension_record_map_limit_is_enforced(self):
        records = {i: b"" for i in range(100001)}
        with self.assertRaisesRegex(AttributeListError, "extension record count"):
            resolve_attribute_list(
                list_entry(), base_record_number=5, base_sequence=2,
                extension_records=records)


if __name__ == "__main__":
    unittest.main()


    def test_extension_record_rejects_used_size_beyond_allocation(self):
        from test_ntfs_attribute_list import make_record, attr
        raw = bytearray(make_record(12, 4, (2 << 48) | 5, attr()))
        struct.pack_into("<I", raw, 24, 2048)
        result = resolve_attribute_list(
            list_entry(number=12, sequence=4), base_record_number=5,
            base_sequence=2, extension_records={12: bytes(raw)})
        self.assertEqual(result["unresolved"][0]["reason"],
                         "invalid-extension-record")

    def test_extension_record_rejects_unknown_attribute_form(self):
        from test_ntfs_attribute_list import make_record, attr
        value = bytearray(attr())
        value[8] = 2
        result = resolve_attribute_list(
            list_entry(number=12, sequence=4), base_record_number=5,
            base_sequence=2,
            extension_records={12: make_record(12, 4, (2 << 48) | 5, value)})
        self.assertEqual(result["unresolved"][0]["reason"],
                         "invalid-extension-record")

    def test_extension_record_rejects_misaligned_name_offset(self):
        from test_ntfs_attribute_list import make_record, attr
        value = bytearray(attr())
        value[9] = 1
        struct.pack_into("<H", value, 10, 65)
        result = resolve_attribute_list(
            list_entry(number=12, sequence=4), base_record_number=5,
            base_sequence=2,
            extension_records={12: make_record(12, 4, (2 << 48) | 5, value)})
        self.assertEqual(result["unresolved"][0]["reason"],
                         "invalid-extension-record")

    def test_extension_map_rejects_boolean_record_number(self):
        with self.assertRaisesRegex(AttributeListError, "invalid record number"):
            resolve_attribute_list(
                list_entry(), base_record_number=5, base_sequence=2,
                extension_records={True: b"not a record"})

    def test_extension_reference_must_match_attribute_name(self):
        from test_ntfs_attribute_list import make_record, attr
        value = bytearray(72)
        encoded = "stream".encode("utf-16-le")
        struct.pack_into("<IIBBHHH", value, 0, 0x80, 72, 1, 6, 64, 0, 7)
        struct.pack_into("<Q", value, 16, 0)
        value[64:64 + len(encoded)] = encoded
        result = resolve_attribute_list(
            list_entry(number=12, sequence=4, name="other"),
            base_record_number=5, base_sequence=2,
            extension_records={12: make_record(12, 4, (2 << 48) | 5, value)})
        self.assertEqual(result["unresolved"][0]["reason"],
                         "referenced-attribute-not-found")

    def test_extension_record_rejects_nonzero_data_after_terminator(self):
        from test_ntfs_attribute_list import make_record, attr
        raw = bytearray(make_record(12, 4, (2 << 48) | 5, attr()))
        raw[124] = 1
        struct.pack_into("<I", raw, 24, 128)
        result = resolve_attribute_list(
            list_entry(number=12, sequence=4), base_record_number=5,
            base_sequence=2, extension_records={12: bytes(raw)})
        self.assertEqual(result["unresolved"][0]["reason"],
                         "invalid-extension-record")
