import struct
import unittest

from windows_recovery.ntfs_mft import parse_record


def resident_attr(kind, value, attr_id):
    length = (24 + len(value) + 7) & ~7
    raw = bytearray(length)
    struct.pack_into("<IIBBHHH", raw, 0, kind, length, 0, 0, 0, 0, attr_id)
    struct.pack_into("<IH", raw, 16, len(value), 24)
    raw[24:24 + len(value)] = value
    return bytes(raw)


def make_file_record(attrs):
    raw = bytearray(1024)
    raw[:4] = b"FILE"
    struct.pack_into("<HH", raw, 4, 48, 3)
    struct.pack_into("<H", raw, 16, 4)
    struct.pack_into("<HHII", raw, 20, 56, 1, 56 + len(attrs) + 4, 1024)
    struct.pack_into("<I", raw, 44, 23)
    raw[56:56 + len(attrs)] = attrs
    raw[56 + len(attrs):60 + len(attrs)] = b"\xff" * 4
    raw[48:50] = b"\xaa\xbb"
    for index in (1, 2):
        end = index * 512
        raw[48 + index * 2:50 + index * 2] = raw[end - 2:end]
        raw[end - 2:end] = b"\xaa\xbb"
    return bytes(raw)


class NtfsMetadataRecoveryTests(unittest.TestCase):
    def test_parses_standard_information_and_filename_attributes(self):
        standard = bytearray(36)
        struct.pack_into("<QQQQI", standard, 0, 1, 2, 3, 4, 0x20)
        name = bytearray(66 + 8)
        struct.pack_into("<Q", name, 0, (4 << 48) | 5)
        struct.pack_into("<QQQQQQI", name, 8, 11, 12, 13, 14, 4096, 2048, 0x20)
        name[64] = 4
        name[65] = 1
        name[66:74] = "db01".encode("utf-16-le")
        raw = make_file_record(
            resident_attr(0x10, bytes(standard), 1) +
            resident_attr(0x30, bytes(name), 2) +
            b"\xff\xff\xff\xff")
        parsed = parse_record(raw)
        self.assertEqual(parsed["metadata"]["standard_information"]["created_filetime"], 1)
        self.assertEqual(parsed["metadata"]["standard_information"]["file_attributes"], 0x20)
        self.assertEqual(parsed["metadata"]["file_names"][0]["name"], "db01")
        self.assertEqual(parsed["metadata"]["file_names"][0]["real_size"], 2048)


if __name__ == "__main__":
    unittest.main()
