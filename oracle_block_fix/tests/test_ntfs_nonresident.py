import struct
import tempfile
import unittest
from pathlib import Path
from test_ntfs_mft import record
from windows_recovery.ntfs_mft import recover_mft, restore_fixups
from windows_recovery.ntfs_nonresident import parse_attribute, export_stream


def attribute(runs=b'\x11\x01\x04\x01\x01\x11\x01\xfe\x00'):
    data = bytearray((72 + len(runs) + 7) & ~7)
    struct.pack_into('<II', data, 0, 0x80, len(data))
    data[8] = 1
    struct.pack_into('<H', data, 12, 0x8000)
    struct.pack_into('<QQH', data, 16, 0, 2, 72)
    struct.pack_into('<QQQ', data, 40, 1024, 1536, 1400)
    data[72:72 + len(runs)] = runs
    return data


def mft_record(attr):
    raw = bytearray(restore_fixups(record()))
    offset = struct.unpack_from('<H', raw, 20)[0]
    while struct.unpack_from('<I', raw, offset)[0] != 0x80:
        offset += struct.unpack_from('<I', raw, offset + 4)[0]
    raw[offset:] = bytes(len(raw) - offset)
    raw[offset:offset + len(attr)] = attr
    raw[offset + len(attr):offset + len(attr) + 4] = b'\xff' * 4
    struct.pack_into('<I', raw, 24, offset + len(attr) + 4)
    for index in (1, 2):
        end = index * 512
        raw[48 + index * 2:50 + index * 2] = raw[end - 2:end]
        raw[end - 2:end] = raw[48:50]
    return raw


class NonresidentTests(unittest.TestCase):
    def test_signed_relative_runs_and_sparse_coverage(self):
        self.assertEqual(parse_attribute(attribute())['runs'],
                         [(0, 4, 1), (1, None, 1), (2, 2, 1)])

    def test_mft_export_fragmented_sparse_initialized_and_source_unchanged(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            mft = root / 'MFT'
            mft.write_bytes(mft_record(attribute()))
            partition = bytearray(12 * 512)
            partition[4 * 512:5 * 512] = b'A' * 512
            partition[2 * 512:3 * 512] = b'B' * 512
            source = root / 'disk'
            original = b'P' * 1024 + partition + b'SUFFIX'
            source.write_bytes(original)
            results = recover_mft(mft, root / 'out', volume_image=source,
                                  cluster_size=512, volume_offset=1024,
                                  volume_length=len(partition))
            self.assertTrue(results[0]['recovered'], results)
            output = Path(results[0]['output'])
            self.assertEqual(output.read_bytes(), b'A' * 512 + bytes(512) + b'B' * 376 + bytes(136))
            self.assertEqual(source.read_bytes(), original)
            self.assertEqual(mft.read_bytes(), mft_record(attribute()))
            again = recover_mft(mft, root / 'out', volume_image=source, cluster_size=512,
                                volume_offset=1024, volume_length=len(partition))
            self.assertFalse(again[0]['recovered'])

    def test_invalid_mapping_and_unsupported_encryption(self):
        for change in ('negative', 'coverage', 'truncated', 'encrypted', 'extension'):
            with self.subTest(change=change):
                raw = attribute()
                if change == 'negative':
                    raw[74] = 255
                elif change == 'coverage':
                    struct.pack_into('<Q', raw, 24, 9)
                elif change == 'truncated':
                    raw = attribute(b'\x81\x01')
                elif change == 'encrypted':
                    struct.pack_into('<H', raw, 12, 0x4000)
                else:
                    struct.pack_into('<Q', raw, 16, 1)
                with self.assertRaises(ValueError):
                    parse_attribute(raw)

    def test_out_of_partition_run_fails_before_output_creation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            image = root / 'image'
            image.write_bytes(b'X' * (8 * 512))
            spec = parse_attribute(attribute())
            spec['runs'][0] = (0, 8, 1)
            output = root / 'output'
            with self.assertRaisesRegex(ValueError, 'partition'):
                export_stream(image, output, spec, cluster_size=512)
            self.assertFalse(output.exists())
