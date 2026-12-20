import os
import shutil
import struct
import subprocess
import tempfile
import unittest
from pathlib import Path
from pgrec.wal import WalReader, BLOCKSZ

ROOT = Path(__file__).resolve().parents[1]
SOURCES = ('licensing/rsa_min.py licensing/machine.py licensing/license.py '
           'licensing/keys.py licensing/guard.py core/audit.py core/recovery_store.py '
           'dmrec/pages.py dmrec/rows.py dmrec/carve.py').split()


class WalVersionTests(unittest.TestCase):
    def test_upstream_13_through_17(self):
        for version, magic in ((13, 0xD106), (14, 0xD10D), (15, 0xD110),
                               (16, 0xD113), (17, 0xD116)):
            with self.subTest(version=version), tempfile.TemporaryDirectory() as tmp:
                page = bytearray(BLOCKSZ)
                struct.pack_into('<HHIQI', page, 0, magic, 2, 1, 0, 0)
                struct.pack_into('<QII', page, 24, 123, 1024 * 1024, BLOCKSZ)
                struct.pack_into('<IIQBBHI', page, 40, 24, 42, 0, 0, 1, 0, 0)
                path = Path(tmp) / 'segment'
                path.write_bytes(page)
                reader = WalReader(str(path))
                reader.parse()
                self.assertEqual([(r.lsn, r.xid) for r in reader.records], [(40, 42)])
                self.assertFalse(reader.kes)


@unittest.skipUnless(shutil.which('bash'), 'Bash required for Linux build tests')
class BuildPortabilityTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='ore build ')
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        shutil.copy(ROOT / 'build_offline.sh', self.root)
        for name in SOURCES:
            p = self.root / name
            p.parent.mkdir(exist_ok=True)
            p.write_text('# original ' + name)
        self.bin = self.root / 'tools with spaces'
        self.bin.mkdir()
        self.python = self.bin / 'python3'
        self.python.write_text('''#!/bin/sh
case "$*" in
  *PyInstaller*)
    if [ "$ORE_TEST_FAIL" = 1 ]; then exit 23; fi
    mkdir -p dist
    touch dist/aidbm
    ;;
esac
exit 0
''')
        self.python.chmod(0o755)

    def run_build(self, explicit=True, fail=False):
        env = os.environ.copy()
        env.pop('PYTHON', None)
        env['PATH'] = str(self.bin) + os.pathsep + env['PATH']
        if explicit:
            env['PYTHON'] = str(self.python)
        env['ORE_TEST_FAIL'] = '1' if fail else '0'
        return subprocess.run(['bash', str(self.root / 'build_offline.sh')],
                              env=env, capture_output=True, text=True)

    def assert_restored(self, exclude=()):
        for name in SOURCES:
            if name not in exclude:
                self.assertEqual((self.root / name).read_text(), '# original ' + name)
        self.assertEqual(list(self.root.glob('.build_src_backup.*')), [])

    def test_interpreter_path_and_working_directory_with_spaces(self):
        result = self.run_build()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assert_restored()

    def test_default_python_from_path(self):
        result = self.run_build(explicit=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assert_restored()

    def test_failed_packaging_preserves_exit_status_and_sources(self):
        result = self.run_build(fail=True)
        self.assertEqual(result.returncode, 23, result.stderr)
        self.assert_restored()

    def test_partial_source_move_failure_restores_already_moved_files(self):
        missing = SOURCES[1]
        (self.root / missing).unlink()
        result = self.run_build()
        self.assertNotEqual(result.returncode, 0)
        self.assert_restored(exclude=(missing,))

    def test_missing_interpreter_fails_before_source_moves(self):
        self.python.unlink()
        result = self.run_build()
        self.assertNotEqual(result.returncode, 0)
        self.assert_restored()
