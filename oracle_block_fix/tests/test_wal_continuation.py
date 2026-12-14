import struct
import tempfile
import unittest
from pathlib import Path

from pgrec.wal import WalReader, BLOCKSZ


def page(addr, flags=0, remaining=0, timeline=1):
    buf = bytearray(BLOCKSZ)
    struct.pack_into("<HHIQI", buf, 0, 0xD118, flags, timeline, addr, remaining)
    return buf


def record(buf, offset):
    struct.pack_into("<IIQBB", buf, offset, 24, 1, 0, 0, 1)


class WalContinuationTests(unittest.TestCase):
    def reader(self, data):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name) / "wal"
        path.write_bytes(data)
        return WalReader(str(path))

    def test_orphan_continuation_is_not_a_record(self):
        buf = page(0, 1, 24)
        record(buf, 24)
        record(buf, 48)
        reader = self.reader(buf)
        reader.parse()
        self.assertEqual([r.lsn for r in reader.records], [48])
        reader.parse()
        self.assertEqual([r.lsn for r in reader.records], [48])

    def test_gap_discards_pending_record(self):
        first = page(0)
        struct.pack_into("<I", first, 24, BLOCKSZ)
        second = page(2 * BLOCKSZ, 1, 24)
        record(second, 48)
        reader = self.reader(first + second)
        reader.parse()
        self.assertEqual([r.lsn for r in reader.records], [2 * BLOCKSZ + 48])
        self.assertTrue(any("discontinuity" in w for w in reader.warnings))

    def test_truncated_page_warns(self):
        reader = self.reader(page(0) + b"short")
        reader.parse()
        self.assertTrue(any("truncated WAL page" in w for w in reader.warnings))
