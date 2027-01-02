import hashlib
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest

from core.oracle import OracleBlock
from recovery.outrow_lob import LobResolver
from recovery.securefile_inode import Extent, short_inode, lobmap, read_runs, bucket_runs

# Numeric layout from the NoCOUG 2014 slide 39 locator. Payload is synthetic.
LOC = bytes.fromhex("00540001010c00800001000000010000001a48a400124090000c21002acf010001018000eb02")
LID = LOC[10:20]
START = (6 << 22) + 235
VALUE = bytes(range(251))*43 + bytes(range(166))
DIGEST = hashlib.sha256(VALUE).hexdigest()


def page(addr, payload, endian="<", lid=LID):
    buf = bytearray(8192)
    buf[0], buf[14], buf[20], buf[76] = 6, 1, 5, 32
    for pos in (4, 72):
        struct.pack_into(endian+"I", buf, pos, addr)
    buf[84:94] = lid
    struct.pack_into(endian+"H", buf, 124, len(payload))
    buf[128:128+len(payload)] = payload
    block = OracleBlock(bytes(buf), len(buf), endian, layout="oracle")
    block.fix_tailchk()
    block.fix_checksum()
    return block.data


class Capture:
    block_size = 8192

    def __init__(self, endian="<"):
        self.endian = endian
        self.blocks = {235: page(START, VALUE[:8060], endian),
                       236: page(START+1, VALUE[8060:], endian)}
        self.reads = []

    def num_blocks(self):
        return 237

    def read_raw(self, n):
        self.reads.append(n)
        return self.blocks.get(n, bytes(8192))


def listing(i, addr, offset, size):
    return (f"LOBID = {LID.hex()}\nEXTENT# = {i}\nrdba = {addr} - 0x {addr:X}\n"
            f"nblks = 1\noffset = {offset}\nlength = {size}\n")


class Direct(unittest.TestCase):
    def test_auto_file(self):
        from recovery.securefile_inode import infer_rfile
        for endian in ("<",">"):
            src = Capture(endian)
            self.assertEqual(infer_rfile(src),6)
            src.blocks[236] = page((7<<22)+236,b"tail",endian)
            with self.assertRaises(ValueError):
                infer_rfile(src)
            src.blocks[236] = bytes(8192)
            with self.assertRaises(ValueError):
                infer_rfile(src)

    def test_counted_locator_cross_file_and_multiblock(self):
        src,peer = Capture(),Capture(">")
        second = (7<<22)+235
        peer.blocks[235] = page(second,b"tail",">")
        vector = struct.pack(">BBHBBBIBIB",33,0,len(VALUE)+4,1,0,2,START,2,second,1)
        loc = LOC[:20]+struct.pack(">HBBH",23,64,144,17)+vector
        spec = {hashlib.sha256(loc).hexdigest():dict(length=len(VALUE)+4,
                sha256=hashlib.sha256(VALUE+b"tail").hexdigest())}
        self.assertEqual(LobResolver(src,files={7:peer},secure_maps=spec).resolve(loc),VALUE+b"tail")
        self.assertIsNone(LobResolver(src,secure_maps=spec).resolve(loc))

    def test_counted_locator_order_and_atomic_length(self):
        src = Capture()
        value = VALUE[8060:] + VALUE[:8060]
        def read(total, last=235, digest=hashlib.sha256(value).hexdigest()):
            vector = struct.pack(">BBHBBBIBIB",33,0,total,1,0,2,START+1,1,(6<<22)+last,1)
            loc = LOC[:20]+struct.pack(">HBBH",23,64,144,17)+vector
            spec = {hashlib.sha256(loc).hexdigest():dict(length=len(value),sha256=digest)}
            return LobResolver(src,secure_maps=spec).resolve(loc)
        self.assertEqual(read(len(value)),value)
        self.assertIsNone(read(len(value)-1))
        self.assertIsNone(read(len(value),237))
        self.assertIsNone(read(len(value),digest="0"*64))

    def test_repeated_tail_across_different_runs(self):
        src = Capture()
        value = VALUE + VALUE[8060:]
        runs = [Extent(0,len(VALUE),START,2), Extent(len(VALUE),len(VALUE)-8060,START+1,1)]
        digest = hashlib.sha256(value).hexdigest()
        result = read_runs(LID,runs,lambda _:src,digest)
        self.assertEqual(bytes.fromhex(result["hex"]),value)
        self.assertEqual(src.reads,[235,236])
        self.assertEqual(result["trace"][-1]["reused_from"],1)
        for expected in (None,"0"*64):
            with self.assertRaises(ValueError):
                read_runs(LID,runs,lambda _:src,expected)
        runs[-1] = Extent(len(VALUE),10,START+1,1)
        with self.assertRaisesRegex(ValueError,"overlapping"):
            read_runs(LID,runs,lambda _:src,digest)

    def test_dump_geometry_and_direct_io(self):
        self.assertEqual(short_inode(LOC[26:]), [Extent(0, 10959, START, 2)])
        for order in ("<", ">"):
            source = Capture(order)
            result = LobResolver(source, forensic=True).fragments(LOC)
            self.assertEqual(result["status"], "inode_candidate")
            self.assertEqual(bytes.fromhex(result["hex"]), VALUE)
            self.assertEqual(source.reads, [235, 236])

    def test_peer_and_digest(self):
        spec = {hashlib.sha256(LOC).hexdigest(): dict(length=len(VALUE), sha256=DIGEST,
                                                       mine_missing=True)}
        base = Capture()
        result = LobResolver(base, files={6: Capture()}, forensic=True, secure_maps=spec).fragments(LOC)
        self.assertEqual(result["status"], "mapped_verified")
        self.assertEqual(result["ordering_source"], "short_inode")
        self.assertFalse(base.reads)

    def test_unload_requires_independent_digest(self):
        from core.rowdata import decode_column_value, TYPE_BLOB
        from recovery.unloader import Unloader
        key = hashlib.sha256(LOC).hexdigest()
        for digest in (None, "0"*64, DIGEST):
            spec = {key: dict(length=len(VALUE), sha256=digest)} if digest else {}
            loader = Unloader(Capture(), secure_maps=spec, lob_files={6: Capture()})
            value = decode_column_value(LOC, TYPE_BLOB, blob_limit=5, lob_resolver=loader.lob)
            self.assertEqual(value, "0x0001020304...(truncated 5/10959 bytes)"
                             if digest == DIGEST else "0x"+LOC.hex())

    def test_candidate_review(self):
        from core.heap_mine import _review_reasons
        lob = LobResolver(Capture(), forensic=True).fragments(LOC)
        self.assertIn("lob_inode_candidate", _review_reasons({"rows": [{"lobs": {"1": lob}}]}))

    def test_cli_native(self):
        with tempfile.TemporaryDirectory() as tmp:
            dbf, out = Path(tmp)/"file.dbf", Path(tmp)/"out"
            dbf.write_bytes(bytes(235*8192)+b"".join(Capture().blocks.values()))
            result = subprocess.run([sys.executable, "-m", "recovery.securefile_inode",
                                     LOC.hex(), str(out), "--file", "6", str(dbf), "--sha256", DIGEST],
                                    cwd=Path(__file__).resolve().parents[1], capture_output=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(out.read_bytes(), VALUE)
            self.assertEqual(json.loads(result.stdout)["ordering_source"], "short_inode")

    def test_cli_native_auto(self):
        with tempfile.TemporaryDirectory() as tmp:
            dbf, out = Path(tmp)/"file.dbf", Path(tmp)/"out"
            dbf.write_bytes(bytes(235*8192)+b"".join(Capture().blocks.values()))
            result = subprocess.run([sys.executable, "-m", "recovery.securefile_inode",
                                     LOC.hex(), str(out), "--file", "auto", str(dbf), "--sha256", DIGEST],
                                    cwd=Path(__file__).resolve().parents[1], capture_output=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(out.read_bytes(), VALUE)
            self.assertEqual(json.loads(result.stdout)["ordering_source"], "short_inode")

    def test_damage(self):
        for idx in (0, 4, 14, 20, 72, 76, 84, 100, 124, 128, -1):
            capture = Capture()
            raw = bytearray(capture.blocks[236])
            raw[idx] ^= 1
            capture.blocks[236] = bytes(raw)
            with self.subTest(idx=idx), self.assertRaises(ValueError):
                read_runs(LID, short_inode(LOC[26:]), lambda _: capture)
        for bad in (page(START+1, VALUE[8060:], lid=b"x"*10),
                    page(START+1, VALUE[8060:-1]), page(START, VALUE[8060:])):
            capture.blocks[236] = bad
            with self.assertRaises(ValueError):
                read_runs(LID, short_inode(LOC[26:]), lambda _: capture)

    def test_foreign_or_inconsistent_map(self):
        row = listing(0, START, 0, 10)
        for bad in (row+row, row.replace(LID.hex(), "00"*10), row+"HOLE? = y\n",
                    row+"File = 5\n", row.replace("18000EB", "18000EA"), listing(1, START, 0, 10)):
            with self.assertRaises(ValueError):
                lobmap(bad, LID)
        for runs in ([Extent(1, 10, START, 1)], [Extent(0, 10, START, 2)],
                     [Extent(0, 1, START, 1), Extent(1, 2, START, 1)]):
            with self.assertRaises(ValueError):
                read_runs(LID, runs, lambda _: Capture())

    def test_cli_counted_locator(self):
        vector = struct.pack(">BBHBBBIBIB",33,0,7,1,0,2,START,1,START+1,1)
        loc = LOC[:20]+struct.pack(">HBBH",23,64,144,17)+vector
        with tempfile.TemporaryDirectory() as tmp:
            source,out = Path(tmp)/"input.dbf",Path(tmp)/"blob"
            original = bytes(235*8192)+page(START,b"abc")+page(START+1,b"defg")
            source.write_bytes(original)
            cmd = [sys.executable,"-m","recovery.securefile_inode",loc.hex(),str(out),
                   "--file","6",str(source),"--sha256",hashlib.sha256(b"abcdefg").hexdigest()]
            result = subprocess.run(cmd,cwd=Path(__file__).resolve().parents[1],capture_output=True)
            self.assertEqual(result.returncode,0,result.stderr)
            self.assertEqual(json.loads(result.stdout)["ordering_source"],"counted_inode_candidate")
            self.assertEqual(out.read_bytes(),b"abcdefg")
            self.assertEqual(source.read_bytes(),original)

    def test_cli_multifile(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            out = root/"out.bin"
            second = (7 << 22) + 3
            mapping = root/"map"
            mapping.write_text(listing(1, second, 3, 4)+listing(0, START, 0, 3))
            cmd = [sys.executable, "-m", "recovery.securefile_inode", LOC.hex(), str(out),
                   "--lobmap", str(mapping)]
            for n, addr, data in [(6, START, b"abc"), (7, second, b"defg")]:
                path = root/str(n)
                path.write_bytes(bytes((addr & 0x3fffff)*8192)+page(addr, data))
                cmd.extend(["--file", str(n), str(path)])
            cmd.extend(["--sha256", "0"*64])
            def run():
                return subprocess.run(cmd, cwd=Path(__file__).resolve().parents[1], capture_output=True)
            cmd[3] = (LOC[:26]+bytes(12)).hex()
            self.assertIn(b"digest mismatch", run().stderr)
            self.assertFalse(out.exists())
            cmd[3] = LOC.hex()
            cmd[-1] = hashlib.sha256(b"abcdefg").hexdigest()
            result = run()
            self.assertIn(b"contradicts", result.stderr)
            self.assertFalse(out.exists())
            # An opaque locator supplies identity only. Ordering comes from the listing.
            cmd[3] = (LOC[:26]+bytes(12)).hex()
            result = run()
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertTrue(json.loads(result.stdout)["integrity_verified"])
            self.assertEqual(out.read_bytes(), b"abcdefg")
            out.write_bytes(b"keep")
            self.assertNotEqual(run().returncode, 0)
            self.assertEqual(out.read_bytes(), b"keep")


class Transformed(unittest.TestCase):
    def setUp(self):
        import gzip, zlib
        self.src = Capture()
        self.value = b"x" * 20000 + b"end"
        self.packed = zlib.compress(self.value[:-3]) + gzip.compress(b"end")
        self.runs = []
        for i, data in enumerate((self.packed[:1], self.packed[1:])):
            block = OracleBlock(page(START+i, data),8192,"<",layout="oracle")
            block.set_u8(100,16)
            block.fix_checksum()
            self.src.blocks[235+i] = block.data
            self.runs.append(Extent(i,len(data),START+i,1))

    def test_repeat_compressed_split_members(self):
        runs = self.runs + [r._replace(offset=r.offset+len(self.packed)) for r in self.runs]
        digest = hashlib.sha256(self.value*2).hexdigest()
        result = read_runs(LID,runs,lambda _:self.src,digest,logical_length=len(self.value)*2)
        self.assertEqual(bytes.fromhex(result["hex"]),self.value*2)
        self.assertEqual(result["compressed_members"],4)
        self.assertEqual(result["repeated_blocks"],2)
        self.assertEqual(self.src.reads,[235,236])

    def test_direct_unload(self):
        desc = b"".join(b"\x21\0"+struct.pack(">H",r.length)+b"\1\0\1"+
                        struct.pack(">IB",r.rdba,1) for r in self.runs)
        loc = LOC[:20]+struct.pack(">HBBH",30,64,144,24)+desc
        spec = {hashlib.sha256(loc).hexdigest():dict(length=len(self.value),
                sha256=hashlib.sha256(self.value).hexdigest())}
        self.assertEqual(LobResolver(self.src,secure_maps=spec).resolve(loc),self.value)

    def test_truncation_limit_untrusted_and_mismatch(self):
        for runs,digest,limit in [(self.runs[:1],"0"*64,100),
                                  (self.runs,"0"*64,20003),(self.runs,"0"*64,2),
                                  (self.runs,None,None)]:
            with self.assertRaises(ValueError):
                read_runs(LID,runs,lambda _:self.src,digest,logical_length=limit)

class BucketDescriptorGuards(unittest.TestCase):
    def test_duplicate_descriptor_key_is_rejected(self):
        descriptor = dict(bucket=100,offset=32,rdba=200,blocks=1,length=3)
        graph = dict(inode_candidates=[descriptor,dict(descriptor,rdba=201)],
                     routes=[dict(root=100,edges=[(100,32,200)],leaves=[200])])
        with self.assertRaisesRegex(ValueError,"duplicate or conflicting"):
            list(bucket_runs(graph))

    def test_descriptor_bounds_are_rejected(self):
        for descriptor in (dict(bucket=0,offset=32,rdba=200,blocks=1,length=3),
                           dict(bucket=100,offset=8190,rdba=200,blocks=1,length=3),
                           dict(bucket=100,offset=32,rdba=200,blocks=0,length=3)):
            graph = dict(inode_candidates=[descriptor],routes=[])
            with self.assertRaisesRegex(ValueError,"descriptor"):
                list(bucket_runs(graph))

    def test_bucket_routes_reject_duplicate_edges_and_ambiguous_leaves(self):
        descriptor = dict(bucket=100, offset=32, rdba=200, blocks=1, length=3)
        edge = (100, 32, 200)
        for route in (
            dict(root=100, edges=[edge, edge], leaves=[200]),
            dict(root=100, edges=[edge], leaves=[200, 200]),
            dict(root=100, edges=[(100, 32, 0)], leaves=[0]),
        ):
            with self.assertRaises(ValueError):
                list(bucket_runs(dict(inode_candidates=[descriptor], routes=[route])))

    def test_bucket_routes_reject_unbounded_or_malformed_graphs(self):
        for graph in (
            dict(inode_candidates=[], routes=[None]),
            dict(inode_candidates=[], routes=[dict(edges=[], leaves=[200])]),
            dict(inode_candidates=[], routes=[dict(edges=[(100, 32)], leaves=[200])]),
        ):
            with self.assertRaises(ValueError):
                list(bucket_runs(graph))

    def test_bucket_routes_require_rooted_acyclic_connected_graphs(self):
        descriptor = dict(bucket=100, offset=32, rdba=200, blocks=1, length=3)
        routes = (
            dict(root=100, object_id=7, edges=[(100, 32, 200), (200, 40, 100)],
                 leaves=[100]),
            dict(root=100, object_id=7, edges=[(100, 32, 200), (300, 40, 400)],
                 leaves=[200, 400]),
            dict(root=100, object_id=7,
                 edges=[(100, 32, 200), (100, 40, 200)], leaves=[200, 200]),
            dict(root=999, object_id=7, edges=[(100, 32, 200)], leaves=[200]),
        )
        for route in routes:
            with self.subTest(route=route), self.assertRaises(ValueError):
                list(bucket_runs(dict(inode_candidates=[descriptor], routes=[route])))


class Shared(unittest.TestCase):
    def setUp(self):
        from recovery.securefile_inode import read_shared
        self.src = Capture()
        self.owner = b"otherowner"
        self.src.blocks[235] = page(START,b"abc")
        self.src.blocks[236] = page(START+1,b"xy",lid=self.owner)
        self.runs = [Extent(0,3,START,1),Extent(3,2,START+1,1),Extent(5,2,START+1,1)]
        self.donor = (self.owner,[Extent(0,2,START+1,1)],hashlib.sha256(b"xy").hexdigest())
        self.digest = hashlib.sha256(b"abcxyxy").hexdigest()
        self.read = lambda donors: read_shared(LID,self.runs,lambda _:self.src,self.digest,donors)

    def test_donor_and_reuse(self):
        result = self.read([self.donor])
        self.assertEqual(bytes.fromhex(result["hex"]),b"abcxyxy")
        self.assertEqual(result["trace"][2]["donor_sha256"],self.donor[2])
        self.assertEqual(self.src.reads,[236,235,236])

    def test_conflicts_and_partial_matches(self):
        with self.assertRaises(ValueError):
            read_runs(LID,self.runs,lambda _:self.src,self.digest)
        for donors in ([self.donor,self.donor],[(*self.donor[:2],"0"*64)]):
            with self.assertRaises(ValueError):
                self.read(donors)
        self.runs[1:] = [Extent(3,1,START+1,1)]
        with self.assertRaisesRegex(ValueError,"identical"):
            self.read([self.donor])

    def test_split_leaf_boundaries_between_owners(self):
        donor = b"A"*8060+b"xy"
        self.src.blocks[236] = page(START+1,donor[:8060],lid=self.owner)
        self.src.blocks[237] = page(START+2,donor[8060:],lid=self.owner)
        self.src.num_blocks = lambda: 238
        self.runs[1:] = [Extent(3,8060,START+1,1), Extent(8063,2,START+2,1)]
        self.digest = hashlib.sha256(b"abc"+donor).hexdigest()
        proof = (self.owner,[Extent(0,8062,START+1,2)],hashlib.sha256(donor).hexdigest())
        result = self.read([proof])
        self.assertEqual(bytes.fromhex(result["hex"]),b"abc"+donor)
        self.assertEqual([part["owner_lob_id"] for part in result["trace"]],
                         [LID.hex(),self.owner.hex(),self.owner.hex()])
        self.digest = "0"*64
        with self.assertRaises(ValueError):
            self.read([proof])

    def test_changed_between_reads(self):
        def read(n):
            if n == 235:
                self.src.blocks[236] = page(START+1,b"zz",lid=self.owner)
            return self.src.blocks[n]
        self.src.read_raw = read
        with self.assertRaisesRegex(ValueError,"changed"):
            self.read([self.donor])

    def test_shared_lob_cli(self):
        def locator(lid,runs):
            raw = b"".join(b"\x21\0"+struct.pack(">H",r.length)+b"\1\0\1"+
                           struct.pack(">IB",r.rdba,r.blocks) for r in runs)
            return (LOC[:10]+lid+struct.pack(">HBBH",len(raw)+6,64,144,len(raw))+raw).hex()
        with tempfile.TemporaryDirectory() as tmp:
            src,out = Path(tmp)/"lob.dbf",Path(tmp)/"result.bin"
            src.write_bytes(bytes(235*8192)+self.src.blocks[235]+self.src.blocks[236])
            cmd = [sys.executable,"-m","recovery.securefile_inode",locator(LID,self.runs),
                   str(out),"--file","6",str(src),"--sha256",self.digest,"--shared-lob",
                   locator(*self.donor[:2]),self.donor[2]]
            result = subprocess.run(cmd,cwd=Path(__file__).resolve().parents[1],capture_output=True)
            self.assertEqual(result.returncode,0,result.stderr)
            self.assertEqual(out.read_bytes(),b"abcxyxy")

class RebuildLeafOrder(unittest.TestCase):
    def setUp(self):
        a = dict(bucket=300,offset=9000,rdba=400,blocks=2,length=9000)
        b = dict(bucket=200,offset=40,rdba=500,blocks=1,length=4)
        self.route = dict(root=100,object_id=7,edges=[
            (200,40,500),(100,60,200),(300,9000,401),(300,9000,400),
            (100,20,101),(101,32,300)])
        self.graph = dict(bucket_sizes={300:16384},routes=[self.route],
                          inode_candidates=[a,b,dict(a)])

    def test_unordered_siblings_and_missing_leaf_vector(self):
        (route,runs), = bucket_runs(self.graph)
        self.assertEqual(route["leaves"],[400,401,500])
        self.assertEqual(runs,[Extent(0,9000,400,2),Extent(9000,4,500,1)])

    def test_refuse_wrong_leaf_order_or_multiple_parents(self):
        self.route["leaves"] = [500,400,401]
        with self.assertRaisesRegex(ValueError,"order"):
            list(bucket_runs(self.graph))
        self.route["edges"].append((101,64,200))
        with self.assertRaisesRegex(ValueError,"shared"):
            list(bucket_runs(self.graph))

    def test_reused_leaf_in_two_separate_slots(self):
        self.route["edges"].append((200,56,500))
        self.graph["inode_candidates"].append(dict(self.graph["inode_candidates"][1],offset=56))
        (route,runs), = bucket_runs(self.graph)
        self.assertEqual(route["leaves"], [400,401,500,500])
        self.assertEqual(runs[-1],Extent(9004,4,500,1))


class BucketIdentityValidation(unittest.TestCase):
    def test_bucket_size_map_rejects_conflicting_numeric_key_forms(self):
        descriptor = dict(bucket=100, offset=32, rdba=200, blocks=1, length=3)
        route = dict(root=100, object_id=7, edges=[(100,32,200)], leaves=[200])
        graph = dict(bucket_sizes={100:4096, "100":8192},
                     inode_candidates=[descriptor], routes=[route])
        with self.assertRaisesRegex(ValueError, "duplicate or out-of-range"):
            list(bucket_runs(graph))

    def test_bucket_size_map_rejects_noncanonical_identity_and_bool_size(self):
        descriptor = dict(bucket=100, offset=32, rdba=200, blocks=1, length=3)
        route = dict(root=100, object_id=7, edges=[(100,32,200)], leaves=[200])
        for sizes in ({"0100":4096}, {True:4096}, {100:True}, {100:12345}):
            with self.subTest(sizes=sizes), self.assertRaises(ValueError):
                list(bucket_runs(dict(bucket_sizes=sizes,
                    inode_candidates=[descriptor], routes=[route])))
