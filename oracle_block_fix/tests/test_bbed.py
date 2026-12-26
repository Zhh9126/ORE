"""Tests for the BBED-compatible interactive session (cli.bbed)."""
from __future__ import annotations

import struct
import unittest

from core import constants as C
from core.blockio import BlockIO
from core.rowdata import TableDataBlock

from tests import (make_datafile, make_temp_dir, read_block_bytes,
                   write_block_bytes)
from tests.test_rowdata import build_table_block, put_block

from cli.bbed import BbedSession


class BbedTestBase(unittest.TestCase):
    def setUp(self):
        self.dir = make_temp_dir()
        self.file = make_datafile(self.dir / "b1.dbf.copy", nblocks=8)
        self.file2 = make_datafile(self.dir / "b2.dbf.copy", nblocks=8,
                                   dbname="DB2")
        rows = [[b"\xc3\x02\x18\x2e", b"HELLO"],
                [b"\xc1\x02", None, bytes([120, 126, 9, 2, 15, 31, 6])]]
        put_block(self.file, 4, build_table_block(sid=777, table_rows=[rows],
                                                  block_no=4))
        self.session = BbedSession([str(self.file), str(self.file2)],
                                   password="bbed")

    def tearDown(self):
        self.session.close()
        import shutil
        shutil.rmtree(self.dir, ignore_errors=True)

    def run_cmds(self, *cmds):
        out = []
        for c in cmds:
            out.extend(self.session.execute(c))
        return out


class TestBbedBrowse(BbedTestBase):
    def test_set_dba_and_show(self):
        out = self.run_cmds("SET DBA 0,4", "SHOW")
        text = "\n".join(out)
        self.assertIn("DBA 0, block 4", text)
        self.assertIn("MODE       BROWSE", text)

    def test_map_on_table_block(self):
        out = self.run_cmds("SET DBA 0,4", "MAP")
        text = "\n".join(out)
        self.assertIn("ktbbh", text)
        self.assertIn("sid=777", text)
        self.assertIn("rows=2", text)
        self.assertIn("slot=0", text)

    def test_print_symbol(self):
        out = self.run_cmds("SET DBA 0,4", "PRINT kcbh.type")
        self.assertIn("kcbh.type = 2", "\n".join(out))

    def test_print_oracle_number(self):
        # row 1 col 0 = 1 (C1 02) followed by a NULL length byte (0x00),
        # which terminates the raw-offset /n decode cleanly
        out = self.run_cmds("SET DBA 0,4", "FIND /x c10200", "PRINT /n")
        self.assertIn("found at offset", "\n".join(out))
        self.assertIn("1", "\n".join(out))

    def test_examine_rows(self):
        out = self.run_cmds("SET DBA 0,4", "EXAMINE /2r")
        text = "\n".join(out)
        self.assertIn("12345", text)
        self.assertIn("HELLO", text)
        self.assertIn("NULL", text)
        self.assertIn("2026-09-02 14:30:05", text)

    def test_print_date(self):
        data = read_block_bytes(self.file, 4)
        date_off = data.find(bytes([120, 126, 9, 2, 15, 31, 6]))
        self.assertGreaterEqual(date_off, 0)
        out = self.run_cmds("SET DBA 0,4", "SET OFFSET %d" % date_off,
                            "PRINT /t")
        self.assertIn("2026-09-02 14:30:05", "\n".join(out))

    def test_dump(self):
        out = self.run_cmds("SET DBA 0,4", "SET OFFSET 0", "SET COUNT 32",
                            "DUMP")
        self.assertEqual(len(out), 2)  # 32 bytes = 2 lines of 16
        self.assertTrue(out[0].startswith("000000"))

    def test_find_char(self):
        out = self.run_cmds("SET DBA 0,4", "FIND /c HELLO")
        self.assertIn("found at offset", "\n".join(out))

    def test_find_not_found(self):
        out = self.run_cmds("SET DBA 0,4", "FIND /c NOSUCH")
        self.assertIn("search string not found", "\n".join(out))

    def test_verify_ok(self):
        out = self.run_cmds("SET DBA 0,4", "VERIFY")
        self.assertIn("Block 4 is OK", "\n".join(out))

    def test_verify_corrupt_codes(self):
        # corrupt the block: seq=0xFF (Oracle's corrupt marker) + zeroed
        # checksum (the block has KCBHFCKV set from fix_checksum)
        data = bytearray(read_block_bytes(self.file, 4))
        data[14] = 0xFF
        data[16:18] = b"\x00\x00"
        write_block_bytes(self.file, 4, bytes(data))
        out = self.run_cmds("SET DBA 0,4", "VERIFY")
        text = "\n".join(out)
        self.assertIn("Block 4 is corrupt", text)
        self.assertIn("Checksum is incorrect", text)

    def test_info_lists_files(self):
        out = self.run_cmds("INFO")
        text = "\n".join(out)
        self.assertIn("b1.dbf.copy", text)
        self.assertIn("b2.dbf.copy", text)
        self.assertIn("*", text)

    def test_push_pop(self):
        out = self.run_cmds("SET DBA 0,4", "SET OFFSET 16", "PUSH",
                            "SET DBA 1,2", "POP")
        text = "\n".join(out)
        self.assertIn("pushed (file=0 block=4 offset=16)", text)
        self.assertIn("file=0 block=4 offset=16", text)

    def test_pop_empty_stack(self):
        out = self.run_cmds("POP")
        self.assertIn("location stack is empty", "\n".join(out))

    def test_edit_blocked_in_browse(self):
        out = self.run_cmds("SET DBA 0,4", "MODIFY /c XX OFFSET 100")
        self.assertIn("editing not allowed in BROWSE mode", "\n".join(out))

    def test_help_all(self):
        out = self.run_cmds("HELP ALL")
        text = "\n".join(out)
        self.assertIn("SET DBA", text)
        self.assertIn("SUM [ DBA", text)
        self.assertIn("CORRUPT", text)


class TestBbedEdit(BbedTestBase):
    def test_wrong_password(self):
        s = BbedSession([str(self.file)], password="nope")
        try:
            out = s.execute("SET MODE EDIT")
            self.assertIn("Invalid password", "\n".join(out))
        finally:
            s.close()

    def test_modify_assign_sum_apply_undo(self):
        out = self.run_cmds(
            "SET DBA 0,4", "SET MODE EDIT",
            "MODIFY /c ZZ OFFSET 100",
        )
        text = "\n".join(out)
        self.assertIn("modified 2 byte(s) at offset 100", text)
        # BBED semantics: MODIFY writes raw bytes WITHOUT touching the
        # checksum (SUM APPLY is the explicit step for that)
        io = BlockIO(self.file)
        io.open()
        try:
            data = io.read_raw(4)
            self.assertEqual(data[100:102], b"ZZ")
            self.assertFalse(io.read_block(4).check_checksum())
        finally:
            io.close()

    def test_assign_symbol_range_check(self):
        out = self.run_cmds("SET DBA 0,4", "SET MODE EDIT",
                            "ASSIGN kcbh.seq=70000")
        self.assertIn("out of range", "\n".join(out))

    def test_undo_restores_before_image(self):
        io = BlockIO(self.file)
        io.open()
        try:
            before = io.read_raw(4)
        finally:
            io.close()
        self.run_cmds("SET DBA 0,4", "SET MODE EDIT",
                      "MODIFY /c ABC OFFSET 200", "UNDO")
        io = BlockIO(self.file)
        io.open()
        try:
            self.assertEqual(io.read_raw(4), before)
        finally:
            io.close()

    def test_sum_apply_fixes_checksum(self):
        # corrupt checksum, then SUM APPLY must fix it
        data = bytearray(BlockIO(self.file).open().read_raw(4))
        data[16:18] = b"\x00\x00"
        put_block(self.file, 4, bytes(data))
        out = self.run_cmds("SET DBA 0,4", "SET MODE EDIT", "SUM APPLY")
        text = "\n".join(out)
        self.assertIn("Checksum applied", text)
        io = BlockIO(self.file)
        io.open()
        try:
            self.assertTrue(io.read_block(4).check_checksum())
        finally:
            io.close()

    def test_corrupt_marks_block(self):
        self.run_cmds("SET DBA 0,4", "SET MODE EDIT", "CORRUPT")
        io = BlockIO(self.file)
        io.open()
        try:
            ob = io.read_block(4)
            self.assertFalse(ob.check_tailchk())
            self.assertEqual(ob.tailchk_actual(), 0xDEADBEEF)
        finally:
            io.close()

    def test_copy_between_files(self):
        out = self.run_cmds("SET MODE EDIT", "COPY FILE 0 BLOCK 4 TO "
                            "FILE 1 BLOCK 6")
        self.assertIn("copied file 0 block 4 -> file 1 block 6",
                      "\n".join(out))
        io = BlockIO(self.file2)
        io.open()
        try:
            src = BlockIO(self.file)
            src.open()
            try:
                self.assertEqual(io.read_raw(6), src.read_raw(4))
            finally:
                src.close()
        finally:
            io.close()

    def test_revert_from_backup(self):
        self.run_cmds("SET DBA 0,4", "SET MODE EDIT", "CORRUPT", "REVERT")
        io = BlockIO(self.file)
        io.open()
        try:
            # reverted from the bakblk before-image: tailchk valid again
            self.assertTrue(io.read_block(4).check_tailchk())
        finally:
            io.close()


if __name__ == "__main__":
    unittest.main()
