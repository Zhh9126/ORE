import struct
import tempfile
import unittest
from pathlib import Path
from pgrec.wal import WalReader, WalError, BLOCKSZ

SIZE = 1024 * 1024


def segment(start, system=42, timeline=1):
    data = bytearray(SIZE)
    for offset in range(0, SIZE, BLOCKSZ):
        struct.pack_into('<HHIQI', data, offset, 0xD118,
                         2 if offset == 0 else 0, timeline, start + offset, 0)
    struct.pack_into('<QII', data, 24, system, SIZE, BLOCKSZ)
    return data


class SegmentTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def save(self, name, data):
        path = Path(self.tmp.name) / name
        path.write_bytes(data)
        return str(path)

    def pair(self):
        first, second = segment(0), segment(SIZE)
        # Fill the last page up to its final 16 bytes with one complete record.
        offset = SIZE - BLOCKSZ + 24
        struct.pack_into('<IIQBB', first, offset, BLOCKSZ - 40, 7, 0, 0, 1)
        raw = struct.pack('<IIQBBHI', 32, 9, 0, 0, 1, 0, 0) + b'payload!'
        first[-16:] = raw[:16]
        struct.pack_into('<H', second, 2, 3)
        struct.pack_into('<I', second, 16, 16)
        second[40:56] = raw[16:]
        return first, second, raw

    def test_cross_segment_record_and_repeat(self):
        first, second, raw = self.pair()
        paths = [self.save('a', first), self.save('b', second)]
        reader = WalReader(paths[0])
        received = []
        original = reader._finish_record
        def capture(data, lsn):
            received.append((data, lsn))
            return original(data, lsn)
        reader._finish_record = capture
        reader.parse_segments(paths)
        self.assertIn((raw, SIZE - 16), received)
        self.assertIn(SIZE - 16, [r.lsn for r in reader.records])
        self.assertFalse(reader.warnings)
        count = len(reader.records)
        reader.parse_segments(paths)
        self.assertEqual(count, len(reader.records))

    def test_reject_invalid_chains_and_clear_output(self):
        for change in ('gap', 'cluster', 'timeline', 'truncated', 'duplicate', 'empty'):
            with self.subTest(change=change):
                first, second, _ = self.pair()
                if change == 'gap':
                    second = segment(2 * SIZE)
                if change == 'cluster':
                    second = segment(SIZE, system=99)
                if change == 'timeline':
                    second = segment(SIZE, timeline=2)
                if change == 'truncated':
                    second = second[:-1]
                if change == 'empty':
                    second = b''
                paths = [self.save('a', first), self.save('b', second)]
                if change == 'duplicate':
                    paths[1] = paths[0]
                reader = WalReader(paths[0])
                with self.assertRaises(WalError):
                    reader.parse_segments(paths)
                self.assertEqual(reader.records, [])
                self.assertEqual(reader.fpis, [])
                self.assertEqual(reader.stats, {})

    def test_single_segment_keeps_incomplete_warning(self):
        first, _, _ = self.pair()
        reader = WalReader(self.save('a', first))
        reader.parse()
        self.assertTrue(any('beyond available segment' in w for w in reader.warnings))

    def test_empty_input(self):
        with self.assertRaises(WalError):
            WalReader('unused').parse_segments([])

    def verified_pair(self):
        from pgrec.wal_integrity import crc32c
        first, second, raw = self.pair()
        offset = SIZE - BLOCKSZ + 24
        end = SIZE - 16
        struct.pack_into("<I", first, offset + 20,
                         crc32c(first[offset + 24:end], first[offset:offset + 20]))
        raw = bytearray(raw)
        struct.pack_into("<Q", raw, 8, offset)
        struct.pack_into("<I", raw, 20, crc32c(raw[24:], raw[:20]))
        first[-16:] = raw[:16]
        second[40:56] = raw[16:]
        return first, second

    def test_verified_cross_segment_and_corruption(self):
        first, second = self.verified_pair()
        paths = [self.save("a", first), self.save("b", second)]
        reader = WalReader(paths[0])
        reader.parse_segments(paths, verify_records=True)
        self.assertEqual(len(reader.records), 2)
        second[55] ^= 1
        self.save("b", second)
        with self.assertRaisesRegex(WalError, "CRC32C"):
            reader.parse_segments(paths, verify_records=True)
        self.assertEqual(reader.records, [])
        self.assertEqual(reader.fpis, [])
        self.assertEqual(reader.stats, {})

    def test_manifest_chain(self):
        from hashlib import sha256
        from pgrec.wal import WalManifestError

        pair = self.verified_pair()
        paths = [self.save(f"0000000100000000{i:08X}", data)
                 for i, data in enumerate(pair)]
        hashes = [sha256(data).hexdigest() for data in pair]
        spec = dict(system_id=42, timeline=1, start=0, stop=2*SIZE,
                    segment_size=SIZE, sha256=hashes)
        reader = WalReader(paths[0])
        for change, code in [
            (dict(system_id=43), "wal_identity_mismatch"),
            (dict(timeline=2), "wal_identity_mismatch"),
            (dict(start=SIZE, stop=3*SIZE), "wal_identity_mismatch"),
            (dict(stop=SIZE), "wal_coverage"),
            (dict(start=1), "invalid_wal_range"),
            (dict(sha256=hashes[:1]), "wal_coverage"),
            (dict(sha256=["?", hashes[1]]), "invalid_wal_digest"),
            (dict(sha256=[hashes[0], "0"*64]), "wal_digest_mismatch"),
        ]:
            with self.subTest(change=change):
                reader.parse_manifest(paths, **spec)
                self.assertEqual(len(reader.records), 2)
                with self.assertRaises(WalManifestError) as err:
                    reader.parse_manifest(paths, **{**spec, **change})
                self.assertEqual(err.exception.code, code)
                self.assertFalse(reader.records or reader.stats or reader.fpis)
        pair[1][-1] ^= 1
        Path(paths[1]).write_bytes(pair[1])
        with self.assertRaises(WalManifestError) as err:
            reader.parse_manifest(paths, **spec)
        self.assertEqual(err.exception.index, 1)
        self.assertFalse(reader.records)

    def test_strict_filename_identity_is_checked_across_segments(self):
        first, second, _ = self.pair()
        first_path = self.save("000000010000000000000000", first)
        second_path = self.save("000000010000000000000001", second)
        reader = WalReader(first_path)
        reader.parse_segments([first_path, second_path], verify_filenames=True)
        self.assertFalse(reader.warnings)

    def test_strict_filename_identity_rejects_mislabeled_segment(self):
        first, second, _ = self.pair()
        first_path = self.save("000000010000000000000000", first)
        second_path = self.save("000000010000000000000002", second)
        reader = WalReader(first_path)
        with self.assertRaisesRegex(WalError, "address"):
            reader.parse_segments([first_path, second_path],
                                  verify_filenames=True)
        self.assertEqual(reader.records, [])

    def test_strict_page_boundary_faults(self):
        for fault, message in (
            ("timeline", "zero WAL timeline"),
            ("system", "zero WAL system"),
            ("address", "invalid WAL page address"),
            ("overflow", "invalid WAL page address"),
            ("oversize", "exceeds declared size"),
            ("empty", "empty WAL segment"),
        ):
            with self.subTest(fault=fault):
                data = segment(0)
                if fault == "timeline":
                    struct.pack_into("<I", data, 4, 0)
                elif fault == "system":
                    struct.pack_into("<Q", data, 24, 0)
                elif fault == "address":
                    struct.pack_into("<Q", data, 8, 1)
                elif fault == "overflow":
                    struct.pack_into("<Q", data, 8, (1 << 64) - 1)
                elif fault == "oversize":
                    data.extend(segment(SIZE)[:BLOCKSZ])
                    struct.pack_into("<H", data, SIZE + 2, 0)
                else:
                    data = b""
                path = self.save("fault", data)
                reader = WalReader(path)
                with self.assertRaisesRegex(WalError, message):
                    reader.parse_segments([path])
                self.assertEqual(reader.records, [])
                self.assertEqual(reader.fpis, [])
                self.assertEqual(reader.stats, {})
