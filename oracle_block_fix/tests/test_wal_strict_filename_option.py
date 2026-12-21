import unittest
from unittest.mock import Mock

from pgrec.wal import WalReader


class WalStrictFilenameOptionTests(unittest.TestCase):
    def test_parse_segments_forwards_filename_verification_flag(self):
        reader = WalReader("unused")
        reader._pages = Mock(return_value=iter(()))
        reader._parse_pages = Mock(return_value={"records": 0})
        result = reader.parse_segments(["segment"], verify_records=True,
                                       verify_filenames=True)
        self.assertEqual(result, {"records": 0})
        reader._pages.assert_called_once_with(
            ["segment"], strict=True, verify_filenames=True)
        reader._parse_pages.assert_called_once_with(
            reader._pages.return_value, True)


if __name__ == "__main__":
    unittest.main()
