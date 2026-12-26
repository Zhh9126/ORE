import struct
import tempfile
import unittest
from pathlib import Path
from test_ntfs_mft import record
from windows_recovery.ntfs_mft import recover_mft, restore_fixups
from windows_recovery.ntfs_nonresident import (parse_attribute, export_stream,
                                                merge_nonresident_attributes)


def attribute(runs=b'\x11\x01\x04\x01\x01\x11\x01\xfe\x00',
              lowest=0, highest=2, allocated=1024, size=1536, initialized=1400):
    data = bytearray((72 + len(runs) + 7) & ~7)
    struct.pack_into('<II', data, 0, 0x80, len(data))
    data[8] = 1
    struct.pack_into('<H', data, 12, 0x8000)
    struct.pack_into('<QQH', data, 16, lowest, highest, 72)
    struct.pack_into('<QQQ', data, 40, allocated, size, initialized)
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


    def test_parse_nonresident_extension_extent_with_nonzero_lowest_vcn(self):
        spec = parse_attribute(attribute(b'\x11\x02\x05\x00',
                                         lowest=3, highest=4))
        self.assertEqual(spec['runs'], [(3, 5, 2)])
        self.assertEqual((spec['lowest_vcn'], spec['highest_vcn']), (3, 4))

    def test_merge_multiple_nonresident_extents_and_export_stream(self):
        first = attribute(b'\x11\x01\x04\x00', lowest=0, highest=0,
                          allocated=1536, size=1536, initialized=1536)
        second = attribute(b'\x11\x02\x05\x00', lowest=1, highest=2,
                           allocated=1536, size=1536, initialized=1536)
        merged = merge_nonresident_attributes([second, first])
        self.assertEqual(merged['runs'], [(0, 4, 1), (1, 5, 2)])
        self.assertEqual(merged['segments'], 2)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / 'volume.img'
            raw = bytearray(8 * 512)
            raw[4 * 512:5 * 512] = b'A' * 512
            raw[5 * 512:7 * 512] = b'B' * 1024
            source.write_bytes(raw)
            output = root / 'recovered.bin'
            self.assertEqual(export_stream(source, output, merged, cluster_size=512), 1536)
            self.assertEqual(output.read_bytes(), b'A' * 512 + b'B' * 1024)

    def test_merge_rejects_vcn_gap_overlap_missing_base_and_metadata_drift(self):
        base_attr = attribute(b'\x11\x01\x04\x00', lowest=0, highest=0,
                              allocated=2048, size=2048, initialized=2048)
        gap = attribute(b'\x11\x01\x05\x00', lowest=2, highest=2,
                        allocated=2048, size=2048, initialized=2048)
        overlap = attribute(b'\x11\x01\x05\x00', lowest=0, highest=0,
                            allocated=2048, size=2048, initialized=2048)
        drift = attribute(b'\x11\x01\x05\x00', lowest=1, highest=1,
                          allocated=2048, size=2047, initialized=2047)
        missing = attribute(b'\x11\x01\x05\x00', lowest=1, highest=1,
                            allocated=2048, size=2048, initialized=2048)
        for parts, message in (([base_attr, gap], 'gap'), ([base_attr, overlap], 'overlap'),
                               ([missing], 'base VCN'), ([base_attr, drift], 'metadata')):
            with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                merge_nonresident_attributes(parts)


    def test_merge_accepts_zero_size_fields_on_extension_extents(self):
        first = attribute(b'\x11\x01\x04\x00', lowest=0, highest=0,
                          allocated=1536, size=1536, initialized=1536)
        extension = attribute(b'\x11\x02\x05\x00', lowest=1, highest=2,
                              allocated=0, size=0, initialized=0)
        merged = merge_nonresident_attributes([extension, first])
        self.assertEqual(merged['runs'], [(0, 4, 1), (1, 5, 2)])
        self.assertEqual((merged['allocated'], merged['size'], merged['initialized']),
                         (1536, 1536, 1536))
