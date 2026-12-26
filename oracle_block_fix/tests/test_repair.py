"""Repair flow tests: FORCE protection, auto-backup, analyze/fix/scanall."""
from __future__ import annotations

import struct
import unittest
from pathlib import Path

from core import constants as C
from core.blockio import BlockIO
from core.header import DatafileHeader
from repair.engine import RepairEngine
from repair.modify import ModifyEngine

from tests import make_datafile, make_temp_dir, read_block_bytes, write_block_bytes


def corrupt_block(path: Path, block_no: int, blocksize: int = 8192) -> None:
    """Corrupt tailchk + a data byte of a block."""
    data = bytearray(read_block_bytes(path, block_no, blocksize))
    data[-4:] = struct.pack(">I", 0xDEADBEEF)          # bad tailchk
    data[20] ^= 0xFF                                   # bad checksum
    struct.pack_into(">I", data, 4, 0xFFFFFFFF)        # bad rdba
    write_block_bytes(path, block_no, bytes(data), blocksize)


class BlockIOTest(unittest.TestCase):
    def setUp(self):
        self.tmp = make_temp_dir("obf_io_")
        self.file = make_datafile(self.tmp / "test.dbf", nblocks=8)

    def test_open_and_num_blocks(self):
        io = BlockIO(str(self.file))
        io.open()
        self.assertEqual(io.num_blocks(), 8)
        self.assertEqual(io.block_size, 8192)
        self.assertEqual(io.endian, ">")
        io.close()

    def test_detect_block_size(self):
        io = BlockIO(str(self.file), block_size=0)
        io.open()
        self.assertEqual(io.block_size, 8192)
        io.close()

    def test_read_block(self):
        io = BlockIO(str(self.file))
        io.open()
        ob = io.read_block(1)
        self.assertTrue(ob.check_checksum())
        io.close()

    def test_write_requires_force(self):
        io = BlockIO(str(self.file), force=False)
        io.open()
        ob = io.read_block(2)
        with self.assertRaises(C.ProtectionError):
            io.write_block(2, ob.data)
        io.close()

    def test_write_with_force_and_backup(self):
        io = BlockIO(str(self.file), force=True)
        io.open()
        original = io.read_raw(2)
        io.write_block(2, original)
        bakdir = io.bakdir
        io.close()
        self.assertTrue(bakdir.exists())
        backups = list(bakdir.glob("test_blk2_*.bin"))
        self.assertGreaterEqual(len(backups), 1)

    def test_copy_marker_allows_write(self):
        copy = self.tmp / "test.copy.dbf"
        copy.write_bytes(self.file.read_bytes())
        io = BlockIO(str(copy), force=False)
        io.open()
        original = io.read_raw(2)
        io.write_block(2, original)  # should not raise (copy marker)
        io.close()


class RepairEngineTest(unittest.TestCase):
    def setUp(self):
        self.tmp = make_temp_dir("obf_rep_")
        self.file = make_datafile(self.tmp / "test.dbf", nblocks=8)

    def test_analyze_ok_block(self):
        io = BlockIO(str(self.file))
        io.open()
        eng = RepairEngine(io, interactive=False)
        res = eng.analyze_block(2)
        self.assertTrue(res["ok"])
        self.assertEqual(res["tailchk"], "OK")
        self.assertEqual(res["checksum"], "OK")
        self.assertEqual(res["rdba"], "OK")
        io.close()

    def test_analyze_corrupt_block(self):
        corrupt_block(self.file, 2)
        io = BlockIO(str(self.file))
        io.open()
        eng = RepairEngine(io, interactive=False)
        res = eng.analyze_block(2)
        self.assertFalse(res["ok"])
        self.assertNotEqual(res["tailchk"], "OK")
        self.assertNotEqual(res["checksum"], "OK")
        self.assertNotEqual(res["rdba"], "OK")
        io.close()

    def test_fix_requires_force(self):
        corrupt_block(self.file, 2)
        io = BlockIO(str(self.file), force=False)
        io.open()
        eng = RepairEngine(io, interactive=False)
        with self.assertRaises(C.ProtectionError):
            eng.fix_block(2, auto_confirm=True)
        io.close()

    def test_fix_with_force(self):
        corrupt_block(self.file, 2)
        io = BlockIO(str(self.file), force=True)
        io.open()
        eng = RepairEngine(io, interactive=False)
        res = eng.fix_block(2, auto_confirm=True)
        self.assertEqual(res["status"], "FIXED")
        self.assertIn("backup", res)
        after = eng.analyze_block(2)
        self.assertTrue(after["ok"])
        io.close()
        # backup file exists
        bakdir = self.tmp / "bakblk"
        self.assertTrue(any(bakdir.glob("test_blk2_*.bin")))

    def test_fix_ok_block_no_change(self):
        io = BlockIO(str(self.file), force=True)
        io.open()
        eng = RepairEngine(io, interactive=False)
        res = eng.fix_block(2, auto_confirm=True)
        self.assertEqual(res["status"], "OK")
        io.close()

    def test_scan_all_stats(self):
        corrupt_block(self.file, 3)
        corrupt_block(self.file, 4)
        io = BlockIO(str(self.file))
        io.open()
        eng = RepairEngine(io, interactive=False)
        stats = eng.scan_all()
        self.assertGreaterEqual(stats["tailchk"], 2)
        self.assertGreaterEqual(stats["checksum"], 2)
        self.assertGreaterEqual(stats["rdba"], 2)
        io.close()

    def test_analyze_file_length(self):
        io = BlockIO(str(self.file))
        io.open()
        eng = RepairEngine(io, interactive=False)
        results = eng.analyze_file()
        # blocks 2..7 (blocks 0 and 1 are OS/file headers)
        self.assertEqual(len(results), 6)
        io.close()


class ModifyEngineTest(unittest.TestCase):
    def setUp(self):
        self.tmp = make_temp_dir("obf_mod_")
        self.file = make_datafile(self.tmp / "test.dbf", nblocks=8)

    def test_modify_requires_force(self):
        io = BlockIO(str(self.file), force=False)
        io.open()
        eng = ModifyEngine(io)
        with self.assertRaises(C.ProtectionError):
            eng.modify(1, "dbname", "NEWDB")
        io.close()

    def test_modify_dbname(self):
        io = BlockIO(str(self.file), force=True)
        io.open()
        eng = ModifyEngine(io)
        res = eng.modify(1, "dbname", "NEWDB")
        self.assertEqual(res["field"], "dbname")
        # verify persisted
        ob = io.read_block(1)
        self.assertEqual(ob.data[C.KCVFH_OFFSETS["dbnx"][0]:C.KCVFH_OFFSETS["dbnx"][0] + 8]
                         .split(b"\x00")[0].decode(), "NEWDB")
        self.assertTrue(ob.check_checksum())
        io.close()

    def test_modify_dbname_too_long(self):
        io = BlockIO(str(self.file), force=True)
        io.open()
        eng = ModifyEngine(io)
        with self.assertRaises(C.ArgError):
            eng.modify(1, "dbname", "TOOLONGTEXT")
        io.close()

    def test_modify_alias(self):
        io = BlockIO(str(self.file), force=True)
        io.open()
        eng = ModifyEngine(io)
        res = eng.modify(1, "tsname", "USERS")
        self.assertEqual(res["field"], "tsname")
        io.close()

    def test_set_scn_ckpscn(self):
        io = BlockIO(str(self.file), force=True)
        io.open()
        eng = ModifyEngine(io)
        res = eng.set_scn("ckpscn", 9876543210)
        self.assertEqual(res["field"], "csc")
        ob = io.read_block(1)
        hdr = DatafileHeader(ob)
        self.assertEqual(hdr.csc, 9876543210)
        io.close()

    def test_fitsize(self):
        io = BlockIO(str(self.file), force=True)
        io.open()
        eng = ModifyEngine(io)
        res = eng.fitsize()
        self.assertEqual(res["fsz"], io.num_blocks() - 1)
        io.close()


if __name__ == "__main__":
    unittest.main()
