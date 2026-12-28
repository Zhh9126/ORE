import hashlib
import tempfile
import unittest
from pathlib import Path

import test_wal_segments as fixtures
from pgrec.wal_archive import inspect_archive

SIZE = fixtures.SIZE


class ArchiveTests(unittest.TestCase):
    def test_extended_archives(self):
        import bz2, json, lzma, subprocess, sys, zlib
        codecs = {
            ".zlib": zlib.compress,
            ".deflate": lambda b: zlib.compress(b)[2:-4],
            ".lzma": lambda b: lzma.compress(b, format=lzma.FORMAT_ALONE),
            ".partial.bz2": bz2.compress,
            ".partial.xz": lzma.compress,
        }
        try:
            import zstandard
        except ImportError:
            pass
        else:
            codecs[".zst"] = zstandard.ZstdCompressor().compress
        first, second = self.hashes
        raw = (self.secondary/first).read_bytes()
        (self.secondary/first).unlink()
        spec = self.primary/"extended.json"
        for suffix, encode in codecs.items():
            with self.subTest(suffix=suffix), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                path = root/(first+suffix)
                args = dict(start=0, stop=2*SIZE, segment_size=SIZE,
                            timeline=1, system_id=42, hashes=self.hashes)
                if suffix.startswith(".partial"):
                    args["page_hashes"] = {first:[hashlib.sha256(raw[i:i+8192]).hexdigest()
                                                  for i in range(0,SIZE,8192)]}
                    payload = encode(raw[:12345])+encode(raw[12345:])
                else:
                    payload = encode(raw)
                path.write_bytes(payload)
                spec.write_text(json.dumps(args))
                out = root/"out"
                run = subprocess.run([sys.executable,"-m","pgrec.wal_archive",str(spec),
                    str(root),str(self.secondary),"--recover-dir",str(out)],
                    cwd=Path(__file__).resolve().parents[1], capture_output=True)
                self.assertEqual(run.returncode,0,run.stderr)
                self.assertEqual(json.loads(run.stdout)["records"],2)
                self.assertEqual((out/first).read_bytes(),raw)
                self.assertEqual((out/second).read_bytes(),(self.secondary/second).read_bytes())
                self.assertEqual(path.read_bytes(),payload)
                from pgrec.wal_archive import check_copy
                for bad in (payload[:-1],payload+b"garbage"):
                    path.write_bytes(bad)
                    self.assertNotEqual(check_copy(path,SIZE,self.hashes[first]),"match")

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.primary = Path(tmp.name)
        self.secondary = self.primary / "mirror"
        self.secondary.mkdir()
        self.hashes = {}
        for i, data in enumerate(fixtures.SegmentTests().verified_pair()):
            name = f"0000000100000000{i:08X}"
            (self.secondary / name).write_bytes(data)
            self.hashes[name] = hashlib.sha256(data).hexdigest()
        self.first = next(iter(self.hashes))

    def audit(self, **changes):
        spec = dict(start="0/F", stop="0/200000", segment_size=SIZE,
                    timeline=1, system_id=42, hashes=self.hashes)
        return inspect_archive([self.primary, self.secondary], **{**spec, **changes})

    def test_corrupt_primary_and_missing_second(self):
        (self.primary / self.first).write_bytes(bytes(SIZE))
        report, reader = self.audit()
        self.assertTrue(report["verified"])
        self.assertEqual(len(reader.records), 2)
        self.assertEqual([e["attempts"][0]["status"] for e in report["segments"]],
                         ["digest_mismatch", "missing"])

    def test_boundary(self):
        report, reader = self.audit(start="0/FFFFFFFF", stop="1/1")
        self.assertIsNone(reader)
        self.assertEqual([s["name"] for s in report["segments"]],
                         ["000000010000000000000FFF", "000000010000000100000000"])
        self.assertEqual(report["gaps"], [dict(start=2**32-SIZE, stop=2**32+SIZE)])

    def test_disjoint_gaps(self):
        del self.hashes[self.first]
        report, reader = self.audit(stop=3*SIZE)
        self.assertIsNone(reader)
        self.assertEqual(report["gaps"], [dict(start=0, stop=SIZE),
                                          dict(start=2*SIZE, stop=3*SIZE)])

    def test_wrong_cluster(self):
        report, reader = self.audit(system_id=43)
        self.assertIsNone(reader)
        self.assertIn("wal_identity_mismatch", report["error"])

    def test_invalid_ranges(self):
        for stop in ("0/F", "FFFFFFFFF/0", True, 2**50):
            with self.assertRaises(ValueError):
                self.audit(stop=stop)

    def test_truncated_and_symlink(self):
        (self.primary / self.first).symlink_to(self.secondary / self.first)
        (self.secondary / self.first).write_bytes(b"x")
        report, reader = self.audit()
        self.assertIsNone(reader)
        self.assertEqual([a["status"] for a in report["segments"][0]["attempts"]],
                         ["not_regular", "wrong_length"])

    def populate_primary(self):
        for name in self.hashes:
            (self.primary / name).write_bytes((self.secondary / name).read_bytes())

    def test_two_copies_single_replay(self):
        self.populate_primary()
        report, reader = self.audit(min_copies=2)
        self.assertEqual(len(reader.records), 2)
        self.assertEqual([s["copies"] for s in report["segments"]], [2, 2])
        self.assertEqual(report["segments"][0]["selected"], str(self.primary / self.first))

    def test_hidden_corruption(self):
        self.populate_primary()
        (self.secondary / self.first).write_bytes(bytes(SIZE))
        self.assertEqual(len(self.audit()[0]["segments"][0]["attempts"]), 1)
        report, reader = self.audit(min_copies=1)
        self.assertIsNotNone(reader)
        self.assertEqual(report["roots"][1]["counts"], {"digest_mismatch": 1, "match": 1})

    def test_hardlinks_do_not_count_twice(self):
        for name in self.hashes:
            (self.primary / name).hardlink_to(self.secondary / name)
        report, reader = self.audit(min_copies=2)
        self.assertIsNone(reader)
        self.assertEqual(report["roots"][1]["counts"], {"duplicate": 2})
        self.assertEqual(report["under_replicated"], [dict(start=0, stop=2*SIZE)])
        self.assertEqual(report["gaps"], [])

    def test_gap_separate_from_shortage(self):
        report, reader = self.audit(min_copies=2, stop=3*SIZE)
        self.assertIsNone(reader)
        self.assertEqual(report["under_replicated"], [dict(start=0, stop=2*SIZE)])
        self.assertEqual(report["gaps"], [dict(start=2*SIZE, stop=3*SIZE)])

    def test_missing_digest_never_counts(self):
        del self.hashes[self.first]
        report, _ = self.audit(min_copies=2)
        self.assertEqual(report["segments"][0]["copies"], 0)
        self.assertEqual(report["roots"][0]["counts"], {"missing": 1})

    def test_bad_threshold(self):
        for value in (True, 0, -1, 3, "2", 1.5):
            with self.assertRaisesRegex(ValueError, "invalid_min_copies"):
                self.audit(min_copies=value)

    def test_audit_budget(self):
        with self.assertRaisesRegex(ValueError, "split_replica_audit"):
            self.audit(min_copies=1, stop=32769*SIZE)

    def compress(self, name, suffix, root=None):
        import gzip, bz2
        path = (root or self.secondary) / name
        target = path.with_suffix(suffix)
        target.write_bytes((gzip if suffix == ".gz" else bz2).compress(path.read_bytes()))
        path.unlink()
        return target

    def test_mixed_cli(self):
        import subprocess, sys, json
        first, second = self.hashes
        gz = self.compress(first, ".gz")
        bz = self.compress(second, ".bz2")
        (self.secondary / first).write_bytes(bytes(SIZE))
        spec = self.primary / "audit.json"
        spec.write_text(json.dumps(dict(start="0/F",stop="0/200000",timeline=1,
            segment_size=SIZE,system_id=42,hashes=self.hashes)))
        before = {p:p.read_bytes() for p in self.secondary.iterdir()}
        cmd = [sys.executable,"-m","pgrec.wal_archive",str(spec),str(self.secondary)]
        run = subprocess.run(cmd,cwd=Path(__file__).resolve().parents[1],capture_output=True)
        report = json.loads(run.stdout)
        self.assertEqual(run.returncode,0,report)
        self.assertEqual(report["records"],2)
        self.assertEqual([p["selected"] for p in report["segments"]],[str(gz),str(bz)])
        self.assertEqual(report["segments"][0]["attempts"][0]["status"],"digest_mismatch")
        self.assertEqual(before,{p:p.read_bytes() for p in self.secondary.iterdir()})
        bz.write_bytes(bz.read_bytes()[:-3])
        run = subprocess.run(cmd,cwd=Path(__file__).resolve().parents[1],capture_output=True)
        self.assertEqual(run.returncode,1)
        self.assertEqual(json.loads(run.stdout)["retry_ranges"],[dict(start=SIZE,stop=2*SIZE)])

    def test_duplicate_encodings(self):
        import gzip
        for name in self.hashes:
            p = self.secondary/name
            p.with_suffix(".gz").write_bytes(gzip.compress(p.read_bytes()))
        report, reader = self.audit(min_copies=2, start=19, stop=SIZE+5)
        self.assertIsNone(reader)
        self.assertEqual(report["retry_ranges"],[dict(start=19,stop=SIZE+5)])
        self.assertEqual(report["segments"][0]["copies"],1)
        self.populate_primary()
        self.compress(self.first,".bz2",self.primary)
        report, reader = self.audit(min_copies=2)
        self.assertEqual(len(reader.records),2)
        self.assertEqual(report["segments"][0]["copies"],2)

    def test_bad_compressed(self):
        import gzip, bz2
        for suffix,codec in [(".gz",gzip),(".bz2",bz2)]:
            path = self.compress(self.first,suffix)
            data = path.read_bytes()
            for payload in (data[:-4],codec.compress(bytes(SIZE+1)),codec.compress(bytes(SIZE))):
                path.write_bytes(payload)
                report, reader = self.audit()
                self.assertIsNone(reader)
                self.assertFalse(report["verified"])
            path.write_bytes(data)
            report, reader = self.audit()
            self.assertTrue(report["verified"])
            (self.secondary/self.first).write_bytes(codec.decompress(data))
            path.unlink()

    def test_bad_length_with_matching_digest(self):
        import struct
        path = self.secondary/self.first
        raw = bytearray(path.read_bytes())
        struct.pack_into("<I",raw,40,7)
        path.write_bytes(raw)
        self.hashes[self.first] = hashlib.sha256(raw).hexdigest()
        self.compress(self.first,".gz")
        report,reader = self.audit()
        self.assertFalse(report["verified"])
        self.assertIsNone(reader)
        self.assertIn("record length",report["error"])

    def test_corrupt_preferred_format(self):
        import gzip, bz2
        path = self.secondary/self.first
        raw = path.read_bytes()
        path.with_suffix(".gz").write_bytes(gzip.compress(raw)+b"trailing")
        path.with_suffix(".bz2").write_bytes(bz2.compress(raw))
        path.unlink()
        report,reader = self.audit()
        self.assertTrue(report["verified"])
        self.assertEqual(report["selected_formats"],{"bzip2":1,"raw":1})
        self.assertIn("invalid_compression",[a["status"] for a in report["segments"][0]["attempts"]])

    def test_salvage_inputs_cli(self):
        import gzip, json, subprocess, sys
        first, second = self.hashes
        raw = (self.secondary/first).read_bytes()
        tail = (self.secondary/second).read_bytes()
        (self.secondary/first).unlink()
        block = 8192
        spec = self.primary/"scan.json"
        pages = [hashlib.sha256(raw[i:i+block]).hexdigest() for i in range(0,SIZE,block)]
        spec.write_text(json.dumps(dict(start=0,stop=2*SIZE,system_id=42,
            segment_size=SIZE,timeline=1,hashes=self.hashes,page_hashes={first:pages})))
        def run(dest, *roots):
            result = subprocess.run([sys.executable,"-m","pgrec.wal_archive",str(spec),
                *map(str,roots),"--recover-dir",str(dest)],
                cwd=Path(__file__).resolve().parents[1], capture_output=True)
            return result.returncode,json.loads(result.stdout)
        for mode in ("partial","resume","shuffle","drift","island","compressed_part","members","slices","sector","vote","gap","packed","mixed","runs","bits","rotate"):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as d:
                root = Path(d)
                out = root/"out"
                if mode == "packed":
                    import bz2, lzma
                    (root/(first+".0.slice.gz")).write_bytes(gzip.compress(raw[:300]))
                    (root/(first+".300.slice.bz2")).write_bytes(bz2.compress(raw[300:798]))
                    (root/(first+".798.slice.xz")).write_bytes(lzma.compress(raw[798:]))
                elif mode == "rotate":
                    (root/first).write_bytes(raw[512:block]+raw[:512]+raw[block:])
                elif mode in ("mixed","runs","bits"):
                    positions = {"mixed":[55,1200], "runs":[55,105], "bits":[55]*3}[mode]
                    for i, pos in enumerate(positions):
                        copy = bytearray(raw)
                        copy[pos] ^= 1 << i
                        filename = [first, first+".partial", first+".0.part"][i]
                        if mode == "mixed" and i:
                            filename += ".gz"
                            copy = gzip.compress(copy)
                        (root/filename).write_bytes(copy)
                elif mode == "compressed_part":
                    (root/(first+".0.part.gz")).write_bytes(gzip.compress(raw))
                elif mode == "members":
                    (root/(first+".partial.gz")).write_bytes(
                        gzip.compress(raw[:block])+gzip.compress(raw[block:]))
                elif mode in ("slices","gap"):
                    # Leave a nonzero byte uncovered in the gap case.
                    split = 777 if mode == "slices" else 24
                    (root/(first+".0.slice")).write_bytes(raw[:split])
                    offset = split if mode == "slices" else split+1
                    (root/(first+f".{offset}.slice")).write_bytes(raw[offset:])
                elif mode in ("sector","vote"):
                    for filename, pos in zip([first, first+".partial", first+".0.part"],
                                             [55, 1200] if mode == "sector" else [55,56,57]):
                        copy = bytearray(raw)
                        copy[pos] ^= 1
                        (root/filename).write_bytes(copy)
                elif mode == "partial":
                    (root/(first+".partial.gz")).write_bytes(gzip.compress(raw[:block]))
                    (root/first).write_bytes(bytes(block)+raw[block:])
                elif mode == "resume":
                    (root/first).write_bytes(raw[:block]+bytes(block)+raw[2*block:])
                    rc,report = run(root/"prior", root, self.secondary)
                    self.assertEqual(rc,1)
                    (root/first).write_bytes(bytes(block)+raw[block:2*block])
                elif mode == "shuffle":
                    (root/first).write_bytes(raw[block:]+raw[:block])
                elif mode == "drift":
                    (root/first).write_bytes(raw[:block]+b"torn!"+raw[block:])
                else:
                    (root/first).write_bytes(raw[:block])
                before = {p:p.read_bytes() for p in root.iterdir() if p.is_file()}
                rc, report = run(out,root,self.secondary,*([root/"prior"] if mode=="resume" else []))
                for p, image in before.items():
                    self.assertEqual(p.read_bytes(),image)
                if mode in ("vote", "sector", "slices", "packed", "mixed", "bits", "runs", "rotate"):
                    expected = {"vote":"majority", "sector":"sectors", "slices":"slices",
                                "packed":"slices", "mixed":"sectors", "bits":"bit_majority",
                                "runs":"runs", "rotate":"sector_rotation"}[mode]
                    self.assertEqual(report["segments"][0]["page_runs"][0]["source"],
                                     "reconstructed:"+expected)
                if mode == "gap":
                    self.assertEqual(rc, 1)
                    self.assertFalse((out/first).exists())
                    self.assertEqual(report["page_retry_ranges"], [dict(start=0,stop=block)])
                elif mode == "island":
                    self.assertEqual(rc,1)
                    self.assertFalse((out/second).exists())
                    self.assertEqual((out/(second+".0.part")).read_bytes(),tail)
                    self.assertEqual(report["page_retry_ranges"],[dict(start=block,stop=SIZE)])
                    (root/first).write_bytes(raw)
                    rc, resumed = run(root/"resumed",root,out)
                    self.assertEqual(rc,0,resumed)
                    self.assertEqual((root/"resumed"/second).read_bytes(),tail)
                    broken = out/(second+".0.part")
                    broken.write_bytes(tail[:-1]+b"X")
                    rc, rejected = run(root/"rejected",root,out)
                    self.assertEqual(rc,1,rejected)
                    self.assertFalse((root/"rejected"/second).exists())
                else:
                    self.assertEqual(rc,0)
                    self.assertEqual(report["records"],2)
                    self.assertEqual((out/first).read_bytes(),raw)
                    self.assertEqual((out/second).read_bytes(),tail)

    def test_physical_page_cli(self):
        import json, struct, subprocess, sys
        from pgrec.wal_integrity import crc32c
        first, second = self.hashes
        raw = bytearray((self.secondary/first).read_bytes())
        (self.secondary/first).unlink()
        # Distinct sectors in the record spanning the end of the page.
        for i in range(1, 15):
            if i != 7:
                raw[-8192+i*512:-8192+(i+1)*512] = bytes([i])*512
        struct.pack_into("<I", raw, SIZE-8192+44, crc32c(raw[-8144:-16], raw[-8168:-8148]))
        digest = lambda b: hashlib.sha256(b).hexdigest()
        self.hashes[first] = digest(raw)
        pages = [digest(raw[i:i+8192]) for i in range(0, SIZE, 8192)]
        spec = self.primary/"physical.json"
        spec.write_text(json.dumps(dict(start=0, stop=2*SIZE, system_id=42,
            segment_size=SIZE, timeline=1, hashes=self.hashes, page_hashes={first:pages})))
        page = bytes(raw[-8192:])
        sectors = [page[i:i+512] for i in range(0,8192,512)]
        swapped = sectors.copy()
        swapped[3], swapped[11] = swapped[11], swapped[3]
        words = bytearray(page)
        words[::2], words[1::2] = page[1::2], page[::2]
        for method, copies in {
            "byte_lanes": [page[::2]+page[1::2]],
            "dword_order": [b"".join(page[i:i+4][::-1] for i in range(0,8192,4))],
            "sector_reverse": [b"".join(reversed(sectors))],
            "four_stripes": [b"".join(sectors[i] for lane in range(4) for i in range(lane,16,4))],
            "sector_move": [b"".join(sectors[:2]+sectors[3:12]+sectors[2:3]+sectors[12:])],
            "byte_rotation": [page[11:]+page[:11]],
            "sector_swap": [b"".join(swapped)],
            "stripe_merge": [b"".join(sectors[::2]+sectors[1::2])],
            "word_order": [words],
            "zero_sector": [page[:3584]+b"X"*512+page[4096:]],
            "torn_seam": [page[:80]+b"X"*40+page[120:], page[:40]+b"Y"*40+page[80:]],
            "unrecoverable": [page[:78]+b"wrong"+page[83:]],
        }.items():
            with self.subTest(method=method), tempfile.TemporaryDirectory() as d:
                root = Path(d)
                images = {}
                for name, copy in zip((first, first+".partial"), copies):
                    images[root/name] = raw[:-8192]+copy
                    (root/name).write_bytes(images[root/name])
                out = root/"out"
                run = subprocess.run([sys.executable,"-m","pgrec.wal_archive",str(spec),
                    str(root),str(self.secondary),"--recover-dir",str(out)],
                    cwd=Path(__file__).resolve().parents[1], capture_output=True)
                for src, image in images.items():
                    self.assertEqual(src.read_bytes(), image)
                if method == "unrecoverable":
                    self.assertEqual(run.returncode, 1)
                    self.assertFalse((out/first).exists())
                    continue
                self.assertEqual(run.returncode, 0, run.stderr)
                report = json.loads(run.stdout)
                self.assertEqual(report["records"], 2)
                self.assertEqual(report["segments"][0]["page_runs"][-1]["source"],
                                 "reconstructed:"+method)
                self.assertEqual((out/first).read_bytes(), raw)
                self.assertEqual((out/second).read_bytes(), (self.secondary/second).read_bytes())

    def test_segment_salvage_cli(self):
        import gzip, json, subprocess, sys
        first, second = self.hashes
        raw, tail = [(self.secondary/n).read_bytes() for n in self.hashes]
        spec = self.primary/"spec.json"
        manifest = dict(start=0, stop=SIZE*2, system_id=42, timeline=1,
                        segment_size=SIZE, hashes=self.hashes)
        for mode in ("join","overlay","members","swapped","image","gap","wrong","cluster","broken"):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as d:
                root = Path(d)
                out = root/"out"
                spec.write_text(json.dumps(dict(manifest, system_id=43 if mode=="cluster" else 42)))
                args = [sys.executable,"-m","pgrec.wal_archive",str(spec),str(root),
                        "--recover-dir",str(out),"--segment-salvage"]
                (root/second).write_bytes(tail)
                if mode == "broken":
                    (root/(first+".partial")).write_bytes(raw)
                    (root/(first+".2.part.gz")).write_bytes(gzip.compress(b"x"*32768)[:-4])
                elif mode in ("join","gap","wrong"):
                    # The missing byte in the negative fixture is part of
                    # the page magic, so a zero-filled guess cannot match.
                    left, offset = (1, 2) if mode == "gap" else (777, 777)
                    (root/first).write_bytes(raw[:left])
                    (root/(first+f".{offset}.slice")).write_bytes(raw[offset:8192])
                    piece = raw[8192:] if mode!="wrong" else bytes(SIZE-8192)
                    (root/(first+".1.part.gz")).write_bytes(gzip.compress(piece))
                elif mode == "overlay":
                    (root/first).write_bytes(raw[:100]+b"x"*999+raw[1099:])
                    (root/(first+".100.slice")).write_bytes(raw[100:1099])
                elif mode == "members":
                    (root/(first+".partial.gz")).write_bytes(
                        gzip.compress(raw[:500])+gzip.compress(raw[500:]))
                elif mode == "swapped":
                    (root/second).write_bytes(raw)
                    (root/first).write_bytes(tail)
                else:
                    (root/second).unlink()
                    image = root/"disk"
                    image.write_bytes(b"x"*65525+tail+b"noise"+raw)
                    args.extend(["--wal-image",str(image)])
                before = {p:p.read_bytes() for p in root.iterdir()}
                result = subprocess.run(args, cwd=Path(__file__).resolve().parents[1], capture_output=True)
                self.assertIn(result.returncode, (0,1), result.stderr)
                self.assertTrue(result.stdout, result.stderr)
                report = json.loads(result.stdout)
                self.assertTrue(all(p.read_bytes()==v for p,v in before.items()))
                if mode in ("gap","wrong","cluster"):
                    self.assertEqual(result.returncode,1)
                    self.assertFalse((out/first).exists())
                    if mode=="gap":
                        self.assertEqual(report["segments"][0]["missing_bytes"], [[1,2]])
                else:
                    self.assertEqual(result.returncode,0,report)
                    self.assertEqual(report["records"],2)
                    self.assertEqual((out/first).read_bytes(),raw)
                    self.assertEqual((out/second).read_bytes(),tail)

    def test_wal_source_recovery_cli(self):
        import gzip
        import json
        import subprocess
        import sys

        first, second = self.hashes
        raw, tail = [(self.secondary/name).read_bytes() for name in self.hashes]
        block = 8192
        page_hashes = [hashlib.sha256(raw[i:i+block]).hexdigest()
                       for i in range(0, SIZE, block)]
        modes = ("image_page", "renamed_archive", "reverse_overlay", "compressed_prefix",
                 "page_to_segment_fallback", "wrong_image_page", "wrong_segment_digest")
        for mode in modes:
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                spec, out = root/"spec.json", root/"out"
                manifest = dict(start=0, stop=2*SIZE, timeline=1, system_id=42,
                                segment_size=SIZE, hashes=dict(self.hashes))
                args = [sys.executable, "-m", "pgrec.wal_archive", str(spec), str(root),
                        "--recover-dir", str(out), "--segment-salvage"]
                (root/second).write_bytes(tail)
                if mode in ("image_page", "wrong_image_page"):
                    manifest["page_hashes"] = {first:page_hashes}
                    (root/first).write_bytes(raw[:-block])
                    image = root/"disk.img"
                    orphan = bytearray(raw[-block:])
                    if mode == "wrong_image_page":
                        orphan[29] ^= 1
                    image.write_bytes(bytes(65511)+orphan+b"tail")
                    args.extend(["--wal-image", str(image)])
                elif mode == "renamed_archive":
                    (root/(second+".gz")).write_bytes(gzip.compress(raw))
                elif mode == "reverse_overlay":
                    (root/first).write_bytes(raw[:2*block])
                    (root/(first+f".{block+64}.slice")).write_bytes(b"wrong overlaps")
                    (root/(first+".2.part")).write_bytes(raw[2*block:])
                elif mode == "compressed_prefix":
                    # A missing gzip trailer makes this archive invalid for
                    # strict reads, but the first two pages remain usable.
                    (root/(first+".partial.gz")).write_bytes(gzip.compress(raw[:2*block])[:-8])
                    (root/(first+".2.part")).write_bytes(raw[2*block:])
                else:
                    manifest["page_hashes"] = {first:page_hashes}
                    if mode == "wrong_segment_digest":
                        manifest["hashes"][first] = "0"*64
                        (root/first).write_bytes(raw)
                    else:
                        (root/"000000010000000000000002").write_bytes(raw)
                spec.write_text(json.dumps(manifest))
                before = {path:path.read_bytes() for path in root.iterdir()}
                run = subprocess.run(args, cwd=Path(__file__).resolve().parents[1],
                                     capture_output=True)
                self.assertTrue(run.stdout, run.stderr)
                report = json.loads(run.stdout)
                self.assertEqual({path:path.read_bytes() for path in before}, before)
                if mode in ("wrong_image_page", "wrong_segment_digest"):
                    self.assertEqual(run.returncode, 1, report)
                    self.assertFalse((out/first).exists())
                    self.assertTrue((out/(first+".0.part")).exists())
                    continue
                self.assertEqual(run.returncode, 0, report)
                self.assertEqual(report["records"], 2)
                self.assertEqual((out/first).read_bytes(), raw)
                self.assertEqual((out/second).read_bytes(), tail)
                entry = report["segments"][0]
                if mode == "image_page":
                    self.assertEqual(entry["page_runs"][-1]["source_offset"], 65511)
                    self.assertEqual(entry["page_runs"][-1]["source"], str(image))
                else:
                    method = {"compressed_prefix":"ranges", "page_to_segment_fallback":"renamed"}
                    self.assertEqual(entry["salvage"]["method"], method.get(mode, mode))
                    if mode == "compressed_prefix":
                        self.assertTrue(entry["salvage"]["writes"][0]["incomplete_stream"])

    def test_archive_donor_selection_cli(self):
        import gzip
        import json
        import subprocess
        import sys

        first, second = self.hashes
        raw, tail = [(self.secondary/name).read_bytes() for name in self.hashes]
        block = 8192
        modes = ("arbitrary_archive_name", "complete_slice", "overlap_priority",
                 "missing_image", "crowded_image")
        for mode in modes:
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                spec, out = root/"spec.json", root/"out"
                manifest = dict(start=0, stop=2*SIZE, timeline=1, system_id=42,
                                segment_size=SIZE, hashes=dict(self.hashes))
                args = [sys.executable, "-m", "pgrec.wal_archive", str(spec), str(root),
                        "--recover-dir", str(out)]
                (root/second).write_bytes(tail)
                if mode == "arbitrary_archive_name":
                    (root/"recovered-001.gz").write_bytes(gzip.compress(raw))
                    args.append("--segment-salvage")
                    method = "renamed_archive"
                elif mode == "complete_slice":
                    (root/(first+".0.slice.gz")).write_bytes(gzip.compress(raw))
                    method = "full_fragment"
                elif mode == "overlap_priority":
                    (root/first).write_bytes(raw[:block]+b"x"*block)
                    (root/(first+f".{block}.slice")).write_bytes(raw[block:2*block])
                    (root/(first+f".{block+1200}.slice")).write_bytes(b"stale"*32)
                    (root/(first+".2.part")).write_bytes(raw[2*block:])
                    args.append("--segment-salvage")
                    method = "preferred_overlay"
                else:
                    image = root/"capture.img"
                    if mode == "missing_image":
                        image.write_bytes(b"wrap"+raw)
                        args += ["--wal-image", str(root/"absent.img")]
                        start = 4
                    else:
                        stale = raw[:128]+b"x"*(SIZE-128)
                        image.write_bytes(stale*33+b"wrap"+raw)
                        start = 33*SIZE+4
                    args += ["--wal-image", str(image)]
                    method = "image"
                spec.write_text(json.dumps(manifest))
                checks = {path: hashlib.sha256(path.read_bytes()).hexdigest() for path in root.iterdir()}
                run = subprocess.run(args, cwd=Path(__file__).resolve().parents[1], capture_output=True)
                self.assertTrue(run.stdout, run.stderr)
                report = json.loads(run.stdout)
                self.assertEqual(run.returncode, 0, report)
                self.assertTrue(report["verified"])
                self.assertEqual(report["records"], 2)
                self.assertEqual((out/first).read_bytes(), raw)
                self.assertEqual((out/second).read_bytes(), tail)
                entry = report["segments"][0]
                self.assertEqual(entry["salvage"]["method"], method)
                if mode in ("missing_image", "crowded_image"):
                    self.assertEqual(entry["salvage"]["offset"], start)
                if mode == "missing_image":
                    self.assertEqual(report["image_issues"][0]["path"], str(root/"absent.img"))
                self.assertEqual({path: hashlib.sha256(path.read_bytes()).hexdigest() for path in checks}, checks)
                manifest["hashes"][first] = "0"*64
                spec.write_text(json.dumps(manifest))
                rejected = root/"rejected"
                args[args.index(str(out))] = str(rejected)
                bad = subprocess.run(args, cwd=Path(__file__).resolve().parents[1], capture_output=True)
                self.assertEqual(bad.returncode, 1, bad.stdout)
                self.assertFalse(json.loads(bad.stdout)["verified"])
                self.assertFalse((rejected/first).exists())

    def test_salvage_complete_chain_from_incomplete_archive_sources(self):
        import gzip
        import json
        import subprocess
        import sys

        first, second = self.hashes
        raw, tail = [(self.secondary/name).read_bytes() for name in self.hashes]
        spec = dict(start=0, stop=2*SIZE, timeline=1, system_id=42,
                    segment_size=SIZE, hashes=self.hashes)
        damaged = bytearray(raw)
        damaged[24] ^= 1  # long-header system ID
        zero_start, zero_stop = 8192+64, 8192+512
        self.assertFalse(any(raw[zero_start:zero_stop]))
        cases = {
            "renamed": {"capture.bin": raw},
            "archive_prefix": {first+".gz": gzip.compress(raw+b"spill")},
            "compressed_part": {first+".0.part.gz": gzip.compress(raw)},
            "zero_ranges": {first: raw[:zero_start],
                            first+f".{zero_stop}.slice": raw[zero_stop:]},
            "reverse_structure": {first: damaged, first+".8292.slice": b"wrong overlay"},
        }
        for method, inputs in cases.items():
            with self.subTest(method=method), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                for name, data in {**inputs, second: tail}.items():
                    (root/name).write_bytes(data)
                manifest = root/"spec.json"
                manifest.write_text(json.dumps(spec))
                out = root/"out"
                cmd = [sys.executable, "-m", "pgrec.wal_archive", str(manifest),
                       str(root), "--recover-dir", str(out)]
                if method != "compressed_part":
                    cmd.append("--segment-salvage")
                cwd = Path(__file__).resolve().parents[1]
                run = subprocess.run(cmd, cwd=cwd, capture_output=True)
                self.assertEqual(run.returncode, 0, (run.stdout, run.stderr))
                report = json.loads(run.stdout)
                self.assertTrue(report["verified"])
                self.assertEqual(report["records"], 2)
                self.assertEqual((out/first).read_bytes(), raw)
                self.assertEqual((out/second).read_bytes(), tail)
                entry = report["segments"][0]
                if method == "compressed_part":
                    self.assertEqual(entry["page_runs"][0]["source"], str(root/next(iter(inputs))))
                else:
                    self.assertEqual(entry["salvage"]["method"], method)
                if method == "zero_ranges":
                    self.assertEqual(entry["salvage"]["zero_ranges"], [[zero_start, zero_stop]])
                if method == "reverse_structure":
                    self.assertIn("long_header", entry["salvage"]["repairs"])

                wrong = {**self.hashes, first: hashlib.sha256(raw[:-1]+b"x").hexdigest()}
                manifest.write_text(json.dumps({**spec, "hashes": wrong}))
                bad = root/"bad"
                cmd[cmd.index(str(out))] = str(bad)
                run = subprocess.run(cmd, cwd=cwd, capture_output=True)
                self.assertEqual(run.returncode, 1, (run.stdout, run.stderr))
                self.assertFalse(json.loads(run.stdout)["verified"])
                self.assertFalse((bad/first).exists())
                for name, data in {**inputs, second: tail}.items():
                    self.assertEqual((root/name).read_bytes(), data)

    def test_structural_segment_cli(self):
        import json, subprocess, sys, struct
        from pgrec.wal_integrity import crc32c
        first, second = self.hashes
        block = 8192
        raw = bytearray((self.secondary/first).read_bytes())
        tail = (self.secondary/second).read_bytes()
        # Insert a record crossing two short pages; retain the fixture's
        # independent cross-segment record and update the predecessor.
        start = block+24
        record = bytearray(struct.pack("<IIQBBHI",block,7,0,0,1,0,0)+b"A"*(block-24))
        struct.pack_into("<I",record,20,crc32c(record[24:],record[:20]))
        raw[start:2*block] = record[:-24]
        struct.pack_into("<H",raw,2*block+2,1)
        struct.pack_into("<I",raw,2*block+16,24)
        raw[2*block+24:2*block+48] = record[-24:]
        last = SIZE-block+24
        struct.pack_into("<Q",raw,last+8,start)
        struct.pack_into("<I",raw,last+20,crc32c(raw[last+24:-16],raw[last:last+20]))
        spec = dict(start=0,stop=2*SIZE,timeline=1,system_id=42,segment_size=SIZE,
                    hashes={first:hashlib.sha256(raw).hexdigest(),second:self.hashes[second]})
        for mode in ("long_header","page_identity","reorder","continuation","prev","crc","payload","combined","bad_manifest"):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                damaged = raw.copy()
                if mode in ("combined","bad_manifest"):
                    damaged[:40] = bytes(40)
                    damaged[2*block+16] = 0
                    damaged[last+8:last+16] = bytes(8)
                    damaged[start+20:start+24] = bytes(4)
                elif mode == "long_header":
                    damaged[:40] = bytes(40)
                elif mode == "page_identity":
                    damaged[block:block+16] = bytes(16)
                elif mode == "reorder":
                    damaged[block:4*block] = raw[2*block:4*block]+raw[block:2*block]
                elif mode == "continuation":
                    damaged[2*block+2] = 0
                    damaged[2*block+16] = 0
                elif mode == "prev":
                    damaged[last+8:last+16] = bytes(8)
                elif mode == "crc":
                    damaged[start+20:start+24] = bytes(4)
                else:
                    damaged[start+88] ^= 1
                import gzip
                source = root/(first+".gz" if mode == "combined" else first)
                original = gzip.compress(damaged) if mode == "combined" else damaged
                source.write_bytes(original)
                (root/second).write_bytes(tail)
                (root/"spec").write_text(json.dumps(dict(spec,system_id=43 if mode=="bad_manifest" else 42)))
                out = root/"out"
                result = subprocess.run([sys.executable,"-m","pgrec.wal_archive",
                    str(root/"spec"),str(root),"--recover-dir",str(out),"--segment-salvage"],
                    capture_output=True,cwd=Path(__file__).resolve().parents[1])
                self.assertEqual(source.read_bytes(),original)
                rejected = mode in ("payload","bad_manifest")
                self.assertEqual(result.returncode,int(rejected),result.stderr)
                if rejected:
                    self.assertFalse((out/first).exists())
                    continue
                report = json.loads(result.stdout)
                self.assertEqual(report["records"],3)
                repairs = report["segments"][0]["salvage"]["repairs"]
                if mode == "combined":
                    self.assertEqual(set(repairs),{"long_header","continuation","prev","crc"})
                else:
                    self.assertIn(mode,repairs)
                self.assertEqual((out/first).read_bytes(),raw)
                self.assertEqual((out/second).read_bytes(),tail)

    def test_recover_cli(self):
        import json, lzma, subprocess, sys, gzip
        first, second = self.hashes
        raw = (self.secondary/first).read_bytes()
        tail = (self.secondary/second).read_bytes()
        (self.secondary/second).unlink()
        (self.secondary/(second+".xz")).write_bytes(lzma.compress(tail))
        page_hashes = [hashlib.sha256(raw[i:i+8192]).hexdigest() for i in range(0,SIZE,8192)]
        spec = self.primary/"manifest.json"
        spec.write_text(json.dumps(dict(start=0,stop=2*SIZE,system_id=42,
            segment_size=SIZE,timeline=1,hashes=self.hashes,page_hashes={first:page_hashes})))
        def run(dest):
            result = subprocess.run([sys.executable,"-m","pgrec.wal_archive",str(spec),
                str(self.primary),str(self.secondary),"--recover-dir",str(dest)],
                cwd=Path(__file__).resolve().parents[1], capture_output=True)
            return result.returncode,json.loads(result.stdout)
        (self.primary/first).write_bytes(raw[:8192]+b"torn")
        (self.secondary/first).unlink()
        compressed = self.secondary/(first+".gz")
        compressed.write_bytes(gzip.compress(bytes(8192)+raw[8192:]))
        before = compressed.read_bytes()
        out = self.primary/"good"
        rc,report = run(out)
        self.assertEqual(rc,0,report)
        self.assertEqual(report["selected_formats"],{"rebuilt":1,"xz":1})
        self.assertEqual(report["records"],2)
        self.assertEqual((out/first).read_bytes(),raw)
        self.assertEqual((out/second).read_bytes(),tail)
        self.assertEqual(compressed.read_bytes(),before)
        self.assertNotEqual(run(out)[0],0)
        self.assertEqual((out/first).read_bytes(),raw)
        compressed.write_bytes(gzip.compress(bytes(16384)+raw[16384:]))
        out = self.primary/"incomplete"
        rc,report = run(out)
        self.assertEqual(rc,1)
        self.assertFalse((out/first).exists())
        self.assertEqual(report["missing_page_ranges"], [dict(start=8192,stop=16384)])
        self.assertEqual((out/(first+".0.part")).read_bytes(),raw[:8192])
        self.assertEqual((out/(first+".2.part")).read_bytes(),raw[16384:])
        self.assertEqual(report["segments"][0]["page_runs"][1],dict(start=1,stop=2,source=None))

    def test_orphan_continuation(self):
        import struct
        path = self.secondary/self.first
        data = bytearray(path.read_bytes())
        struct.pack_into("<H",data,2,3)
        struct.pack_into("<I",data,16,8)
        self.hashes[self.first] = hashlib.sha256(data).hexdigest()
        path.write_bytes(data)
        report, reader = self.audit()
        self.assertIsNone(reader)
        self.assertIn("orphan",report["error"])

    def test_large_record(self):
        import struct
        from pgrec.wal_integrity import crc32c
        data = fixtures.segment(0)
        record = bytearray(300000)
        struct.pack_into("<IIQBB",record,0,len(record),9,0,0,1)
        struct.pack_into("<I",record,20,crc32c(record[24:],record[:20]))
        for pos in range(0,SIZE,8192):
            start = pos + (24 if pos else 40)
            if pos:
                struct.pack_into("<H",data,pos+2,1)
                struct.pack_into("<I",data,pos+16,len(record))
            n = min(pos+8192-start,len(record))
            data[start:start+n] = record[:n]
            del record[:n]
            if not record:
                break
        (self.secondary/self.first).write_bytes(data)
        self.hashes[self.first] = hashlib.sha256(data).hexdigest()
        report, reader = self.audit(stop=SIZE)
        self.assertTrue(report["verified"],report)
        self.assertEqual(len(reader.records),1)

    def run_capture(self, spec, inputs, *, salvage=False):
        import json
        import subprocess
        import sys

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name, data in inputs.items():
                (root/name).write_bytes(data)
            manifest = root/"spec.json"
            manifest.write_text(spec if isinstance(spec, str) else json.dumps(spec))
            dest = root/"out"
            cmd = [sys.executable, "-m", "pgrec.wal_archive",
                   str(manifest), str(root), "--recover-dir", str(dest)]
            if salvage:
                cmd.append("--segment-salvage")
            result = subprocess.run(cmd, capture_output=True)
            self.assertEqual({name: (root/name).read_bytes() for name in inputs}, inputs)
            output = {p.name: p.read_bytes() for p in dest.iterdir()} if dest.exists() else {}
            return result.returncode, json.loads(result.stdout), output

    def capture_inputs(self):
        first, second = self.hashes
        raw, tail = ((self.secondary/name).read_bytes() for name in (first, second))
        spec = dict(start=0, stop=2*SIZE, timeline=1, system_id=42,
                    segment_size=SIZE, hashes=dict(self.hashes))
        return first, second, raw, tail, spec

    def test_full_multi_member_gzip_cli(self):
        import gzip

        first, second, raw, tail, spec = self.capture_inputs()
        packed = gzip.compress(raw[:137]) + gzip.compress(raw[137:])
        code, report, output = self.run_capture(spec, {first+".gz": packed, second: tail})
        self.assertEqual((code, report.get("records")), (0, 2), report)
        self.assertEqual(output, {first: raw, second: tail})
        code, report, output = self.run_capture(spec, {first+".gz": packed+b"bogus", second: tail})
        self.assertEqual(code, 1, report)
        self.assertNotIn(first, output)

    def test_ambiguous_digest_manifest_is_rejected_cli(self):
        import json

        first, second, raw, tail, spec = self.capture_inputs()
        key = json.dumps(first)
        body = json.dumps(spec).replace(key+":", key+':"'+("0"*64)+'", '+key+":", 1)
        code, report, output = self.run_capture(body, {first: raw, second: tail})
        self.assertEqual(code, 1, report)
        self.assertIn("duplicate_manifest_key", report.get("error", ""))
        self.assertFalse(output)

    def test_displaced_capture_with_multi_page_prefix_cli(self):
        first, second, raw, tail, spec = self.capture_inputs()
        block = 8192
        spec["page_hashes"] = {first: [hashlib.sha256(raw[i:i+block]).hexdigest()
                                       for i in range(0, SIZE, block)]}
        prefix = b"X"*(3*block+19)
        code, report, output = self.run_capture(spec, {first: prefix+raw, second: tail})
        self.assertEqual((code, report.get("records")), (0, 2), report)
        self.assertEqual(output, {first: raw, second: tail})
        self.assertEqual(report["segments"][0]["page_runs"][0]["source_offset"], len(prefix))

    def test_rebuild_zero_hole_inside_page_cli(self):
        first, second, raw, tail, spec = self.capture_inputs()
        block = 8192
        start, stop = block+64, block+512
        spec["page_hashes"] = {first: [hashlib.sha256(raw[i:i+block]).hexdigest()
                                       for i in range(0, SIZE, block)]}
        inputs = {first: raw[:start], first+f".{stop}.slice": raw[stop:], second: tail}
        code, report, output = self.run_capture(spec, inputs)
        self.assertEqual((code, report.get("records")), (0, 2), report)
        self.assertEqual(output, {first: raw, second: tail})
        self.assertEqual(report["segments"][0]["page_runs"][1]["source"],
                         "reconstructed:zero_fill_slices")
        spec["page_hashes"][first][1] = "0"*64
        code, report, output = self.run_capture(spec, inputs)
        self.assertEqual(code, 1, report)
        self.assertNotIn(first, output)

    def test_sparse_conflicting_overlay_recovers_earlier_bytes_cli(self):
        first, second, raw, tail, spec = self.capture_inputs()
        start, stop = 8192+64, 8192+512
        inputs = {first: raw[:start], first+".128.slice": b"wrong",
                  first+f".{stop}.slice": raw[stop:], second: tail}
        code, report, output = self.run_capture(spec, inputs, salvage=True)
        self.assertEqual((code, report.get("records")), (0, 2), report)
        self.assertEqual(output, {first: raw, second: tail})
        evidence = report["segments"][0]["salvage"]
        self.assertEqual(evidence["method"], "reverse_zero_ranges")
        self.assertEqual(evidence["zero_ranges"], [[start, stop]])
        spec["hashes"][first] = "0"*64
        code, report, output = self.run_capture(spec, inputs, salvage=True)
        self.assertEqual(code, 1, report)
        self.assertNotIn(first, output)

    def test_compound_page_capture_cli(self):
        import bz2
        import gzip
        import lzma
        import zlib

        first, second, raw, tail, spec = self.capture_inputs()
        block = 8192
        start = len(raw)-block
        page = raw[start:]
        hashes = [hashlib.sha256(raw[i:i+block]).hexdigest() for i in range(0, len(raw), block)]
        spec["page_hashes"] = {first: hashes}

        def damaged(lo, hi, mask):
            return page[:lo]+bytes(v ^ mask for v in page[lo:hi])+page[hi:]

        rotated = page[512:]+page[:512]
        cases = {
            "bit_majority": {
                first+f".{start}.slice"+suffix: data
                for suffix, data in zip(("", ".gz", ".bz2", ".xz", ".zlib"), (
                    damaged(100,101,3),
                    gzip.compress(damaged(100,101,6)),
                    bz2.compress(damaged(100,101,12)),
                    lzma.compress(damaged(100,101,24)),
                    zlib.compress(damaged(100,101,17)),
                ))
            },
            "replica_torn_seam": {
                first+".partial": raw[:start]+damaged(150,190,255),
                first+f".{start}.slice": damaged(110,150,255),
                first+f".{start}.slice.gz": gzip.compress(damaged(0,block,170)),
            },
            "slice_conflict_ranges": {
                first+".partial": raw[:start]+damaged(120,122,255)[:800],
                first+f".{start+64}.slice": damaged(145,147,255)[64:],
            },
            "odd_first_byte_lanes": {
                first+f".{start}.slice": page[1::2]+page[::2],
            },
            "word_order_sector_rotation": {
                first+f".{start}.slice": bytes(v for pair in zip(rotated[1::2], rotated[::2]) for v in pair),
            },
        }
        for method, captures in cases.items():
            with self.subTest(method=method):
                inputs = {first: raw[:start], second: tail, **captures}
                code, report, output = self.run_capture(spec, inputs)
                self.assertEqual((code, report.get("records")), (0, 2), report.get("gaps"))
                self.assertEqual(output, {first: raw, second: tail})
                self.assertEqual(report["segments"][0]["page_runs"][-1]["source"],
                                 "reconstructed:"+method)
                hashes[-1] = "0"*64
                try:
                    code, _, output = self.run_capture(spec, inputs)
                    self.assertEqual(code, 1)
                    self.assertNotIn(first, output)
                finally:
                    hashes[-1] = hashlib.sha256(page).hexdigest()
