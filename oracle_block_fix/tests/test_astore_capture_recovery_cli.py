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
    def recover(self, original, primary, method, *, donor=None, offset=None, slot=None, evidence=None):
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
                    for key, expected in (evidence or {}).items():
                        self.assertEqual(rows[0]["page_repair"][key], expected)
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

    def recover_mirrors(self, original, damaged, method):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            manifest = root/"manifest.json"
            inputs = {root/str(i): bytes(payload) for i, payload in enumerate(damaged)}
            for path, payload in inputs.items():
                path.write_bytes(payload)
            source, *donors = inputs
            cmd = ["ogrecover", str(source), "--cols", "id:int4", "--page", "0",
                   "--page-hashes", str(manifest)]
            for donor in donors:
                cmd += ["--mirror", str(donor)]
            for verified in (True, False):
                with self.subTest(verified=verified):
                    digest = hashlib.sha256(original).hexdigest() if verified else "0"*64
                    manifest.write_text(json.dumps({"0": digest}))
                    dest = root/str(verified)
                    out, err = io.StringIO(), io.StringIO()
                    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                        rc = CliRunner(cmd+["--export-pages", str(dest)]).run()
                    self.assertEqual(rc, int(not verified), (out.getvalue(), err.getvalue()))
                    self.assertEqual({p: p.read_bytes() for p in inputs}, inputs)
                    if verified:
                        result, = map(json.loads, out.getvalue().splitlines())
                        self.assertEqual(result["values"], [42])
                        self.assertEqual(result["page_repair"]["method"], method)
                        self.assertEqual((dest/"0.page").read_bytes(), original)
                    else:
                        self.assertEqual(out.getvalue(), "")
                        self.assertFalse(list(dest.iterdir()))

    def test_word_swapped_capture(self):
        original = page((4096, 1, row(struct.pack("<i", 42))))
        swapped = bytearray(original)
        swapped[::2], swapped[1::2] = original[1::2], original[::2]
        self.recover_mirrors(original, [swapped], "capture_word_swap")

    def test_transposed_sectors(self):
        original = page((4096, 1, row(struct.pack("<i", 42))))
        original[1700] = 63  # A third sector distinguishes a swap from a rotation.
        transposed = bytearray(original)
        transposed[0:512], transposed[4096:4608] = original[4096:4608], original[0:512]
        self.recover_mirrors(original, [transposed], "capture_sector_swap")

    def test_bit_majority_recovers_without_byte_majority(self):
        original = page((4096, 1, row(struct.pack("<i", 42))))
        captures = []
        for bit in (1, 2, 4):
            damaged = bytearray(original)
            damaged[4103] ^= bit
            captures.append(damaged)
        self.recover_mirrors(original, captures, "capture_bit_majority")

    def test_non_aligned_torn_write_seam(self):
        original = page((4096, 1, row(struct.pack("<i", 42))))
        first, second = bytearray(original), bytearray(original)
        cut = 4173
        first[cut:cut+32] = bytes(v ^ 0xff for v in first[cut:cut+32])
        second[cut-32:cut] = bytes(v ^ 0xff for v in second[cut-32:cut])
        self.recover_mirrors(original, [first, second], "capture_torn_seam")

    def test_truncated_capture_with_lost_page_profile(self):
        original = page((4096, 1, row(struct.pack("<i", 42))))
        damaged = bytearray(original[:-117])
        damaged[16:20] = b"XXXX"
        self.recover_mirrors(original, [damaged], "zero_tail_profile")

    def test_slice_recovers_page_with_missing_zero_prefix(self):
        original = page((4096, 1, row(struct.pack("<i", 42))))
        original[:12] = bytes(12)
        self.recover(original, b"", "capture_zero_gaps",
                     donor=original[8:], offset=8, evidence={"zero_gaps": [[0, 8]]})

    def test_sparse_capture_recovers_zero_gap_and_missing_profile(self):
        original = page((4096, 1, row(struct.pack("<i", 42))))
        self.recover(original, original[:16], "capture_zero_gaps_profile",
                     donor=original[24:], offset=24,
                     evidence={"zero_gaps": [[20, 24]], "profile_range": [16, 20]})

    def test_reverse_bytes_in_each_four_byte_word(self):
        original = page((4096, 1, row(struct.pack("<i", 42))))
        swapped = b"".join(original[i:i+4][::-1] for i in range(0, len(original), 4))
        self.recover_mirrors(original, [swapped], "capture_dword_swap")

    def test_bit_majority_across_five_distinct_captures(self):
        original = page((4096, 1, row(struct.pack("<i", 42))))
        captures = []
        for mask in (3, 6, 12, 24, 17):
            damaged = bytearray(original)
            damaged[4103] ^= mask
            captures.append(damaged)
        self.recover_mirrors(original, captures, "capture_bit_majority")

    def test_torn_seam_with_third_capture_present(self):
        original = page((4096, 1, row(struct.pack("<i", 42))))
        first, second = bytearray(original), bytearray(original)
        cut = 4173
        first[cut:cut+32] = bytes(v ^ 0xff for v in first[cut:cut+32])
        second[cut-32:cut] = bytes(v ^ 0xff for v in second[cut-32:cut])
        third = bytes(v ^ 0xaa for v in original)
        self.recover_mirrors(original, [third, first, second], "capture_torn_seam")
