import hashlib
import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from disk_recovery.stream_export import export_stream, StreamExportError


class StreamExportTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.path = self.root / "recovered"
        self.data = b"abcdef"
        self.digest = hashlib.sha256(self.data).hexdigest()

    def export(self, data=None, **kwargs):
        return export_stream(self.path, io.BytesIO(self.data if data is None else data),
                             len(self.data), self.digest, **kwargs)

    def test_success(self):
        self.assertTrue(self.export(chunk_size=2)["integrity_verified"])
        self.assertEqual(self.path.read_bytes(), self.data)
        self.assertEqual(list(self.root.iterdir()), [self.path])

    def test_truncated(self):
        with self.assertRaises(StreamExportError):
            self.export(b"abc")
        self.assertEqual(list(self.root.iterdir()), [])

    def test_excess(self):
        with self.assertRaises(StreamExportError):
            self.export(b"abcdefg")
        self.assertFalse(self.path.exists())

    def test_digest_mismatch(self):
        with self.assertRaises(StreamExportError):
            self.export(b"xxxxxx")
        self.assertFalse(self.path.exists())

    def test_existing_destination(self):
        self.path.write_bytes(b"original")
        with self.assertRaises(FileExistsError):
            self.export()
        self.assertEqual(self.path.read_bytes(), b"original")

    def test_sync_failure(self):
        with patch("disk_recovery.stream_export.os.fsync", side_effect=OSError("sync")):
            with self.assertRaises(OSError):
                self.export()
        self.assertEqual(list(self.root.iterdir()), [])

    def test_readback_failure(self):
        with patch("disk_recovery.stream_export.verify_export", side_effect=ValueError("bad")):
            with self.assertRaises(ValueError):
                self.export()
        self.assertFalse(self.path.exists())

    def test_invalid_chunk(self):
        with self.assertRaises(StreamExportError):
            self.export(chunk_size=0)

    def test_link_failure(self):
        with patch("disk_recovery.stream_export.os.link", side_effect=OSError("unsupported")):
            with self.assertRaises(OSError):
                self.export()
        self.assertEqual(list(self.root.iterdir()), [])
