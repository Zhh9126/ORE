"""Synthetic address hypotheses; no proprietary bucket layout is assumed."""
import hashlib
import struct
import unittest
import zlib

from core.oracle import OracleBlock
from recovery.outrow_lob import LobResolver, LOCATOR_PREFIX

LID = b"0123456789"
LOC = LOCATOR_PREFIX + bytes([1, 12, 0, 128, 0, 0]) + LID + bytes([0, 6, 64, 144, 0, 0])


def addr(fid, block):
    return fid << 22 | block


class Capture:
    block_size = 8192
    endian = "<"

    def __init__(self, fid, payload, oid=81):
        self.fid = fid
        self.blocks = [bytes(self.block_size)] * 14
        header = self.block(2, 0x45)
        for off in (20, 64):
            struct.pack_into("<II", header, off, addr(fid, 13), 1)
        struct.pack_into("<I", header, 52, oid)
        self.block(3, 0x3f)
        item = self.block(13, 6)
        item[20], item[76] = 5, 32
        item[84:94] = LID
        struct.pack_into("<I", item, 72, addr(fid, 13))
        struct.pack_into("<H", item, 124, len(payload))
        item[128:128+len(payload)] = payload

    def block(self, n, kind):
        data = self.blocks[n] = bytearray(self.block_size)
        data[0] = kind
        struct.pack_into("<I", data, 4, addr(self.fid, n))
        return data

    def bucket(self, n, *links):
        raw = self.block(n, 0x3d)
        for i, target in enumerate(links):
            struct.pack_into("<I", raw, 80+i*4, target)
        block = OracleBlock(bytes(raw), self.block_size, "<", layout="oracle")
        block.fix_tailchk()
        block.fix_checksum()
        self.blocks[n] = block.data

    def num_blocks(self):
        return len(self.blocks)

    def read_raw(self, n):
        return bytes(self.blocks[n])


class Routes(unittest.TestCase):
    def setUp(self):
        self.a = Capture(2, b"A")
        self.b = Capture(3, zlib.compress(b"BB"))
        self.a.bucket(4, addr(3, 5), addr(2, 13))
        self.b.bucket(5, addr(3, 13), addr(2, 13), addr(3, 13))
        self.expected = b"BBABBA"

    def read(self, expected=None):
        maps = {}
        if expected:
            maps[hashlib.sha256(LOC).hexdigest()] = dict(
                length=len(expected), sha256=hashlib.sha256(expected).hexdigest(), mine_missing=True)
        return LobResolver(self.a, forensic=True, files={3:self.b}, secure_maps=maps).fragments(LOC)

    def test_cross_file_and_repeat(self):
        raw = self.read()
        self.assertFalse(raw["ordered"])
        route, = raw["bucket_word_evidence"]["routes"]
        self.assertEqual(route["root"], addr(2, 4))
        self.assertEqual(route["edges"][0][1], 80)
        result = self.read(self.expected)
        self.assertEqual(result["status"], "mapped_verified")
        self.assertEqual(bytes.fromhex(result["hex"]), self.expected)
        self.assertIn("bucket_word_candidate", str(result["trace"]))

    def test_more_than_six_references(self):
        self.b.bucket(5, *([addr(3, 13)] * 8))
        self.assertEqual(self.read(b"BB"*8+b"A")["status"], "mapped_verified")

    def test_wrong_digest(self):
        self.assertNotIn("hex", self.read(b"X"*6))

    def test_cycle(self):
        self.b.bucket(5, addr(2, 4))
        graph = self.read()["bucket_word_evidence"]
        self.assertTrue(graph["cycles"])
        self.assertFalse(graph["routes"])

    def test_changed_bucket(self):
        reader = LobResolver(self.a, forensic=True, files={3:self.b})
        reader._scan()
        self.a.bucket(4, addr(2, 13))
        graph = reader.fragments(LOC)["bucket_word_evidence"]
        self.assertIn(addr(2, 4), graph["changed"])

    def test_wrong_object(self):
        struct.pack_into("<I", self.b.blocks[2], 52, 82)
        routes = self.read()["bucket_word_evidence"]["routes"]
        self.assertTrue(all(len(r["leaves"]) == 1 or len(set(r["leaves"])) == 1 for r in routes))

    def test_root_with_only_remote_data(self):
        self.a.blocks[13] = bytes(self.a.block_size)
        self.a.bucket(4, addr(3, 5))
        self.b.bucket(5, *([addr(3, 13)] * 7))
        raw = self.read()
        self.assertEqual([c["file_id"] for c in raw["native_catalog"]["candidates"]], [3])
        self.assertEqual(raw["bucket_word_evidence"]["routes"][0]["root"], addr(2, 4))
        self.assertEqual(self.read(b"BB"*7)["status"], "mapped_verified")

    def test_split_mixed_members(self):
        import gzip
        stream = zlib.compress(b"first") + gzip.compress(b"second")
        self.a = Capture(2, stream[:5])
        self.b = Capture(3, stream[5:])
        self.a.bucket(4, addr(3, 5))
        self.b.bucket(5, addr(2, 13), addr(3, 13))
        result = self.read(b"firstsecond")
        self.assertEqual(result["status"], "mapped_verified")
        self.assertIn("route_stream", str(result["trace"]))
        self.assertNotIn("hex", self.read(b"firstseconX"))
        self.b = Capture(3, stream[5:-1])
        self.b.bucket(5, addr(2, 13), addr(3, 13))
        self.assertNotIn("hex", self.read(b"firstsecond"))

    def test_non_default_block_routes(self):
        for size in (4096, 16384, 32768):
            with self.subTest(size=size):
                class Sized(Capture):
                    block_size = size
                payload = b"q"*(size-132)
                self.a = Sized(2, payload)
                self.b = Sized(3, b"tail")
                self.a.bucket(4, addr(3, 5))
                self.b.bucket(5, addr(3, 6))
                self.b.bucket(6, addr(2, 13), addr(3, 13), addr(2, 13))
                result = self.read(payload+b"tail"+payload)
                self.assertEqual(result["status"], "mapped_verified")
                self.assertIn("bucket_word_candidate", str(result["trace"]))
                struct.pack_into("<H", self.a.blocks[13], 124, size-131)
                self.assertNotIn("hex", self.read(payload+b"tail"+payload))

    def test_split_stream_surrounded_by_reused_plain_leaves(self):
        packed = zlib.compress(b"split" * 200)
        self.a = Capture(2, packed[:7])
        self.b = Capture(3, packed[7:])
        c = Capture(4, b"raw")
        self.a.bucket(4, addr(3, 5), addr(4, 13))
        self.b.bucket(5, addr(4, 13), addr(2, 13), addr(3, 13))
        expected = b"raw" + b"split"*200 + b"raw"
        maps = {hashlib.sha256(LOC).hexdigest(): dict(
            length=len(expected), sha256=hashlib.sha256(expected).hexdigest(), mine_missing=True)}
        result = LobResolver(self.a, forensic=True, files={3:self.b, 4:c},
                             secure_maps=maps).fragments(LOC)
        self.assertEqual(bytes.fromhex(result["hex"]), expected)
        self.assertIn("mixed_streams", str(result["trace"]))

    def test_mixed_stream_rejects_trailing_and_limit(self):
        from recovery.securefile_routes import _mixed_streams
        packed = zlib.compress(b"x"*100)
        for suffix, limit in [(b"tail", 1024), (b"", 10), (b"", 0)]:
            parts = [dict(stored_hex=p.hex()) for p in (b"a", packed[:5], packed[5:]+suffix)]
            self.assertIsNone(_mixed_streams(parts, [limit]))


class BrokenParent(unittest.TestCase):
    def graph(self, broken):
        a = Capture(2, b"A")
        b = Capture(3, b"B")
        a.bucket(4, addr(3, 5), addr(2, 6))
        b.bucket(5, addr(2, 13), addr(3, 13), addr(2, 13))
        a.bucket(6, addr(2, 6) if broken else addr(2, 13))
        return a, b

    def test_cycle_does_not_hide_intact_sibling(self):
        a, b = self.graph(True)
        reader = LobResolver(a, forensic=True, files={3:b})
        info = reader.fragments(LOC)
        graph = info["bucket_word_evidence"]
        route, = graph["routes"]
        self.assertTrue(route["subtree"])
        self.assertEqual(route["root"], addr(3, 5))
        self.assertEqual(route["leaves"], [addr(2,13), addr(3,13), addr(2,13)])
        self.assertFalse(info["ordered"])
        self.assertNotIn("hex", info)

    def test_whole_tree_suppresses_redundant_routes(self):
        a, b = self.graph(False)
        graph = LobResolver(a, forensic=True, files={3:b}).fragments(LOC)["bucket_word_evidence"]
        route, = graph["routes"]
        self.assertFalse(route["subtree"])
        self.assertEqual(len(route["leaves"]), 4)

    def test_subtree_digest(self):
        a, b = self.graph(True)
        maps = {hashlib.sha256(LOC).hexdigest(): dict(length=3,
                sha256=hashlib.sha256(b"ABA").hexdigest(), mine_missing=True)}
        info = LobResolver(a, forensic=True, files={3:b}, secure_maps=maps).fragments(LOC)
        self.assertEqual(bytes.fromhex(info["hex"]), b"ABA")
        self.assertIn("subtree", str(info["trace"]))

    def test_split_header_and_nested_member_boundary(self):
        import gzip
        from recovery.securefile_routes import _mixed_streams
        for one, two in [(gzip.compress(b"first"), zlib.compress(b"second")),
                         (zlib.compress(b"first"), gzip.compress(b"second"))]:
            parts = [dict(stored_hex=v.hex()) for v in
                     (b"plain", one[:1], one[1:]+two[:1], two[1:], b"end")]
            value, spans = _mixed_streams(parts, [19])
            self.assertEqual(value, b"plainfirstsecondend")
            self.assertEqual([s[:2] for s in spans], [(0,0),(1,2),(2,3),(4,4)])
            self.assertIsNone(_mixed_streams(parts, [18]))
            self.assertIsNone(_mixed_streams(parts[:3], [100]))

    def test_intact_adjacent_children_of_broken_parent(self):
        a, b = self.graph(True)
        a.bucket(4, addr(2,13), addr(3,5), addr(2,6), addr(3,13))
        expected = b"AABA"
        maps = {hashlib.sha256(LOC).hexdigest(): dict(length=4,
                sha256=hashlib.sha256(expected).hexdigest(), mine_missing=True)}
        info = LobResolver(a, forensic=True, files={3:b}, secure_maps=maps).fragments(LOC)
        self.assertEqual(bytes.fromhex(info["hex"]), expected)
        self.assertIn("partial_parent", str(info["trace"]))

    def test_nested_suffix_and_prefix(self):
        a, b = self.graph(True)
        a.bucket(4, addr(3,5), addr(3,7))
        b.bucket(5, addr(2,6), addr(2,13), addr(3,13))
        b.bucket(7, addr(3,13), addr(2,13), addr(2,6))
        graph = LobResolver(a,forensic=True,files={3:b}).fragments(LOC)["bucket_word_evidence"]
        route, = [r for r in graph["ranges"] if r["root"] == addr(2,4)]
        self.assertEqual(route["leaves"], [addr(2,13),addr(3,13),addr(3,13),addr(2,13)])
        self.assertEqual(len(route["edges"]),6)
        maps = {hashlib.sha256(LOC).hexdigest(): dict(length=4,
                sha256=hashlib.sha256(b"ABBA").hexdigest(), mine_missing=True)}
        info = LobResolver(a,forensic=True,files={3:b},secure_maps=maps).fragments(LOC)
        self.assertEqual(bytes.fromhex(info["hex"]), b"ABBA")
        self.assertIn("partial_parent", str(info["trace"]))

    def test_disconnected_subtrees(self):
        a,b = self.graph(True)
        a.bucket(4,addr(3,5),addr(2,6),addr(3,7))
        b.bucket(5,addr(2,13),addr(3,13),addr(2,13),addr(2,13))
        b.bucket(7,addr(3,13),addr(3,13),addr(2,13),addr(3,13))
        value = b"BBABABAA"
        spec = dict(length=len(value),sha256=hashlib.sha256(value).hexdigest(),mine_missing=True)
        maps = {hashlib.sha256(LOC).hexdigest():spec}
        info = LobResolver(a,forensic=True,files={3:b},secure_maps=maps).fragments(LOC)
        self.assertEqual(info.get("hex"),value.hex())
        spec["sha256"] = "0"*64
        info = LobResolver(a,forensic=True,files={3:b},secure_maps=maps).fragments(LOC)
        self.assertNotIn("hex",info)

    def test_four_detached_routes(self):
        a,b = self.graph(True)
        a.bucket(4,addr(3,5),addr(2,6),addr(3,7),addr(2,6),addr(3,8),addr(2,6),addr(3,9))
        for n,word in enumerate(("ABAA","BBAB","AAAA","BABA"),5):
            b.bucket(n if n==5 else n+1,*(addr(2 if c=="A" else 3,13) for c in word))
        value = b"BABAAAAAABAABBAB"
        spec = dict(length=len(value),sha256=hashlib.sha256(value).hexdigest(),mine_missing=True)
        maps = {hashlib.sha256(LOC).hexdigest():spec}
        info = LobResolver(a,forensic=True,files={3:b},secure_maps=maps).fragments(LOC)
        self.assertEqual(info.get("hex"),value.hex())

    def test_orphan_between_detached_subtrees(self):
        a,b = self.graph(True)
        a.bucket(4,addr(3,5),addr(2,6),addr(3,7))
        b.bucket(5,addr(2,13),addr(3,13),addr(2,13),addr(2,13))
        b.bucket(7,addr(3,13),addr(3,13),addr(2,13),addr(3,13))
        value = b"BBABBABAA"
        spec = dict(length=len(value),sha256=hashlib.sha256(value).hexdigest(),mine_missing=True)
        maps = {hashlib.sha256(LOC).hexdigest():spec}
        info = LobResolver(a,forensic=True,files={3:b},secure_maps=maps).fragments(LOC)
        self.assertEqual(info.get("hex"),value.hex())
        spec["sha256"] = "0"*64
        self.assertNotIn("hex",LobResolver(a,forensic=True,files={3:b},secure_maps=maps).fragments(LOC))

    def test_orphans_outside_detached_routes(self):
        a,b = self.graph(True)
        a.bucket(4,addr(3,5),addr(2,6),addr(3,7))
        b.bucket(5,addr(2,13),addr(3,13),addr(2,13),addr(2,13))
        b.bucket(7,addr(3,13),addr(3,13),addr(2,13),addr(3,13))
        for value in (b"ABBABABAA",b"BBABABAAB",b"ABBABABAAB"):
            spec = dict(length=len(value),sha256=hashlib.sha256(value).hexdigest(),mine_missing=True)
            maps = {hashlib.sha256(LOC).hexdigest():spec}
            info = LobResolver(a,forensic=True,files={3:b},secure_maps=maps).fragments(LOC)
            self.assertEqual(info.get("hex"),value.hex())

    def test_two_internal_orphans(self):
        a,b = self.graph(True)
        a.bucket(4,addr(3,5),addr(2,6),addr(3,7),addr(2,6),addr(3,8))
        for n,word in ((5,"ABAA"),(7,"BBAB"),(8,"BABA")):
            b.bucket(n,*(addr(2 if c=="A" else 3,13) for c in word))
        value = b"BABA"+b"B"+b"ABAA"+b"A"+b"BBAB"
        spec = dict(length=len(value),sha256=hashlib.sha256(value).hexdigest(),mine_missing=True)
        maps = {hashlib.sha256(LOC).hexdigest():spec}
        info = LobResolver(a,forensic=True,files={3:b},secure_maps=maps).fragments(LOC)
        self.assertEqual(info.get("hex"),value.hex())

    def test_nested_window(self):
        a,b = self.graph(True)
        a.bucket(4,addr(3,5),addr(3,7))
        b.bucket(5,addr(2,6),addr(2,13),addr(3,13))
        b.bucket(7,addr(3,13),addr(2,13),addr(2,6))
        info = LobResolver(a,forensic=True,files={3:b}).fragments(LOC)
        from recovery.securefile_routes import candidates
        graph = info["bucket_word_evidence"]
        pieces = [dict(rdba=addr(i,13),stored_hex=v,tail_ok=True) for i,v in ((2,"41"),(3,"42"))]
        self.assertTrue(any(v==b"BB" and t.get("window")== (1,3)
                            for v,t in candidates(graph,pieces)))

    def test_no_join_across_broken_child(self):
        a, b = self.graph(True)
        a.bucket(4, addr(2,13), addr(2,6), addr(3,13))
        graph = LobResolver(a, forensic=True, files={3:b}).fragments(LOC)["bucket_word_evidence"]
        self.assertFalse(graph["ranges"])


class PackedInode(unittest.TestCase):
    def graph(self, size=1, oid=81, broken=False, gap=0):
        a, b = Capture(2,b"A"), Capture(3,b"B",oid)
        a.bucket(4,addr(3,5),addr(2,13))
        raw = b.block(5,0x3d)
        if broken:
            b.bucket(6,addr(3,6))
            struct.pack_into("<I",raw,112,addr(3,6))
        for pos in (81,93+gap):
            raw[pos:pos+12] = b"\x21\0"+struct.pack(">H",size)+b"\1\0\1"+struct.pack(">IB",addr(3,13),1)
        block = OracleBlock(bytes(raw), b.block_size, "<", layout="oracle")
        block.fix_tailchk()
        block.fix_checksum()
        b.blocks[5] = block.data
        return LobResolver(a,forensic=True,files={3:b}).fragments(LOC)["bucket_word_evidence"]

    def test_packed_child_and_word_parent(self):
        graph = self.graph()
        self.assertEqual([d["offset"] for d in graph["inode_candidates"]], [81,93])
        self.assertEqual(graph["routes"][0]["leaves"], [addr(3,13),addr(3,13),addr(2,13)])

    def test_wrong_run_length(self):
        self.assertFalse(self.graph(size=2)["inode_candidates"])

    def test_packed_siblings_survive_cycle(self):
        graph = self.graph(broken=True)
        self.assertEqual(graph["ranges"][0]["leaves"], [addr(3,13)]*2)
        self.assertFalse(self.graph(broken=True,gap=4)["ranges"])


class InodeTree(unittest.TestCase):
    def setUp(self):
        self.a,self.b = Capture(2,b"first"), Capture(3,b"last")
        self.a.bucket(4,addr(3,5))
        self.b.bucket(5,addr(2,6),addr(3,7))
        self.runs = []
        for reader,index,length in ((self.a,6,5),(self.b,7,4)):
            inode = b"\x21\0"+struct.pack(">H",length)+b"\1\0\1"+struct.pack(">IB",addr(reader.fid,13),1)
            self.runs.append(inode)
            raw = reader.block(index,0x3d)
            raw[93:105] = inode
            for n in (index,13):
                block = OracleBlock(bytes(reader.blocks[n]),8192,"<",layout="oracle")
                block.fix_tailchk()
                block.fix_checksum()
                reader.blocks[n] = block.data

    def make(self,loc=LOC,value=b"firstlast",forensic=False):
        maps = {hashlib.sha256(loc).hexdigest():dict(
            length=len(value),sha256=hashlib.sha256(value).hexdigest(),mine_missing=True)}
        return LobResolver(self.a,files={3:self.b},secure_maps=maps,forensic=forensic)

    def test_lost_internal_branch_joint_recovery(self):
        self.b.bucket(5,addr(2,6))
        report = self.make(forensic=True).fragments(LOC)
        self.assertEqual(report.get("ordering_source"),"joined_inode_candidates")
        self.assertEqual(report["inode_roots"],[addr(2,4),addr(3,7)])
        self.assertEqual(self.make().resolve(LOC),b"firstlast")
        self.assertEqual(self.make(value=b"lastfirst").resolve(LOC),b"lastfirst")
        self.assertIsNone(self.make(value=b"firstlost").resolve(LOC))

    def test_three_disconnected_roots(self):
        self.b.bucket(5,addr(2,6))
        c = Capture(4,b"third")
        raw = c.block(8,0x3d)
        raw[93:105] = self.runs[0][:7]+struct.pack(">IB",addr(4,13),1)
        for n in (8,13):
            block = OracleBlock(bytes(c.blocks[n]),8192,"<",layout="oracle")
            block.fix_tailchk()
            block.fix_checksum()
            c.blocks[n] = block.data
        value = b"thirdlastfirst"
        maps = {hashlib.sha256(LOC).hexdigest():dict(length=len(value),
                sha256=hashlib.sha256(value).hexdigest(),mine_missing=True)}
        src = LobResolver(self.a,files={3:self.b,4:c},secure_maps=maps,forensic=True)
        result = src.fragments(LOC)
        self.assertEqual(result.get("inode_roots"),[addr(4,8),addr(3,7),addr(2,4)])
        self.assertEqual(bytes.fromhex(result["hex"]),value)

    def test_three_levels_and_row_unload(self):
        from core.rowdata import decode_column_value,TYPE_BLOB
        result = self.make(forensic=True).fragments(LOC)
        self.assertEqual(result.get("ordering_source"),"bucket_inode_candidate")
        self.assertEqual(result["inode_root"],addr(2,4))
        self.assertEqual(len(result["inode_edges"]),5)
        self.assertEqual(self.make().resolve(LOC), b"firstlast")
        self.assertEqual(decode_column_value(LOC,TYPE_BLOB,lob_resolver=self.make()),
                         "0x"+b"firstlast".hex())

    def test_wrong_digest_or_unbacked_terminal(self):
        self.assertIsNone(self.make(value=b"firstlost").resolve(LOC))
        self.b.bucket(7,addr(3,13))
        self.assertIsNone(self.make().resolve(LOC))

    def test_inline_descriptor_vector(self):
        loc = LOC[:20]+struct.pack(">HBBH",30,64,144,24)+b"".join(self.runs)
        self.assertEqual(self.make(loc).resolve(loc), b"firstlast")
        self.assertIsNone(self.make(loc,value=b"lastfirst").resolve(loc))

    def test_compressed_member_across_bucket_leaves(self):
        value = b"lob"*4000
        packed = zlib.compress(value)
        for reader,index,piece in ((self.a,6,packed[:5]),(self.b,7,packed[5:])):
            for n in (index,13):
                block = OracleBlock(bytes(reader.blocks[n]),8192,"<",layout="oracle")
                if n == index:
                    block.set_u8(95,len(piece) >> 8)
                    block.set_u8(96,len(piece) & 255)
                else:
                    block.set_u8(100,16)
                    block.set_u16(124,len(piece))
                    for i,b in enumerate(piece):
                        block.set_u8(128+i,b)
                block.fix_tailchk()
                block.fix_checksum()
                reader.blocks[n] = block.data
        self.assertEqual(self.make(value=value).resolve(LOC),value)
        self.assertIsNone(self.make(value=value[:-1]).resolve(LOC))

    def test_bucket_cli_export(self):
        import json
        from pathlib import Path
        import subprocess
        import sys
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            out = root/"lob.bin"
            cmd = [sys.executable,"-m","recovery.securefile_inode",LOC.hex(),str(out),
                   "--scan-inodes","2","9"]
            for reader in (self.a,self.b):
                path = root/f"{reader.fid}.dbf"
                path.write_bytes(b"".join(reader.blocks))
                cmd.extend(["--file",str(reader.fid),str(path)])
            cmd.extend(["--sha256","0"*64])
            def run():
                return subprocess.run(cmd,capture_output=True,cwd=Path(__file__).resolve().parents[1])
            self.assertNotEqual(run().returncode,0)
            self.assertFalse(out.exists())
            cmd[-1] = hashlib.sha256(b"firstlast").hexdigest()
            result = run()
            self.assertEqual(result.returncode,0,result.stderr)
            report = json.loads(result.stdout)
            self.assertEqual(report["ordering_source"],"bucket_inode_candidate")
            self.assertTrue(report["integrity_verified"])
            self.assertEqual(out.read_bytes(),b"firstlast")

    def test_cross_owner_tree_cli(self):
        import json,subprocess,sys,tempfile
        from pathlib import Path
        owner = b"otherowner"
        raw = bytearray(self.b.blocks[13])
        raw[84:94] = owner
        block = OracleBlock(bytes(raw),8192,"<",layout="oracle")
        block.fix_tailchk()
        block.fix_checksum()
        self.b.blocks[13] = block.data
        loc = LOC[:10]+owner+struct.pack(">HBBH",18,64,144,12)+self.runs[1]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            out = root/"shared.bin"
            cmd = [sys.executable,"-m","recovery.securefile_inode",LOC.hex(),str(out),
                   "--scan-inodes","2","9","--sha256",hashlib.sha256(b"firstlast").hexdigest()]
            for reader in (self.a,self.b):
                path = root/f"{reader.fid}.dbf"
                path.write_bytes(b"".join(reader.blocks))
                cmd.extend(["--file",str(reader.fid),str(path)])
            cmd.extend(["--shared-lob",loc.hex(),"0"*64])
            def run():
                return subprocess.run(cmd,capture_output=True,cwd=Path(__file__).resolve().parents[1])
            self.assertNotEqual(run().returncode,0)
            self.assertFalse(out.exists())
            cmd[-1] = hashlib.sha256(b"last").hexdigest()
            cmd[3] = (LOC[:20]+struct.pack(">HBBH",18,64,144,12)+self.runs[0]).hex()
            self.assertIn(b"existing direct INODE",run().stderr)
            self.assertFalse(out.exists())
            cmd[3] = LOC.hex()
            result = run()
            self.assertEqual(result.returncode,0,result.stderr)
            info = json.loads(result.stdout)
            self.assertEqual(info["ordering_source"],"shared_bucket_candidate")
            self.assertEqual(info["trace"][1]["owner_lob_id"],owner.hex())
            self.assertEqual(out.read_bytes(),b"firstlast")

    def test_independent_donor_index(self):
        from recovery.securefile_inode import scan_shared
        owner = b"otherowner"
        def install(n,raw):
            block = OracleBlock(bytes(raw),8192,"<",layout="oracle")
            block.fix_tailchk()
            block.fix_checksum()
            self.b.blocks[n] = block.data
        data = bytearray(self.b.blocks[13])
        data[84:94] = owner
        install(13,data)
        def add_root(n):
            raw = self.b.block(n,0x3d)
            raw[81:93] = self.runs[1]
            install(n,raw)
        def read():
            scanner = self.make(forensic=True)
            scanner.expected_rfile = 2
            return scan_shared(scanner,LID,{2:self.a,3:self.b}.get,
                               hashlib.sha256(b"firstlast").hexdigest(),9,
                               [(owner,None,hashlib.sha256(b"last").hexdigest())])
        with self.assertRaisesRegex(ValueError,"owner index"):
            read()
        add_root(8)
        result = read()
        self.assertEqual(result["owner_roots"],{owner.hex():addr(3,8)})
        self.assertEqual(bytes.fromhex(result["hex"]),b"firstlast")
        def automatic(digests):
            scanner = self.make(forensic=True)
            scanner.expected_rfile = 2
            return scan_shared(scanner,LID,{2:self.a,3:self.b}.get,
                               hashlib.sha256(b"firstlast").hexdigest(),9,[],owner_hashes=digests)
        digest = hashlib.sha256(b"last").hexdigest()
        auto = automatic([digest])
        self.assertEqual(auto["owner_roots"],result["owner_roots"])
        self.assertEqual(auto["hex"],result["hex"])
        for invalid in (["0"*64],[digest,digest]):
            with self.assertRaises(ValueError):
                automatic(invalid)
        add_root(9)
        with self.assertRaisesRegex(ValueError,"ambiguous"):
            automatic([digest])
        with self.assertRaisesRegex(ValueError,"ambiguous"):
            read()


class CountedBucket(unittest.TestCase):
    def build(self, length=9, last=13, proof=True, count=2, order=">"):
        a,b = Capture(2,b"first"), Capture(3,b"last")
        a.bucket(4,addr(3,5))
        for reader in (a,b):
            block = OracleBlock(bytes(reader.blocks[13]),8192,"<",layout="oracle")
            block.fix_tailchk()
            block.fix_checksum()
            reader.blocks[13] = block.data
        raw = b.block(5,0x3d)
        vector = struct.pack(order+"BBHBBBIBIB",33,0,length,1,0,count,addr(2,13),1,addr(3,last),1)
        raw[93:93+len(vector)] = vector
        block = OracleBlock(bytes(raw),8192,"<",layout="oracle")
        block.fix_tailchk()
        block.fix_checksum()
        b.blocks[5] = block.data
        maps = {hashlib.sha256(LOC).hexdigest():dict(
            length=9,sha256=hashlib.sha256(b"firstlast").hexdigest(),mine_missing=True)}
        return LobResolver(a,files={3:b},secure_maps=maps if proof else {},forensic=True)

    def test_variable_vector_across_files(self):
        result = self.build().fragments(LOC)
        self.assertEqual(result.get("ordering_source"),"bucket_inode_candidate")
        self.assertEqual(result["inode_edges"][-2:],[(addr(3,5),93,addr(2,13)),
                                                     (addr(3,5),105,addr(3,13))])
        self.assertEqual(bytes.fromhex(result["hex"]),b"firstlast")

    def test_little_endian_bucket_vector(self):
        for count in (0,2):
            result = self.build(count=count,order="<").fragments(LOC)
            self.assertEqual(result.get("ordering_source"),"bucket_inode_candidate")
            self.assertEqual(bytes.fromhex(result["hex"]),b"firstlast")
            graph = self.build(count=count,order="<",proof=False).fragments(LOC)["bucket_word_evidence"]
            self.assertEqual(graph["counted_vectors"][0]["byte_order"],"little")
        broken = self.build(order="<",length=8,proof=False).fragments(LOC)
        self.assertFalse(broken["bucket_word_evidence"].get("counted_vectors"))

    def test_torn_vector_total(self):
        for order in (">","<"):
            result = self.build(length=0,order=order).fragments(LOC)
            self.assertEqual(result.get("ordering_source"),"bucket_inode_candidate")
            self.assertEqual(bytes.fromhex(result["hex"]),b"firstlast")
            graph = self.build(length=0,order=order,proof=False).fragments(LOC)["bucket_word_evidence"]
            self.assertTrue(graph["counted_vectors"][0]["length_inferred"])
        for opts in (dict(count=0),dict(last=14)):
            graph = self.build(length=0,proof=False,**opts).fragments(LOC)["bucket_word_evidence"]
            self.assertFalse(graph.get("counted_vectors"))

    def test_lost_vector_count(self):
        result = self.build(count=0).fragments(LOC)
        self.assertEqual(bytes.fromhex(result["hex"]),b"firstlast")
        graph = self.build(count=0,proof=False).fragments(LOC)["bucket_word_evidence"]
        self.assertTrue(graph["counted_vectors"][0]["count_inferred"])
        for options in (dict(last=14),dict(length=10)):
            broken = self.build(count=0,proof=False,**options).fragments(LOC)
            self.assertFalse(broken["bucket_word_evidence"].get("counted_vectors"))

    def test_vector_is_atomic(self):
        for source in (self.build(8,proof=False),self.build(last=14,proof=False)):
            evidence = source.fragments(LOC)["bucket_word_evidence"]
            self.assertFalse(evidence["inode_candidates"])
            self.assertFalse(evidence.get("counted_vectors"))
