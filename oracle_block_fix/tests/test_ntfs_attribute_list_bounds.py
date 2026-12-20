import struct
import unittest

from windows_recovery.ntfs_attribute_list import (
    AttributeListError, parse_attribute_list, resolve_attribute_list,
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
