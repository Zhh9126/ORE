"""Real Oracle 11.2.0.4 out-of-row BASICFILE LOB evidence + structural tests.

Real bytes below come from ora133 (11.2.0.4, ZHS16GBK / AL16UTF16),
tablespace ORE_CAL_LOB_TS, table ORE_CAL_LOB_OUT (data object 87983)::

    create table ORE_CAL_LOB_OUT (id number, cl clob, cb blob)
      lob (cl, cb) store as (disable storage in row chunk 8192);
    -- row 1: rpad('X',5000,'X'), rpad('Y',5000,'Y') as raw
    -- row 2: rpad('Z',3000,'Z'), empty_blob()
    -- commit + checkpoint -> copy ore_cal_lob01.dbf

SQL truth (queried on the live instance) is::

    ID=1 CL_LEN=5000 CL_HEAD=XXXXXXXXXXXX CL_TAIL=XXXXXXXXXXXX
         CB_LEN=5000 CB_HEAD=595959595959595959595959
    ID=2 CL_LEN=3000 CL_HEAD=ZZZZZZZZZZZZ CL_TAIL=ZZZZZZZZZZZZ
         CB_LEN=0

The synthetic blocks in ``_FakeIO`` are NOT evidence - they only lock the
byte layout learned from the real file so a future refactor cannot silently
start trimming padding or reordering chunks.  The real-file check is the
env-gated ``RealOutRowWorkflowTest``.
"""
from __future__ import annotations

import os
import struct
import tempfile
import unittest
from pathlib import Path

from core import rowdata as R
from recovery.outrow_lob import (BLOB_MARK, CLOB_MARK, LobResolver,
                                 is_outrow_locator, parse_locator)
from core.oracle import OracleBlock

CL1 = "005400010208800000020000000100000024d5e3"   # 'X' * 5000
CB1 = "005400010108000000010000000100000024d5e4"   # 0x59 * 5000
CL2 = "005400010208800000020000000100000024d5e5"   # 'Z' * 3000
CB2 = "005400010108000000010000000100000024d5e6"   # empty blob

OUT_DDL = "CREATE TABLE ORE_CAL_LOB_OUT (ID NUMBER, CL CLOB, CB BLOB)"
BS = 8192
CHUNK_BYTES = BS - 56 - 4          # 8132 payload bytes per LOB data block

# A 36+ byte in-row locator from the sibling calibration table, for contrast.
INROW_CLOB = ("00540001020c800000020000000100000024d54d002a0900"
              "00000000001a0000000000010069006e006c0069006e0065"
              "002d0063006c006f0062002d0031")


class _FakeIO:
    """Minimal BlockIO stand-in with explicitly constructed 8K blocks."""

    block_size = BS
    endian = "<"

    def __init__(self, blocks):
        self.blocks = [b""] * 2 + list(blocks)

    def num_blocks(self):
        return len(self.blocks)

    def read_raw(self, n):
        return self.blocks[n] if 0 <= n < len(self.blocks) else b""


def _data_block(lob_id: int, seq: int, rdba: int, payload: bytes) -> bytes:
    d = bytearray(BS)
    d[0] = 0x28
    struct.pack_into("<I", d, 4, rdba)
    d[20:24] = struct.pack("<I", 87984)
    d[30:34] = lob_id.to_bytes(4, "big")
    struct.pack_into("<I", d, 44, seq)
    d[48:52] = struct.pack("<I", 0x02c00088)
    d[56:56 + len(payload)] = payload
    d[-4:] = b"\x02\x28\x80\x3f"
    return bytes(d)


def _index_block(entries) -> bytes:
    """entries: [(lob_id, last_len, [rdba, ...])], 50 bytes each."""
    d = bytearray(BS)
    d[0] = 0x06
    d[20] = 0x02                      # ktbbh.typ = index block
    for i, (lob_id, last_len, rdbas) in enumerate(entries):
        p = 8000 + i * 50 + 40        # offset of the 4-byte BE LOB id
        struct.pack_into(">H", d, p - 31, last_len)
        for j, rdba in enumerate(rdbas):
            d[p - 23 + j * 4:p - 19 + j * 4] = rdba.to_bytes(4, "big")
        d[p:p + 4] = lob_id.to_bytes(4, "big")
    d[-4:] = b"\x01\x06\x82\x3f"
    return bytes(d)


def _padded(data: bytes, clob: bool) -> bytes:
    pad = b"\x00\x20" if clob else b"\x00"
    tail = pad * ((CHUNK_BYTES - len(data)) // len(pad))
    return data + tail


def _locator(lob_id: int, kind: int) -> bytes:
    return bytes.fromhex("0054000102088000000200000001000000"
                         if kind == CLOB_MARK else
                         "0054000101080000000100000001000000")[:16] + \
        lob_id.to_bytes(4, "big")


class RealLocatorShapeTest(unittest.TestCase):
    def test_kind_and_lob_id(self):
        for hx, lid, mark in ((CL1, 0x24d5e3, CLOB_MARK),
                              (CB1, 0x24d5e4, BLOB_MARK),
                              (CL2, 0x24d5e5, CLOB_MARK),
                              (CB2, 0x24d5e6, BLOB_MARK)):
            with self.subTest(hx=hx):
                raw = bytes.fromhex(hx)
                self.assertTrue(is_outrow_locator(raw))
                self.assertEqual((lid, mark), parse_locator(raw))

    def test_inrow_locator_is_not_outrow(self):
        raw = bytes.fromhex(INROW_CLOB)
        self.assertFalse(is_outrow_locator(raw))
        self.assertIsNone(parse_locator(raw))

    def test_truncated_and_flagged_shapes_are_rejected(self):
        raw = bytes.fromhex(CL1)
        self.assertFalse(is_outrow_locator(raw[:19]))
        flagged = bytearray(raw)
        flagged[5] |= 0x04
        self.assertFalse(is_outrow_locator(bytes(flagged)))


class OutRowLayoutTest(unittest.TestCase):
    """Synthetic blocks built from the real 11g layout (not evidence)."""

    def _two_chunks(self):
        lob_id = 0x0024d5e3
        r1, r2 = 0x02c0008c, 0x02c0008d
        first = b"A" * CHUNK_BYTES
        last = b"B" * 100 + b"C" * (CHUNK_BYTES - 100)
        return lob_id, r1, r2, first, last

    def test_index_length_cuts_padding(self):
        lob_id, r1, r2, first, last = self._two_chunks()
        io = _FakeIO([_data_block(lob_id, 0, r1, first),
                      _data_block(lob_id, 1, r2, last),
                      _index_block([(lob_id, 100, [r1, r2])])])
        res = LobResolver(io)
        data = res.resolve(_locator(lob_id, CLOB_MARK), CLOB_MARK)
        self.assertIsNotNone(data, res.last_error)
        self.assertEqual(CHUNK_BYTES + 100, len(data))
        self.assertEqual(b"A" * CHUNK_BYTES + b"B" * 100, data)

    def test_index_and_ordinal_disagreement_falls_back(self):
        lob_id, r1, r2, first, last = self._two_chunks()
        # Index lists r2 first; on-disk ordinals stay 0/1 as on the real file.
        io = _FakeIO([_data_block(lob_id, 0, r1, first),
                      _data_block(lob_id, 1, r2, last),
                      _index_block([(lob_id, 100, [r2, r1])])])
        self.assertIsNone(LobResolver(io).resolve(
            _locator(lob_id, CLOB_MARK), CLOB_MARK))

    def test_missing_chunk_falls_back(self):
        lob_id, r1, r2, first, _last = self._two_chunks()
        io = _FakeIO([_data_block(lob_id, 0, r1, first),
                      _index_block([(lob_id, 100, [r1, r2])])])
        res = LobResolver(io)
        self.assertIsNone(res.resolve(_locator(lob_id, CLOB_MARK)))
        self.assertIn("found 1 blocks", res.last_error)

    def test_non_contiguous_ordinals_fall_back(self):
        lob_id, r1, r2, first, last = self._two_chunks()
        io = _FakeIO([_data_block(lob_id, 3, r1, first),
                      _data_block(lob_id, 4, r2, last),
                      _index_block([(lob_id, 100, [r1, r2])])])
        res = LobResolver(io)
        self.assertIsNone(res.resolve(_locator(lob_id, CLOB_MARK)))
        self.assertIn("contiguous", res.last_error)

    def test_empty_lob(self):
        lob_id = 0x0024d5e6
        io = _FakeIO([_index_block([(lob_id, 0, [])])])
        res = LobResolver(io)
        self.assertEqual(b"", res.resolve(_locator(lob_id, BLOB_MARK),
                                          BLOB_MARK))

    def test_kind_mismatch_is_not_guessed(self):
        lob_id, r1, r2, first, last = self._two_chunks()
        io = _FakeIO([_data_block(lob_id, 0, r1, first),
                      _data_block(lob_id, 1, r2, last),
                      _index_block([(lob_id, 100, [r1, r2])])])
        res = LobResolver(io)
        self.assertIsNone(res.resolve(_locator(lob_id, CLOB_MARK),
                                      BLOB_MARK))

    def test_decode_column_value_keeps_hex_without_evidence(self):
        lob_id = 0x0024d5e3
        io = _FakeIO([_index_block([])])
        raw = _locator(lob_id, CLOB_MARK)
        out = R.decode_column_value(raw, R.TYPE_CLOB, ">", None, 0,
                                    None, lob_resolver=LobResolver(io))
        self.assertEqual("0x" + raw.hex(), out)
        # Without a resolver the 20-byte locator is never interpreted.
        self.assertEqual("0x" + raw.hex(),
                         R.decode_column_value(raw, R.TYPE_CLOB))

    def test_blob_limit_and_bad_utf16(self):
        lob_id = 0x0024d5e4
        rdba = 0x02c0009c
        # 21 bytes: valid BLOB, but an odd length cannot be UTF-16 BE.
        io = _FakeIO([_data_block(lob_id, 0, rdba,
                                  _padded(b"\x59" * 21, False)),
                      _index_block([(lob_id, 21, [rdba])])])
        res = LobResolver(io)
        blob_raw = _locator(lob_id, BLOB_MARK)
        self.assertIn("truncated 2/21 bytes", R.decode_column_value(
            blob_raw, R.TYPE_BLOB, ">", None, 2, None, lob_resolver=res))
        clob_raw = _locator(lob_id, CLOB_MARK)
        self.assertIsNone(R.decode_outrow_lob(clob_raw, R.TYPE_CLOB,
                                              res, 0, "utf-16-be"))
        self.assertEqual("0x" + clob_raw.hex(), R.decode_column_value(
            clob_raw, R.TYPE_CLOB, ">", None, 0, "utf-16-be",
            lob_resolver=res))

    def test_clob_round_trip(self):
        lob_id = 0x0024d5e5
        rdba = 0x02c0008e
        text = "数据恢复" * 3
        payload = text.encode("utf-16-be")
        io = _FakeIO([_data_block(lob_id, 0, rdba, _padded(payload, True)),
                      _index_block([(lob_id, len(payload), [rdba])])])
        out = R.decode_column_value(_locator(lob_id, CLOB_MARK),
                                    R.TYPE_CLOB, ">", None, 0,
                                    "utf-16-be", lob_resolver=LobResolver(io))
        self.assertEqual(text, out)


@unittest.skipUnless(os.environ.get("ORE_ORA11G_OUTROW_DBF"),
                     "set ORE_ORA11G_OUTROW_DBF to the real 11g LOB .dbf")
class RealOutRowWorkflowTest(unittest.TestCase):
    """Full chain: real .dbf -> workflow -> SQL truth for all 4 LOB values."""

    def test_workflow_reassembles_out_of_row_lobs(self):
        from web.api import ApiHandler
        path = os.environ["ORE_ORA11G_OUTROW_DBF"]
        with tempfile.TemporaryDirectory() as d:
            ddl = Path(d) / "lob.sql"
            ddl.write_text(OUT_DDL, encoding="utf-8")
            res = ApiHandler().handle("/api/oracle/workflow", {
                "FILE": [path], "OBJ": ["87983"], "DDL": [str(ddl)],
                "CHARSET": ["ZHS16GBK"], "NCHARSET": ["AL16UTF16"],
                "PREVIEW": ["1"], "PREVIEWLIMIT": ["10"]})
            self.assertTrue(res["ok"], res)
            rows = res["data"]["preview"]
            self.assertEqual(2, len(rows))
            self.assertEqual("1", rows[0]["ID"])
            self.assertEqual("X" * 5000, rows[0]["CL"])
            self.assertEqual("0x" + "59" * 5000, rows[0]["CB"])
            self.assertEqual("2", rows[1]["ID"])
            self.assertEqual("Z" * 3000, rows[1]["CL"])
            self.assertEqual("0x", rows[1]["CB"])


class FragmentTest(unittest.TestCase):
    def setUp(self):
        self.key = 0x24d5e3
        self.raw = _locator(self.key, BLOB_MARK)
        self.index = _index_block([(self.key, 3, [81, 82, 83])])
        self.a = _data_block(self.key, 0, 81, b"A"*CHUNK_BYTES)
        self.c = _data_block(self.key, 2, 83, b"XYZpadding")

    def inspect(self, *blocks):
        return LobResolver(_FakeIO(blocks), forensic=True).fragments(self.raw)

    def test_cross_file(self):
        a, b = 0x800002, 0xc00002
        root = _FakeIO([_data_block(self.key, 0, a, b"A"*CHUNK_BYTES),
                        _index_block([(self.key, 3, [a, b])])])
        peer = _FakeIO([_data_block(self.key, 1, b, b"ENDpadding")])
        evidence = LobResolver(root, forensic=True, files={3: peer}).fragments(self.raw)
        self.assertEqual(evidence["status"], "indexed")
        self.assertEqual(evidence["pieces"][1]["file_id"], 3)
        self.assertEqual(evidence["pieces"][1]["hex"], "454e44")
        import hashlib
        self.assertEqual(evidence["sha256"], hashlib.sha256(b"A"*CHUNK_BYTES+b"END").hexdigest())
        wrong = LobResolver(root, forensic=True, files={4: peer}).fragments(self.raw)
        self.assertEqual(wrong["status"], "partial")

    def test_peer_index(self):
        root = _FakeIO([])
        index = bytearray(_index_block([(self.key, 3, [0xc00002])]))
        struct.pack_into("<I", index, 4, 0xc00003)
        peer = _FakeIO([_data_block(self.key, 0, 0xc00002, b"END"), bytes(index)])
        result = LobResolver(root, forensic=True, files={3: peer}).fragments(self.raw)
        self.assertEqual(result["pieces"][0]["hex"], "454e44")

    def secure_page(self, payload, number=2):
        block = bytearray(BS)
        block[0], block[20], block[76] = 6, 5, 32
        for off in (4, 72):
            struct.pack_into("<I", block, off, 0x800000+number)
        block[84:94] = self.locator[10:20]
        struct.pack_into("<H", block, 124, len(payload))
        block[128:128+len(payload)] = payload
        return block

    locator = bytes.fromhex("00540001010c008000010000000100000000000100124090000c21002acf0100010080000202")

    def mapped(self):
        import hashlib
        import zlib
        def digest(x):
            return hashlib.sha256(x).hexdigest()
        data = b"repeat"*500
        packed = zlib.compress(data)
        blocks = [self.secure_page(packed[:9],2), self.secure_page(packed[9:],3),
                  self.secure_page(b"start",4)]
        blocks[0][100] = 16
        blocks[2][84] ^= 1
        refs = [dict(rdba=0x800002+i, block_sha256=digest(b)) for i,b in enumerate(blocks)]
        nodes = dict(root=dict(children=["raw","branch"]), branch=dict(children=["z","z"]),
                     raw=dict(codec="raw", blocks=refs[2:], sha256=digest(b"start")),
                     z=dict(codec="zlib", blocks=refs[:2], sha256=digest(data)))
        out = b"start"+data*2
        spec = dict(nodes=nodes, root="root", length=len(out), sha256=digest(out))
        resolver = LobResolver(_FakeIO(blocks), forensic=True, secure_maps={digest(self.locator):spec})
        return resolver, spec, out

    def test_shared_multilevel(self):
        resolver, spec, out = self.mapped()
        result = resolver.fragments(self.locator)
        self.assertEqual(result["status"], "mapped_verified")
        self.assertEqual(result["hex"], out.hex())
        self.assertEqual(result["unique_chunks"], 2)
        self.assertEqual([p["offset"] for p in result["trace"]], [0,5,3005])

    def test_secure_recovery_cli_digest_bound_ranges(self):
        import hashlib
        import json
        import subprocess
        import sys
        from test_heap_mine import page

        def digest(data):
            return hashlib.sha256(data).hexdigest()

        payload = b"native payload"
        stored = self.secure_page(payload)
        good = dict(codec="raw", blocks=[dict(rdba=0x800002, block_sha256=digest(stored))],
                    sha256=digest(payload))
        unavailable = dict(codec="raw", blocks=[dict(rdba=0x800004, block_sha256=digest(stored))],
                           sha256=digest(payload))
        cases = {
            "root_leaf_without_length": (
                dict(root=dict(sha256=digest(payload))), payload, {"mine_missing": True},
                "mapped_verified", "mined_sources"),
            "wrong_edge_keeps_sibling": (
                dict(root=dict(children=["good", dict(node="good", length=len(payload),
                                                      sha256=digest(b"wrong"))]), good=good),
                payload * 2, {}, "partial", "subtree_digest_mismatch"),
            "sparse_edge_before_unreadable_extent": (
                dict(root=dict(children=[
                    dict(node="sparse", length=len(payload)+2, sha256=digest(bytes(2)+payload)),
                    dict(node="missing", length=4)]),
                    sparse=dict(children=[dict(node="good", offset=2, length=len(payload))], relative=True),
                    good=good),
                bytes(2) + payload + b"lost", {}, "partial", "edge_sha256"),
            "mapped_leaf_catalog_donor": (
                dict(root=unavailable, donor=good), payload, {}, "mapped_verified", "catalog_alias"),
            "peer_block_from_primary_copy": (
                dict(root=good), payload, {}, "mapped_verified", "source_file"),
        }
        heap = page()
        row = bytes([44, 0, 2, len(self.locator)]) + self.locator + bytes([255])
        heap[8006:8006+len(row)] = row
        image = bytes(heap) + bytes(BS) + stored
        with tempfile.TemporaryDirectory() as tmp:
            db, mapping, peer = (Path(tmp)/name for name in ("sample.dbf", "map.json", "peer.dbf"))
            db.write_bytes(image)
            peer.write_bytes(bytes(3*BS))
            for name, (nodes, logical, flags, status, evidence) in cases.items():
                with self.subTest(name=name):
                    mapping.write_text(json.dumps({digest(self.locator): dict(
                        root="root", nodes=nodes, length=len(logical), sha256=digest(logical), **flags)}))
                    args = [sys.executable, "-m", "core.heap_mine", str(db), "0",
                            "--columns", "2", "--lob", "--secure-map", str(mapping)]
                    if name == "peer_block_from_primary_copy":
                        args.extend(["--chain-file", f"2={peer}"])
                    run = subprocess.run(args, capture_output=True, check=True,
                                         cwd=Path(__file__).resolve().parents[1])
                    reports = [json.loads(line) for line in run.stdout.splitlines()]
                    matching = [lob for report in reports for row in report["rows"]
                                for lob in row.get("lobs", {}).values()]
                    self.assertEqual(len(matching), 1, reports)
                    lob = matching[0]
                    self.assertEqual(lob["status"], status, lob)
                    self.assertIn(evidence, json.dumps(lob))
                    if status == "mapped_verified":
                        self.assertEqual(lob["hex"], logical.hex())
                    else:
                        self.assertNotIn("hex", lob)
                        self.assertEqual(lob["recovered_bytes"], len(payload) +
                                         (2 if name.startswith("sparse") else 0))
            self.assertEqual(db.read_bytes(), image)
            self.assertEqual(peer.read_bytes(), bytes(3*BS))

    def test_securefile_mixed_index_and_peer_recovery_cli(self):
        import hashlib
        import json
        import subprocess
        import sys
        from test_heap_mine import page

        def digest(data):
            return hashlib.sha256(data).hexdigest()

        for mode in ("mixed_implicit_edge", "missing_root_catalog_only", "peer_primary_header",
                     "bounded_bad_subtree", "positioned_missing_child"):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as tmp:
                resolver, spec, expected = self.mapped()
                nodes = spec["nodes"]
                peer_image = bytes(5*BS)
                if mode == "mixed_implicit_edge":
                    nodes["root"]["children"][1] = dict(node="branch", offset=5,
                                                        sha256=digest(expected[5:]))
                elif mode == "missing_root_catalog_only":
                    del nodes["root"]
                    donor = self.secure_page(expected, 5)
                    resolver.io.blocks.append(donor)
                    nodes["donor"] = dict(codec="raw", sha256=digest(expected),
                                          blocks=[dict(rdba=0x800005, block_sha256=digest(donor))])
                elif mode == "peer_primary_header":
                    spec.update(mine_missing=True, mine_repair=True)
                    blocks = [bytearray(b) for b in resolver.io.blocks[2:]]
                    blocks[0][200] ^= 1
                    peer_image = bytes(2*BS)+b"".join(blocks)
                    resolver.io.blocks[2][4:8] = bytes(4)
                elif mode == "bounded_bad_subtree":
                    nodes["root"]["children"][1] = dict(node="branch", offset=5, length=6000,
                                                        sha256=digest(expected[5:]))
                    nodes["branch"]["children"].append("branch")
                else:
                    nodes["root"]["children"] = ["missing", dict(node="branch", offset=5, length=6000)]

                heap = page()
                row = bytes([44, 0, 2, len(self.locator)])+self.locator+b"\xff"
                heap[8006:8006+len(row)] = row
                db, mapping, peer = (Path(tmp)/name for name in ("copy.dbf", "map.json", "peer.dbf"))
                image = bytes(heap)+bytes(BS)+b"".join(resolver.io.blocks[2:])
                db.write_bytes(image)
                peer.write_bytes(peer_image)
                args = [sys.executable, "-m", "core.heap_mine", str(db), "0",
                        "--columns", "2", "--lob", "--secure-map", str(mapping)]
                if mode == "peer_primary_header":
                    args += ["--chain-file", f"2={peer}"]

                def recover():
                    mapping.write_text(json.dumps(resolver.secure_maps))
                    run = subprocess.run(args, capture_output=True, check=True,
                                         cwd=Path(__file__).resolve().parents[1])
                    self.assertEqual(db.read_bytes(), image)
                    self.assertEqual(peer.read_bytes(), peer_image)
                    return json.loads(run.stdout)["rows"][1]["lobs"]["1"]

                lob = recover()
                if mode in ("bounded_bad_subtree", "positioned_missing_child"):
                    self.assertEqual(lob["status"], "partial", lob)
                    self.assertNotIn("hex", lob)
                    problem = next(p for p in lob["pieces"] if "gap" in p)
                    if mode == "bounded_bad_subtree":
                        self.assertEqual(lob["recovered_bytes"], 5)
                        self.assertEqual(lob["chunks"], {"raw": b"start".hex()})
                        self.assertEqual((problem["offset"], problem["length"], problem["gap"]),
                                         (5, 6000, "invalid_index_subtree"))
                    else:
                        self.assertEqual(lob["recovered_bytes"], 6000)
                        self.assertEqual(lob["chunks"], {"z": expected[5:3005].hex()})
                        self.assertEqual((problem["offset"], problem["length"], problem["gap"]),
                                         (0, 5, "missing_index_subtree"))
                    continue
                self.assertEqual(lob["status"], "mapped_verified", lob.get("error"))
                self.assertEqual(bytes.fromhex(lob["hex"]), expected)
                if mode == "peer_primary_header":
                    source = lob["trace"][1]["sources"][0]
                    self.assertEqual(source["source_file"], "primary")
                    self.assertEqual(source["repaired_header_fields"], ["rdba"])
                elif mode == "missing_root_catalog_only":
                    self.assertEqual(lob["trace"][0]["catalog_alias"], "donor")
                spec["sha256"] = digest(b"not the recovered LOB")
                self.assertNotIn("hex", recover())

    def test_index_extents(self):
        import hashlib
        resolver, spec, out = self.mapped()
        edge = dict(node="branch", offset=5, length=6000,
                    sha256=hashlib.sha256(out[5:]).hexdigest())
        spec["nodes"]["root"]["children"][1] = edge
        self.assertEqual(resolver.fragments(self.locator)["hex"],out.hex())
        for field, bad in (("offset",4), ("length",5999), ("sha256","0"*64)):
            old = edge[field]
            edge[field] = bad
            result = resolver.fragments(self.locator)
            self.assertEqual(result["status"], "partial" if field == "sha256" else "unresolved")
            self.assertNotIn("hex", result)
            edge[field] = old
        del spec["nodes"]["branch"]
        result = resolver.fragments(self.locator)
        self.assertEqual(result["chunks"], {"raw":b"start".hex()})
        self.assertEqual(result["pieces"][1]["gap"],"missing_index_subtree")

    def test_sparse_map(self):
        resolver, spec, out = self.mapped()
        spec["nodes"]["raw"]["length"] = 5
        resolver.io.blocks[4][128] ^= 1
        result = resolver.fragments(self.locator)
        self.assertEqual(result["status"], "partial")
        self.assertEqual(result["chunks"], {"z":out[5:3005].hex()})
        self.assertEqual([p["offset"] for p in result["pieces"]], [0,5,3005])
        self.assertNotIn("hex",result)
        self.assertEqual(result["recovered_bytes"],6000)

    def test_length_conflict(self):
        resolver, spec, _ = self.mapped()
        spec["nodes"]["raw"]["length"] = 6
        result = resolver.fragments(self.locator)
        self.assertEqual(result["status"], "unresolved")
        self.assertNotIn("chunks", result)

    def test_replica(self):
        import hashlib
        resolver, spec, out = self.mapped()
        alt = self.secure_page(b"start",5)
        resolver.io.blocks.append(alt)
        spec["nodes"]["raw"]["replicas"] = [[dict(rdba=0x800005,
            block_sha256=hashlib.sha256(alt).hexdigest())]]
        resolver.io.blocks[4][128] ^= 1
        result = resolver.fragments(self.locator)
        self.assertEqual(result["hex"],out.hex())
        self.assertEqual(result["trace"][0]["selected_copy"],1)
        self.assertFalse(result["trace"][0]["tail_ok"])

    def test_positioned_map(self):
        resolver, spec, out = self.mapped()
        children = [dict(node="branch", offset=5, length=6000),
                    dict(node="raw", offset=0, length=5)]
        spec["nodes"]["root"]["children"] = children
        self.assertEqual(resolver.fragments(self.locator)["hex"], out.hex())
        resolver.io.blocks[4][128] ^= 1
        self.assertEqual(resolver.fragments(self.locator)["recovered_bytes"], 6000)
        children.pop()
        result = resolver.fragments(self.locator)
        self.assertEqual(result["pieces"][0]["gap"], "unmapped_index_range")
        self.assertEqual(result["recovered_bytes"], 6000)
        self.assertNotIn("hex", result)

    def test_extent_copy(self):
        import hashlib
        resolver, spec, out = self.mapped()
        first = spec["nodes"]["z"]["blocks"][0]
        alt = self.secure_page(bytes(resolver.io.blocks[2][128:137]), 5)
        resolver.io.blocks.append(alt)
        first["copies"] = [dict(rdba=0x800005, block_sha256=hashlib.sha256(alt).hexdigest())]
        resolver.io.blocks[2][128] ^= 1
        result = resolver.fragments(self.locator)
        self.assertEqual(result["hex"], out.hex())
        self.assertEqual([s["extent_copy"] for s in result["trace"][1]["sources"]], [1,0])

    def test_packed_gzip(self):
        import hashlib, gzip
        resolver, spec, out = self.mapped()
        data = gzip.compress(out[5:3005])
        block = self.secure_page(b"start"+data+b"extra", 4)
        resolver.io.blocks[4] = block
        ref = dict(rdba=0x800004, block_sha256=hashlib.sha256(block).hexdigest())
        spec["nodes"]["raw"]["blocks"] = [dict(ref, payload_length=5)]
        piece = dict(ref, payload_offset=5, payload_length=len(data))
        spec["nodes"]["z"].update(codec="gzip", blocks=[piece])
        self.assertEqual(resolver.fragments(self.locator)["hex"], out.hex())
        for size in (len(data)-1, len(data)+1, 8192):
            piece["payload_length"] = size
            self.assertEqual(resolver.fragments(self.locator)["status"], "unresolved")

    def test_index_ranges_cli(self):
        import hashlib, json, subprocess, sys, tempfile, zlib
        from pathlib import Path
        from test_heap_mine import page
        def digest(data):
            return hashlib.sha256(data).hexdigest()
        for mode in ("relative", "repeat", "tail", "members", "slice",
                     "order", "retry", "digest", "deflate", "dictionary"):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as d:
                resolver, spec, out = self.mapped()
                nodes = spec["nodes"]
                if mode == "order":
                    refs = nodes["z"]["blocks"]
                    refs[0]["packed_offset"], refs[1]["packed_offset"] = 0, 9
                    refs.reverse()
                elif mode == "retry":
                    first = nodes["z"]["blocks"][0]
                    first["copies"] = [first.copy()]
                    first.update(nodes["raw"]["blocks"][0])
                elif mode == "digest":
                    nodes["branch"]["children"] = [
                        dict(node="lost", length=3000, sha256=nodes["z"]["sha256"]), "z"]
                elif mode == "relative":
                    nodes["branch"] = dict(relative=True, children=[
                        dict(node="z", offset=i, length=3000) for i in (3000,0)])
                elif mode == "repeat":
                    nodes["branch"]["children"] = [dict(node="z", repeat=2, length=3000)]
                elif mode == "tail":
                    nodes["root"]["children"] = [dict(node="raw", offset=0, length=5)]
                else:
                    data = out[5:3005]
                    if mode in ("deflate", "dictionary"):
                        if mode == "deflate":
                            nodes["z"]["codec"] = "deflate"
                            encoder = zlib.compressobj(wbits=-15)
                        else:
                            nodes["z"]["dictionary_hex"] = b"repeat".hex()
                            encoder = zlib.compressobj(zdict=b"repeat")
                        packed = encoder.compress(data) + encoder.flush()
                    elif mode == "members":
                        packed = zlib.compress(data[:123])+zlib.compress(data[123:])
                        nodes["z"]["members"] = 2
                    else:
                        packed = zlib.compress(b"abc"+data+b"xyz")
                        nodes["z"].update(decoded_offset=3, decoded_length=3000)
                    b = self.secure_page(packed,2)
                    resolver.io.blocks[2] = b
                    nodes["z"]["blocks"] = [dict(rdba=0x800002, block_sha256=digest(b))]
                block = page()
                row = bytes([44,0,2,len(self.locator)])+self.locator+b"\xff"
                block[8006:8006+len(row)] = row
                db, mapping = Path(d)/"test.dbf", Path(d)/"map.json"
                image = bytes(block)+bytes(8192)+b"".join(resolver.io.blocks[2:])
                db.write_bytes(image)
                mapping.write_text(json.dumps(resolver.secure_maps))
                run = subprocess.run([sys.executable,"-m","core.heap_mine",str(db),"0",
                    "--columns","2","--lob","--secure-map",str(mapping),"--summary"],
                    capture_output=True,cwd=Path(__file__).resolve().parents[1])
                self.assertEqual(run.returncode,0,run.stderr)
                report = json.loads(run.stdout.splitlines()[0])
                lob = report["rows"][1]["lobs"]["1"]
                self.assertEqual(db.read_bytes(),image)
                if mode == "tail":
                    self.assertEqual(lob["status"],"partial")
                    self.assertEqual(lob["chunks"],{"raw":out[:5].hex()})
                    self.assertEqual(lob["pieces"][-1]["length"],6000)
                    self.assertNotIn("hex",lob)
                else:
                    self.assertEqual(lob["status"],"mapped_verified")
                    self.assertEqual(lob["hex"],out.hex())
                    self.assertEqual([p["offset"] for p in lob["trace"]],[0,5,3005])

    def test_secure_map_recovery_cli(self):
        import gzip
        import hashlib
        import json
        import subprocess
        import sys
        import zlib
        from test_heap_mine import page

        def digest(data):
            return hashlib.sha256(data).hexdigest()

        for mode in ("zero", "overlap", "alternate_encoding", "deduplicated_alias", "tail_gap"):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as directory:
                resolver, spec, expected = self.mapped()
                nodes = spec["nodes"]
                data = expected[5:3005]

                def put(number, payload):
                    block = self.secure_page(payload, number)
                    if number == len(resolver.io.blocks):
                        resolver.io.blocks.append(block)
                    else:
                        resolver.io.blocks[number] = block
                    return dict(rdba=0x800000+number, block_sha256=digest(block))

                if mode == "zero":
                    expected = bytes(5)+expected[5:]
                    nodes["raw"] = dict(zero=True, length=5, sha256=digest(bytes(5)))
                    spec["sha256"] = digest(expected)
                elif mode == "overlap":
                    packed = zlib.compress(data)
                    nodes["z"].update(packed_overlap=True, blocks=[
                        dict(put(2, packed[:12]), packed_offset=0),
                        dict(put(3, packed[7:]), packed_offset=7),
                    ])
                elif mode == "alternate_encoding":
                    nodes["z"]["replicas"] = [dict(codec="gzip", blocks=[put(5, gzip.compress(data))])]
                    resolver.io.blocks[2][128] ^= 1
                elif mode == "deduplicated_alias":
                    nodes["bad_alias"] = dict(nodes.pop("z"), blocks=nodes["raw"]["blocks"])
                    nodes["good_alias"] = dict(codec="zlib", sha256=digest(data),
                                               blocks=[put(5, zlib.compress(data))])
                    nodes["branch"]["children"] = [dict(node="lost", length=3000,
                                                        sha256=digest(data))]*2
                else:
                    nodes["root"]["children"] = [
                        "raw", dict(node="branch", length=6000, sha256=digest(expected[5:]))]
                    nodes["branch"]["children"] = ["good", "bad"]
                    nodes["good"] = nodes.pop("z")
                    nodes["bad"] = dict(nodes["good"], blocks=nodes["raw"]["blocks"],
                                        sha256=digest(b"different unavailable chunk"))

                heap = page()
                row = bytes([44,0,2,len(self.locator)])+self.locator+b"\xff"
                heap[8006:8006+len(row)] = row
                db, mapping = Path(directory)/"copy.dbf", Path(directory)/"map.json"

                def recover():
                    image = bytes(heap)+bytes(BS)+b"".join(resolver.io.blocks[2:])
                    db.write_bytes(image)
                    mapping.write_text(json.dumps(resolver.secure_maps))
                    run = subprocess.run([sys.executable, "-m", "core.heap_mine", str(db), "0",
                        "--columns", "2", "--lob", "--secure-map", str(mapping), "--summary"],
                        capture_output=True, cwd=Path(__file__).resolve().parents[1])
                    self.assertEqual(run.returncode, 0, run.stderr)
                    self.assertEqual(db.read_bytes(), image)
                    return json.loads(run.stdout.splitlines()[0])["rows"][1]["lobs"]["1"]

                lob = recover()
                if mode == "tail_gap":
                    self.assertEqual(lob["status"], "partial")
                    self.assertEqual(lob["chunks"], {"raw": b"start".hex(), "good": data.hex()})
                    self.assertEqual(lob["recovered_bytes"], 3005)
                    self.assertEqual(lob["pieces"][-1]["offset"], 3005)
                    self.assertEqual(lob["pieces"][-1]["length"], 3000)
                    self.assertNotIn("hex", lob)
                    continue
                self.assertEqual(lob["status"], "mapped_verified")
                self.assertEqual(bytes.fromhex(lob["hex"]), expected)
                if mode == "zero":
                    self.assertTrue(lob["trace"][0]["zero"])
                    nodes["raw"]["sha256"] = digest(b"wrong")
                elif mode == "overlap":
                    packed = bytearray(packed)
                    packed[7] ^= 1
                    nodes["z"]["blocks"][1] = dict(put(3, packed[7:]), packed_offset=7)
                elif mode == "alternate_encoding":
                    self.assertEqual(lob["trace"][1]["selected_copy"], 1)
                    nodes["z"]["replicas"][0]["codec"] = "raw"
                else:
                    self.assertEqual([piece["substitute_for"] for piece in lob["trace"][1:]],
                                     ["lost", "lost"])
                    resolver.io.blocks[5][128] ^= 1
                rejected = recover()
                self.assertIn(rejected["status"], ("unresolved", "partial"))
                self.assertNotIn("hex", rejected)

    def test_verified_securefile_donors_cli(self):
        import gzip
        import hashlib
        import json
        import subprocess
        import sys
        import zlib
        from test_heap_mine import page

        def digest(value):
            return hashlib.sha256(value).hexdigest()

        for mode in ("xor", "stripe", "replica_rank", "replica_only", "subtree"):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as tmp:
                resolver, spec, expected = self.mapped()
                nodes = spec["nodes"]
                leaf = nodes["z"]
                value = expected[5:3005]

                def add(payload):
                    number = len(resolver.io.blocks)
                    block = self.secure_page(payload, number)
                    resolver.io.blocks.append(block)
                    return dict(rdba=0x800000+number, block_sha256=digest(block))

                if mode == "xor":
                    packed = zlib.compress(value)
                    mask = b"\x5a"*len(packed)
                    leaf.update(packed_mode="xor", blocks=[
                        add(mask), add(bytes(a^b for a,b in zip(packed, mask)))])
                elif mode == "stripe":
                    stripes = [value[i:i+3] for i in range(0, len(value), 3)]
                    leaf.update(codec="raw", packed_mode="stripe", stripe_bytes=3,
                                blocks=[add(b"".join(stripes[i::2])) for i in range(2)])
                elif mode == "replica_rank":
                    pieces = [value[i:i+600] for i in range(0, len(value), 600)]
                    leaf.update(codec="raw", blocks=[dict(add(b"X"*len(part)), copies=[add(part)])
                                                     for part in pieces])
                elif mode == "replica_only":
                    leaf.pop("blocks")
                    leaf["replicas"] = [dict(codec="gzip", blocks=[add(gzip.compress(value))])]
                else:
                    spec["mine_missing"] = True
                    nodes["root"]["children"][1] = dict(node="branch", length=6000,
                                                       sha256=digest(expected[5:]))
                    nodes["branch"]["children"] = [dict(node="lost", length=3000), "z"]
                    add(expected[5:])

                heap = page()
                raw = bytes([44, 0, 2, len(self.locator)])+self.locator+b"\xff"
                heap[8006:8006+len(raw)] = raw
                db, mapping = Path(tmp)/"copy.dbf", Path(tmp)/"map.json"
                image = bytes(heap)+bytes(BS)+b"".join(resolver.io.blocks[2:])
                db.write_bytes(image)

                def recover():
                    mapping.write_text(json.dumps(resolver.secure_maps))
                    run = subprocess.run([sys.executable, "-m", "core.heap_mine", str(db), "0",
                        "--columns", "2", "--lob", "--secure-map", str(mapping)],
                        capture_output=True, cwd=Path(__file__).resolve().parents[1])
                    self.assertEqual(run.returncode, 0, run.stderr)
                    self.assertEqual(db.read_bytes(), image)
                    return json.loads(run.stdout)["rows"][1]["lobs"]["1"]

                result = recover()
                self.assertEqual(result["status"], "mapped_verified", result.get("error"))
                self.assertEqual(bytes.fromhex(result["hex"]), expected)
                if mode == "replica_rank":
                    self.assertEqual([entry["extent_copy"] for entry in result["trace"][1]["sources"]],
                                     [1]*5)
                elif mode == "replica_only":
                    self.assertEqual(result["trace"][1]["selected_copy"], 1)
                elif mode == "subtree":
                    self.assertTrue(result["trace"][1]["mined_subtree"])
                    nodes["root"]["children"][1]["sha256"] = "0"*64
                    result = recover()
                    self.assertEqual(result["status"], "partial")
                    self.assertEqual(result["recovered_bytes"], 3005)
                    self.assertNotIn("hex", result)
                    continue
                if mode in ("xor", "stripe"):
                    compatible = leaf["blocks"][1]
                    leaf["blocks"][1] = add(b"odd")
                    image = bytes(heap)+bytes(BS)+b"".join(resolver.io.blocks[2:])
                    db.write_bytes(image)
                    self.assertNotIn("hex", recover())
                    leaf["blocks"][1] = compatible
                spec["sha256"] = "0"*64
                self.assertNotIn("hex", recover())

    def test_securefile_damaged_catalog_cli(self):
        import hashlib
        import json
        import subprocess
        import sys
        from test_heap_mine import page

        def digest(data):
            return hashlib.sha256(data).hexdigest()

        for mode in ("root_missing", "extent_missing", "stale_branch",
                     "damaged_leaf_alias", "range_length_missing"):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as tmp:
                resolver, spec, expected = self.mapped()
                spec["mine_missing"] = True
                nodes = spec["nodes"]
                value = expected[5:3005]
                payload = {
                    "root_missing": expected, "extent_missing": value,
                    "stale_branch": expected[5:], "damaged_leaf_alias": value,
                    "range_length_missing": value,
                }[mode]
                donor = self.secure_page(payload, 5)
                if mode == "damaged_leaf_alias":
                    # Only the authenticated catalog can locate this copy.
                    donor[84] ^= 1
                resolver.io.blocks.append(donor)
                if mode == "root_missing":
                    del nodes["root"]
                elif mode == "extent_missing":
                    nodes["z"].pop("blocks")
                    nodes["z"]["length"] = 3000
                elif mode == "stale_branch":
                    old = self.secure_page(b"x"*6000, 6)
                    resolver.io.blocks.append(old)
                    nodes["stale"] = dict(codec="raw", sha256=digest(b"x"*6000), blocks=[
                        dict(rdba=0x800006, block_sha256=digest(old))])
                    nodes["branch"]["children"] = ["stale"]
                    nodes["root"]["children"][1] = dict(
                        node="branch", length=6000, sha256=digest(payload))
                elif mode == "damaged_leaf_alias":
                    nodes["alias"] = dict(codec="raw", sha256=digest(value), length=3000, blocks=[
                        dict(rdba=0x800005, block_sha256=digest(donor))])
                    resolver.io.blocks[2][128] ^= 1
                    nodes["z"]["length"] = 3000
                else:
                    nodes["root"]["children"] = [dict(node="raw", offset=0, length=5),
                        dict(node="missing", offset=5, sha256=digest(value)),
                        dict(node="z", offset=3005, length=3000)]

                heap = page()
                row = bytes([44,0,2,len(self.locator)])+self.locator+b"\xff"
                heap[8006:8006+len(row)] = row
                db, mapping = Path(tmp)/"copy.dbf", Path(tmp)/"map.json"
                image = bytes(heap)+bytes(BS)+b"".join(resolver.io.blocks[2:])
                db.write_bytes(image)

                def recover():
                    mapping.write_text(json.dumps(resolver.secure_maps))
                    run = subprocess.run([sys.executable,"-m","core.heap_mine",str(db),"0",
                        "--columns","2","--lob","--secure-map",str(mapping)],
                        capture_output=True,cwd=Path(__file__).resolve().parents[1])
                    self.assertEqual(run.returncode,0,run.stderr)
                    self.assertEqual(db.read_bytes(),image)
                    return json.loads(run.stdout)["rows"][1]["lobs"]["1"]

                result = recover()
                self.assertEqual(result["status"], "mapped_verified", result.get("error"))
                self.assertEqual(bytes.fromhex(result["hex"]), expected)
                piece = result["trace"][0 if mode == "root_missing" else 1]
                if mode in ("root_missing", "stale_branch"):
                    self.assertTrue(piece["mined_subtree"])
                elif mode == "damaged_leaf_alias":
                    self.assertEqual(piece["catalog_alias"], "alias")
                elif mode == "range_length_missing":
                    self.assertEqual(piece["substitute_for"], "missing")
                    self.assertEqual((piece["offset"], piece["length"]), (5, 3000))
                else:
                    self.assertEqual(piece["length"], 3000)
                    self.assertTrue(piece["mined_sources"])
                if mode == "stale_branch":
                    edge = nodes["root"]["children"][1]
                    edge["sha256"] = digest(b"irrelevant")
                    self.assertNotIn("hex", recover())
                    edge["sha256"] = digest(payload)
                spec["sha256"] = "0"*64
                self.assertNotIn("hex", recover())

    def test_securefile_index_damage_isolation_cli(self):
        import hashlib
        import json
        import subprocess
        import sys
        from test_heap_mine import page

        def digest(data):
            return hashlib.sha256(data).hexdigest()

        for mode in ("missing_root_alias", "damaged_primary_codec", "mixed_sparse_index",
                     "cyclic_subtree_donor", "stale_subtree_isolation"):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as tmp:
                resolver, spec, expected = self.mapped()
                nodes = spec["nodes"]
                value = expected[5:]
                if mode == "missing_root_alias":
                    spec["mine_missing"] = True
                    del nodes["root"]
                    payload = expected
                elif mode == "damaged_primary_codec":
                    nodes["z"]["replicas"] = [dict(codec=nodes["z"].pop("codec"),
                                                   blocks=nodes["z"]["blocks"])]
                elif mode == "mixed_sparse_index":
                    expected = expected[:5]+bytes(4)+value
                    spec.update(length=len(expected), sha256=digest(expected))
                    nodes["raw"]["length"] = 5
                    nodes["root"]["children"][1] = dict(node="branch", offset=9, length=6000)
                elif mode == "cyclic_subtree_donor":
                    spec["mine_missing"] = True
                    nodes["branch"]["children"] = ["z", "branch"]
                    nodes["root"]["children"][1] = dict(node="branch", length=6000, sha256=digest(value))
                    payload = value
                else:
                    spec["mine_missing"] = True
                    nodes["root"]["children"] = ["raw", dict(node="z", length=3000,
                        sha256=digest(b"x"*3000)), "z"]

                if mode in ("missing_root_alias", "cyclic_subtree_donor"):
                    block = self.secure_page(payload, 5)
                    # This catalog copy is absent from locator-based mining.
                    block[84] ^= 1
                    resolver.io.blocks.append(block)
                    nodes["donor"] = dict(codec="raw", length=len(payload), sha256=digest(payload),
                        blocks=[dict(rdba=0x800005, block_sha256=digest(block))])

                heap = page()
                row = bytes([44,0,2,len(self.locator)])+self.locator+b"\xff"
                heap[8006:8006+len(row)] = row
                db, mapping = Path(tmp)/"copy.dbf", Path(tmp)/"map.json"
                image = bytes(heap)+bytes(BS)+b"".join(resolver.io.blocks[2:])
                db.write_bytes(image)
                mapping.write_text(json.dumps(resolver.secure_maps))
                run = subprocess.run([sys.executable,"-m","core.heap_mine",str(db),"0",
                    "--columns","2","--lob","--secure-map",str(mapping)],
                    capture_output=True,cwd=Path(__file__).resolve().parents[1])
                self.assertEqual(run.returncode, 0, run.stderr)
                lob = json.loads(run.stdout)["rows"][1]["lobs"]["1"]
                self.assertEqual(db.read_bytes(), image)
                if mode == "stale_subtree_isolation":
                    self.assertEqual(lob["status"], "partial")
                    self.assertNotIn("hex", lob)
                    self.assertEqual(lob["recovered_bytes"], 3005)
                    self.assertEqual([(p["offset"], p["length"], p.get("gap")) for p in lob["pieces"]],
                                     [(0, 5, None), (5, 3000, "subtree_digest_mismatch"), (3005, 3000, None)])
                    continue
                self.assertEqual(lob["status"], "mapped_verified", lob.get("error"))
                self.assertEqual(bytes.fromhex(lob["hex"]), expected)
                if mode == "missing_root_alias":
                    self.assertEqual(lob["trace"][0]["catalog_alias"], "donor")
                elif mode == "damaged_primary_codec":
                    self.assertEqual(lob["trace"][1]["selected_copy"], 1)
                elif mode == "mixed_sparse_index":
                    self.assertEqual(lob["trace"][1]["verified_by"], "whole_lob_sha256")
                else:
                    self.assertEqual(lob["trace"][1]["catalog_alias"], "donor")

    def test_securefile_catalog_and_capture_recovery_cli(self):
        import hashlib
        import json
        import subprocess
        import sys
        from test_heap_mine import page

        def digest(data):
            return hashlib.sha256(data).hexdigest()

        cases = ("missing_length", "zero_gap", "stale_subtree_alias",
                 "two_bad_primaries", "displaced_cross_file")
        for case in cases:
            with self.subTest(case=case), tempfile.TemporaryDirectory() as tmp:
                resolver, spec, expected = self.mapped()
                blocks = resolver.io.blocks
                nodes = spec["nodes"]
                value = expected[5:3005]

                def append(payload):
                    number = len(blocks)
                    block = self.secure_page(payload, number)
                    blocks.append(block)
                    return dict(rdba=0x800000+number, block_sha256=digest(block))

                if case == "missing_length":
                    spec["mine_missing"] = True
                    nodes["raw"].pop("blocks")
                    append(b"start")
                    nodes["root"]["children"][1] = dict(node="branch", offset=5, length=6000)
                elif case == "zero_gap":
                    expected = bytes(5)+expected[5:]
                    spec["sha256"] = digest(expected)
                    nodes["root"]["children"] = [dict(node="branch", offset=5, length=6000)]
                elif case == "stale_subtree_alias":
                    nodes["old"] = dict(codec="raw", blocks=[append(b"x"*6000)], sha256=digest(b"x"*6000))
                    nodes["branch"]["children"] = ["old"]
                    nodes["catalog_copy"] = dict(codec="raw", blocks=[append(expected[5:])],
                                                sha256=digest(expected[5:]))
                    nodes["root"]["children"][1] = dict(node="branch", length=6000,
                                                       sha256=digest(expected[5:]))
                elif case == "two_bad_primaries":
                    extents = []
                    for index in range(6):
                        part = value[index*500:(index+1)*500]
                        stale = b"x"*len(part)
                        primary, alternate = (stale, part) if index < 2 else (part, stale)
                        extents.append(dict(append(primary), copies=[append(alternate)]))
                    nodes["z"].update(codec="raw", blocks=extents)
                else:
                    spec.update(mine_missing=True, mine_repair=True)
                    moved = bytes(blocks[2])
                    blocks[2] = bytes(BS)
                    nodes["z"]["blocks"][0].update(physical_file=3, physical_block=3)

                root = Path(tmp)
                heap = page()
                row = bytes([44, 0, 2, len(self.locator)])+self.locator+b"\xff"
                heap[8006:8006+len(row)] = row
                db, mapping = root/"copy.dbf", root/"map.json"
                db.write_bytes(bytes(heap)+bytes(BS)+b"".join(blocks[2:]))
                sources = {db: db.read_bytes()}
                cmd = [sys.executable, "-m", "core.heap_mine", str(db), "0",
                       "--columns", "2", "--lob", "--secure-map", str(mapping)]
                if case == "displaced_cross_file":
                    peer = root/"spill.dbf"
                    peer.write_bytes(bytes(3*BS)+moved)
                    sources[peer] = peer.read_bytes()
                    cmd += ["--chain-file", f"3={peer}"]

                def recover():
                    mapping.write_text(json.dumps(resolver.secure_maps))
                    run = subprocess.run(cmd, capture_output=True,
                                         cwd=Path(__file__).resolve().parents[1])
                    self.assertEqual(run.returncode, 0, run.stderr)
                    for source, initial in sources.items():
                        self.assertEqual(source.read_bytes(), initial)
                    return json.loads(run.stdout)["rows"][1]["lobs"]["1"]

                result = recover()
                self.assertEqual(result["status"], "mapped_verified", result.get("error"))
                self.assertEqual(bytes.fromhex(result["hex"]), expected)
                trace = result["trace"]
                if case == "missing_length":
                    self.assertEqual(trace[0]["length"], 5)
                    self.assertTrue(trace[0]["mined_sources"])
                elif case == "zero_gap":
                    self.assertEqual(trace[0]["verified_by"], "whole_lob_sha256")
                    nodes["root"]["children"] = [dict(node="nested", offset=0, length=len(expected),
                                                      sha256="0"*64)]
                    nodes["nested"] = dict(children=[dict(node="branch", offset=5, length=6000)])
                    self.assertNotIn("hex", recover())
                elif case == "stale_subtree_alias":
                    self.assertTrue(trace[1]["catalog_subtree"])
                    self.assertEqual(trace[1]["catalog_alias"], "catalog_copy")
                elif case == "two_bad_primaries":
                    self.assertEqual([src["extent_copy"] for src in trace[1]["sources"]],
                                     [1, 1, 0, 0, 0, 0])
                else:
                    self.assertEqual(trace[1]["sources"][0]["physical_file"], 3)
                    self.assertEqual(trace[1]["sources"][0]["rdba"], 0x800002)
                    nodes["z"]["blocks"][0]["physical_file"] = 4
                    self.assertNotIn("hex", recover())
                spec["sha256"] = "0"*64
                self.assertNotIn("hex", recover())

    def test_securefile_extent_headers_and_displaced_blocks_cli(self):
        import json
        import subprocess
        import sys
        from test_heap_mine import page

        cases = (
            ("rdba", ((4, bytes(4)),)),
            ("mirrored_rdba", ((72, bytes(4)),)),
            ("chunk_signature", ((0, b"\x00"), (20, b"\x00"), (76, bytes(2)))),
            ("high_water_mark", ((124, b"\x01\x00"),)),
            ("physical_block", ()),
            ("combined", ((4, bytes(4)), (72, bytes(4)), (124, bytes(2)))),
        )
        for name, patches in cases:
            with self.subTest(case=name), tempfile.TemporaryDirectory() as tmp:
                resolver, spec, expected = self.mapped()
                spec.update(mine_missing=True, mine_repair=True)
                ref = spec["nodes"]["z"]["blocks"][0]
                original_digest = ref["block_sha256"]
                blocks = resolver.io.blocks[2:]
                damaged = blocks[0]
                for offset, replacement in patches:
                    damaged[offset:offset+len(replacement)] = replacement
                if name == "physical_block":
                    blocks[0] = bytes(BS)
                    blocks.append(damaged)
                    ref["physical_block"] = 5
                heap = page()
                row = bytes([44, 0, 2, len(self.locator)])+self.locator+b"\xff"
                heap[8006:8006+len(row)] = row
                db, mapping = Path(tmp)/"copy.dbf", Path(tmp)/"map.json"

                def recover():
                    image = bytes(heap)+bytes(BS)+b"".join(blocks)
                    db.write_bytes(image)
                    mapping.write_text(json.dumps(resolver.secure_maps))
                    run = subprocess.run([sys.executable, "-m", "core.heap_mine", str(db), "0",
                        "--columns", "2", "--lob", "--secure-map", str(mapping)],
                        capture_output=True, cwd=Path(__file__).resolve().parents[1])
                    self.assertEqual(run.returncode, 0, run.stderr)
                    self.assertEqual(db.read_bytes(), image)
                    return json.loads(run.stdout)["rows"][1]["lobs"]["1"]

                result = recover()
                self.assertEqual(result["status"], "mapped_verified", result.get("error"))
                self.assertEqual(bytes.fromhex(result["hex"]), expected)
                source = result["trace"][1]["sources"][0]
                self.assertEqual(source["rdba"], 0x800002)
                if name == "physical_block":
                    self.assertEqual(source["physical_block"], 5)
                elif name == "combined":
                    self.assertEqual(set(source["repaired_header_fields"]),
                                     {"rdba", "mirrored_rdba", "high_water_mark"})
                else:
                    self.assertIn(name, source["repaired_header_fields"])
                ref["block_sha256"] = "0"*64
                self.assertNotIn("hex", recover())
                # Even a valid header repair cannot authenticate damaged payload.
                damaged[128] ^= 1
                ref["block_sha256"] = original_digest
                self.assertNotIn("hex", recover())

    def test_reject_inconsistent_packed_evidence(self):
        for mode in ("overlap", "dictionary", "digest"):
            resolver, spec, _ = self.mapped()
            node = spec["nodes"]["z"]
            if mode == "overlap":
                for ref in node["blocks"]:
                    ref["packed_offset"] = 0
            elif mode == "dictionary":
                import zlib, hashlib
                enc = zlib.compressobj(zdict=b"repeat")
                block = self.secure_page(enc.compress(b"repeat"*500)+enc.flush(), 2)
                resolver.io.blocks[2] = block
                node.update(dictionary_hex="00", blocks=[
                    dict(rdba=0x800002, block_sha256=hashlib.sha256(block).hexdigest())])
            else:
                spec["nodes"]["branch"]["children"] = [
                    dict(node="missing", length=3000, sha256="0"*64), "z"]
            result = resolver.fragments(self.locator)
            self.assertNotEqual(result["status"], "mapped_verified")
            self.assertNotIn("hex", result)

    def test_index_range_limits(self):
        for bad in (dict(members=2), dict(members=True), dict(decoded_offset=-1, decoded_length=3000),
                    dict(decoded_length=3001)):
            resolver, spec, _ = self.mapped()
            spec["nodes"]["z"].update(bad)
            result = resolver.fragments(self.locator)
            self.assertEqual(result["status"], "unresolved")
            self.assertNotIn("hex", result)
        for count in (0, True, 4097):
            resolver, spec, _ = self.mapped()
            spec["nodes"]["branch"]["children"] = [dict(node="z", repeat=count, length=3000)]
            self.assertEqual(resolver.fragments(self.locator)["status"], "unresolved")

    def test_sparse_cli(self):
        import json, tempfile, subprocess, sys
        from pathlib import Path
        from test_heap_mine import page
        resolver, spec, out = self.mapped()
        spec["nodes"]["root"]["children"][1] = dict(node="branch", offset=5, length=6000)
        spec["nodes"]["root"]["children"][0] = dict(node="raw", offset=0, length=5)
        spec["nodes"]["root"]["children"].reverse()
        spec["nodes"]["branch"]["children"] = [
            dict(node="z", offset=3005, length=3000), dict(node="z", offset=5, length=3000)]
        resolver.io.blocks[2][128] ^= 1
        block = page()
        data = bytes([44,0,2,len(self.locator)]) + self.locator + bytes([255])
        block[8006:8006+len(data)] = data
        with tempfile.TemporaryDirectory() as d:
            db = Path(d)/"test.dbf"
            mapping = Path(d)/"map.json"
            image = bytes(block)+bytes(8192)+b"".join(resolver.io.blocks[2:])
            db.write_bytes(image)
            mapping.write_text(json.dumps(resolver.secure_maps))
            run = subprocess.run([sys.executable,"-m","core.heap_mine",str(db),"0",
                "--columns","2","--lob","--secure-map",str(mapping),"--strict","--summary"],
                capture_output=True,cwd=Path(__file__).resolve().parents[1])
            self.assertEqual(run.returncode,2,run.stderr)
            report, stats = map(json.loads,run.stdout.splitlines())
            self.assertIn("lob_gap",report["review_reasons"])
            self.assertIn("lob_tail",report["review_reasons"])
            self.assertEqual(stats["summary"]["mapped_partial_bytes"],5)
            self.assertEqual(stats["summary"]["lob_gaps"],2)
            self.assertEqual(db.read_bytes(),image)

            import hashlib
            copy, hashes = Path(d)/"copy", Path(d)/"hashes"
            resolver.io.blocks[2][128] ^= 1
            good = bytes(block)+bytes(8192)+b"".join(resolver.io.blocks[2:])
            copy.write_bytes(good)
            hashes.write_text(json.dumps({str(n):hashlib.sha256(good[n*8192:(n+1)*8192]).hexdigest()
                                          for n in range(5)}))
            result = subprocess.run(run.args+["--mirror",str(copy),"--block-hashes",str(hashes)],
                capture_output=True,cwd=Path(__file__).resolve().parents[1])
            report,stats = map(json.loads,result.stdout.splitlines())
            self.assertEqual(stats["summary"]["dependent_fallbacks"],1)
            self.assertEqual(report["rows"][1]["lobs"]["1"]["hex"],out.hex())
            self.assertEqual(db.read_bytes(),image)

    def test_bad_map(self):
        for change in ("cycle","short","hash","missing","order","address","limit"):
            resolver, spec, _ = self.mapped()
            nodes = spec["nodes"]
            if change == "cycle":
                nodes["branch"]["children"].append("root")
            elif change == "short":
                nodes["z"]["blocks"].pop()
            elif change == "hash":
                spec["sha256"] = "0"*64
            elif change == "missing":
                del nodes["raw"]
            elif change == "order":
                nodes["z"]["blocks"].reverse()
            elif change == "address":
                nodes["raw"]["blocks"][0]["rdba"] += 1
            else:
                spec["length"] = 42
            result = resolver.fragments(self.locator)
            self.assertEqual(result["status"], "unresolved")
            self.assertNotIn("hex",result)

    def test_secure_heap_path(self):
        from test_heap_mine import page
        from core.heap_mine import mine
        block = page()
        data = bytes([44, 0, 2, len(self.locator)]) + self.locator + bytes([255])
        block[8006:8006+len(data)] = data
        resolver = LobResolver(_FakeIO([self.secure_page(b"xyz")]), forensic=True)
        row = mine(bytes(block), columns=2, lob_resolver=resolver)["rows"][1]
        self.assertEqual(row["lobs"]["1"]["pieces"][0]["stored_hex"], "78797a")

    def test_stream_mining_cli(self):
        import gzip, json, tempfile, subprocess, sys, zlib
        from pathlib import Path
        from test_heap_mine import page
        block = page()
        data = bytes([44,0,2,len(self.locator)])+self.locator+bytes([255])
        block[8006:8006+len(data)] = data

        def scan(*chunks):
            image = bytes(block)+bytes(8192)+b"".join(
                self.secure_page(chunk,i+2) for i,chunk in enumerate(chunks))
            with tempfile.TemporaryDirectory() as d:
                path = Path(d)/"copy.dbf"
                path.write_bytes(image)
                run = subprocess.run([sys.executable,"-m","core.heap_mine",str(path),"0",
                    "--columns","2","--lob","--strict","--summary"],capture_output=True,
                    cwd=Path(__file__).resolve().parents[1])
                self.assertEqual(run.returncode,2,run.stderr)
                self.assertEqual(path.read_bytes(),image)
                report, stats = map(json.loads,run.stdout.splitlines())
                lob = report["rows"][1]["lobs"]["1"]
                self.assertFalse(lob["ordered"])
                self.assertNotIn("hex",lob)
                return lob,stats["summary"]

        plain = b"sample"*80
        z = zlib.compress(plain)
        g = gzip.compress(plain,mtime=0)
        lob,_ = scan(z[5:9],z[9:],z[:5])
        stream, = lob["stream_candidates"]
        self.assertEqual(stream["rdbas"],[0x800004,0x800002,0x800003])
        self.assertEqual(stream["hex"],plain.hex())
        lob,_ = scan(g[12:16],g[16:],g[1:12],g[:1])
        self.assertEqual(lob["stream_candidates"][0]["hex"],plain.hex())
        self.assertEqual(scan(g)[0]["pieces"][0]["inflated_hex"],plain.hex())
        lob,stats = scan(z+g)
        members = lob["pieces"][0]["members"]
        self.assertEqual([m["offset_in_block"] for m in members],[128,128+len(z)])
        self.assertEqual(stats["secure_members"],2)
        lob,_ = scan(z[:-1]+b"damage"+g)
        member, = lob["pieces"][0]["members"]
        self.assertEqual(member["offset_in_block"],128+len(z)-1+6)
        self.assertEqual(member["hex"],plain.hex())
        lob,stats = scan(z[:6],z[6:],z[6:])
        self.assertNotIn("stream_candidates",lob)
        self.assertEqual(lob["replica_candidates"][0]["hex"],plain.hex())
        self.assertEqual(stats["secure_replica_candidates"],1)
        self.assertNotIn("members",scan(g[:-1])[0]["pieces"][0])
        big = b"Z"*600000
        packed = zlib.compress(big)
        lob,_ = scan(packed[:10],packed[10:])
        self.assertEqual(lob["stream_candidates"][0]["length"],len(big))

    def test_mine_cross_file(self):
        import hashlib
        digest = lambda b: hashlib.sha256(b).hexdigest()
        head = self.secure_page(b"first")
        for off in (4,72):
            struct.pack_into("<I",head,off,0xc00002)
        spec = dict(length=9,sha256=digest(b"firstlast"),mine_missing=True)
        resolver = LobResolver(_FakeIO([head]), forensic=True,
            files={2:_FakeIO([self.secure_page(b"last")])},
            secure_maps={digest(self.locator):spec})
        result = resolver.fragments(self.locator)
        self.assertEqual(result["hex"],b"firstlast".hex())
        self.assertEqual([p["rdbas"] for p in result["trace"][0]["mined_sources"]],
                         [[0xc00002],[0x800002]])
        spec.update(root="r",nodes={"r":dict(children=[
            dict(node="x",length=5,sha256=digest(b"first")),
            dict(node="x",length=4,sha256=digest(b"last"))])})
        self.assertNotIn("hex",resolver.fragments(self.locator))
        spec.update(nodes={"r":dict(children=[dict(node="x",length=9,
                                                    sha256=digest(b"firstlast"))])})
        spec["sha256"] = "0"*64
        self.assertNotIn("hex",resolver.fragments(self.locator))

    def test_mine_missing_cli(self):
        import hashlib, json, tempfile, subprocess, sys, zlib, gzip
        from pathlib import Path
        from test_heap_mine import page
        digest = lambda b: hashlib.sha256(b).hexdigest()
        block = page()
        data = bytes([44,0,2,len(self.locator)])+self.locator+bytes([255])
        block[8006:8006+len(data)] = data
        value = b"oracle"*100
        packed = zlib.compress(value)
        sectors = [bytes([i])*512 for i in range(1,7)]
        ordered = b"".join(sectors)
        repairs = {
            "sector_swap": ([b"".join(sectors[i] for i in (0,4,2,3,1,5))], ordered),
            "stripe_merge": ([b"".join(sectors[::2]+sectors[1::2])], ordered),
            "word_swap": ([b"badcfe!"], b"abcdef!"),
            "zero_hole": ([b"leftRIGHT"], b"left"+bytes(512)+b"RIGHT"),
            "single_bit": ([b"oracLe"], b"oracle"),
            "gzip_no_footer": ([gzip.compress(value,mtime=0)[:-8]],value),
            "zlib_no_header": ([packed[2:]],value),
            "repeat": ([b"ab"], b"ab"*17),
            "overlap": ([b"cdef", b"abcd"], b"abcdef"),
            "slice": ([b"X"+packed+b"Y"], packed[2:-4]),
            "runs": ([b"AxCDE",b"ABCyE"],b"ABCDE"),
            "bit_vote": ([b"@BC",b"CBC",b"EBC"],b"ABC"),
            "deflate": ([packed[2:-4]],value),
            "split_deflate": ([packed[8:-4], packed[2:8]], value),
            "raw_members": ([packed[2:-4]*2], value*2),
            "lost_adler": ([packed[:-4]], value),
            "sector_rotate": ([b"B"*512+b"A"*512], b"A"*512+b"B"*512),
            "remove_insert": ([b"abcBADdef"], b"abcdef"),
            "zero_gap": ([b"def",b"abc"], b"abc"+bytes(11)+b"def"),
            "torn_join": ([b"abcxxx",b"yyydef"], b"abcdef"),
        }
        for mode in ("unordered","mixed","dedup","missing","stale","member","partial","wrong",
                     *repairs,"bad_repair","nested_repair","bad_whole","repair_off"):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as d:
                chunks = [b"end",b"start"]
                expected = b"startend"
                spec = dict(mine_missing=True)
                if mode in repairs or mode in ("bad_repair","nested_repair","bad_whole","repair_off"):
                    spec.update(mine_repair=mode!="repair_off")
                    chunks, expected = repairs.get(mode,repairs["torn_join"])
                    if mode in ("nested_repair","bad_whole"):
                        edge = dict(node="lost",length=len(expected),sha256=digest(expected))
                        spec.update(root="root",nodes=dict(root=dict(children=["branch"]),
                                                           branch=dict(children=[edge])))
                    if mode == "bad_repair":
                        expected = b"wrong"
                elif mode == "mixed":
                    chunks = [packed[7:],b"start",packed[:7]]
                    expected = b"start"+value
                elif mode == "dedup":
                    chunks = [gzip.compress(value)]
                    expected = value*3
                elif mode == "member":
                    chunks = [b"damage"+packed+b"other"]
                    expected = value
                elif mode in ("missing","stale","partial"):
                    edge = dict(node="lost", length=3, sha256=digest(b"end"))
                    nodes = dict(root=dict(children=[dict(node="head",length=5,
                        sha256=digest(b"start")), "branch"]), branch=dict(children=[edge]))
                    if mode == "stale":
                        nodes["lost"] = dict(codec="raw",sha256=digest(b"end"),length=3,
                            blocks=[dict(rdba=0x800002,block_sha256="0"*64)])
                    if mode == "partial":
                        chunks[0] = b"not end"
                    spec.update(nodes=nodes, root="root")
                spec.update(length=len(expected),sha256=digest(expected) if mode!="wrong" else "0"*64)
                if mode == "bad_whole":
                    spec["sha256"] = "0"*64
                db,mapping = Path(d)/"test.dbf",Path(d)/"map.json"
                image = bytes(block)+bytes(8192)+b"".join(self.secure_page(c,i+2)
                                                          for i,c in enumerate(chunks))
                db.write_bytes(image)
                mapping.write_text(json.dumps({digest(self.locator):spec}))
                run = subprocess.run([sys.executable,"-m","core.heap_mine",str(db),"0",
                    "--columns","2","--lob","--secure-map",str(mapping),"--summary"],
                    capture_output=True,cwd=Path(__file__).resolve().parents[1])
                self.assertEqual(run.returncode,0,run.stderr)
                lob = json.loads(run.stdout.splitlines()[0])["rows"][1]["lobs"]["1"]
                self.assertEqual(db.read_bytes(),image)
                if mode == "bad_whole":
                    self.assertIn("whole LOB mismatch",lob["error"])
                    self.assertNotIn("hex",lob)
                elif mode in ("wrong","bad_repair","repair_off"):
                    self.assertEqual(len(lob["physical_pieces"]),2)
                    self.assertNotIn("hex",lob)
                elif mode == "partial":
                    self.assertEqual(lob["chunks"],{"head":b"start".hex()})
                    self.assertNotIn("hex",lob)
                else:
                    self.assertEqual(lob["status"],"mapped_verified",lob)
                    self.assertEqual(lob["hex"],expected.hex())
                    self.assertTrue(lob["trace"][-1]["mined_sources"])
                    if mode in repairs or mode == "nested_repair":
                        self.assertEqual(lob["trace"][-1]["repair"]["method"],
                                         "torn_join" if mode == "nested_repair" else mode)

    def test_pair_cli(self):
        import json, tempfile, subprocess, sys, zlib, hashlib
        from pathlib import Path
        from test_heap_mine import page
        plain = b"compressed"*100
        packed = zlib.compress(plain)
        head = self.secure_page(packed[:8],3)
        head[100] = 16
        block = page()
        data = bytes([44,0,2,len(self.locator)])+self.locator+bytes([255])
        block[8006:8006+len(data)] = data
        with tempfile.TemporaryDirectory() as d:
            path = Path(d)/"probe.dbf"
            image = bytes(block)+bytes(8192)+self.secure_page(packed[8:],2)+head
            path.write_bytes(image)
            run = subprocess.run([sys.executable,"-m","core.heap_mine",str(path),"0",
                "--columns","2","--lob","--strict","--summary"],capture_output=True,
                cwd=Path(__file__).resolve().parents[1])
            self.assertEqual(run.returncode,2,run.stderr)
            report, stats = map(json.loads,run.stdout.splitlines())
            lob = report["rows"][1]["lobs"]["1"]
            self.assertFalse(lob["ordered"])
            self.assertNotIn("hex",lob)
            stream = lob["stream_candidates"][0]
            self.assertEqual(stream["rdbas"],[0x800003,0x800002])
            self.assertEqual(stream["sha256"],hashlib.sha256(plain).hexdigest())
            self.assertEqual(stats["summary"]["secure_stream_candidates"],1)
            self.assertEqual(path.read_bytes(),image)

    def test_cross_file_split_and_conflicts(self):
        import zlib, hashlib
        comp = zlib.compressobj(wbits=10)
        packed = comp.compress(b"sample")+comp.flush()
        def recover(a,b,duplicate=False):
            head = self.secure_page(a)
            for off in (4,72):
                struct.pack_into("<I",head,off,0xc00002)
            tails = [self.secure_page(b)]
            if duplicate:
                tails.append(self.secure_page(b,3))
            return LobResolver(_FakeIO([head]),forensic=True,files={2:_FakeIO(tails)},
                secure_maps={hashlib.sha256(self.locator).hexdigest():{}}).fragments(self.locator)
        out = recover(packed[:1],packed[1:])
        self.assertEqual(out["status"],"unresolved")
        self.assertEqual(out["stream_candidates"][0]["hex"],b"sample".hex())
        self.assertIn("map rejected",out["error"])
        self.assertEqual(recover(packed,b"x")["pieces"][0]["inflated_hex"],b"sample".hex())
        self.assertNotIn("stream_candidates",recover(packed[:5],packed[5:]+b"x"))
        conflict = recover(packed[:5],packed[5:],True)
        self.assertEqual(conflict["ambiguous_heads"],[0xc00002])
        self.assertNotIn("stream_candidates",conflict)

    def test_secure_unordered(self):
        import zlib
        a = self.secure_page(b"abc")
        b = self.secure_page(zlib.compress(b"B"*300), 3)
        other = self.secure_page(b"unrelated", 4)
        other[84] ^= 1
        out = LobResolver(_FakeIO([a,b,other]), forensic=True).fragments(self.locator)
        self.assertFalse(out["ordered"])
        first, second = out["pieces"]
        self.assertEqual(first["stored_hex"], "616263")
        self.assertEqual(bytes.fromhex(second["inflated_hex"]), b"B"*300)

    def test_secure_refuses_bad_blocks(self):
        for off in (72, 100, 125, 15):
            page = self.secure_page(b"abc")
            page[off] = 255
            out = LobResolver(_FakeIO([page]), forensic=True).fragments(self.locator)
            self.assertIn("gap", out["pieces"][0])
            self.assertNotIn("stored_hex", out["pieces"][0])

    def test_secure_mapped(self):
        page = self.secure_page(b"peer")
        resolver = LobResolver(_FakeIO([]), forensic=True, files={2:_FakeIO([page])})
        self.assertEqual(resolver.fragments(self.locator)["pieces"][0]["mapped_file"], 2)
        page[128] ^= 1
        self.assertEqual(resolver.fragments(self.locator)["pieces"][0]["gap"], "changed_block")

    def test_secure_truncated(self):
        import zlib
        a = self.secure_page(zlib.compress(b"test")[:-2])
        out = LobResolver(_FakeIO([a]), forensic=True).fragments(self.locator)
        self.assertNotIn("inflated_hex", out["pieces"][0])

    def test_securefile_inline(self):
        raw = bytes.fromhex("00540001010c0080000100000001000000000001000e489000080100000301") + b"abc"
        result = LobResolver(_FakeIO([]), forensic=True)
        self.assertEqual(result.fragments(raw)["hex"], "616263")
        self.assertEqual(result.fragments(raw[:-1])["status"], "unresolved")
        other = bytearray(raw)
        other[22] = 64
        self.assertEqual(result.fragments(other)["error"], "out_of_line_inode")

    def test_false_empty(self):
        block = bytearray(_index_block([]))
        block[500:504] = self.key.to_bytes(4, "big")
        result = self.inspect(bytes(block), self.a)
        self.assertEqual(result["error"], "empty_index_with_chunks")
        self.assertEqual(result["status"], "unresolved")

    def test_changed_payload(self):
        io = _FakeIO([self.a, _index_block([(self.key, 3, [81])])])
        resolver = LobResolver(io, forensic=True)
        resolver._scan()
        io.blocks[2] = _data_block(self.key, 0, 81, b"BAD")
        result = resolver.fragments(self.raw)
        self.assertEqual(result["pieces"][0]["gap"], "changed_block")
        self.assertNotIn("sha256", result)

    def test_middle_hole(self):
        r = self.inspect(self.index, self.c, self.a)
        self.assertEqual(r["status"], "partial")
        a, b, c = r["pieces"]
        self.assertEqual(b["gap"], "missing")
        self.assertEqual(c["offset"], 2*CHUNK_BYTES)
        self.assertEqual(bytes.fromhex(c["hex"]), b"XYZ")
        self.assertEqual(a["block"], 4)

    def test_duplicate_and_bad_sequence(self):
        r = self.inspect(self.index, self.a, self.a, _data_block(self.key, 1, 83, b"x"))
        self.assertTrue(all("gap" in p for p in r["pieces"]))

    def test_bad_checksum(self):
        damaged = bytearray(self.a)
        damaged[15] = 4
        r = self.inspect(self.index, bytes(damaged))
        self.assertEqual(r["pieces"][0]["gap"], "checksum")

    def test_conflict(self):
        other = _index_block([(self.key, 2, [81])])
        self.assertEqual(self.inspect(self.index, other)["status"], "unresolved")

    def test_short_read(self):
        res = LobResolver(_FakeIO([self.a[:150], self.index, self.c]), forensic=True)
        self.assertEqual(res.fragments(self.raw)["pieces"][2]["hex"], "58595a")
        self.assertEqual(res.unreadable, [2])

    def test_heap_cli(self):
        import subprocess
        import tempfile
        import json
        import sys
        from test_heap_mine import page
        block = page()
        block[8006:8031] = bytes([44, 0, 2, 20]) + self.raw + bytes([255])
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"evidence.dbf"
            source = bytes(2*BS) + block + self.index + self.a + self.c
            path.write_bytes(source)
            output = subprocess.check_output(
                [sys.executable, "-m", "core.heap_mine", str(path), "2",
                 "--columns", "2", "--lob"], cwd=Path(__file__).resolve().parents[1])
            row = json.loads(output)["rows"][1]
            self.assertEqual(row["raw"][0], self.raw.hex())
            self.assertEqual(row["lobs"]["1"]["pieces"][2]["hex"], "58595a")
            self.assertEqual(path.read_bytes(), source)



class StrictIndexEntryTest(unittest.TestCase):
    def setUp(self):
        self.key = 0x24d5e3
        self.r1 = 0x02c0008c
        self.r2 = 0x02c0008d

    def parse(self, *blocks):
        resolver = LobResolver(_FakeIO([]), forensic=True)
        return resolver._index_entry(self.key, list(blocks))

    def test_conflicting_index_copies_are_rejected_in_all_modes(self):
        a = _index_block([(self.key, 100, [self.r1, self.r2])])
        b = _index_block([(self.key, 200, [self.r1, self.r2])])
        for forensic in (False, True):
            resolver = LobResolver(_FakeIO([]), forensic=forensic)
            self.assertIsNone(resolver._index_entry(self.key, [a, b]))

    def test_identical_index_copies_remain_usable(self):
        block = _index_block([(self.key, 100, [self.r1, self.r2])])
        self.assertEqual(self.parse(block, block), (100, [self.r1, self.r2]))

    def test_duplicate_chunk_addresses_are_rejected(self):
        block = _index_block([(self.key, 100, [self.r1, self.r1])])
        self.assertIsNone(self.parse(block))

    def test_missing_address_terminator_is_rejected(self):
        block = bytearray(_index_block([(self.key, 100, [self.r1])]))
        p = block.find(self.key.to_bytes(4, "big"))
        block[p-19:p-4] = bytes([1]) * 15
        self.assertIsNone(self.parse(bytes(block)))

    def test_zero_final_length_with_chunks_is_rejected(self):
        block = _index_block([(self.key, 0, [self.r1])])
        self.assertIsNone(self.parse(block))

    def test_oversized_final_length_is_rejected(self):
        block = _index_block([(self.key, CHUNK_BYTES + 1, [self.r1])])
        self.assertIsNone(self.parse(block))

    def test_empty_lob_requires_zero_length_and_no_addresses(self):
        empty = _index_block([(self.key, 0, [])])
        self.assertEqual(self.parse(empty), (0, []))
        nonempty = _index_block([(self.key, 1, [])])
        self.assertIsNone(self.parse(nonempty))



class SecureFileNativeCatalogDiscoveryTest(unittest.TestCase):
    def _block(self, number, kind):
        data = bytearray(BS)
        data[0] = kind
        struct.pack_into("<I", data, 4, 0x800000 + number)
        return data

    def _extent(self, number=2, first=13, count=2, objid=454499):
        data = self._block(number, 0x45)
        struct.pack_into("<I", data, 20, 0x800000 + first)
        struct.pack_into("<I", data, 24, count)
        struct.pack_into("<I", data, 52, objid)
        struct.pack_into("<I", data, 64, 0x800000 + first)
        struct.pack_into("<I", data, 68, count)
        return bytes(data)

    def _hash_bucket(self, number):
        data = self._block(number, 0x3D)
        ob = OracleBlock(bytes(data), BS, "<", layout="oracle")
        ob.fix_tailchk()
        ob.fix_checksum()
        return ob.data

    def _secure_data(self, number, lob_id):
        data = self._block(number, 0x06)
        data[20] = 5
        data[76:78] = bytes([32, 0])
        data[84:94] = lob_id
        struct.pack_into("<H", data, 124, 4)
        data[128:132] = b"DATA"
        return bytes(data)

    def _io(self, blocks):
        class IO(_FakeIO):
            def __init__(self, values):
                self.blocks = list(values)
                self.block_size, self.endian = BS, "<"
            def num_blocks(self): return len(self.blocks)
            def read_raw(self, n): return self.blocks[n] if 0 <= n < len(self.blocks) else b''
        return IO(blocks)

    def test_discovers_extent_segment_and_hash_bucket_chain(self):
        lob_id = bytes.fromhex("00010000000100000001")
        blocks = [bytes(BS)] * 2 + [self._extent(), self._block(3, 0x3F)]
        blocks += [self._hash_bucket(i) for i in range(4, 13)]
        blocks += [self._secure_data(13, lob_id), self._secure_data(14, lob_id)]
        result = LobResolver(self._io(blocks), forensic=True).discover_securefile_catalog(lob_id.hex())
        self.assertEqual(result["status"], "discovered")
        candidate, = result["candidates"]
        self.assertEqual(candidate["object_id"], 454499)
        self.assertEqual(candidate["segment_header"]["block"], 3)
        self.assertEqual(len(candidate["hash_buckets"]), 9)
        self.assertEqual([x["block"] for x in candidate["matching_data_blocks"]], [13, 14])
        self.assertFalse(result["logical_order_established"])

    def test_classifies_nine_native_hash_buckets_only_in_canonical_order(self):
        lob_id = bytes.fromhex("00010000000100000001")
        blocks = [bytes(BS)] * 15
        blocks[2:4] = [self._extent(), self._block(3, 0x3F)]
        blocks[4:13] = [self._hash_bucket(i) for i in range(4, 13)]
        blocks[13], blocks[14] = self._secure_data(13, lob_id), self._secure_data(14, lob_id)
        result = LobResolver(self._io(blocks), forensic=True).discover_securefile_catalog(lob_id.hex())
        candidate, = result["candidates"]
        self.assertEqual(candidate["hash_bucket_layout_status"], "classified_initial_extent")
        self.assertEqual([b["role"] for b in candidate["hash_buckets"][:2]], ["ufs", "ufs"])
        self.assertEqual([b["minimum_chunk_bytes"] for b in candidate["hash_buckets"][2:]],
                         [2048, 32768, 65536, 131072, 262144, 524288, 1048576])
        self.assertTrue(all(b["tailchk_valid"] and b["checksum_valid"]
                            for b in candidate["hash_buckets"]))

    def test_hash_bucket_without_optional_checksum_is_marked_not_present(self):
        lob_id = bytes.fromhex("00010000000100000001")
        bucket = bytearray(self._hash_bucket(4))
        bucket[15] &= ~0x04
        ob = OracleBlock(bytes(bucket), BS, "<", layout="oracle")
        ob.fix_tailchk()
        blocks = [bytes(BS)] * 15
        blocks[2:13] = [self._extent(), self._block(3, 0x3F),
                        ob.data] + [self._hash_bucket(i) for i in range(5, 13)]
        blocks[13], blocks[14] = self._secure_data(13, lob_id), self._secure_data(14, lob_id)
        candidate, = LobResolver(self._io(blocks), forensic=True).discover_securefile_catalog(lob_id.hex())["candidates"]
        item = next(x for x in candidate["hash_buckets"] if x["block"] == 4)
        self.assertFalse(item["checksum_checked"])
        self.assertIsNone(item["checksum_valid"])
        self.assertEqual(item["checksum_status"], "not_present")
        self.assertTrue(item["tailchk_valid"])

    def test_bad_hash_bucket_tail_is_excluded_from_catalog(self):
        lob_id = bytes.fromhex("00010000000100000001")
        bad = bytearray(self._hash_bucket(4))
        bad[-1] ^= 0x01
        blocks = [bytes(BS)] * 15
        blocks[2:5] = [self._extent(), self._block(3, 0x3F), bytes(bad)]
        blocks[5:13] = [self._hash_bucket(i) for i in range(5, 13)]
        blocks[13], blocks[14] = self._secure_data(13, lob_id), self._secure_data(14, lob_id)
        candidate, = LobResolver(self._io(blocks), forensic=True).discover_securefile_catalog(lob_id.hex())["candidates"]
        self.assertNotIn(4, [b["block"] for b in candidate["hash_buckets"]])
        self.assertIn("tailchk", candidate["hash_bucket_issues"][0]["failed_checks"])

    def test_bad_hash_bucket_checksum_is_excluded_from_catalog(self):
        lob_id = bytes.fromhex("00010000000100000001")
        bad = bytearray(self._hash_bucket(4))
        bad[100] ^= 0x01
        blocks = [bytes(BS)] * 15
        blocks[2:5] = [self._extent(), self._block(3, 0x3F), bytes(bad)]
        blocks[5:13] = [self._hash_bucket(i) for i in range(5, 13)]
        blocks[13], blocks[14] = self._secure_data(13, lob_id), self._secure_data(14, lob_id)
        candidate, = LobResolver(self._io(blocks), forensic=True).discover_securefile_catalog(lob_id.hex())["candidates"]
        self.assertNotIn(4, [b["block"] for b in candidate["hash_buckets"]])
        self.assertIn("checksum", candidate["hash_bucket_issues"][0]["failed_checks"])

    def test_wrong_hash_bucket_rdba_is_excluded(self):
        lob_id = bytes.fromhex("00010000000100000001")
        bad = bytearray(self._hash_bucket(4))
        struct.pack_into("<I", bad, 4, 0x800005)
        ob = OracleBlock(bytes(bad), BS, "<", layout="oracle")
        ob.fix_tailchk()
        ob.fix_checksum()
        blocks = [bytes(BS)] * 15
        blocks[2:5] = [self._extent(), self._block(3, 0x3F), ob.data]
        blocks[5:13] = [self._hash_bucket(i) for i in range(5, 13)]
        blocks[13], blocks[14] = self._secure_data(13, lob_id), self._secure_data(14, lob_id)
        candidate, = LobResolver(self._io(blocks), forensic=True).discover_securefile_catalog(lob_id.hex())["candidates"]
        self.assertNotIn(4, [b["block"] for b in candidate["hash_buckets"]])
        self.assertIn("rdba", candidate["hash_bucket_issues"][0]["failed_checks"])

    def test_partial_hash_bucket_chain_is_not_assigned_size_classes(self):
        lob_id = bytes.fromhex("00010000000100000001")
        blocks = [bytes(BS)] * 14
        blocks[2:4] = [self._extent(count=1), self._block(3, 0x3F)]
        blocks[4:12] = [self._hash_bucket(i) for i in range(4, 12)]
        blocks[13] = self._secure_data(13, lob_id)
        candidate, = LobResolver(self._io(blocks), forensic=True).discover_securefile_catalog(lob_id.hex())["candidates"]
        self.assertEqual(candidate["hash_bucket_layout_status"], "incomplete_or_noncanonical")
        self.assertTrue(all(b["role"] == "unclassified" for b in candidate["hash_buckets"]))
        self.assertNotIn("minimum_chunk_bytes", candidate["hash_buckets"][0])

    def test_rejects_conflicting_extent_header_copies(self):
        extent = bytearray(self._extent())
        struct.pack_into("<I", extent, 68, 3)
        result = LobResolver(self._io([bytes(BS)]*2 + [bytes(extent)]),
                             forensic=True).discover_securefile_catalog()
        self.assertEqual(result["status"], "unresolved")
        self.assertEqual(result["candidates"], [])

    def test_rejects_wrong_physical_rdba(self):
        extent = bytearray(self._extent())
        struct.pack_into("<I", extent, 4, 0x800003)
        result = LobResolver(self._io([bytes(BS)]*2 + [bytes(extent)]),
                             forensic=True).discover_securefile_catalog()
        self.assertEqual(result["status"], "unresolved")

    def test_requires_segment_and_bucket_evidence(self):
        lob_id = bytes.fromhex("00010000000100000001")
        blocks = [bytes(BS)]*2 + [self._extent(), self._block(3, 0x3F),
                                  self._secure_data(13, lob_id), self._secure_data(14, lob_id)]
        result = LobResolver(self._io(blocks), forensic=True).discover_securefile_catalog()
        self.assertEqual(result["status"], "unresolved")
        self.assertEqual(result["candidates"][0]["status"], "incomplete_metadata_chain")

    def test_discovers_native_catalog_in_peer_datafile(self):
        lob_id = bytes.fromhex("00010000000100000001")
        blocks = [bytes(BS)] * 15
        blocks[2:5] = [self._extent(), self._block(3, 0x3F), self._block(4, 0x3D)]
        blocks[13], blocks[14] = self._secure_data(13, lob_id), self._secure_data(14, lob_id)
        peer = self._io(blocks)
        root = self._io([bytes(BS)] * 2)
        result = LobResolver(root, forensic=True, files={2: peer}).discover_securefile_catalog(lob_id.hex())
        candidate, = result["candidates"]
        self.assertEqual(candidate["mapped_file"], 2)
        self.assertEqual(candidate["file_id"], 2)
        self.assertEqual(len(candidate["matching_data_blocks"]), 2)

    def test_lob_filter_does_not_mix_locator_ids(self):
        wanted = bytes.fromhex("00010000000100000001")
        other = bytes.fromhex("00010000000100000002")
        blocks = [bytes(BS)]*15
        blocks[2:5] = [self._extent(), self._block(3, 0x3F), self._block(4, 0x3D)]
        blocks[13], blocks[14] = self._secure_data(13, wanted), self._secure_data(14, other)
        result = LobResolver(self._io(blocks), forensic=True).discover_securefile_catalog(wanted.hex())
        candidate, = result["candidates"]
        self.assertEqual([x["lob_id"] for x in candidate["matching_data_blocks"]], [wanted.hex()])

    def _native_cli(self, blocks):
        import json
        import subprocess
        import sys

        from test_heap_mine import page

        table = page()
        locator = FragmentTest.locator
        row = bytes([44, 0, 2, len(locator)]) + locator + bytes([255])
        table[8006:8006+len(row)] = row
        image = bytes(table) + b"".join(blocks[1:])
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "capture.dbf"
            path.write_bytes(image)
            run = subprocess.run([sys.executable, "-m", "core.heap_mine", str(path),
                                  "0", "--columns", "2", "--lob", "--summary"],
                                 cwd=Path(__file__).resolve().parents[1],
                                 capture_output=True, text=True, timeout=15)
            self.assertEqual(run.returncode, 0, run.stderr)
            self.assertEqual(path.read_bytes(), image)
        lob = json.loads(run.stdout.splitlines()[0])["rows"][1]["lobs"]["1"]
        self.assertNotIn("hex", lob)
        return lob["native_catalog"]

    def _capture(self, count=2, pages=15):
        blocks = [bytes(BS)] * pages
        blocks[2:4] = [self._extent(count=count), self._block(3, 0x3F)]
        blocks[4:13] = [self._hash_bucket(n) for n in range(4, 13)]
        for n in range(13, pages):
            blocks[n] = self._secure_data(n, FragmentTest.locator[10:20])
        return blocks

    def test_cli_ignores_unrelated_block_resembling_locator_id(self):
        blocks = self._capture(count=3, pages=16)
        unrelated = bytearray(blocks[14])
        unrelated[76:78] = b"\x00\x00"
        blocks[14] = unrelated
        torn = bytearray(blocks[15])
        struct.pack_into("<I", torn, 4, 0)
        blocks[15] = torn
        entry, = self._native_cli(blocks)["candidates"]
        self.assertEqual([p["block"] for p in entry["matching_data_blocks"]], [13])
        self.assertEqual(entry["data_gaps"], [
            dict(first_block=15, end_block=16, reason="data_address_mismatch")])

    def test_cli_reports_truncated_extent_without_scanning_missing_pages(self):
        entry, = self._native_cli(self._capture(count=80))["candidates"]
        self.assertEqual([p["block"] for p in entry["matching_data_blocks"]], [13, 14])
        self.assertEqual(entry["data_gaps"], [
            dict(first_block=15, end_block=93, reason="outside_capture")])

    def test_cli_overlapping_extents_keep_only_unambiguous_data(self):
        blocks = self._capture(pages=16)
        blocks[6] = self._extent(number=6, first=14, objid=454500)
        blocks[7] = self._block(7, 0x3F)
        entries = self._native_cli(blocks)["candidates"]
        self.assertEqual([[p["block"] for p in e["matching_data_blocks"]] for e in entries],
                         [[13], [15]])
        self.assertEqual([b["block"] for b in entries[0]["hash_buckets"]], [4, 5])
        for entry in entries:
            self.assertEqual(entry["data_gaps"], [
                dict(first_block=14, end_block=15, reason="overlapping_extents")])

    def test_cli_scopes_bad_bucket_evidence_to_its_physical_prefix(self):
        blocks = self._capture(pages=21)
        blocks[15:17] = [self._extent(number=15, first=19, objid=454500),
                         self._block(16, 0x3F)]
        for n, claimed_file in [(4, 2), (17, 3)]:
            bad = bytearray(self._hash_bucket(n))
            struct.pack_into("<I", bad, 4, (claimed_file << 22) + n + 1)
            blocks[n] = bad
        entries = self._native_cli(blocks)["candidates"]
        self.assertEqual([[b["block"] for b in e["hash_bucket_issues"]] for e in entries],
                         [[4], [17]])

    def test_cli_keeps_unclassified_buckets_when_segment_header_is_missing(self):
        blocks = self._capture()
        blocks[3] = bytes(BS)
        entry, = self._native_cli(blocks)["candidates"]
        self.assertIsNone(entry["segment_header"])
        self.assertEqual(entry["status"], "incomplete_metadata_chain")
        self.assertEqual([b["block"] for b in entry["hash_buckets"]], list(range(4, 13)))
        self.assertTrue(all(b["role"] == "unclassified" for b in entry["hash_buckets"]))


if __name__ == "__main__":
    unittest.main()
