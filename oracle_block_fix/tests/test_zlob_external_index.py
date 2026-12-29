import hashlib
import struct
import unittest

from mysqlrec.lob import LobError, read_lob_checked
if __package__:
    from . import test_mysql_lob_checked as fixtures
else:
    import test_mysql_lob_checked as fixtures


class ExternalIndex(unittest.TestCase):
    def setUp(self):
        root, frag, self.ref = fixtures.CheckedLobReaderTests().shared()
        frag[25] = 28
        self.pages = {5: root, 6: frag}
        for page in (7, 8):
            raw = self.pages[page] = bytearray(1024)
            raw[25] = 27
            struct.pack_into(">I", raw, 4, page)
        self.relink([(5, 136), (8, 39), (7, 105)])

    def relink(self, addresses):
        root = self.pages[5]
        null = (0xffffffff, 0)
        records = [bytes(root[i:i+66]) for i in (136, 202, 268)]
        root[136:334] = bytes(198)
        struct.pack_into(">IHIH", root, 92, *addresses[0], *addresses[-1])
        for i, (num, off) in enumerate(addresses):
            pg = self.pages[num]
            pg[off:off+66] = records[i]
            struct.pack_into(">IHIH", pg, off, *(addresses[i-1] if i else null),
                             *(addresses[i+1] if i < 2 else null))

    def read(self, **kwargs):
        self.scanner = fixtures.Scanner(self.pages)
        return read_lob_checked(self.scanner, self.ref, 1024, zip_space=0, **kwargs)

    def test_mixed_reverse_order(self):
        trace = []
        self.assertEqual(self.read(trace=trace), b"onemiddleend")
        self.assertEqual(self.scanner.calls, [5, 8, 7, 6])
        self.assertEqual([t["page"] for t in trace if t.get("role") == "zlob_index"], [8, 7])
        self.assertTrue(all(t["page_type"] == 28 for t in trace if t["page"] == 6))

    def test_external_only_and_revisit(self):
        self.pages[5] = fixtures.CheckedLobReaderTests().shared()[0]
        self.relink([(7, 39), (8, 39), (7, 105)])
        self.assertEqual(self.read(), b"onemiddleend")
        self.assertEqual(self.scanner.calls.count(7), 1)

    def test_verified_mirror(self):
        manifest = {n: dict(sha256=hashlib.sha256(p).hexdigest()) for n,p in self.pages.items()}
        self.pages[9] = self.pages[8].copy()
        manifest[8]["copies"] = [9]
        self.pages[8][39] ^= 1
        self.assertEqual(self.read(trusted=manifest), b"onemiddleend")
        self.assertIn(9, self.scanner.calls)

    def test_invalid_index(self):
        for offset in (4, 25, 34, 38, 39, 45):
            with self.subTest(offset=offset), self.assertRaises(LobError):
                self.pages[8][offset] ^= 1
                try:
                    self.read()
                finally:
                    self.pages[8][offset] ^= 1

    def test_payload_alias(self):
        struct.pack_into(">I", self.pages[8], 39+48, 7)
        with self.assertRaisesRegex(LobError, "reused as payload"):
            self.read()

    def test_budget(self):
        with self.assertRaises(LobError):
            self.read(max_pages=2)

    def test_cycle(self):
        struct.pack_into(">IH", self.pages[8], 45, 5, 136)
        with self.assertRaisesRegex(LobError, "cyclic"):
            self.read()

    def test_external_index_data_to_shared_fragment(self):
        page = self.pages[9] = bytearray(1024)
        page[25] = 26
        struct.pack_into(">I", page, 4, 9)
        struct.pack_into(">I", page, 12, 6)
        struct.pack_into(">I", page, 39, 5)
        struct.pack_into(">I", self.pages[8], 39+48, 9)
        frag = self.pages[6]
        extent, = struct.unpack_from(">H", frag, 284)
        page[49:54] = frag[288:293]
        struct.pack_into(">H", frag, 284, extent-5)
        frag[288:280+extent-5] = frag[293:280+extent]
        self.assertEqual(self.read(), b"onemiddleend")
        self.assertEqual(self.scanner.calls, [5, 8, 7, 6, 9])

    def test_fragment_damage_preserves_neighbors(self):
        from mysqlrec.lob import PartialZlobError
        self.pages[6][288] ^= 1
        with self.assertRaises(PartialZlobError) as err:
            self.read()
        left, gap, right = err.exception.pieces
        self.assertEqual(bytes.fromhex(left["hex"]), b"one")
        self.assertEqual((gap["offset"], gap["length"]), (3, 6))
        self.assertNotIn("hex", gap)
        self.assertEqual(bytes.fromhex(right["hex"]), b"end")
