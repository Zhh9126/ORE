import struct
import unittest
from unittest.mock import patch

from pgrec.wal_integrity import (
    MAX_WAL_RECORD_SIZE, crc32c, validate_record,
)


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

    def test_rejects_non_bytes_record(self):
        with self.assertRaisesRegex(ValueError, "bytes-like"):
            validate_record([0] * 24, 40)

    def test_rejects_invalid_record_lsn_types_and_ranges(self):
        for lsn in (True, -8, 1 << 64, "40", None):
            with self.subTest(lsn=lsn), self.assertRaisesRegex(ValueError, "record LSN"):
                validate_record(record(), lsn)

    def test_rejects_unaligned_record_lsn(self):
        for lsn in (39, 41):
            with self.subTest(lsn=lsn), self.assertRaisesRegex(ValueError, "unaligned"):
                validate_record(record(), lsn)

    def test_rejects_unaligned_expected_previous_lsn(self):
        with self.assertRaisesRegex(ValueError, "unaligned"):
            validate_record(record(), 80, 41)

    def test_rejects_unaligned_embedded_previous_lsn(self):
        raw = record(41)
        with self.assertRaisesRegex(ValueError, "prev-link"):
            validate_record(raw, 80)

    def test_enforces_record_size_ceiling(self):
        with patch("pgrec.wal_integrity.MAX_WAL_RECORD_SIZE", 24):
            with self.assertRaisesRegex(ValueError, "maximum size"):
                validate_record(record(), 40)


if __name__ == "__main__":
    unittest.main()
