import ast
import hashlib
import json
import os
import struct
import tempfile
import types
import typing
import unittest
import uuid
import zlib
from pathlib import Path
from test_ntfs_volume import volume_image
from disk_recovery.partitions import discover, PartitionError
from disk_recovery.workflow import execute
from windows_recovery.ntfs_volume import NtfsVolume

ROOT = Path(__file__).parents[1]


def gpt_disk(sector=512):
    volume, _ = volume_image(sector)
    volume = volume.replace('database.bin'.encode('utf-16-le'), 'database.mdf'.encode('utf-16-le'))
    disk = bytearray(256 * sector)
    disk[510:512] = b'\x55\xaa'
    disk[450] = 0xEE
    struct.pack_into('<II', disk, 454, 1, 255)
    table = bytearray(128 * 128)
    table[:16] = uuid.UUID('ebd0a0a2-b9e5-4433-87c0-68b6b72699c7').bytes_le
    table[16:32] = bytes(range(16))
    start = 40 if sector == 512 else 10
    struct.pack_into('<QQ', table, 32, start, start + len(volume) // sector - 1)
    name = 'Windows 数据'.encode('utf-16-le')
    table[56:56 + len(name)] = name
    blocks = len(table) // sector
    first, last = 2 + blocks, 254 - blocks
    disk[2 * sector:2 * sector + len(table)] = table
    disk[(255 - blocks) * sector:255 * sector] = table
    for current, alternate, array in ((1, 255, 2), (255, 1, 255 - blocks)):
        header = bytearray(sector)
        struct.pack_into('<8sIIIIQQQQ16sQIII', header, 0, b'EFI PART', 0x10000, 92, 0, 0,
                         current, alternate, first, last, bytes(range(16)), array, 128, 128,
                         zlib.crc32(table) & 0xFFFFFFFF)
        struct.pack_into('<I', header, 16, zlib.crc32(header[:92]) & 0xFFFFFFFF)
        disk[current * sector:(current + 1) * sector] = header
    disk[start * sector:start * sector + len(volume)] = volume
    return disk


def mbr_entry(disk, sector_offset, slot, kind, start, length):
    base = sector_offset + 446 + slot * 16
    disk[sector_offset + 510:sector_offset + 512] = b'\x55\xaa'
    disk[base + 4] = kind
    struct.pack_into('<II', disk, base + 8, start, length)


class DiskRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.image = self.root / 'disk.img'

    def test_gpt_crc_and_sector_autodetection(self):
        for sector in (512, 4096):
            disk = gpt_disk(sector)
            self.image.write_bytes(disk)
            table = discover(self.image)
            self.assertEqual(table['scheme'], 'gpt')
            self.assertEqual(table['sector_size'], sector)
            self.assertEqual(table['partitions'][0]['filesystem'], 'ntfs')
            self.assertEqual(table['partitions'][0]['name'], 'Windows 数据')
            for location in (sector + 56, sector * 2 + 80, 255 * sector + 56):
                bad = bytearray(disk)
                bad[location] ^= 1
                self.image.write_bytes(bad)
                with self.assertRaises(PartitionError):
                    discover(self.image, sector)

    def test_mbr_ebr_relative_links_and_cycle_rejection(self):
        disk = bytearray(256 * 512)
        mbr_entry(disk, 0, 0, 0x83, 5, 20)
        mbr_entry(disk, 0, 1, 0x0F, 40, 160)
        disk[5 * 512:5 * 512 + 4] = b'XFSB'
        mbr_entry(disk, 40 * 512, 0, 7, 1, 64)
        mbr_entry(disk, 40 * 512, 1, 0x0F, 80, 80)
        mbr_entry(disk, 120 * 512, 0, 7, 1, 64)
        volume, _ = volume_image()
        disk[41 * 512:105 * 512] = volume
        disk[121 * 512:185 * 512] = volume
        self.image.write_bytes(disk)
        table = discover(self.image, 512)
        self.assertEqual([p['id'] for p in table['partitions']], ['1', '5', '6'])
        self.assertEqual([p['offset'] for p in table['partitions']], [5 * 512, 41 * 512, 121 * 512])
        mbr_entry(disk, 120 * 512, 1, 0x0F, 0, 160)
        self.image.write_bytes(disk)
        with self.assertRaisesRegex(PartitionError, 'cyclic'):
            discover(self.image, 512)

    def test_mbr_4096_sector_autodetection(self):
        disk = bytearray(256 * 4096)
        mbr_entry(disk, 0, 0, 7, 8, 64)
        volume, _ = volume_image(4096)
        disk[8 * 4096:72 * 4096] = volume
        self.image.write_bytes(disk)
        table = discover(self.image)
        self.assertEqual(table['sector_size'], 4096)
        self.assertEqual(table['partitions'][0]['offset'], 8 * 4096)
        self.assertEqual(table['partitions'][0]['filesystem'], 'ntfs')

    def test_filesystem_signatures(self):
        for fs, position, signature in (('ntfs', 3, b'NTFS    '), ('ext4', 1080, b'\x53\xef'), ('xfs', 0, b'XFSB')):
            disk = bytearray(8192)
            disk[position:position + len(signature)] = signature
            if fs == 'ntfs':
                disk[510:512] = b'\x55\xaa'
            self.image.write_bytes(disk)
            self.assertEqual(discover(self.image)['partitions'][0]['filesystem'], fs)

    def test_backup_boot_read_only_recovery(self):
        for sector in (512, 4096):
            disk, _ = volume_image(sector)
            disk[len(disk) - sector:len(disk) - sector + 512] = disk[:512]
            disk[:512] = bytes(512)
            self.image.write_bytes(disk)
            with self.assertRaises(ValueError):
                NtfsVolume(self.image)
            with NtfsVolume(self.image, allow_backup_boot=True) as volume:
                self.assertEqual(volume.info()['boot_source'], 'backup-read-only')
            report = execute('recover', {'file': str(self.image), 'BACKUP_BOOT': '1', 'OUT': str(self.root / str(sector))})
            self.assertEqual(report['status'], 'completed', report)
            self.assertEqual(report['recovered_count'], 2)
            self.assertEqual(self.image.read_bytes(), disk)

    def test_selection_hash_report_and_independent_reverify(self):
        self.image.write_bytes(gpt_disk())
        original = self.image.read_bytes()
        params = {'file': str(self.image), 'PARTITION': '1', 'DB_ONLY': '1', 'OUT': str(self.root / 'exports')}
        preview = execute('preview', params)
        self.assertEqual(preview['status'], 'completed', preview)
        self.assertEqual([e['id'] for e in preview['results']], ['ntfs:2'])
        params['IDS'] = 'ntfs:2'
        report = execute('recover', params)
        self.assertEqual(report['status'], 'completed', report)
        self.assertEqual(report['recovered_count'], 1)
        entry = report['results'][0]
        self.assertTrue(entry['integrity_verified'])
        self.assertEqual(entry['expected_sha256'], hashlib.sha256(Path(entry['output']).read_bytes()).hexdigest())
        self.assertEqual(len(list((Path(report['outdir']) / 'files').iterdir())), 1)
        stored = json.loads(Path(report['report_path']).read_text())
        self.assertEqual(stored['status'], 'completed')
        self.assertTrue(stored['risks'])
        self.assertEqual(execute('verify', {'file': report['report_path']})['status'], 'verified')
        Path(entry['output']).write_bytes(b'tampered')
        self.assertEqual(execute('verify', {'file': report['report_path']})['status'], 'unverified')
        self.assertEqual(self.image.read_bytes(), original)

    def test_linux_exports_are_verified_and_selective(self):
        import test_xfs_formats as xf
        from test_ext4_formats import superblock
        for fs in ('ext4', 'xfs'):
            if fs == 'xfs':
                disk = xf.image()
                wanted, expected = 'xfs:disk:17', b'R' * 1024
            else:
                disk = bytearray(64 * 4096)
                sb = superblock(feature64=True)
                struct.pack_into('<I', sb, 0, 16)
                struct.pack_into('<I', sb, 40, 16)
                disk[1024:2048] = sb
                struct.pack_into('<III', disk, 4096, 3, 4, 5)
                off = 5 * 4096 + 10 * 256
                expected = b'ext4 source bytes'
                struct.pack_into('<H', disk, off, 0x8180)
                struct.pack_into('<I', disk, off + 4, len(expected))
                struct.pack_into('<I', disk, off + 28, 8)
                struct.pack_into('<I', disk, off + 32, 0x80000)
                struct.pack_into('<HHHHI', disk, off + 40, 0xF30A, 1, 4, 0, 0)
                struct.pack_into('<IHHI', disk, off + 52, 0, 1, 0, 8)
                disk[8 * 4096:8 * 4096 + len(expected)] = expected
                wanted = 'ext4:11'
            self.image.write_bytes(disk)
            report = execute('recover', {'file': str(self.image), 'IDS': wanted,
                                          'OUT': str(self.root / fs)})
            self.assertEqual(report['status'], 'completed', report)
            self.assertEqual(report['recovered_count'], 1, report)
            entry = report['results'][0]
            self.assertEqual(Path(entry['output']).read_bytes(), expected)
            self.assertTrue(entry['integrity_verified'])

    def test_cancel_retains_completed_export_and_report(self):
        disk, _ = volume_image()
        self.image.write_bytes(disk)
        stop = [False]
        def progress(value, message):
            if value >= .3:
                stop[0] = True
        report = execute('recover', {'file': str(self.image), 'OUT': str(self.root / 'kept')},
                         progress=progress, cancelled=lambda: stop[0])
        self.assertEqual(report['status'], 'cancelled')
        self.assertEqual(report['recovered_count'], 1)
        entry = report['results'][0]
        self.assertTrue(Path(entry['output']).exists())
        self.assertTrue(entry['integrity_verified'])
        self.assertEqual(json.loads(Path(report['report_path']).read_text())['status'], 'cancelled')

    def test_cancellation_error_and_partial_reports(self):
        disk, _ = volume_image()
        self.image.write_bytes(disk)
        params = {'file': str(self.image), 'OUT': str(self.root / 'cancel')}
        report = execute('recover', params, cancelled=lambda: True)
        self.assertEqual(report['status'], 'cancelled')
        self.assertTrue(Path(report['report_path']).is_file())
        bad = execute('recover', dict(params, PARTITION='999'))
        self.assertEqual(bad['status'], 'error')
        self.assertTrue(Path(bad['report_path']).is_file())
        disk[6 * 512 + 510] ^= 1
        self.image.write_bytes(disk)
        partial = execute('recover', params)
        self.assertEqual(partial['status'], 'partial', partial)
        self.assertGreater(partial['failed_count'], 0)
        self.assertGreater(partial['recovered_count'], 0)


def load_api():
    tree = ast.parse((ROOT / 'web/api.py').read_text())
    cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == 'ApiHandler')
    namespace = dict(vars(typing), C=types.SimpleNamespace(), time=__import__('time'),
                     tempfile=__import__('tempfile'), os=os, Path=Path)
    exec(compile(ast.fix_missing_locations(ast.Module(body=[ast.ImportFrom(module='__future__', names=[ast.alias(name='annotations')], level=0), cls], type_ignores=[])), 'web/api.py', 'exec'), namespace)
    return namespace['ApiHandler']()


class EntryPointTests(unittest.TestCase):
    def test_main_cli_registration_and_handler(self):
        commands = ast.parse((ROOT / 'cli/commands.py').read_text())
        cls = next(n for n in commands.body if isinstance(n, ast.ClassDef) and n.name == 'CliRunner')
        class Handlers:
            def __getattr__(self, name):
                return lambda *args: None
        ns = dict(vars(typing), argparse=__import__('argparse'), os=os, sys=__import__('sys'),
                  C=types.SimpleNamespace(), H=Handlers(), deleted_rows=Handlers())
        exec(compile(ast.Module(body=[cls], type_ignores=[]), 'cli/commands.py', 'exec'), ns)
        parser = ns['CliRunner']([]).build_parser()
        args = parser.parse_args(['disk-recover', 'preview', 'disk.img', 'DB_ONLY=1'])
        self.assertEqual((args.cmd, args.mode, args.file), ('disk-recover', 'preview', 'disk.img'))
        handlers = ast.parse((ROOT / 'cli/handlers.py').read_text())
        wanted = [n for n in handlers.body if isinstance(n, ast.FunctionDef) and n.name in ('cmd_diskrecover', 'parse_kwargs')]
        scope = {'C': types.SimpleNamespace(EXIT_OK=0, EXIT_IO=3)}
        exec(compile(ast.Module(body=wanted, type_ignores=[]), 'cli/handlers.py', 'exec'), scope)
        with tempfile.TemporaryDirectory() as tmp:
            image = Path(tmp) / 'disk'
            image.write_bytes(gpt_disk())
            args = types.SimpleNamespace(mode='partitions', file=str(image), kwargs=[])
            import contextlib, io
            capture = io.StringIO()
            with contextlib.redirect_stdout(capture):
                result = scope['cmd_diskrecover'](args)
            self.assertEqual(result, 0)
            self.assertEqual(json.loads(capture.getvalue())['scheme'], 'gpt')

    def test_web_routes_preview_worker_and_cancel_state(self):
        import importlib.util, sys, threading
        spec = importlib.util.spec_from_file_location('web.jobs', ROOT / 'web/jobs.py')
        jobs = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(jobs)
        old = sys.modules.get('web.jobs')
        sys.modules['web.jobs'] = jobs
        self.addCleanup(lambda: sys.modules.pop('web.jobs', None) if old is None else sys.modules.__setitem__('web.jobs', old))
        api = load_api()
        with tempfile.TemporaryDirectory() as tmp:
            image = Path(tmp) / 'disk'
            image.write_bytes(gpt_disk())
            form = {'file': [str(image)], 'PARTITION': ['1'], 'DB_ONLY': ['1']}
            self.assertEqual(api.handle_disk_partitions(form)['scheme'], 'gpt')
            self.assertEqual(len(api.handle_disk_preview(form)['results']), 1)
            params = {key: value[0] for key, value in form.items()}
            params['OUT'] = str(Path(tmp) / 'out')
            worker = api._task_factory('disk.recover', params)
            job = jobs.Job('disk.recover', params)
            result = worker(job)
            self.assertEqual(result['recovered_count'], 1)
            self.assertFalse(job.resumable)
            self.assertEqual(api.handle_disk_verify({'file': [result['report_path']]})['status'], 'verified')
            cancelled = jobs.Job('disk.recover', params)
            cancelled.cancel()
            with self.assertRaises(jobs.StopRequested):
                worker(cancelled)
            self.assertEqual(cancelled.result['status'], 'cancelled')
            failed = jobs.Job('disk.recover', dict(params, PARTITION='999'))
            with self.assertRaises(RuntimeError):
                api._task_factory('disk.recover', failed.params)(failed)
            self.assertEqual(failed.result['status'], 'error')
            # Exercise the existing manager publishing the real worker result.
            manager = jobs.JobManager()
            done = manager.submit('disk.recover', params, worker)
            for thread in threading.enumerate():
                if thread.name == 'job-' + done.id:
                    thread.join(3)
            self.assertEqual(done.status, 'done', done.error)
            self.assertEqual(done.result['status'], 'completed')
