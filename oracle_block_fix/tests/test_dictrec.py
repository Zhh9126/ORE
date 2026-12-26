"""Dictionary recovery tests: scantab / undel* on a minimal TAB$ sample."""
from __future__ import annotations

import csv
import struct
import unittest
from pathlib import Path

from core import constants as C
from core.blockio import BlockIO
from recovery.dictrec import DictRecovery

from tests import add_row, make_datafile, make_temp_dir, read_block_bytes, write_block_bytes


class DictRecoveryTest(unittest.TestCase):
    def setUp(self):
        self.tmp = make_temp_dir("obf_dict_")
        self.file = make_datafile(self.tmp / "dict.dbf", nblocks=8)

    def _install_rows(self):
        # active row + deleted row in block 3
        add_row(self.file, 3, 1001, "EMP", flag=0x2C, offset=512)
        add_row(self.file, 3, 1002, "DEPT", flag=0x3C, offset=640)
        add_row(self.file, 4, 2001, "BONUS", flag=0x2C, offset=512)

    def test_scantab_finds_rows(self):
        self._install_rows()
        io = BlockIO(str(self.file))
        io.open()
        rec = DictRecovery(io)
        rows = rec.scantab()
        names = [r["name"] for r in rows]
        self.assertIn("EMP", names)
        self.assertIn("DEPT", names)
        self.assertIn("BONUS", names)
        deleted = [r for r in rows if r["deleted"]]
        self.assertEqual(len(deleted), 1)
        io.close()

    def test_scantab_csv_output(self):
        self._install_rows()
        io = BlockIO(str(self.file))
        io.open()
        rec = DictRecovery(io)
        out = self.tmp / "scantab_out"
        rows = rec.scantab(output=str(out))
        self.assertEqual(len(rows), 3)
        csv_file = out.with_name(out.stem + "_tab.csv")
        io.close()

    def test_undel_tab_without_force_only_csv(self):
        self._install_rows()
        io = BlockIO(str(self.file), force=False)
        io.open()
        rec = DictRecovery(io, force=False)
        res = rec.undel_tab(output_dir=str(self.tmp / "out"), force=False)
        self.assertEqual(res["recovered"], 0)
        self.assertFalse(res["written_back"])
        io.close()

    def test_undel_tab_with_force(self):
        self._install_rows()
        io = BlockIO(str(self.file), force=True)
        io.open()
        rec = DictRecovery(io, force=True)
        res = rec.undel_tab(output_dir=str(self.tmp / "out"), force=True)
        self.assertEqual(res["recovered"], 1)
        self.assertTrue(res["written_back"])
        io.close()
        # the deleted row's flag must now be 0x2c in block 3
        blk = read_block_bytes(self.file, 3)
        self.assertEqual(blk[640], 0x2C)
        # CSV written
        csv_files = list((self.tmp / "out").glob("dict_tab_*.csv"))
        self.assertGreaterEqual(len(csv_files), 1)

    def test_undel_dict(self):
        self._install_rows()
        io = BlockIO(str(self.file), force=True)
        io.open()
        rec = DictRecovery(io, force=True)
        res = rec.undel_dict(output_dir=str(self.tmp / "out"), force=True)
        self.assertEqual(res["total_recovered"], 1)
        io.close()


if __name__ == "__main__":
    unittest.main()
