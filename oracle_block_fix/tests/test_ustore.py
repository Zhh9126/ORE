"""Synthetic UHeap layout tests, not vendor sample validation."""
import hashlib
import io
import json
import struct
import tempfile
import unittest
from contextlib import redirect_stdout

from pgrec.ustore import extract, main


class UHeapTests(unittest.TestCase):
    def setUp(self):
        self.page = bytearray(8192)
        struct.pack_into("<6H", self.page, 12, 168, 8152, 8192, 0x2007, 0, 4)
        struct.pack_into("<QQ", self.page, 32, 9000, 123)
        for i, start in enumerate((8176, 8152)):
            struct.pack_into("<I", self.page, 160 + i * 4, start | 32768 | (16 << 17))
            struct.pack_into("<IBBHHB5s", self.page, start, 10+i, i, 0, 8, 1, 12, b'xDATA')

    def test_physical(self):
        result = extract(self.page, 160)
        self.assertEqual(result["xid_base"], 9000)
        self.assertEqual([r["short_xid"] for r in result["rows"]], [10, 11])
        self.assertEqual(result["rows"][0]["payload_hex"], b"DATA".hex())
        self.assertEqual(result["visibility"], "unknown")

    def test_geometry(self):
        for offset in (0, 161, 172):
            with self.assertRaises(ValueError):
                extract(self.page, offset)
        with self.assertRaises(ValueError):
            extract(self.page[:-1], 160)
        self.page[20] = 255  # potential free space does not affect physical bounds
        self.page[22] = 255
        with self.assertRaises(ValueError):
            extract(self.page, 160)

    def test_digest_and_slot(self):
        extract(self.page, 160, sha256=hashlib.sha256(self.page).hexdigest())
        with self.assertRaises(ValueError):
            extract(self.page, 160, sha256="00"*32)
        for slot in (0, 3):
            with self.assertRaises(ValueError):
                extract(self.page, 160, slot=slot)

    def test_alias_hidden_by_selection(self):
        self.page[164:168] = self.page[160:164]
        result = extract(self.page, 160, slot=1)
        self.assertFalse(result["rows"])
        self.assertIn("overlap", result["rejected"][0]["reason"])

    def test_damaged_header(self):
        for field, value in ((4, 5), (10, 10), (10, 17)):
            page = self.page.copy()
            page[8176+field] = value
            self.assertEqual([r["slot"] for r in extract(page, 160)["rows"]], [2])

    def test_pointer_damage(self):
        for word in (1 << 16, 8151 | 32768 | (16 << 17), 8190 | 32768 | (16 << 17)):
            struct.pack_into("<I", self.page, 160, word)
            result = extract(self.page, 160)
            self.assertEqual(len(result["rows"]), 1)
            self.assertEqual(result["rejected"][0]["slot"], 1)

    def test_cli(self):
        with tempfile.NamedTemporaryFile() as source, redirect_stdout(io.StringIO()) as out:
            source.write(bytes(8192) + self.page)
            source.flush()
            self.assertEqual(main([source.name, "--directory-offset", "160",
                                   "--page", "1", "--slot", "2"]), 0)
            row, = json.loads(out.getvalue())["rows"]
            self.assertEqual(row["file_offset"], 8192 + 8152)
            self.assertEqual(bytes.fromhex(row["tuple_hex"]), self.page[8152:8168])
