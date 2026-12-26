"""Tests for the `linux-recover` CLI command and the /api/linux/* endpoints.

These deliberately avoid needing root or loop devices: carving is exercised on a
plain file (the non-ext4 fallback path), which is also the code path a user hits
on a host where the image is not ext4.  The one root-gated case at the bottom
runs the full CLI against a real ext4 image when the environment allows it.
"""
from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
import shutil
import tempfile
import unittest

from cli import commands as CM
from cli import handlers as H
from core import constants as C
from web.api import ApiHandler

from tests.test_linux_carve import FsImage, _mk_png, _mk_zip


def _ns(mode: str, file: str = None, **kw) -> argparse.Namespace:
    kwargs = ["%s=%s" % (k, v) for k, v in kw.items()]
    return argparse.Namespace(mode=mode, file=file, kwargs=kwargs)


def _run_handler(mode, file=None, **kw):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = H.cmd_linuxrecover(_ns(mode, file, **kw))
    return rc, buf.getvalue()


class _Blob(unittest.TestCase):
    """A plain (non-filesystem) file holding two real files back to back."""

    png: bytes = b""
    zip: bytes = b""

    @classmethod
    def setUpClass(cls):
        cls.png = _mk_png()
        cls.zip = _mk_zip()
        cls.tmp = tempfile.mkdtemp(prefix="lxcli_")
        cls.blob = os.path.join(cls.tmp, "blob.bin")
        with open(cls.blob, "wb") as f:
            f.write(cls.png)
            f.write(b"\x00" * 2048)          # gap: must not stop the carver
            f.write(cls.zip)
            f.write(b"\x00" * 4096)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)


class TestLinuxRecoverCli(_Blob):
    def test_parser_accepts_command(self):
        p = CM.CliRunner().build_parser()
        args = p.parse_args(["linux-recover", "carve", "/tmp/x.img",
                             "OUT=/tmp/o"])
        self.assertEqual("linux-recover", args.cmd)
        self.assertEqual("carve", args.mode)
        self.assertEqual(["OUT=/tmp/o"], args.kwargs)

    def test_parser_registered_in_dispatch(self):
        self.assertIn("linux-recover", CM.CliRunner.HANDLERS)
        self.assertEqual(H.cmd_linuxrecover,
                         CM.CliRunner.HANDLERS["linux-recover"])

    def test_types_lists_signatures(self):
        rc, out = _run_handler("types")
        self.assertEqual(C.EXIT_OK, rc)
        self.assertIn("png", out)
        self.assertIn("oracle", out)
        self.assertIn("sqlite", out)

    def test_carve_plain_file(self):
        """Non-ext4 source: falls back to content carving."""
        out = tempfile.mkdtemp(prefix="lxcli_out_")
        try:
            rc, text = _run_handler("carve", self.blob, OUT=out)
            self.assertEqual(C.EXIT_OK, rc, text)
            self.assertIn("png", text)
            self.assertIn("zip", text)
            names = sorted(os.listdir(out))
            self.assertTrue(any(n.endswith(".png") for n in names), names)
            self.assertTrue(any(n.endswith(".zip") for n in names), names)
        finally:
            shutil.rmtree(out, ignore_errors=True)

    def test_carve_recovers_exact_bytes(self):
        out = tempfile.mkdtemp(prefix="lxcli_out_")
        try:
            _run_handler("carve", self.blob, OUT=out)
            blobs = [open(os.path.join(out, n), "rb").read()
                     for n in os.listdir(out)]
            self.assertIn(self.png, blobs)
            self.assertIn(self.zip, blobs)
        finally:
            shutil.rmtree(out, ignore_errors=True)

    def test_carve_types_filter(self):
        out = tempfile.mkdtemp(prefix="lxcli_out_")
        try:
            _run_handler("carve", self.blob, OUT=out, TYPES="png")
            names = os.listdir(out)
            self.assertTrue(names)
            self.assertTrue(all(n.endswith(".png") for n in names), names)
        finally:
            shutil.rmtree(out, ignore_errors=True)

    def test_carve_minconf_filters(self):
        out = tempfile.mkdtemp(prefix="lxcli_out_")
        try:
            _run_handler("carve", self.blob, OUT=out, MINCONF="0.99")
            self.assertEqual([], os.listdir(out))
        finally:
            shutil.rmtree(out, ignore_errors=True)

    def test_report_written(self):
        out = tempfile.mkdtemp(prefix="lxcli_out_")
        try:
            rep = os.path.join(out, "report.txt")
            rc, text = _run_handler("carve", self.blob, OUT=out, REPORT=rep)
            self.assertEqual(C.EXIT_OK, rc)
            self.assertIn("written:", text)
            self.assertTrue(os.path.getsize(rep) > 0)
        finally:
            shutil.rmtree(out, ignore_errors=True)

    def test_missing_file_is_io_error(self):
        rc, text = _run_handler("carve", "/nonexistent/image.img")
        self.assertEqual(C.EXIT_IO, rc)
        self.assertIn("Error", text)

    def test_unknown_option_is_arg_error(self):
        rc, _ = _run_handler("carve", self.blob, BOGUS="1")
        self.assertEqual(C.EXIT_ARG, rc)

    def test_unknown_mode(self):
        rc, _ = _run_handler("nosuchmode", self.blob)
        self.assertEqual(C.EXIT_ARG, rc)

    def test_image_mode_roundtrip(self):
        out = tempfile.mkdtemp(prefix="lxcli_img_")
        try:
            dst = os.path.join(out, "copy.img")
            rc, text = _run_handler("image", self.blob, OUT=dst)
            self.assertEqual(C.EXIT_OK, rc, text)
            self.assertEqual(os.path.getsize(self.blob), os.path.getsize(dst))
        finally:
            shutil.rmtree(out, ignore_errors=True)

    def test_lsof_list_mode(self):
        if not shutil.which("lsof"):
            self.skipTest("lsof not installed")
        rc, text = _run_handler("lsof")
        self.assertEqual(C.EXIT_OK, rc)
        self.assertIn("deleted-but-open files:", text)


class TestLinuxWebApi(_Blob):
    def setUp(self):
        self.api = ApiHandler()

    def test_types_endpoint(self):
        res = self.api.handle("/api/linux/types", {})
        self.assertTrue(res["ok"], res.get("message"))
        names = [t["name"] for t in res["data"]["types"]]
        self.assertIn("png", names)
        self.assertIn("oracle", names)

    def test_carve_endpoint(self):
        out = tempfile.mkdtemp(prefix="lxweb_out_")
        try:
            res = self.api.handle("/api/linux/carve",
                                  {"file": [self.blob], "OUT": [out]})
            self.assertTrue(res["ok"], res.get("message"))
            self.assertGreaterEqual(res["data"]["count"], 2)
            blobs = [open(os.path.join(out, n), "rb").read()
                     for n in os.listdir(out)]
            self.assertIn(self.png, blobs)
        finally:
            shutil.rmtree(out, ignore_errors=True)

    def test_carve_endpoint_requires_file(self):
        res = self.api.handle("/api/linux/carve", {})
        self.assertFalse(res["ok"])
        self.assertEqual(C.EXIT_ARG, res["code"])

    def test_scan_endpoint_rejects_non_ext4(self):
        res = self.api.handle("/api/linux/scan", {"file": [self.blob]})
        self.assertFalse(res["ok"])
        self.assertEqual(C.EXIT_IO, res["code"])

    def test_image_endpoint(self):
        out = tempfile.mkdtemp(prefix="lxweb_img_")
        try:
            dst = os.path.join(out, "copy.img")
            res = self.api.handle("/api/linux/image",
                                  {"file": [self.blob], "OUT": [dst]})
            self.assertTrue(res["ok"], res.get("message"))
            self.assertEqual(os.path.getsize(self.blob),
                             os.path.getsize(dst))
        finally:
            shutil.rmtree(out, ignore_errors=True)

    def test_results_are_json_serialisable(self):
        out = tempfile.mkdtemp(prefix="lxweb_out_")
        try:
            res = self.api.handle("/api/linux/carve",
                                  {"file": [self.blob], "OUT": [out]})
            json.dumps(res)
        finally:
            shutil.rmtree(out, ignore_errors=True)

    def test_carve_endpoint_exposes_fragmented_count(self):
        out = tempfile.mkdtemp(prefix="lxweb_out_")
        try:
            res = self.api.handle("/api/linux/carve",
                                  {"file": [self.blob], "OUT": [out]})
            self.assertTrue(res["ok"], res.get("message"))
            self.assertIn("fragmented", res["data"])
            self.assertEqual(0, res["data"]["fragmented"])
        finally:
            shutil.rmtree(out, ignore_errors=True)


class TestLinuxRecoverReportFormatting(unittest.TestCase):
    """The text report must surface fragmentation, not just the file name."""

    def test_table_marks_fragmented_and_partial(self):
        rows = [
            {"type": "oracle", "source": "header", "size": 4096,
             "confidence": 0.9, "segments": 3, "fragmented": True,
             "complete": False, "recovered": True, "output": "/tmp/a.dbf"},
            {"type": "png", "source": "footer", "size": 100,
             "confidence": 0.8, "recovered": True, "output": "/tmp/b.png"},
        ]
        text = "\n".join(H._lr_table(rows, "carve img -> out"))
        self.assertIn("SEGS", text)
        self.assertIn("FRAG", text)
        self.assertIn("yes", text)             # oracle row is fragmented
        self.assertIn("[partial]", text)       # ...and incomplete
        self.assertIn("1 fragmented", text)

    def test_table_handles_rows_without_fragmentation_fields(self):
        rows = [{"type": "png", "source": "footer", "size": 100,
                 "confidence": 0.8, "recovered": True, "output": "/tmp/b.png"}]
        text = "\n".join(H._lr_table(rows, "carve img -> out"))
        self.assertNotIn("[partial]", text)
        self.assertIn("recovered 1/1", text)


class TestLinuxRecoverOnRealImage(unittest.TestCase):
    """Root-gated: run the CLI against a real ext4 image after a real rm."""

    @classmethod
    def setUpClass(cls):
        if os.geteuid() != 0:
            raise unittest.SkipTest("needs root + loop devices")
        for c in ("dd", "mkfs.ext4", "mount", "losetup"):
            if not shutil.which(c):
                raise unittest.SkipTest("missing %s" % c)
        cls.fs = FsImage(size_mb=64)
        cls.png = _mk_png()
        cls.zip = _mk_zip()
        cls.fs.write("shot.png", cls.png)
        cls.fs.write("arch.zip", cls.zip)
        cls.fs.rm("shot.png")
        cls.fs.rm("arch.zip")
        cls.snap = cls.fs.image()
        cls.outdir = tempfile.mkdtemp(prefix="lxcli_real_")

    @classmethod
    def tearDownClass(cls):
        cls.fs.cleanup()
        shutil.rmtree(cls.outdir, ignore_errors=True)

    def test_cli_carve_real_image(self):
        rc, text = _run_handler("carve", self.snap, OUT=self.outdir)
        self.assertEqual(C.EXIT_OK, rc, text)
        blobs = [open(os.path.join(self.outdir, n), "rb").read()
                 for n in os.listdir(self.outdir)]
        self.assertIn(self.png, blobs)
        self.assertIn(self.zip, blobs)


if __name__ == "__main__":
    unittest.main(verbosity=2)
