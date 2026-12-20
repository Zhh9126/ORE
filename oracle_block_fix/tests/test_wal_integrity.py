import struct
import unittest

from pgrec.wal_integrity import crc32c, validate_record


def record(prev=0, payload=b"payload"):
    raw = struct.pack("<IIQBBHI", 24 + len(payload), 1, prev, 0, 1, 0, 0)
    return raw[:20] + struct.pack("<I", crc32c(payload, raw[:20])) + payload


class RecordIntegrityTests(unittest.TestCase):
    def test_standard_vector(self):
        self.assertEqual(crc32c(b"123456789"), 0xE3069283)
        self.assertEqual(crc32c(b"1234", b"56789"), 0xE3069283)

    def test_valid_chain(self):
        validate_record(record(), 40)
        validate_record(record(40), 80, 40)

    def test_corrupt_header_and_body(self):
        for offset in (4, 20, 24):
            raw = bytearray(record())
            raw[offset] ^= 1
            with self.assertRaisesRegex(ValueError, "CRC32C"):
                validate_record(raw, 40)

    def test_truncated(self):
        with self.assertRaisesRegex(ValueError, "length"):
            validate_record(record()[:-1], 40)

    def test_stale_record_with_valid_crc(self):
        with self.assertRaisesRegex(ValueError, "prev-link"):
            validate_record(record(32), 80, 40)
        with self.assertRaisesRegex(ValueError, "prev-link"):
            validate_record(record(80), 80)
