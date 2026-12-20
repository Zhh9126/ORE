import struct
import unittest
from linux_recovery.jbd2_preflight import inspect_superblock, MAGIC


def fixture(**kw):
    b = bytearray(1024)
    fields = dict(magic=MAGIC, kind=4, sequence=0, size=1024,
                  count=8, first=1, tid=9, start=2)
    fields.update(kw)
    struct.pack_into(">8I", b, 0, *fields.values())
    return bytes(b)


class JournalPreflightTests(unittest.TestCase):
    def test_valid(self):
        r = inspect_superblock(fixture(), 8192)
        self.assertEqual(r["transaction_sequence"], 9)
        self.assertFalse(r["replay_authorized"])

    def test_short(self):
        with self.assertRaises(ValueError):
            inspect_superblock(b"x", 8192)

    def test_magic(self):
        with self.assertRaises(ValueError):
            inspect_superblock(fixture(magic=0), 8192)

    def test_geometry(self):
        with self.assertRaises(ValueError):
            inspect_superblock(fixture(size=2048), 8192)

    def test_ring(self):
        with self.assertRaises(ValueError):
            inspect_superblock(fixture(first=8), 8192)

    def test_start(self):
        with self.assertRaises(ValueError):
            inspect_superblock(fixture(start=8), 8192)

    def test_truncated(self):
        self.assertIn("truncated-journal", inspect_superblock(fixture(), 4096)["issues"])

    def test_features(self):
        b = bytearray(fixture())
        struct.pack_into(">I", b, 40, 0x80000018)
        r = inspect_superblock(bytes(b), 8192)
        self.assertIn("unknown-feature", r["issues"])
        self.assertIn("conflicting-checksum-versions", r["issues"])
