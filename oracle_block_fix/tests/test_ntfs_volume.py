import json
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from test_ntfs_mft import attribute
from windows_recovery.ntfs_volume import NtfsVolume, parse_boot


def nonresident(runs, clusters, size, cluster_size=512):
    data = bytearray((64 + len(runs) + 7) & ~7)
    struct.pack_into('<II', data, 0, 0x80, len(data))
    data[8] = 1
    struct.pack_into('<QQH', data, 16, 0, clusters - 1, 64)
    struct.pack_into('<QQQ', data, 40, clusters * cluster_size, size, size)
    data[64:64 + len(runs)] = runs
    return data


def file_record(data_attr, name, size, active=False):
    filename = bytearray(66)
    filename[64] = len(name.encode('utf-16-le')) // 2
    filename[65] = 1
    filename += name.encode('utf-16-le')
    attrs = attribute(0x30, filename) + data_attr + b'\xff' * 4
    raw = bytearray(size)
    raw[:4] = b'FILE'
    count = size // 512 + 1
    first = (48 + count * 2 + 7) & ~7
    struct.pack_into('<HH', raw, 4, 48, count)
    struct.pack_into('<HHII', raw, 20, first, int(active), first + len(attrs), size)
    raw[first:first + len(attrs)] = attrs
    raw[48:50] = b'\x12\x34'
    for index in range(1, count):
        end = index * 512
        raw[48 + index * 2:50 + index * 2] = raw[end - 2:end]
        raw[end - 2:end] = raw[48:50]
    return raw


def volume_image(sector=512):
    cluster = sector
    record_size = 1024 if sector == 512 else 4096
    first = 3 if sector == 512 else 1
    count = 3 * record_size // cluster
    mapping = bytes((0x11, first, 4, 0x11, count - first, 16, 0))
    metadata = file_record(nonresident(mapping, count, 3 * record_size, cluster), '$MFT', record_size, True)
    resident = file_record(attribute(0x80, b'resident bytes'), '中文.txt', record_size)
    payload = b'fragment data\x00' * 50
    file_clusters = (len(payload) + cluster - 1) // cluster
    data_mapping = bytes((0x11, file_clusters, 30, 0))
    external = file_record(nonresident(data_mapping, file_clusters, len(payload), cluster), 'database.bin', record_size)
    logical = metadata + resident + external
    disk = bytearray(64 * cluster)
    disk[3:11] = b'NTFS    '
    struct.pack_into('<H', disk, 11, sector)
    disk[13] = 1
    struct.pack_into('<QQQ', disk, 40, 64, 4, 40)
    struct.pack_into('<b', disk, 64, -10 if sector == 512 else -12)
    struct.pack_into('<Q', disk, 72, 0x42)
    disk[510:512] = b'\x55\xaa'
    split = first * cluster
    disk[4 * cluster:4 * cluster + split] = logical[:split]
    disk[20 * cluster:20 * cluster + len(logical) - split] = logical[split:]
    disk[40 * cluster:40 * cluster + record_size] = metadata
    disk[30 * cluster:30 * cluster + len(payload)] = payload
    return disk, payload


class NtfsVolumeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.image = self.root / 'disk.img'

    def test_boot_geometry_512_and_4096_sectors(self):
        for sector in (512, 4096):
            disk, _ = volume_image(sector)
            geometry = parse_boot(disk[:512], len(disk))
            self.assertEqual(geometry['sector_size'], sector)
            self.assertEqual(geometry['record_size'], 1024 if sector == 512 else 4096)
        disk, _ = volume_image()
        for field in ('signature', 'size', 'cluster'):
            bad = bytearray(disk[:512])
            if field == 'signature':
                bad[3] = 0
            elif field == 'size':
                struct.pack_into('<Q', bad, 40, 10000)
            else:
                bad[13] = 3
            with self.assertRaises(ValueError):
                parse_boot(bad, len(disk))

    def test_volume_recovery_without_exported_mft_and_source_preserved(self):
        for sector in (512, 4096):
            with self.subTest(sector=sector):
                disk, payload = volume_image(sector)
                self.image.write_bytes(b'P' * 4096 + disk + b'next partition')
                before = self.image.read_bytes()
                output = self.root / str(sector)
                with NtfsVolume(self.image, offset=4096, length=len(disk)) as volume:
                    self.assertEqual(volume.info()['record_count'], 3)
                    self.assertEqual([e['name'] for e in volume.preview()], ['中文.txt', 'database.bin'])
                    result = volume.recover(output)
                self.assertEqual(len(result), 2, result)
                self.assertTrue(all(r['recovered'] for r in result), result)
                self.assertEqual((output / 'ntfs_record_1.bin').read_bytes(), b'resident bytes')
                self.assertEqual((output / 'ntfs_record_2.bin').read_bytes(), payload)
                self.assertEqual(before, self.image.read_bytes())

    def test_fragmented_mft_record_crosses_mapping_boundary(self):
        disk, _ = volume_image()
        self.image.write_bytes(disk)
        with NtfsVolume(self.image) as volume:
            raw = volume.read_mft(1024, 1024)
            self.assertEqual(raw, disk[6 * 512:7 * 512] + disk[20 * 512:21 * 512])
            self.assertEqual(len(list(volume.records(2))), 2)
            with self.assertRaises(ValueError):
                volume.read_mft(3072, 1)

    def test_mirror_bootstrap_is_explicit_and_reported(self):
        disk, _ = volume_image()
        disk[4 * 512:4 * 512 + 4] = b'BAAD'
        self.image.write_bytes(disk)
        with self.assertRaises(ValueError):
            NtfsVolume(self.image)
        with NtfsVolume(self.image, allow_mirror=True) as volume:
            self.assertEqual(volume.info()['bootstrap_source'], 'MFTMirr')
            self.assertTrue(volume.info()['bootstrap_warning'])
            entries = list(volume.preview())
            self.assertIn('error', entries[0])  # damaged original remains visible
            self.assertEqual(entries[1]['name'], '中文.txt')

    def test_progress_and_cancellation_keep_completed_outputs(self):
        disk, _ = volume_image()
        self.image.write_bytes(disk)
        progress = []
        output = self.root / 'cancelled'
        with NtfsVolume(self.image) as volume:
            with self.assertRaises(InterruptedError):
                volume.recover(output, progress=progress.append,
                               cancelled=lambda: len(progress) >= 2)
        self.assertEqual(progress, [0, 1])
        self.assertEqual((output / 'ntfs_record_1.bin').read_bytes(), b'resident bytes')
        self.assertFalse((output / 'ntfs_record_2.bin').exists())

    def test_cli_preview_and_recovery(self):
        disk, _ = volume_image()
        self.image.write_bytes(disk)
        cwd = Path(__file__).parents[1]
        command = [sys.executable, '-m', 'windows_recovery.ntfs_volume', str(self.image)]
        preview = subprocess.run(command + ['--list-only'], cwd=cwd, capture_output=True, text=True)
        self.assertEqual(preview.returncode, 0, preview.stderr)
        self.assertEqual(len(json.loads(preview.stdout)['records']), 2)
        output = self.root / 'cli'
        recovery = subprocess.run(command + [str(output)], cwd=cwd, capture_output=True, text=True)
        self.assertEqual(recovery.returncode, 0, recovery.stdout + recovery.stderr)
        self.assertTrue(all(e['recovered'] for e in json.loads(recovery.stdout)['records']))
