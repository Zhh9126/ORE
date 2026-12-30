import json
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from core.heap_mine import _replica_conflict_ranges, _Sources, _assemble, _fragment_overlay, _select_block, mine


def page(order="<"):
    b = bytearray(8192)
    b[:2] = b"\x06\xa2"
    b[20] = 1
    struct.pack_into(order+"BBHhHHHHHHHH", b, 100, 0, 1, 2, -1,
                     22, 7900, 0, 0, 0, 2, 7906, 7900)
    b[8000:8012] = b"\x2c\0\2\1A\xff\x2c\0\2\1B\xff"
    return b


class MineTests(unittest.TestCase):
    def test_typed_mining_cli(self):
        date = bytes([120,124,2,29,1,1,1])
        ts = date + (123456789).to_bytes(4,"big")
        for code, raw, expected in [
            (1, "恢复".encode("gbk"), "恢复"),
            (119, "数据".encode("utf-16-be"), "数据"),
            (109, b"\xd8\x00", None),
            (2, b"\x80\x02", "0."+"0"*129+"1"),
            (180, ts, "2024-02-29 00:00:00.123456789"),
            (181, ts+bytes([25,90]), "2024-02-29 05:30:00.123456789 +05:30"),
            (183, bytes.fromhex("7fffffff3c3c3c7fffffff"), "-01 00:00:00.000000001"),
            (12, bytes([120,123,2,29,1,1,1]), None),
            (182, bytes.fromhex("8000000135"), None),
            (2, bytes.fromhex("c102ff"), None),
            (180, date+bytes.fromhex("ffffffff"), None),
            (181, ts+bytes([128,0]), None),
        ]:
            with self.subTest(code=code, raw=raw), tempfile.TemporaryDirectory() as d:
                b = page()
                row = bytes([44,0,2,len(raw)])+raw+b"\x01Z"
                b[8006:8006+len(row)] = row
                db = Path(d)/"data.dbf"
                db.write_bytes(b)
                run = subprocess.run([sys.executable,"-m","core.heap_mine",str(db),"0",
                    "--columns","2","--slot","0","--types",f"{code},1","--strict","--charset","gbk","--ncharset","utf-16-be"],
                    capture_output=True,cwd=Path(__file__).resolve().parents[1])
                report = json.loads(run.stdout)
                item = report["rows"][0]
                self.assertEqual(db.read_bytes(),b)
                self.assertEqual(item["raw"],[raw.hex(),"5a"])
                if expected is None:
                    self.assertEqual(run.returncode,2)
                    self.assertIn("invalid_column",report["review_reasons"])
                    self.assertIn("1",item["column_errors"])
                    expected = "0x"+raw.hex()
                self.assertEqual(item["preview"],[expected,"Z"])

    def test_torn(self):
        b = page()
        b[15] = 4
        b[16:18] = b"\x01\x02"
        r = mine(bytes(b), columns=2, types=[1, 1])
        self.assertFalse(r["tail_ok"])
        self.assertFalse(r["checksum_ok"])
        self.assertEqual([x["slot"] for x in r["rows"]], [1, 0])
        self.assertEqual(r["rows"][0]["preview"], ["A", None])

    def test_damaged_length(self):
        b = page()
        b[8005] = 99
        a, c = mine(bytes(b), columns=2)["rows"]
        self.assertEqual((a["raw"], a["unknown_columns"]), (["41"], 1))
        self.assertEqual(c["raw"], ["42", None])

    def test_lost_header(self):
        b = page()
        b[:200] = bytes(200)
        self.assertFalse(mine(bytes(b), columns=2)["rows"])
        rows = mine(bytes(b), columns=2, scan_from=7900)["rows"]
        self.assertEqual([x["source"] for x in rows], ["heuristic"]*2)
        b[8006] = 0
        self.assertFalse(mine(bytes(b), columns=2, scan_from=7900)["rows"])

    def test_deleted(self):
        b = page()
        b[8000] = 0x3c
        self.assertEqual(len(mine(bytes(b), columns=2)["rows"]), 1)
        self.assertTrue(mine(bytes(b), columns=2, deleted=True)["rows"][0]["deleted"])

    def test_long_big_endian(self):
        b = page(">")
        b[108:110] = struct.pack(">H", 7500)
        b[118:122] = struct.pack(">HH", 7906, 7500)
        b[7600:7907] = b"\x2c\0\2\xfe\x01\x2c" + b"Z"*300 + b"\xff"
        r = mine(bytes(b), columns=2, order="big")
        self.assertEqual(r["rows"][0]["raw"][0], "5a"*300)

    def test_duplicate(self):
        b = page()
        b[118:120] = b[120:122]
        r = mine(bytes(b), columns=2)
        self.assertEqual(r["rejected_slots"], [0, 1])
        self.assertFalse(r["rows"])

    def test_cli(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)/"sample.dbf"
            p.write_bytes(page())
            run = subprocess.run([sys.executable, "-m", "core.heap_mine", str(p),
                                  "4", "0", "--columns", "2"], capture_output=True,
                                 cwd=Path(__file__).resolve().parents[1])
            self.assertEqual(run.returncode, 1)
            err, ok = map(json.loads, run.stdout.splitlines())
            self.assertEqual(err["error"], "short block")
            self.assertEqual(len(ok["rows"]), 2)
            self.assertEqual(p.read_bytes(), page())


class FragmentEvidenceIntegrityTests(unittest.TestCase):
    def test_trusted_block_digest_rejects_non_hex_and_wrong_length(self):
        stream = tempfile.TemporaryFile()
        self.addCleanup(stream.close)
        readers = _Sources([stream], 8192)
        for digest in ("g" * 64, "0" * 63, "0" * 65, None):
            with self.subTest(digest=digest), self.assertRaisesRegex(
                    ValueError, "trusted block digest"):
                _select_block(readers, 0, 8192, {"0": digest}, [])

    def test_trusted_block_digest_accepts_uppercase_hex(self):
        import hashlib
        raw = bytes(8192)
        stream = tempfile.TemporaryFile()
        self.addCleanup(stream.close)
        stream.write(raw)
        stream.flush()
        readers = _Sources([stream], 8192)
        selected, source = _select_block(
            readers, 0, 8192, {"0": hashlib.sha256(raw).hexdigest().upper()}, [])
        self.assertEqual(selected, raw)
        self.assertEqual(source, 0)

    def test_fragment_assembly_reports_every_uncovered_interval(self):
        attempts = []
        _assemble([(0, 0, b"ab"), (1, 6, b"gh")], 16, "0" * 64, attempts)
        self.assertEqual(attempts[-1], {
            "reason": "uncovered_ranges",
            "ranges": [[2, 6], [8, 16]],
        })

    def test_fragment_overlay_accepts_identical_overlap_and_preserves_union(self):
        merged = _fragment_overlay([
            ("a", 0, b"abcdef"),
            ("b", 3, b"defghi"),
            ("c", 2, b"cdef"),
        ])
        self.assertEqual(merged, [(0, b"abcdefghi")])

    def test_fragment_overlay_rejects_conflicting_overlap(self):
        self.assertIsNone(_fragment_overlay([
            ("a", 0, b"abcdef"),
            ("b", 3, b"Xghi"),
        ]))


class ChainTests(unittest.TestCase):
    block_size = 8192

    def read_raw(self, n):
        return self.pages[n]

    def make(self, number, flags, payload, target=0, slot=0, sid=37):
        b = page()
        struct.pack_into("<I", b, 4, 0x800000 + number)
        struct.pack_into("<I", b, 24, sid)
        b[8006:8188] = bytes(182)
        piece = bytes([flags, 0, 1])
        if not flags & 4:
            piece += struct.pack(">IH", 0x800000 + target, slot)
        piece += bytes([len(payload)]) + payload
        b[8006:8006+len(piece)] = piece
        return bytes(b)

    def setUp(self):
        self.pages = {2: self.make(2, 0x28, b"A", 3),
                      3: self.make(3, 0, b"B", 4),
                      4: self.make(4, 4, b"C")}

    def extract(self, count=3):
        return mine(self.pages[2], columns=count, chain_io=self, block_no=2)["rows"][-1]

    def test_three(self):
        row = self.extract()
        self.assertEqual(row["raw"], ["41", "42", "43"])
        self.assertEqual(row["chain_status"], "assembled")
        self.assertEqual(len(row["chain"]), 3)

    def test_split(self):
        self.pages[2] = self.make(2, 0x29, b"A", 3)
        self.pages[3] = self.make(3, 3, b"B", 4)
        self.pages[4] = self.make(4, 6, b"C")
        self.assertEqual(self.extract(1)["raw"], ["414243"])

    def test_broken_split(self):
        self.pages[2] = self.make(2, 0x29, b"A", 3)
        row = self.extract()
        self.assertEqual(row["partial_column_hex"], "41")
        self.assertEqual(row["raw"], [])

    def test_cycle(self):
        self.pages[3] = self.make(3, 0, b"B", 2)
        row = self.extract()
        self.assertEqual(row["chain_status"], "cycle")
        self.assertEqual(row["unknown_columns"], 1)

    def test_sid(self):
        self.pages[3] = self.make(3, 4, b"x", sid=38)
        self.assertEqual(self.extract()["chain_status"], "identity_mismatch")

    def test_slot(self):
        self.pages[2] = self.make(2, 0x28, b"A", 3, slot=99)
        self.assertEqual(self.extract()["chain_status"], "missing_slot")

    def test_cli(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"chain.dbf"
            source = bytes(16384) + b"".join(self.pages.values())
            path.write_bytes(source)
            output = subprocess.check_output(
                [sys.executable, "-m", "core.heap_mine", str(path), "2",
                 "--columns", "3", "--chains"], cwd=Path(__file__).resolve().parents[1])
            self.assertEqual(json.loads(output)["rows"][0]["chain_status"], "assembled")
            self.assertEqual(path.read_bytes(), source)

    def test_same_block(self):
        b = bytearray(self.make(2, 0x28, b"A", 2, slot=1))
        b[8000:8005] = bytes([4, 0, 1, 1, 66])
        self.pages[2] = bytes(b)
        self.assertEqual(self.extract(2)["raw"], ["41", "42"])

    def test_foreign_file(self):
        self.pages[2] = self.make(2, 0x28, b"A", 0x400003)
        self.assertEqual(self.extract()["chain_status"], "foreign_file")

    def test_cross_file_return(self):
        self.pages[2] = self.make(2, 0x28, b"A", 0x400003)
        other = bytearray(self.make(3, 0, b"B", 4))
        struct.pack_into("<I", other, 4, 0xc00003)
        from unittest.mock import Mock
        reader = Mock()
        reader.read_raw.return_value = bytes(other)
        row = mine(self.pages[2], columns=3, chain_io=self, block_no=2,
                   chain_files={3: reader})["rows"][-1]
        self.assertEqual(row["raw"], ["41", "42", "43"])
        self.assertTrue(row["cross_file"])
        self.assertEqual([p["file_id"] for p in row["chain"]], [2, 3, 2])
        reader.read_raw.assert_called_once_with(3)

    def test_wrong_mapped_identity(self):
        self.pages[2] = self.make(2, 0x28, b"A", 0x400003)
        row = mine(self.pages[2], columns=3, chain_io=self, block_no=2,
                   chain_files={3: self})["rows"][-1]
        self.assertEqual(row["chain_status"], "identity_mismatch")
        self.assertEqual(row["raw"], ["41"])

    def test_mirrored_chain(self):
        import hashlib
        with tempfile.TemporaryDirectory() as tmp:
            root, copy, manifest = [Path(tmp)/s for s in ("root","copy","hashes")]
            root.write_bytes(bytes(16384)+self.pages[2]+bytes(8192)+self.pages[4])
            copy.write_bytes(bytes(24576)+self.pages[3])
            hashes = {str(k):hashlib.sha256(v).hexdigest() for k,v in self.pages.items()}
            cmd = [sys.executable,"-m","core.heap_mine",str(root),"2","--columns","3",
                   "--chains","--mirror",str(copy),"--block-hashes",str(manifest),"--summary"]
            for ok in (True, False):
                if not ok:
                    del hashes["3"]
                manifest.write_text(json.dumps(hashes))
                report, stats = map(json.loads,subprocess.check_output(
                    cmd,cwd=Path(__file__).resolve().parents[1]).splitlines())
                row = report["rows"][0]
                self.assertEqual(row["raw"], ["41","42","43"] if ok else ["41"])
                self.assertEqual(report["dependent_reads"][0]["block"],3)
                metric = "dependent_fallbacks" if ok else "dependent_errors"
                self.assertEqual(stats["summary"][metric],1)

    def test_cli_mapped_split(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, peer = Path(tmp)/"one.dbf", Path(tmp)/"two.dbf"
            root.write_bytes(bytes(16384)+self.make(2, 0x29, b"A", 0x400003))
            target = bytearray(self.make(3, 6, b"B"))
            struct.pack_into("<I", target, 4, 0xc00003)
            peer.write_bytes(bytes(24576)+target)
            cmd = [sys.executable, "-m", "core.heap_mine", str(root), "2",
                   "--columns", "1", "--chains", "--chain-file", "3="+str(peer)]
            cwd = Path(__file__).resolve().parents[1]
            result = json.loads(subprocess.check_output(cmd, cwd=cwd))
            row = next(r for r in result["rows"] if r.get("cross_file"))
            self.assertEqual(row["raw"], ["4142"])
            self.assertEqual(row["chain_status"], "assembled")
            self.assertNotEqual(subprocess.run(cmd + cmd[-2:], cwd=cwd,
                                               capture_output=True).returncode, 0)

            import hashlib
            copy, manifest = Path(tmp)/"backup", Path(tmp)/"hashes"
            copy.write_bytes(peer.read_bytes())
            manifest.write_text(json.dumps({"3":hashlib.sha256(target).hexdigest()}))
            peer.write_bytes(bytes(32768))
            cmd.extend(["--chain-mirror","3="+str(copy)])
            self.assertNotEqual(subprocess.run(cmd,cwd=cwd,capture_output=True).returncode,0)
            cmd.extend(["--chain-hashes","3="+str(manifest)])
            result = json.loads(subprocess.check_output(cmd,cwd=cwd))
            self.assertEqual(result["dependent_reads"][0]["file_id"],3)
            self.assertEqual(next(r for r in result["rows"] if r.get("cross_file"))["raw"],["4142"])

            peer.write_bytes(bytes(24576)+b"x"*512+target[512:])
            copy.write_bytes(bytes(24576)+target[:512]+b"y"*512+target[1024:])
            result = json.loads(subprocess.check_output(cmd,cwd=cwd))
            self.assertEqual(result["dependent_reads"][0]["selected_copy"], "sectors")
            self.assertEqual(next(r for r in result["rows"] if r.get("cross_file"))["raw"], ["4142"])

    def test_mapped_salvage_sources_cli(self):
        import hashlib
        from core.oracle import OracleBlock

        def checked(data):
            block = bytearray(data)
            struct.pack_into("<H", block, 102, 1)
            struct.pack_into("<H", block, 106, 20)
            struct.pack_into("<H", block, 116, 1)
            header = OracleBlock(bytes(block), 8192, "<")
            header.fix_tailchk()
            return header.data

        for option in ("--chain-fragment", "--chain-block-pack"):
            with self.subTest(option=option), tempfile.TemporaryDirectory() as tmp:
                directory = Path(tmp)
                root, peer, piece, manifest = [
                    directory/name for name in ("source.dbf", "peer.dbf", "piece", "hashes")]
                root.write_bytes(bytes(16384)+checked(self.make(2, 0x29, b"A", 0x400003)))
                target = bytearray(self.make(3, 6, b"B"))
                struct.pack_into("<I", target, 4, 0xc00003)
                target = checked(target)
                peer.write_bytes(bytes(24576)+target[:123] if option == "--chain-fragment"
                                 else bytes(24576))
                piece.write_bytes(target[123:] if option == "--chain-fragment"
                                  else bytes(8192)+target)
                source = ("3:24699=" if option == "--chain-fragment" else "3=")+str(piece)
                command = [sys.executable, "-m", "core.heap_mine", str(root), "2",
                           "--columns", "1", "--chains", "--strict", "--chain-file", "3="+str(peer),
                           option, source]
                cwd = Path(__file__).resolve().parents[1]
                before = [path.read_bytes() for path in (root, peer, piece)]
                rejected = subprocess.run(command, cwd=cwd, capture_output=True)
                self.assertNotEqual(rejected.returncode, 0)
                manifest.write_text(json.dumps({"3":hashlib.sha256(target).hexdigest()}))
                command.extend(["--chain-hashes", "3="+str(manifest)])
                run = subprocess.run(command, cwd=cwd, capture_output=True)
                self.assertEqual(run.returncode, 0, (run.stderr, run.stdout))
                report = json.loads(run.stdout)
                row = next(item for item in report["rows"] if item.get("cross_file"))
                self.assertEqual(row["raw"], ["4142"])
                self.assertEqual(row["chain_status"], "assembled")
                self.assertEqual(report["dependent_reads"][0]["selected_copy"],
                                 "sectors" if option == "--chain-fragment" else "pack")
                self.assertEqual([path.read_bytes() for path in (root, peer, piece)], before)
                manifest.write_text(json.dumps({"3":"0"*64}))
                failed = subprocess.run(command, cwd=cwd, capture_output=True)
                self.assertEqual(failed.returncode, 2)
                self.assertIn("error", json.loads(failed.stdout)["dependent_reads"][0])

    def test_migrated(self):
        stub = bytearray(self.make(2, 0x20, b"", 3))
        stub[8008] = 0
        self.pages[2] = bytes(stub)
        for slot in (0, 1):
            dest = bytearray(self.make(3, 12, b""))
            dest[8009:8017] = struct.pack(">IH", 0x800002, slot) + bytes([1, 65])
            self.pages[3] = bytes(dest)
            row = self.extract(1)
            self.assertTrue(row["migrated"])
            if slot:
                self.assertEqual(row["chain_status"], "migration_backlink_mismatch")
                self.assertFalse(row["raw"])
            else:
                self.assertEqual(row["raw"], ["41"])
                self.assertEqual(row["chain_status"], "assembled")

            import hashlib
            with tempfile.TemporaryDirectory() as tmp:
                root, backup, mf = [Path(tmp)/s for s in ("primary","backup","manifest")]
                root.write_bytes(bytes(16384)+stub)
                backup.write_bytes(bytes(24576)+dest)
                mf.write_text(json.dumps({str(k):hashlib.sha256(v).hexdigest()
                                          for k,v in self.pages.items()}))
                result = json.loads(subprocess.check_output([sys.executable,"-m","core.heap_mine",
                    str(root),"2","--columns","1","--chains","--mirror",str(backup),
                    "--block-hashes",str(mf)],cwd=Path(__file__).resolve().parents[1]))
                recovered = next(r for r in result["rows"] if r.get("migrated"))
                self.assertEqual(recovered["chain_status"],row["chain_status"])
                self.assertEqual(recovered["raw"],row["raw"])

    def test_recover_chain_from_incomplete_or_damaged_dbfs_cli(self):
        import hashlib
        from core.oracle import OracleBlock

        def digest(data):
            return hashlib.sha256(data).hexdigest()

        cases = ("peer_image", "missing_primary", "short_chain",
                 "bad_dependent_checksum", "null_fragment")
        for case in cases:
            with self.subTest(case=case), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                source, mirror, peer, image, hashes = [
                    root/name for name in ("primary.dbf", "mirror.dbf", "peer.dbf", "capture", "hashes")]
                head = bytearray(self.make(2, 0x28, b"A", 3))
                tail = bytearray(self.make(3, 4, b"B"))
                extra = []
                columns = 2
                if case == "peer_image":
                    struct.pack_into(">I", head, 8009, 0xc00003)
                    struct.pack_into("<I", tail, 4, 0xc00003)
                    block = OracleBlock(bytes(tail), 8192, "<")
                    block.fix_tailchk()
                    tail = block.data
                    peer.write_bytes(bytes(32768))
                    image.write_bytes(bytes(65533)+tail)
                    hashes.write_text(json.dumps({"3": digest(tail)}))
                    extra += ["--chain-file", f"3={peer}", "--chain-hashes", f"3={hashes}",
                              "--chain-block-image", f"3={image}"]
                elif case == "missing_primary":
                    mirror.write_bytes(bytes(16384)+head+tail)
                    hashes.write_text(json.dumps({"2": digest(head), "3": digest(tail)}))
                    extra += ["--mirror", str(mirror), "--block-hashes", str(hashes)]
                elif case == "short_chain":
                    columns = 3
                    extra += ["--short-rows"]
                elif case == "bad_dependent_checksum":
                    tail[15] |= 4
                    self.assertFalse(OracleBlock(bytes(tail), 8192, "<").check_checksum())
                else:
                    head[8006] = 0x29
                    head[8008] = 2
                    head[8017] = 255
                if case != "missing_primary":
                    source.write_bytes(bytes(16384)+head+(bytes(8192) if case == "peer_image" else tail))
                sources = {p: p.read_bytes() for p in (source, mirror, peer, image) if p.exists()}
                cmd = [sys.executable, "-m", "core.heap_mine", str(source), "2",
                       "--columns", str(columns), "--slot", "0", "--chains", *extra]

                def mine_chain():
                    run = subprocess.run(cmd, cwd=Path(__file__).resolve().parents[1], capture_output=True)
                    self.assertEqual(run.returncode, 0, (run.stdout, run.stderr))
                    report = json.loads(run.stdout)
                    for path, initial in sources.items():
                        self.assertEqual(path.read_bytes(), initial)
                    return report, report["rows"][0]

                report, row = mine_chain()
                if case in ("bad_dependent_checksum", "null_fragment"):
                    self.assertEqual(row["raw"], ["41"])
                    self.assertEqual(row["chain_status"],
                                     "dependent_checksum" if case == "bad_dependent_checksum" else case)
                    self.assertTrue(report["incomplete"])
                    continue
                self.assertEqual(row["chain_status"], "assembled")
                self.assertEqual(row["raw"], ["41", "42"])
                if case == "short_chain":
                    self.assertEqual((row["stored_columns"], row["unknown_columns"]), (2, 1))
                elif case == "missing_primary":
                    self.assertFalse(source.exists())
                    self.assertEqual(report["selected_copy"], 1)
                    self.assertEqual(report["attempts"][0]["reason"], "source_unavailable")
                else:
                    attempt, = report["dependent_reads"]
                    self.assertEqual(attempt["selected_copy"], "image")
                    self.assertEqual(attempt["attempts"][-1]["image_offset"], 65533)
                    hashes.write_text(json.dumps({"3": "0"*64}))
                    rejected, prefix = mine_chain()
                    self.assertEqual(prefix["raw"], ["41"])
                    self.assertTrue(rejected["incomplete"])

    def test_migration_followed_by_chain(self):
        stub = bytearray(self.make(2, 0x20, b"", 3))
        stub[8008] = 0
        self.pages[2] = bytes(stub)
        dest = bytearray(self.make(3, 8, b"", 4))
        dest[8009:8023] = struct.pack(">IHIH", 0x800002, 0, 0x800004, 0) + bytes([1, 66])
        self.pages[3] = bytes(dest)
        self.assertEqual(self.extract(2)["raw"], ["42", "43"])

    def test_mapped_chain_recovers_when_primary_dbf_copy_is_missing(self):
        import hashlib

        self.pages[2] = self.make(2, 0x28, b"A", 0x400003)
        target = bytearray(self.make(3, 0, b"B", 4))
        struct.pack_into("<I", target, 4, 0xc00003)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source, missing, mirror, manifest = map(root.joinpath, ("source", "missing", "mirror", "hashes"))
            image = bytes(16384) + self.pages[2] + bytes(8192) + self.pages[4]
            source.write_bytes(image)
            peer = bytes(24576) + target
            mirror.write_bytes(peer)
            manifest.write_text(json.dumps({"3": hashlib.sha256(target).hexdigest()}))
            cmd = [sys.executable, "-m", "core.heap_mine", str(source),
                   "2", "--columns", "3", "--chains", "--chain-file", f"3={missing}",
                   "--chain-mirror", f"3={mirror}", "--chain-hashes", f"3={manifest}"]
            run = subprocess.run(cmd, capture_output=True)
            self.assertEqual(run.returncode, 0, run.stderr)
            report = json.loads(run.stdout)
            recovered, = [r for r in report["rows"] if r.get("cross_file")]
            self.assertEqual(recovered["raw"], ["41", "42", "43"])
            self.assertEqual(report["dependent_reads"][0]["selected_copy"], 1)
            manifest.write_text(json.dumps({"3": "0"*64}))
            rejected = subprocess.run(cmd + ["--strict"], capture_output=True)
            self.assertEqual(rejected.returncode, 2, rejected.stderr)
            report = json.loads(rejected.stdout)
            self.assertTrue(all(row["raw"] != ["41", "42", "43"] for row in report["rows"]))
            self.assertFalse(missing.exists())
            self.assertEqual(source.read_bytes(), image)
            self.assertEqual(mirror.read_bytes(), peer)

class BatchTests(unittest.TestCase):
    def test_verified_oracle_fragment_gaps_and_displaced_metadata_cli(self):
        import base64
        import hashlib
        from core.oracle import OracleBlock

        for order, endian in (("little", "<"), ("big", ">")):
            block = page(endian)
            struct.pack_into(endian+"II", block, 4, 3<<22, 0x12345678)
            block[14] = 7
            header = OracleBlock(bytes(block), 8192, endian)
            header.fix_tailchk()
            good = header.data
            for mode in ("zero_gaps", "fragment_tail", "image_tailchk", "image_header_from_tail"):
                with self.subTest(order=order, mode=mode):
                    if mode == "zero_gaps":
                        primary, donor = good[:3500], good[3670:]
                        arg = ("--fragment", f"3670={self.copy}")
                    elif mode == "fragment_tail":
                        primary, donor = good[:4300], good[4300:-4]
                        arg = ("--fragment", f"4300={self.copy}")
                    else:
                        primary = bytes(8192)
                        damaged = bytearray(good)
                        if mode == "image_tailchk":
                            damaged[-4:] = bytes(4)
                        else:
                            damaged[0] = 0
                            damaged[14] = 0
                        donor = bytes(65529) + damaged
                        arg = ("--block-image", str(self.copy))
                    self.src.write_bytes(primary)
                    self.copy.write_bytes(donor)
                    for verified in (True, False):
                        digest = hashlib.sha256(good).hexdigest() if verified else "0"*64
                        self.spec.write_text(json.dumps({"0": digest}))
                        rc, records = self.recover("--order", order, "--emit-block-base64", *arg)
                        self.assertEqual(rc, int(not verified), records)
                        report, = records
                        if verified:
                            self.assertEqual(base64.b64decode(report["block_base64"]), good)
                            self.assertEqual([r["raw"] for r in report["rows"]],
                                             [["41", None], ["42", None]])
                            attempt = report["attempts"][-1]
                            if mode.startswith("image_"):
                                self.assertEqual(attempt["image_repair"], mode.removeprefix("image_"))
                                self.assertEqual(attempt["image_offset"], 65529)
                            else:
                                self.assertEqual(report["selected_copy"], mode)
                        else:
                            self.assertNotIn("block_base64", report)
                    self.assertEqual(self.src.read_bytes(), primary)
                    self.assertEqual(self.copy.read_bytes(), donor)

    def test_verified_oracle_repairs(self):
        import base64, hashlib
        from core.oracle import OracleBlock
        for order, endian in (("little","<"),("big",">")):
            block = page(endian)
            struct.pack_into(endian+"II",block,4,3<<22,0x12345678)
            block[14] = 7
            header = OracleBlock(bytes(block),8192,endian)
            header.fix_tailchk()
            header.fix_checksum()
            good = header.data
            for method, spans in (
                ("tailchk",[(8188,4)]),
                ("header_from_tail",[(0,1),(8 if order=="little" else 10,2),(14,1)]),
                ("rdba",[(4 if order=="little" else 6,2)]),
                ("checksum",[(16,2)]),
                ("xor_word",[(8004,2)]),
                ("short_tail",[]),
            ):
                with self.subTest(order=order,method=method):
                    damaged = bytearray(good)
                    for start, length in spans:
                        damaged[start:start+length] = bytes([255])*length
                    if not spans:
                        del damaged[-3:]
                    self.src.write_bytes(damaged)
                    self.spec.write_text(json.dumps({"0":hashlib.sha256(good).hexdigest()}))
                    args = ("--order",order,"--emit-block-base64")
                    rc, results = self.recover(*args)
                    self.assertEqual(rc,0,str(results)[:200])
                    self.assertEqual(results[0]["selected_copy"],method)
                    self.assertEqual(base64.b64decode(results[0]["block_base64"]),good)
                    self.assertTrue(results[0]["rows"])
                    self.spec.write_text(json.dumps({"0":"0"*64}))
                    rc, results = self.recover(*args)
                    self.assertEqual(rc,1)
                    self.assertNotIn("block_base64",results[0])
                    self.assertEqual(self.src.read_bytes(),damaged)

    def setUp(self):
        import hashlib
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        b = page()
        struct.pack_into("<I", b, 24, 77)
        from core.oracle import OracleBlock
        header = OracleBlock(bytes(b), 8192, "<")
        header.fix_tailchk()
        b = header.data
        self.src = self.dir/"primary"
        self.src.write_bytes(bytes(8192)+b)
        self.copy = self.dir/"mirror"
        self.copy.write_bytes(b+b)
        self.spec = self.dir/"manifest"
        self.spec.write_text(json.dumps(dict.fromkeys(["0","1"], hashlib.sha256(b).hexdigest())))

    def cli(self, *args):
        result = subprocess.run([sys.executable,"-m","core.heap_mine",str(self.src),*args,
                                 "--columns","2"],cwd=Path(__file__).resolve().parents[1],
                                capture_output=True)
        return result.returncode, [json.loads(line) for line in result.stdout.splitlines()]

    def recover(self, *args):
        return self.cli("0", "--block-hashes", str(self.spec), *args)

    def test_verified_capture_layouts_cli(self):
        import base64
        import hashlib

        from core.oracle import OracleBlock
        original = bytearray(self.copy.read_bytes()[:8192])
        for i in range(1, 15):
            if i != 8:
                original[512*i+19] = i
        header = OracleBlock(bytes(original), 8192, "<")
        header.fix_tailchk()
        original = header.data
        sectors = [original[i:i+512] for i in range(0, 8192, 512)]
        swapped = bytearray(len(original))
        for lane in range(4):
            swapped[lane::4] = original[3-lane::4]
        damaged = {
            "capture_word_order": bytes(swapped),
            "capture_byte_lanes": b"".join(original[lane::4] for lane in range(4)),
            "capture_sector_lanes": b"".join(sectors[1::2]+sectors[::2]),
            "capture_sector_rotation": original[1536:]+original[:1536],
            "capture_zero_sector": original[:4096]+b"\xff"*512+original[4608:],
        }
        for method, image in damaged.items():
            with self.subTest(method=method):
                self.src.write_bytes(image)
                for verified in (True, False):
                    digest = hashlib.sha256(original).hexdigest() if verified else "0"*64
                    self.spec.write_text(json.dumps({"0": digest}))
                    code, result = self.recover("--emit-block-base64")
                    self.assertEqual(self.src.read_bytes(), image)
                    self.assertEqual(code, int(not verified), result)
                    report, = result
                    if verified:
                        self.assertEqual(report["selected_copy"], method)
                        self.assertEqual(base64.b64decode(report["block_base64"]), original)
                        self.assertEqual(len(report["rows"]), 2)
                    else:
                        self.assertNotIn("block_base64", report)
                        self.assertNotIn("rows", report)

    def test_sector_recovery(self):
        block = self.copy.read_bytes()[:8192]
        self.src.write_bytes(bytes(512)+block[512:])
        self.copy.write_bytes(block[:512]+b"x"*7680)
        rc, rows = self.recover("--mirror", str(self.copy))
        self.assertEqual(rc, 0, rows)
        self.assertEqual(rows[0]["selected_copy"], "sectors")
        self.assertTrue(rows[0]["rows"])
        self.copy.write_bytes(b"x"*8192)
        self.assertEqual(self.recover("--mirror", str(self.copy))[0], 1)

    def test_byte_vote(self):
        block = self.copy.read_bytes()[:8192]
        third = self.dir/"third"
        for i, path in enumerate([self.src, self.copy, third]):
            damaged = bytearray(block)
            damaged[8000+i] ^= 255
            path.write_bytes(damaged)
        rc, rows = self.recover("--mirror", str(self.copy), "--mirror", str(third))
        self.assertEqual(rc, 0, rows)
        self.assertEqual(rows[0]["selected_copy"], "majority")

    def test_unaligned_fragments(self):
        block = self.copy.read_bytes()[:8192]
        self.src.write_bytes(block[:123])
        self.copy.write_bytes(block[123:4097])
        tail = self.dir/"tail"
        tail.write_bytes(block[4097:])
        args = ["--fragment", "123="+str(self.copy), "--fragment", "4097="+str(tail)]
        rc, rows = self.recover(*args)
        self.assertEqual(rc, 0, rows)
        self.assertTrue(rows[0]["rows"])
        self.assertEqual(self.recover(*args[:-2])[0], 1)

    def test_overlay(self):
        block = self.copy.read_bytes()[:8192]
        self.src.write_bytes(block[:91]+b"x"*8000+block[8091:])
        self.copy.write_bytes(block[91:8091])
        rc, rows = self.recover("--fragment", "91="+str(self.copy))
        self.assertEqual(rc, 0, rows)
        self.assertEqual(rows[0]["selected_copy"], "overlay")
        self.assertEqual(self.src.read_bytes()[91:8091], b"x"*8000)

    def test_image_and_torn_copies_cli(self):
        import base64
        import hashlib
        block = self.copy.read_bytes()[:8192]
        for mode in ("image", "torn_mirrors", "overlay"):
            with self.subTest(mode=mode):
                patch = self.dir/"patch"
                if mode == "image":
                    self.src.write_bytes(bytes(8192))
                    self.copy.write_bytes(bytes(65529)+block+b"trailing")
                    args = ["--block-image", str(self.copy)]
                elif mode == "torn_mirrors":
                    cut = 2187
                    self.src.write_bytes(block[:cut]+b"x"*(8192-cut))
                    self.copy.write_bytes(b"y"*cut+block[cut:])
                    args = ["--mirror", str(self.copy)]
                else:
                    self.src.write_bytes(b"x"*8192)
                    self.copy.write_bytes(block[:99]+b"y"*7900+block[7999:])
                    patch.write_bytes(block[99:7999])
                    args = ["--mirror", str(self.copy), "--fragment", "99="+str(patch)]
                before = {path:path.read_bytes() for path in (self.src, self.copy, patch)
                          if path.exists()}
                self.spec.write_text(json.dumps({"0":hashlib.sha256(block).hexdigest()}))
                rc, reports = self.recover(*args, "--emit-block-base64")
                self.assertEqual(rc, 0, reports)
                report = reports[0]
                self.assertEqual(report["selected_copy"], mode)
                self.assertEqual(base64.b64decode(report["block_base64"]), block)
                self.assertEqual([row["raw"][0] for row in report["rows"]], ["41", "42"])
                if mode == "image":
                    self.assertEqual(report["attempts"][-1]["image_offset"], 65529)
                elif mode == "overlay":
                    self.assertEqual(report["attempts"][-1]["base_copy"], 1)
                else:
                    self.assertEqual(report["attempts"][-1]["split"], cut)
                self.spec.write_text(json.dumps({"0":"0"*64}))
                rc, reports = self.recover(*args, "--emit-block-base64")
                self.assertEqual(rc, 1)
                self.assertNotIn("block_base64", reports[0])
                self.assertEqual({path:path.read_bytes() for path in before}, before)

    def test_verified_mixed_capture_repairs_cli(self):
        import base64
        import hashlib

        recorded = self.copy.read_bytes()[:8192]
        missing = self.dir/"missing-mirror"
        donor_a, donor_b = self.dir/"fragment-a", self.dir/"fragment-b"
        for mode in ("missing_mirror", "damaged_image_tail", "fragment_overlay",
                     "three_torn_copies", "rotated_full_fragment"):
            with self.subTest(mode=mode):
                original = recorded
                inputs = {self.src: bytes(8192)}
                if mode == "missing_mirror":
                    inputs[self.copy] = original
                    args = ["--mirror", str(missing), "--mirror", str(self.copy)]
                    method = 2
                elif mode == "damaged_image_tail":
                    original = original[:-4] + b"torn"
                    inputs[self.copy] = bytes(65529)+original
                    args = ["--block-image", str(self.copy)]
                    method = "image"
                elif mode == "fragment_overlay":
                    spans = [(0,3584), (4096,7680)]
                    primary = bytearray(original)
                    args = []
                    for (start, end), path in zip(spans, (donor_a, donor_b)):
                        primary[start:end] = b"x"*(end-start)
                        inputs[path] = original[start:end]
                        args.extend(["--fragment", f"{start}={path}"])
                    inputs[self.src] = primary
                    method = "fragment_overlay"
                elif mode == "three_torn_copies":
                    cut = 2187
                    inputs[self.src] = original[:cut]+b"x"*(8192-cut)
                    inputs[self.copy] = b"y"*cut+original[cut:]
                    inputs[donor_a] = b"z"*8192
                    args = ["--mirror", str(donor_a), "--mirror", str(self.copy)]
                    method = "torn_mirrors"
                else:
                    inputs[donor_a] = original[512:]+original[:512]
                    args = ["--fragment", f"0={donor_a}"]
                    method = "capture_sector_rotation"
                for path, data in inputs.items():
                    path.write_bytes(data)
                for valid in (True, False):
                    digest = hashlib.sha256(original).hexdigest() if valid else "0"*64
                    self.spec.write_text(json.dumps({"0": digest}))
                    code, reports = self.recover(*args, "--emit-block-base64")
                    self.assertEqual(code, int(not valid), reports)
                    report, = reports
                    if not valid:
                        self.assertNotIn("block_base64", report)
                        continue
                    self.assertEqual(report["selected_copy"], method)
                    self.assertEqual(base64.b64decode(report["block_base64"]), original)
                    self.assertEqual([row["raw"][0] for row in report["rows"]], ["41", "42"])
                    if mode == "damaged_image_tail":
                        self.assertFalse(report["tail_ok"])
                        self.assertTrue(report["incomplete"])
                    elif mode == "rotated_full_fragment":
                        self.assertEqual(report["attempts"][-1]["copy"], "fragment:0")
                    elif mode == "missing_mirror":
                        self.assertIn(dict(copy=1, reason="source_unavailable"), report["attempts"])
                self.assertEqual({path:path.read_bytes() for path in inputs}, inputs)

    def test_relocated_pack(self):
        self.copy.write_bytes(bytes(16384)+self.copy.read_bytes())
        rc, rows = self.recover("--block-pack", str(self.copy))
        self.assertEqual(rc, 0, rows)
        self.assertEqual(rows[0]["attempts"][-1]["pack_offset"], 16384)
        self.assertTrue(rows[0]["rows"])

    def test_verified_binary_output(self):
        import base64
        rc, rows = self.recover("--mirror", str(self.copy), "--emit-block-base64")
        self.assertEqual(rc, 0, rows)
        self.assertEqual(base64.b64decode(rows[0]["block_base64"]), self.copy.read_bytes()[:8192])
        self.assertEqual(self.cli("0","--emit-block-base64")[0], 2)

    def test_mirror(self):
        rc, rows = self.cli("0:2","1","--mirror",str(self.copy),"--block-hashes",
                            str(self.spec),"--summary")
        self.assertEqual(rc,0)
        self.assertEqual([r["selected_copy"] for r in rows[:-1]],[1,0])
        self.assertEqual(rows[-1]["summary"]["fallback"],1)
        self.assertEqual(self.src.read_bytes()[:8192],bytes(8192))

    def test_partial_heap_cli(self):
        import hashlib
        data = page()[:8011]
        self.src.write_bytes(data)
        rc, reports = self.cli("0", "--partial-block", "--strict")
        self.assertEqual(rc, 2)
        report = reports[0]
        self.assertEqual(report["sha256"], hashlib.sha256(data).hexdigest())
        self.assertEqual(report["missing_bytes"],181)
        self.assertEqual([r["raw"] for r in report["rows"]], [["41",None],["42"]])
        self.assertIsNone(report["checksum_ok"])
        self.assertEqual(self.src.read_bytes(),data)

    def test_short_and_alias_cli(self):
        b = page()
        b[8002] = 1
        self.src.write_bytes(b)
        rc, reports = self.cli("0","--short-rows","--strict")
        self.assertEqual(rc,2)
        row = reports[0]["rows"][0]
        self.assertEqual((row["raw"],row["unknown_columns"]),(["41"],1))
        b[118:120] = b[120:122]
        self.src.write_bytes(b)
        rc, reports = self.cli("0","--short-rows","--aliases","--slot","0","--strict")
        self.assertEqual(rc,2)
        row, = reports[0]["rows"]
        self.assertEqual(row["slot_candidates"],[0,1])
        self.assertIsNone(row["slot"])

    def test_lost_successor_cli(self):
        b = page()
        b[118:120] = bytes(2)
        self.src.write_bytes(b)
        rc, reports = self.cli("0","--scan-from","7900","--strict")
        self.assertEqual(rc,2)
        self.assertEqual(reports[0]["rows"][1]["raw"], ["42",None])
        b[8005] = 99
        self.src.write_bytes(b)
        self.assertEqual(len(self.cli("0","--scan-from","7900")[1][0]["rows"]),1)

    def test_retry_unreported_damage(self):
        previous = self.dir/"stale"
        for evidence in (dict(missing_slots=[0]),dict(rejected_slots=[1]),
                         dict(rows=[dict(unknown_columns=1)]),
                         dict(rows=[dict(chain_status="cycle")])):
            previous.write_text(json.dumps(dict(block=1,incomplete=False,**evidence)))
            self.assertEqual(self.cli("--retry",str(previous))[1][0]["block"],1)

    def test_filters(self):
        rc, rows = self.cli("1","--slot","0","--object-id","77")
        self.assertEqual(rows[0]["rows"][0]["raw"][0],"42")
        self.assertEqual(len(rows[0]["rows"]),1)
        self.assertNotEqual(self.cli("1","--object-id","78")[0],0)

    def test_retry(self):
        _, rows = self.cli("0:3","--summary")
        path = self.dir/"previous"
        path.write_text("\n".join(map(json.dumps,rows)))
        rc, retry = self.cli("--retry",str(path))
        self.assertEqual([r["block"] for r in retry],[0,2])
        self.assertEqual(rc,1)

    def test_no_unverified_fallback(self):
        self.assertNotEqual(self.cli("0","--mirror",str(self.copy))[0],0)
        rc, rows = self.cli("0","--block-hashes",str(self.spec))
        self.assertEqual(rc,1)
        self.assertNotIn("rows",rows[0])

    def test_integrity_and_legacy_retry(self):
        b = bytearray(page())
        b[15] = 4
        b[16:18] = b"AB"
        self.src.write_bytes(b)
        rc, rows = self.cli("0","--strict","--summary")
        self.assertEqual(rc,2)
        self.assertEqual(rows[-1]["summary"]["incomplete"],1)
        report = rows[0]
        self.assertTrue(report["incomplete"])
        self.assertEqual(len(report["rows"]),2)
        self.assertEqual(report.pop("review_reasons"),["block_checksum","block_tail"])
        report["incomplete"] = False
        previous = self.dir/"legacy"
        previous.write_text(json.dumps(report))
        self.assertEqual(self.cli("--retry",str(previous))[1][0]["block"],0)

    def test_lob_cli(self):
        import hashlib
        import test_oracle_11g_outrow_lob as f
        key = 0x24d5e3
        b = bytearray(self.src.read_bytes()[8192:])
        b[8006:8031] = bytes([44, 0, 2, 20]) + f._locator(key, f.BLOB_MARK) + bytes([255])
        chunk = f._data_block(key, 0, 0x800002, b"ENDpadding")
        index = f._index_block([(key, 3, [0x800002])])
        self.src.write_bytes(bytes(8192)+b+chunk+index)
        rc, rows = self.cli("1","--lob","--strict","--summary")
        self.assertEqual(rc, 2, rows)
        self.assertIn("lob_tail", rows[0]["review_reasons"])
        self.assertEqual(rows[1]["summary"]["lob_status"], {"indexed": 1})
        lob = next(r["lobs"]["1"] for r in rows[0]["rows"] if r["lobs"])
        self.assertEqual(lob["sha256"], hashlib.sha256(b"END").hexdigest())
        self.src.write_bytes(bytes(8192)+b+bytes(8192)+index)
        rc, rows = self.cli("1","--lob","--strict","--summary")
        self.assertEqual(rc, 2)
        self.assertEqual(rows[1]["summary"]["lob_gaps"], 1)

        self.copy.write_bytes(bytes(16384)+chunk+index)
        self.src.write_bytes(bytes(8192)+b)
        self.spec.write_text(json.dumps({str(i):hashlib.sha256(v).hexdigest()
                                         for i,v in enumerate([b,chunk,index],1)}))
        rc, rows = self.cli("1","--lob","--mirror",str(self.copy),"--block-hashes",str(self.spec))
        self.assertEqual(rc,0)
        self.assertEqual([e["block"] for e in rows[0]["dependent_reads"]],[2,3])
        lob = next(r["lobs"]["1"] for r in rows[0]["rows"] if r["lobs"])
        self.assertEqual(lob["sha256"],hashlib.sha256(b"END").hexdigest())

        self.copy.write_bytes(index+chunk)
        rc, rows = self.cli("1","--lob","--block-pack",str(self.copy),"--block-hashes",str(self.spec))
        self.assertEqual(rc, 0, rows)
        lob = next(r["lobs"]["1"] for r in rows[0]["rows"] if r["lobs"])
        self.assertEqual(lob["sha256"], hashlib.sha256(b"END").hexdigest())

    def test_legacy_lob_retry(self):
        previous = self.dir/"legacy"
        for fields in [dict(lob_scan_issues=[9]), dict(mapped_lob_issues={"3":[9]}),
                       dict(rows=[dict(lobs={"1":dict(status="unresolved")})])]:
            previous.write_text(json.dumps(dict(block=1, incomplete=False, **fields)))
            self.assertEqual(self.cli("--retry",str(previous))[1][0]["block"],1)

    def test_unchecked_is_not_failed(self):
        rc, rows = self.cli("1","--strict")
        self.assertIsNone(rows[0]["checksum_ok"])
        self.assertEqual(rc,0)
        self.assertEqual(rows[0]["review_reasons"],[])

    def test_chain_review(self):
        from core.heap_mine import _review_reasons
        row = dict(chain=[dict(checksum_ok=False, tail_ok=True),dict(tail_ok=False)])
        self.assertEqual(_review_reasons(dict(rows=[row])),["chain_checksum","chain_tail"])


class ReplicaConflictEvidenceTests(unittest.TestCase):
    def test_reports_exact_conflicting_byte_ranges_and_replica_votes(self):
        copies = [(0, b"abcXefYh"), (1, b"abcZefYh"), (2, b"abcXefWh")]
        self.assertEqual(_replica_conflict_ranges(copies), [
            {"start": 3, "end": 4, "votes": [
                {"byte": "58", "sources": [0, 2]},
                {"byte": "5a", "sources": [1]}]},
            {"start": 6, "end": 7, "votes": [
                {"byte": "57", "sources": [2]},
                {"byte": "59", "sources": [0, 1]}]},
        ])

    def test_coalesces_adjacent_identical_conflict_patterns(self):
        self.assertEqual(_replica_conflict_ranges([
            ("a", b"aa"), ("b", b"XX")]), [
            {"start": 0, "end": 2, "votes": [
                {"byte": "58", "sources": ["b"]},
                {"byte": "61", "sources": ["a"]}]}])

    def test_rejects_inconsistent_duplicate_and_non_binary_evidence(self):
        for copies in ([(0, b"ab"), (1, b"a")],
                       [(0, b"ab"), (0, b"xy")],
                       [(0, "ab"), (1, b"xy")]):
            with self.subTest(copies=copies), self.assertRaises(ValueError):
                _replica_conflict_ranges(copies)

    def test_bounds_conflict_summary(self):
        copies = [(0, b"aaaa"), (1, b"bbbb")]
        self.assertEqual(len(_replica_conflict_ranges(copies, max_ranges=1)), 1)
        with self.assertRaisesRegex(ValueError, "range limit"):
            _replica_conflict_ranges(copies, max_ranges=0)

    def test_distinct_adjacent_bytes_and_truncation(self):
        ranges = _replica_conflict_ranges([("a", b"ab"), ("b", b"XY")])
        self.assertEqual([(r["start"], r["end"]) for r in ranges], [(0, 1), (1, 2)])
        self.assertEqual([v["byte"] for v in ranges[1]["votes"]], ["59", "62"])
        files = []
        for raw in (bytes(8192), bytes(range(256))*32):
            stream = tempfile.TemporaryFile()
            self.addCleanup(stream.close)
            stream.write(raw)
            stream.flush()
            files.append(stream)
        attempts = []
        with self.assertRaisesRegex(ValueError, "replica_conflict"):
            _select_block(_Sources(files, 8192), 0, 8192, {"0": "a"*64}, attempts)
        self.assertTrue(attempts[-1]["truncated"])
        self.assertEqual(len(attempts[-1]["ranges"]), 64)
