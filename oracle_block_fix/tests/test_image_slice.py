import ast
import contextlib
import io
import os
import struct
import tempfile
import types
import unittest
from pathlib import Path
import test_xfs_formats as xfs_fixture
from test_ext4_formats import superblock
from linux_recovery.partition_view import PartitionView as ImageSlice
from linux_recovery.ext4_undelete import Ext4Undelete
from linux_recovery.xfs_undelete import XfsUndelete


class ImageSliceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / 'disk.img'

    def test_seek_end_and_reads_stay_within_partition(self):
        self.path.write_bytes(b'prefix' + b'CONTENT' + b'other partition')
        with ImageSlice(self.path, 6, 7) as view:
            self.assertEqual(view.read(99), b'CONTENT')
            self.assertEqual(view.read(), b'')
            self.assertEqual(view.seek(-3, os.SEEK_END), 4)
            self.assertEqual(view.read(), b'ENT')
            view.seek(8)
            self.assertEqual(view.read(), b'')
            with self.assertRaises(ValueError):
                view.seek(-1)
        self.assertEqual(self.path.read_bytes(), b'prefixCONTENTother partition')

    def test_invalid_ranges(self):
        self.path.write_bytes(b'12345678')
        for offset, length in ((-1, None), (8, None), (0, 0), (0, -1), (7, 2)):
            with self.subTest(offset=offset, length=length), self.assertRaises(ValueError):
                ImageSlice(self.path, offset, length)

    def test_xfs_scan_from_partition_without_extracting_image(self):
        partition = xfs_fixture.image()
        prefix = b'P' * 4096
        self.path.write_bytes(prefix + partition + b'next partition')
        before = self.path.read_bytes()
        out = Path(self.tmp.name) / 'out'
        with XfsUndelete(str(self.path), offset=len(prefix), length=len(partition)) as reader:
            hits = [r for r in reader.scan(str(out)) if r['recovered']]
        self.assertEqual(len(hits), 1)
        self.assertEqual(Path(hits[0]['output']).read_bytes(), b'R' * 1024)
        self.assertEqual(self.path.read_bytes(), before)

    def test_ext4_inode_data_from_partition(self):
        partition = bytearray(64 * 4096)
        partition[1024:2048] = superblock(feature64=True)
        struct.pack_into('<III', partition, 4096, 3, 4, 5)
        off = 5 * 4096
        struct.pack_into('<H', partition, off, 0x8180)
        struct.pack_into('<I', partition, off + 4, 7)
        struct.pack_into('<I', partition, off + 32, 0x80000)
        struct.pack_into('<HHHHI', partition, off + 40, 0xF30A, 1, 4, 0, 0)
        struct.pack_into('<IHHI', partition, off + 52, 0, 1, 0, 8)
        partition[8 * 4096:8 * 4096 + 7] = b'payload'
        self.path.write_bytes(b'P' * 8192 + partition + b'next partition')
        reader = Ext4Undelete(str(self.path), offset=8192, length=len(partition))
        try:
            self.assertEqual(reader.read_file_data(reader.read_inode(1)), b'payload')
            self.assertEqual(reader.f.seek(0, 2), len(partition))
        finally:
            reader.f.close()

    def test_cli_scan_uses_offset_and_length(self):
        # Execute the actual CLI handler with argument parsing and engine,
        # avoiding unrelated Oracle/DB clients imported at module startup.
        path = Path(__file__).parents[1] / 'cli' / 'handlers.py'
        parsed = ast.parse(path.read_text())
        selected = [n for n in parsed.body if isinstance(n, ast.FunctionDef)
                    and n.name in ('cmd_linuxrecover', 'parse_kwargs')]
        class ArgError(Exception):
            def __init__(self, message):
                self.message = message
        constants = types.SimpleNamespace(EXIT_OK=0, EXIT_ARG=2, EXIT_IO=3, ArgError=ArgError)
        namespace = {'C': constants, 'os': os, 'struct': struct,
                     '_lr_emit': lambda *args: None, '_lr_table': lambda *args: []}
        exec(compile(ast.Module(body=selected, type_ignores=[]), str(path), 'exec'), namespace)
        partition = xfs_fixture.image()
        self.path.write_bytes(b'P' * 4096 + partition)
        out = Path(self.tmp.name) / 'cli-out'
        args = types.SimpleNamespace(mode='scan', file=str(self.path),
                    kwargs=['OUT=' + str(out), 'OFFSET=4096', 'LENGTH=' + str(len(partition))])
        self.assertEqual(namespace['cmd_linuxrecover'](args), 0)
        self.assertEqual(next(out.glob('rec_*.bin')).read_bytes(), b'R' * 1024)
        args.mode = 'carve'
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(namespace['cmd_linuxrecover'](args), 2)
