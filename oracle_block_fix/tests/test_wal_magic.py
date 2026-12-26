"""WAL page-magic acceptance guard.

Real PostgreSQL 16.9 (192.168.220.171, PG 16.9 / page magic 0xD118) segments
used to be skipped entirely because 0xD118 was missing from the accepted set:
`pgwal` printed "records: 0" on a segment that held 1303 heap inserts.  This
test builds a synthetic but structurally valid segment so the acceptance list
can never regress silently again.
"""
import os
import shutil
import struct
import tempfile
import unittest

from pgrec import wal as W
from pgrec.pages import BLOCKSZ


def build_segment(magic: int, rmid: int = W.RM_HEAP_ID, info: int = 0x00,
                  body: bytes = b"") -> bytes:
    """One 8 KB WAL page (long header) holding a single record."""
    page = bytearray(BLOCKSZ)
    struct.pack_into("<H H I Q I", page, 0, magic, 0x0002, 1, 0, 0)
    # XLogLongPageHeaderData: sysid, seg size, xlog_blcksz, pad
    struct.pack_into("<Q I I I", page, 24, 0x1122334455667788, BLOCKSZ, BLOCKSZ, 0)
    # XLogRecord: tot_len u32, xid u32, prev u64, info u8, rmid u8, crc u32
    rec_len = W.SIZEOF_XLOG_RECORD + len(body)
    struct.pack_into("<I I Q", page, 40, rec_len, 42, 0)
    struct.pack_into("<B B", page, 56, info, rmid)
    struct.pack_into("<I", page, 58, 0)                        # crc placeholder
    page[40 + W.SIZEOF_XLOG_RECORD:40 + W.SIZEOF_XLOG_RECORD + len(body)] = body
    return bytes(page)


class WalMagicTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="aidbm_walmagic_")
        self.path = os.path.join(self.dir, "000000010000000000000001")

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def _parse(self, magic):
        with open(self.path, "wb") as fh:
            fh.write(build_segment(magic))
        return W.WalReader(self.path).parse()

    def test_pg16_magic_0xd118_is_accepted(self):
        self.assertIn(0xD118, W.XLOG_PAGE_MAGIC_V)
        stats = self._parse(0xD118)
        self.assertGreaterEqual(stats["records"], 1,
                                "PG16 page magic rejected -> 0 records")

    def test_known_magics_still_accepted(self):
        for magic in (0xD087, 0xD10D, 0xD113, 0xD118, 0xD101):
            self.assertGreaterEqual(self._parse(magic)["records"], 1, hex(magic))

    def test_unknown_magic_still_ignored(self):
        self.assertEqual(0, self._parse(0xD1FF)["records"])


if __name__ == "__main__":
    unittest.main()
