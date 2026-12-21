import struct
import tempfile
import unittest
from pathlib import Path

from windows_recovery.ntfs_nonresident import (
    read_nonresident_segments, merge_nonresident_attributes,
)


def segment(lowest_vcn, highest_vcn, lcn, *, size=1024, initialized=1024,
            name=""):
    name_bytes = name.encode("utf-16-le")
    name_offset = 64 if name else 0
    mapping_offset = 72 + len(name_bytes)
    run = bytes((0x11, highest_vcn - lowest_vcn + 1, lcn, 0))
    length = (mapping_offset + len(run) + 7) & ~7
    raw = bytearray(length)
    struct.pack_into("<IIBBHHH", raw, 0, 0x80, length, 1, len(name),
                     name_offset, 0, 7)
    if name:
        raw[name_offset:name_offset + len(name_bytes)] = name_bytes
    struct.pack_into("<QQH", raw, 16, lowest_vcn, highest_vcn, mapping_offset)
    struct.pack_into("<QQQ", raw, 40, 1024 if lowest_vcn == 0 else 0,
                     size if lowest_vcn == 0 else 0,
                     initialized if lowest_vcn == 0 else 0)
    raw[mapping_offset:mapping_offset + len(run)] = run
    return bytes(raw)


class NtfsMultiExtentTests(unittest.TestCase):
    def test_reads_two_nonresident_segments_as_one_vcn_stream(self):
        first = segment(0, 0, 4)
        second = segment(1, 1, 7)
        with tempfile.TemporaryDirectory() as tmp:
            image = Path(tmp) / "disk.img"
            raw = bytearray(8 * 512)
            raw[4 * 512:5 * 512] = b"A" * 512
            raw[7 * 512:8 * 512] = b"B" * 512
            image.write_bytes(raw)
            result = read_nonresident_segments(
                image, [second, first], cluster_size=512,
                offset=0, length=len(raw), max_bytes=2048)
        self.assertEqual(result, b"A" * 512 + b"B" * 512)

    def test_rejects_missing_vcn_segment(self):
        first = segment(0, 0, 4)
        third = segment(2, 2, 7)
        with self.assertRaisesRegex(ValueError, "VCN gap"):
            merge_nonresident_attributes([first, third])

    def test_rejects_segments_from_different_named_streams(self):
        first = segment(0, 0, 4, name="$I30")
        second = segment(1, 1, 7, name="$DATA")
        with self.assertRaisesRegex(ValueError, "different attribute streams"):
            merge_nonresident_attributes([first, second])


if __name__ == "__main__":
    unittest.main()
