"""Adversarial tests for native Page-Zip field descriptors and zlib framing."""
import struct
import unittest
import zlib

from mysqlrec.pagezip import (PageZipError, reconstruct_secondary_leaf_page, _decode_field_descriptor, decode_page_zip_frame)


def make_frame(*, descriptor=b"\x03\x03\x00", stream=b"record", log=b"\x00"):
    raw = bytearray(1024)
    struct.pack_into(">I", raw, 4, 17)
    struct.pack_into(">H", raw, 24, 0x45BF)
    struct.pack_into(">H", raw, 38, 3)
    struct.pack_into(">H", raw, 40, 160)
    struct.pack_into(">H", raw, 42, 0x8003)
    struct.pack_into(">H", raw, 54, 1)
    struct.pack_into(">H", raw, 64, 0)
    struct.pack_into(">Q", raw, 66, 1234)
    compressor = zlib.compressobj(wbits=14)
    packed = (compressor.compress(descriptor) + compressor.flush(zlib.Z_BLOCK)
              + compressor.compress(stream) + compressor.flush())
    raw[94:94 + len(packed)] = packed
    raw[94 + len(packed):94 + len(packed) + len(log)] = log
    struct.pack_into(">H", raw, 1022, 130)
    return bytes(raw)


class NativeDescriptorValidationTests(unittest.TestCase):
    def test_accepts_bytes_bytearray_and_memoryview(self):
        expected = _decode_field_descriptor(b"\x03\x03\x00", leaf=True)
        for source in (b"\x03\x03\x00", bytearray(b"\x03\x03\x00"),
                       memoryview(b"\x03\x03\x00")):
            with self.subTest(source_type=type(source)):
                self.assertEqual(_decode_field_descriptor(source, leaf=True), expected)

    def test_rejects_non_bytes_descriptor(self):
        with self.assertRaisesRegex(PageZipError, "bytes-like"):
            _decode_field_descriptor("descriptor", leaf=True)

    def test_rejects_empty_and_oversized_descriptor(self):
        for source in (b"", bytes(4097)):
            with self.subTest(length=len(source)), self.assertRaisesRegex(
                    PageZipError, "length"):
                _decode_field_descriptor(source, leaf=True)

    def test_rejects_truncated_extended_field_token(self):
        with self.assertRaisesRegex(PageZipError, "truncated"):
            _decode_field_descriptor(bytes((0x80, 1, 0x80)), leaf=True)

    def test_rejects_zero_width_extended_fixed_field(self):
        with self.assertRaisesRegex(PageZipError, "fixed field"):
            _decode_field_descriptor(bytes((0x80, 1, 0)), leaf=True)

    def test_rejects_too_many_descriptor_fields(self):
        with self.assertRaisesRegex(PageZipError, "too many fields"):
            _decode_field_descriptor(bytes([2]) * 1026, leaf=True)

    def test_rejects_leaf_transaction_marker_outside_field_range(self):
        with self.assertRaisesRegex(PageZipError, "marker is out of range"):
            _decode_field_descriptor(bytes((3, 3, 3)), leaf=True)

    def test_rejects_inconsistent_nonleaf_nullable_count(self):
        with self.assertRaisesRegex(PageZipError, "nullable-field count"):
            _decode_field_descriptor(bytes((2, 0, 1)), leaf=False)

    def test_preserves_modification_log_after_zlib_end(self):
        log = b"\x02update\x00"
        frame = decode_page_zip_frame(make_frame(log=log))
        self.assertEqual(frame["post_stream_bytes"][:len(log)], log)
        self.assertFalse(any(frame["post_stream_bytes"][len(log):]))
        self.assertEqual(frame["record_stream_sha256"], __import__("hashlib").sha256(
            frame["record_stream"]).hexdigest())

    def test_rejects_zlib_output_limit_overrun(self):
        raw = make_frame(stream=b"A" * 256)
        with self.assertRaisesRegex(PageZipError, "output limit"):
            decode_page_zip_frame(raw, max_output=32)

    def test_rejects_truncated_zlib_member(self):
        raw = bytearray(make_frame())
        raw[100] ^= 0x80
        with self.assertRaises(PageZipError):
            decode_page_zip_frame(bytes(raw))

    def replay_wide(self, log):
        from test_mysql_pagezip import pagezip_frame
        raw = pagezip_frame(slots=(127,), heap_top=440, descriptor=bytes((127, 27, 1)),
                            stream=b"", modification_log=log)
        return reconstruct_secondary_leaf_page(raw, decode_page_zip_frame(raw),
                                               index_is_clustered=True)

    def test_replays_two_byte_variable_length_heap_insert(self):
        payload = b"V" * 300
        result = self.replay_wide(bytes((2, 0x81, 0x2c)) + payload + b"\x00")
        self.assertEqual(result["inserted_heap_numbers"], [2])
        self.assertEqual(result["page"][120:122], bytes((0x2c, 0x81)))
        self.assertEqual(result["records"][0]["raw"][:300], payload)

    def test_rejects_truncated_two_byte_variable_length_insert(self):
        with self.assertRaises(PageZipError):
            self.replay_wide(bytes((2, 0x81)))


if __name__ == "__main__":
    unittest.main()
