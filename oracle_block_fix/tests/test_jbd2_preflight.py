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


from linux_recovery.jbd2_preflight import inspect_revoke_block


class RevokeTests(unittest.TestCase):
    def parse(self, entries=(7, 8), flags=1, used=None, sequence=9,
              kind=5, size=1024, limit=100):
        sb = bytearray(fixture())
        struct.pack_into(">I", sb, 40, flags)
        profile = inspect_superblock(bytes(sb), 8192)
        b = bytearray(1024)
        width = 8 if flags & 2 else 4
        struct.pack_into(">4I", b, 0, MAGIC, kind, sequence,
                         16 + width * len(entries) if used is None else used)
        for i, entry in enumerate(entries):
            struct.pack_into(">Q" if width == 8 else ">I", b, 16+i*width, entry)
        return inspect_revoke_block(bytes(b[:size]), profile, limit, 9)

    def test_32bit(self):
        self.assertEqual(self.parse()["revoked_blocks"], [7, 8])

    def test_64bit(self):
        self.assertEqual(self.parse((2**32,), flags=3, limit=2**33)["revoked_blocks"], [2**32])

    def test_duplicate(self):
        self.assertEqual(self.parse((7, 7))["duplicate_count"], 1)

    def test_bounds(self):
        for used in (12, 17, 1028):
            with self.assertRaises(ValueError):
                self.parse(used=used)

    def test_checksum_tail(self):
        with self.assertRaises(ValueError):
            self.parse(flags=17, used=1024)
        self.assertFalse(self.parse(flags=17)["checksum_verified"])

    def test_sequence_and_type(self):
        for kw in (dict(sequence=8), dict(kind=2)):
            with self.assertRaises(ValueError):
                self.parse(**kw)

    def test_truncated_and_outside(self):
        for kw in (dict(size=512), dict(entries=(100,))):
            with self.assertRaises(ValueError):
                self.parse(**kw)

    def test_feature_and_authorization(self):
        with self.assertRaises(ValueError):
            self.parse(flags=0)
        self.assertFalse(self.parse()["replay_authorized"])
