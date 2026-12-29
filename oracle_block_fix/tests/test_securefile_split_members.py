import gzip
import hashlib
import struct
import unittest
import zlib

from recovery.outrow_lob import LOCATOR_PREFIX, LobResolver

LID = b"0123456789"
LOC = LOCATOR_PREFIX + bytes([1, 12, 0, 128, 0, 0]) + LID + bytes([0, 6, 64, 144, 0, 0])
DATA = b"oracle split member" * 30


def sha(data):
    return hashlib.sha256(data).hexdigest()


class File:
    endian = "<"
    block_size = 8192

    def __init__(self, fid, payload):
        page = bytearray(8192)
        page[0], page[20], page[76] = 6, 5, 32
        for pos in (4, 72):
            struct.pack_into("<I", page, pos, (fid << 22) + 2)
        page[84:94] = LID
        struct.pack_into("<H", page, 124, len(payload))
        page[128:128+len(payload)] = payload
        self.page = bytes(page)

    def num_blocks(self):
        return 3

    def read_raw(self, number):
        assert number == 2
        return self.page


def recover(parts, expected=None, spec=None):
    if expected is not None:
        spec = dict(mine_missing=True, length=len(expected), sha256=sha(expected))
    files = {i: File(i, data) for i, data in enumerate(parts, 1)}
    resolver = LobResolver(files.pop(1), files=files, forensic=True,
                           secure_maps={sha(LOC): spec} if spec else {})
    return resolver.fragments(LOC)


class SplitMembers(unittest.TestCase):
    def test_reverse_file_order_and_exact_offsets(self):
        for compress in (gzip.compress, zlib.compress):
            packed = compress(DATA)
            parts = [packed[12:] + b"suffix", b"prefix" + packed[:12]]
            result = recover(parts)
            self.assertFalse(result["ordered"])
            item = result["split_member_candidates"][0]
            self.assertEqual(bytes.fromhex(item["hex"]), DATA)
            self.assertEqual([(p["rdba"] >> 22, p["offset_in_block"], p["stored_length"])
                              for p in item["paths"][0]], [(2, 134, 12), (1, 128, len(packed)-12)])
            self.assertEqual(recover(parts, DATA)["status"], "mapped_verified")

    def test_four_files_and_split_header(self):
        z = zlib.compress(DATA)
        parts = [b"bad"+z[:1], z[8:17], z[1:8], z[17:]]
        self.assertEqual(recover(parts, DATA)["hex"], DATA.hex())

    def test_suffix_only(self):
        z = gzip.compress(DATA)
        parts = [z[:11], z[11:]+zlib.compress(b"other")]
        self.assertEqual(recover(parts, DATA)["hex"], DATA.hex())

    def test_replica_witnesses(self):
        z = zlib.compress(DATA)
        item = recover([b"prefix"+z[:8], z[8:], z[8:]])["split_member_candidates"][0]
        self.assertEqual(len(item["paths"]), 2)

    def test_corrupt_footer_and_wrong_digest(self):
        z = zlib.compress(DATA)
        for tail, expected in [(z[8:-1]+bytes([z[-1]^1]), DATA), (z[8:], b"x"*len(DATA))]:
            result = recover([b"prefix"+z[:8], tail], expected)
            self.assertNotEqual(result["status"], "mapped_verified")
            self.assertNotIn("hex", result)

    def test_missing_leaf_reused_under_two_levels(self):
        z = zlib.compress(DATA)
        edge = dict(node="lost", length=len(DATA), sha256=sha(DATA), repeat=2)
        spec = dict(length=len(DATA)*2, sha256=sha(DATA*2), mine_missing=True,
                    root="root", nodes={"root": dict(children=["branch"]),
                                        "branch": dict(children=[edge])})
        result = recover([b"prefix"+z[:9], z[9:]], spec=spec)
        self.assertEqual(result.get("hex"), (DATA*2).hex(), result.get("error"))
