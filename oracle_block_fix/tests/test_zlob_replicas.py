import hashlib
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from mysqlrec.zlob_replicas import LobError, recover
if __package__:
    from . import test_mysql_lob_checked as fixtures
else:
    import test_mysql_lob_checked as fixtures


VALUE = b"onemiddleend"
DIGEST = hashlib.sha256(VALUE).hexdigest()


class Replicas(unittest.TestCase):
    def copy(self, broken, first=b"one"):
        root, page, self.ref = fixtures.CheckedLobReaderTests().shared((first, b"middle", b"end"))
        for i in broken:
            page[208 + i*80] ^= 1
        return fixtures.Scanner({5: root, 6: page})

    def test_complementary(self):
        scans = [self.copy([0]), self.copy([1, 2])]
        value, ranges = recover(scans, self.ref, DIGEST, 1024)
        self.assertEqual(value, VALUE)
        self.assertEqual([r["source"] for r in ranges], [1, 0, 0])

    def test_conflicting_valid_slot(self):
        scans = [self.copy([1], b"bad"), self.copy([2])]
        value, ranges = recover(scans, self.ref, DIGEST, 1024)
        self.assertEqual(value, VALUE)
        self.assertEqual(ranges[0]["source"], 1)

    def test_missing(self):
        scans = [self.copy([1]), self.copy([1])]
        with self.assertRaisesRegex(LobError, "3, 9"):
            recover(scans, self.ref, DIGEST, 1024)

    def test_wrong_digest(self):
        scans = [self.copy([1]), self.copy([0])]
        with self.assertRaises(LobError):
            recover(scans, self.ref, "0"*64, 1024)

    def test_cli(self):
        with tempfile.TemporaryDirectory() as tmp:
            paths = []
            for i in range(2):
                scan = self.copy([i])
                path = Path(tmp) / str(i)
                path.write_bytes(bytes(5120)+scan.pages[5]+scan.pages[6])
                paths.append(str(path))
            out = Path(tmp) / "out"
            cmd = [sys.executable, "-m", "mysqlrec.zlob_replicas", self.ref.hex(),
                   DIGEST, str(out), *paths, "--page-size", "1024"]
            subprocess.run(cmd, check=True, capture_output=True, cwd=Path(__file__).resolve().parents[1])
            self.assertEqual(out.read_bytes(), VALUE)
            out.write_bytes(b"keep")
            result = subprocess.run(cmd, capture_output=True, cwd=Path(__file__).resolve().parents[1])
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(out.read_bytes(), b"keep")
