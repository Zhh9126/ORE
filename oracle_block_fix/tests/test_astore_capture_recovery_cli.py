"""Synthetic openGauss Astore capture recovery through the existing CLI."""
import contextlib
import hashlib
import io
import json
import struct
import tempfile
import unittest
from pathlib import Path

from cli.commands import CliRunner
from test_astore import page, row


class CaptureRecoveryCliTests(unittest.TestCase):
    def recover(self, original, primary, method, *, donor=None, offset=None, slot=None):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src, manifest, dest = root / "main", root / "digest.json", root / "export"
            inputs = {src: primary}
            cmd = ["ogrecover", str(src), "--cols", "id:int4", "--page", "0",
                   "--page-hashes", str(manifest)]
            if donor is not None:
                copy = root / "donor"
                inputs[copy] = donor
                cmd += ["--slice", str(offset), str(copy)]
            if slot is not None:
                cmd += ["--slot", str(slot)]
            for path, data in inputs.items():
                path.write_bytes(data)
            digest = hashlib.sha256(original).hexdigest()
            for verified in (False, True):
                with self.subTest(verified=verified):
                    manifest.write_text(json.dumps({"0": digest if verified else "0"*64}))
                    out, err = io.StringIO(), io.StringIO()
                    export = dest / str(verified)
                    dest.mkdir(exist_ok=True)
                    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                        rc = CliRunner(cmd + ["--export-pages", str(export)]).run()
                    self.assertEqual({p: p.read_bytes() for p in inputs}, inputs)
                    self.assertEqual(rc, int(not verified), (out.getvalue(), err.getvalue()))
                    if not verified:
                        self.assertEqual(out.getvalue(), "")
                        self.assertEqual(list(export.iterdir()), [])
                        continue
                    self.assertEqual(err.getvalue(), "")
                    rows = list(map(json.loads, out.getvalue().splitlines()))
                    self.assertEqual([r["values"] for r in rows], [[42]])
                    self.assertEqual(rows[0]["page_repair"]["method"], method)
                    self.assertEqual(rows[0]["page_sha256"], digest)
                    self.assertEqual((export / "0.page").read_bytes(), original)

    def test_dangling_redirect_to_unused_slot(self):
        original = page((2, 2, b""), (4096, 1, row(struct.pack("<i", 42))), (0, 0, b""))
        damaged = bytearray(original)
        struct.pack_into("<I", damaged, 40, 3 | (2 << 15))
        self.recover(original, damaged, "redirect_retarget", slot=1)

    def test_plausible_but_wrong_tuple_length(self):
        original = page((4096, 1, row(struct.pack("<i", 42))))
        damaged = bytearray(original)
        struct.pack_into("<I", damaged, 40, 4096 | (1 << 15) | (24 << 17))
        self.recover(original, damaged, "slot_length_bit")

    def test_lost_tuple_area_start_with_free_space_below_live_row(self):
        original = page((4096, 1, row(struct.pack("<i", 42))))
        struct.pack_into("<H", original, 14, 4000)
        damaged = bytearray(original)
        struct.pack_into("<H", damaged, 14, 0)
        self.recover(original, damaged, "tuple_area_start")

    def test_nonsector_circular_capture_with_wrapped_header(self):
        original = page((4096, 1, row(struct.pack("<i", 42))))
        # The four-byte page profile crosses the buffer boundary.
        self.recover(original, original[18:] + original[:18], "capture_rotation")

    def test_partial_overlaps_with_conflicting_bytes_inside_one_sector(self):
        original = page((4096, 1, row(struct.pack("<i", 42))))
        first = bytearray(original[:4450])
        donor = bytearray(original[4010:])
        first[4120] ^= 1
        donor[4137-4010] ^= 1
        self.recover(original, first, "capture_fragments", donor=donor, offset=4010)
