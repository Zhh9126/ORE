import unittest

from pgrec.wal import WalError, validate_segment_filename


class WalSegmentFilenameTests(unittest.TestCase):
    def test_valid_first_segment(self):
        result = validate_segment_filename(
            "000000010000000000000000", 1, 16 * 1024 * 1024, 0)
        self.assertEqual(result["timeline"], 1)
        self.assertEqual(result["log_id"], 0)
        self.assertEqual(result["segment_id"], 0)

    def test_valid_next_segment(self):
        size = 16 * 1024 * 1024
        result = validate_segment_filename(
            "000000010000000000000001", 1, size, size)
        self.assertEqual(result["first_page_address"], size)

    def test_valid_log_id_rollover(self):
        size = 16 * 1024 * 1024
        result = validate_segment_filename(
            "000000010000000100000000", 1, size, 1 << 32)
        self.assertEqual(result["log_id"], 1)
        self.assertEqual(result["segment_id"], 0)

    def test_rejects_timeline_mismatch(self):
        with self.assertRaisesRegex(ValueError, "timeline"):
            validate_segment_filename(
                "000000020000000000000000", 1, 16 * 1024 * 1024, 0)

    def test_rejects_page_address_mismatch(self):
        with self.assertRaisesRegex(ValueError, "address"):
            validate_segment_filename(
                "000000010000000000000001", 1, 16 * 1024 * 1024, 0)

    def test_rejects_segment_index_outside_size(self):
        with self.assertRaisesRegex(ValueError, "segment index"):
            validate_segment_filename(
                "000000010000000000000100", 1, 16 * 1024 * 1024,
                256 * 16 * 1024 * 1024)

    def test_rejects_non_wal_filename(self):
        for name in ("wal-segment", "00000001000000000000000Z",
                     "000000010000000000000000.partial"):
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "filename"):
                validate_segment_filename(name, 1, 16 * 1024 * 1024, 0)

    def test_rejects_invalid_geometry(self):
        for size in (0, 1000, True):
            with self.subTest(size=size), self.assertRaisesRegex(ValueError, "geometry"):
                validate_segment_filename(
                    "000000010000000000000000", 1, size, 0)


if __name__ == "__main__":
    unittest.main()
