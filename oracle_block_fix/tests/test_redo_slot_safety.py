import struct
import unittest
from unittest.mock import patch

from pgrec.redo import _decode_update_new, _values_from_fpi


class RedoSlotSafetyTests(unittest.TestCase):
    def test_missing_old_payload(self):
        self.assertIsNone(_decode_update_new(b"", bytes(14), None, 1))

    def test_suffix_cannot_include_tuple_header(self):
        main = bytearray(14)
        main[7] = 0x40
        old = struct.pack("<HHB", 1, 0, 23) + b"ab"
        new = struct.pack("<H", 3) + struct.pack("<HHB", 1, 0, 23)
        self.assertIsNone(_decode_update_new(new, main, old, 1))

    def test_unknown_fpi_slot_never_scans_other_rows(self):
        with patch("pgrec.pages.Page") as page:
            page.return_value.items = [(24, 30, 1)]
            for slot in (None, 0, -1, 2):
                self.assertIsNone(_values_from_fpi(bytes(8192), [], slot))


if __name__ == "__main__":
    unittest.main()
