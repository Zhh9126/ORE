import struct
import tempfile
import unittest
from pathlib import Path
from windows_recovery.ntfs_mft import NtfsError, parse_record, recover_mft


def attribute(kind, value):
    size = (24 + len(value) + 7) & ~7
    buf = bytearray(size)
    struct.pack_into('<IIBBHHH', buf, 0, kind, size, 0, 0, 0, 0, 1)
    struct.pack_into('<IH', buf, 16, len(value), 24)
    buf[24:24 + len(value)] = value
    return buf


def record(payload=b'hello', name='中文文件.txt', active=False, nonresident=False):
    filename = bytearray(66)
    filename[64] = len(name.encode('utf-16-le')) // 2
    filename[65] = 1
    filename += name.encode('utf-16-le')
    data = attribute(0x80, payload)
    if nonresident:
        data = bytearray(64)
        struct.pack_into('<II', data, 0, 0x80, 64)
        data[8] = 1
    attrs = attribute(0x30, filename) + data + b'\xff' * 4
    buf = bytearray(1024)
    buf[:4] = b'FILE'
    struct.pack_into('<HH', buf, 4, 48, 3)
    struct.pack_into('<HHII', buf, 20, 56, int(active), 56 + len(attrs), 1024)
    buf[56:56 + len(attrs)] = attrs
    buf[48:50] = b'\xab\xcd'
    for index in (1, 2):
        end = index * 512
        buf[48 + index * 2:50 + index * 2] = buf[end - 2:end]
        buf[end - 2:end] = b'\xab\xcd'
    return bytes(buf)

def named_attribute(kind, name, value, attr_id=9):
    encoded = name.encode('utf-16-le')
    value_offset = (24 + len(encoded) + 7) & ~7
    size = (value_offset + len(value) + 7) & ~7
    raw = bytearray(size)
    struct.pack_into('<IIBBHHH', raw, 0, kind, size, 0, len(encoded) // 2, 24, 0, attr_id)
    struct.pack_into('<IH', raw, 16, len(value), value_offset)
    raw[24:24 + len(encoded)] = encoded
    raw[value_offset:value_offset + len(value)] = value
    return bytes(raw)

def filename_value(name, parent_ref):
    encoded = name.encode('utf-16-le')
    raw = bytearray(66 + len(encoded))
    struct.pack_into('<Q', raw, 0, parent_ref)
    raw[64] = len(encoded) // 2
    raw[65] = 1
    raw[66:] = encoded
    return bytes(raw)

def file_record_with_attrs(attrs, number=20, sequence=7):
    raw = bytearray(1024)
    raw[:4] = b'FILE'
    struct.pack_into('<HH', raw, 4, 48, 3)
    struct.pack_into('<H', raw, 16, sequence)
    struct.pack_into('<HHII', raw, 20, 56, 1, 56 + len(attrs) + 4, 1024)
    struct.pack_into('<I', raw, 44, number)
    raw[56:56 + len(attrs)] = attrs
    raw[56 + len(attrs):60 + len(attrs)] = b'\\xff' * 4
    raw[48:50] = b'\\xab\\xcd'
    for index in (1, 2):
        end = index * 512
        raw[48 + index * 2:50 + index * 2] = raw[end - 2:end]
        raw[end - 2:end] = b'\\xab\\xcd'
    return bytes(raw)


class NtfsMftTests(unittest.TestCase):
    def test_unicode_resident_data_crosses_fixup_stride(self):
        payload = bytes(range(256)) * 2 + b'end'
        item = parse_record(record(payload))
        self.assertEqual(item['data'], payload)
        self.assertEqual(item['name'], '中文文件.txt')
        self.assertTrue(item['deleted'])

    def test_torn_record_and_nonresident_are_explicit_failures(self):
        raw = bytearray(record())
        raw[510] ^= 1
        with self.assertRaisesRegex(NtfsError, 'sequence mismatch'):
            parse_record(raw)
        with self.assertRaisesRegex(NtfsError, 'nonresident'):
            parse_record(record(nonresident=True))

    def test_export_and_filename_confinement_no_overwrite(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / 'MFT'
            original = record(name='..\\逃逸.txt') + record(active=True) + record(nonresident=True)
            source.write_bytes(original)
            out = Path(tmp) / 'out'
            result = recover_mft(source, out)
            self.assertEqual(len(result), 2)
            self.assertTrue(result[0]['recovered'])
            self.assertEqual((out / 'ntfs_record_0.bin').read_bytes(), b'hello')
            self.assertIn('nonresident', result[1]['error'])
            self.assertEqual(source.read_bytes(), original)
            again = recover_mft(source, out)
            self.assertFalse(again[0]['recovered'])
            self.assertEqual((out / 'ntfs_record_0.bin').read_bytes(), b'hello')

    def test_truncated_stream_and_attribute_bounds(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'MFT'
            path.write_bytes(record()[:-1])
            result = recover_mft(path, Path(tmp) / 'out')
            self.assertFalse(result[0]['recovered'])
            self.assertIn('truncated', result[0]['error'])
        raw = bytearray(record())
        struct.pack_into('<I', raw, 60, 2000)
        with self.assertRaisesRegex(NtfsError, 'attribute bounds'):
            parse_record(raw)


    def test_named_data_streams_and_multiple_file_names_are_preserved(self):
        attrs = (attribute(0x30, filename_value('primary.db', (1 << 48) | 5)) +
                 attribute(0x30, filename_value('hardlink.db', (2 << 48) | 10)) +
                 attribute(0x80, b'base-data') +
                 named_attribute(0x80, 'secret', b'named-stream') + b'\\xff' * 4)
        item = parse_record(file_record_with_attrs(attrs))
        self.assertEqual(len(item['metadata']['file_names']), 2)
        self.assertEqual(len(item['metadata']['hard_links']), 2)
        self.assertEqual(item['metadata']['file_names'][1]['name'], 'hardlink.db')
        self.assertEqual(item['named_streams'][0]['name'], 'secret')
        self.assertEqual(item['named_streams'][0]['data'], b'named-stream')
