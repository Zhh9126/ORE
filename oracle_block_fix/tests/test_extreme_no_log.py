"""Regression tests for no-log / no-flashback / no-backup recovery gaps.

These were found by running the shipped CLI against real PG16.9, KES V9R3,
MySQL 8.0.46 (binlog disabled), Oracle 19c and DM8 on-disk scenes.  Every
fixture here is built in memory, so the suite stays offline and fast.
"""
from __future__ import annotations

import os
import struct
import tempfile
import unittest
from unittest import mock

from pgrec.catalog import Column
from pgrec.pages import BLOCKSZ, LP_DEAD, Page


def pg_heap_page(bodies, natts=2, xmins=None):
    """One standard 8K PG heap page with real line pointers."""
    blk = bytearray(BLOCKSZ)
    struct.pack_into("<I I H H H H H H I", blk, 0,
                     0, 1, 0, 0, 24, BLOCKSZ, BLOCKSZ, 0x2004, 0)
    upper = BLOCKSZ
    lps = []
    for i, body in enumerate(bodies):
        xmin = (xmins or [1000 + i for i in range(len(bodies))])[i]
        hdr = struct.pack("<I I I H H H H H B",
                          xmin, 0, 0, 0, 0, 1, natts, 0x0002, 24)
        raw = hdr + b"\x00" * (24 - len(hdr)) + body
        upper -= len(raw)
        upper &= ~7
        blk[upper:upper + len(raw)] = raw
        lps.append((upper, len(raw)))
    lower = 24 + 4 * len(lps)
    struct.pack_into("<H H", blk, 12, lower, upper)
    for i, (off, ln) in enumerate(lps):
        struct.pack_into("<I", blk, 24 + 4 * i,
                         (off & 0x7FFF) | (1 << 15) | ((ln & 0x7FFF) << 17))
    return bytes(blk), lps


COLS = [Column("id", 23, 4, 1), Column("val", 23, 4, 2)]


def int_body(i):
    """Two fixed-width int4 columns: no varlena header needed."""
    return struct.pack("<ii", i, i * 10)


class ResidualTupleTest(unittest.TestCase):
    def test_lp_dead_item_forces_deleted_state(self):
        from pgrec.pages import HeapTuple
        raw = bytearray(64)
        struct.pack_into("<I I I H H H H H B", raw, 0,
                         100, 0, 0, 0, 0, 1, 2, 0x0002, 24)
        t = HeapTuple(bytes(raw), 512, lp_dead=True)
        self.assertTrue(t.deleted, "LP_DEAD is authoritative even without "
                                   "an xmax hint bit")

    def test_residual_tuples_find_pruned_versions_below_pd_upper(self):
        bodies = [int_body(i) for i in range(1, 9)]
        blk, lps = pg_heap_page(bodies)
        blk = bytearray(blk)
        # prune the first 3 line pointers: PG zeroes off/len, but the tuple
        # bytes stay in the freed area until the space is reused
        for i in range(3):
            struct.pack_into("<I", blk, 24 + 4 * i, LP_DEAD << 15)
        pg = Page(bytes(blk))
        self.assertEqual(5, len(pg.tuples(include_deleted=True)))
        residual = pg.residual_tuples(expected_natts=2)
        found = {r["offset"] for r in residual}
        self.assertTrue({p for p, _l in lps[:3]} <= found,
                        "pruned (unpointed) versions must still be evidence")
        self.assertTrue({p for p, _l in lps[3:]} <= found)


class NoLogCarveTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="extreme_nolog_")
        self.cols = COLS

    def tearDown(self):
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _write(self, name, data):
        p = os.path.join(self.tmp, name)
        with open(p, "wb") as fh:
            fh.write(data)
        return p

    def test_512_grid_finds_page_at_4k_offset(self):
        from pgrec.carve import carve
        bodies = [int_body(i) for i in range(1, 7)]
        page, _ = pg_heap_page(bodies)
        src = self._write("residual.img", b"\x00" * 4096 + page)
        out = os.path.join(self.tmp, "out.csv")
        res = carve(src, self.cols, out, align=512)
        self.assertEqual(1, res["pages_hit"])
        self.assertEqual(len(bodies), res["rows"])
        with open(out, encoding="utf-8") as fh:
            self.assertIn("4096", fh.read())

    def test_byte_level_scan_does_not_emit_duplicate_or_bogus_rows(self):
        from pgrec.carve import carve
        bodies = [int_body(i) for i in range(1, 9)]
        p0, _ = pg_heap_page(bodies[:4])
        p1, _ = pg_heap_page(bodies[4:])
        blob = os.urandom(512) + p0 + os.urandom(512) + p1
        for align in (512, 1):
            out = os.path.join(self.tmp, "o%d.csv" % align)
            res = carve(self._write("b%d.img" % align, blob),
                        self.cols, out, align=align)
            self.assertEqual(len(bodies), res["rows"],
                             "align=%d produced duplicate/missing rows: %r"
                             % (align, res))

    def test_directory_scan_ignores_foreign_attribute_counts(self):
        from pgrec.carve import carve
        d = os.path.join(self.tmp, "tablespace")
        os.makedirs(d)
        good, _ = pg_heap_page([int_body(3)])
        with open(os.path.join(d, "16384"), "wb") as fh:
            fh.write(good)
        # a catalog-like page has many attributes; the natts gate must
        # keep its tuples out of a 2-column result
        bad, _ = pg_heap_page([int_body(9)], natts=31)
        with open(os.path.join(d, "1259"), "wb") as fh:
            fh.write(bad)
        out = os.path.join(self.tmp, "dir.csv")
        res = carve(d, self.cols, out, align=512)
        self.assertEqual(1, res["rows"], res)


class OrchestratorNoLogTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="orch_nolog_")

    def tearDown(self):
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_detect_pg_heap_and_oracle(self):
        from recovery.orchestrator import detect_file_type
        page, _ = pg_heap_page([struct.pack("<i", 1) + b"a"])
        p = self._write_pg(page)
        self.assertEqual("pg-heap", detect_file_type(p))
        dbf = bytearray(16384 + 64)
        dbf[8192] = 0x0B
        dbf[8193] = 0xA2
        op = os.path.join(self.tmp, "x.dbf")
        with open(op, "wb") as fh:
            fh.write(bytes(dbf))
        self.assertEqual("oracle-datafile", detect_file_type(op))

    def _write_pg(self, page):
        p = os.path.join(self.tmp, "heap")
        with open(p, "wb") as fh:
            fh.write(page)
        return p

    def test_logical_error_triggers_fallback_not_false_success(self):
        from recovery.orchestrator import (DBConn, FileTarget, ProbeResult,
                                           RecoveryPlan, execute, KIND_MYSQL)
        conn = DBConn(KIND_MYSQL, user="root", schema="db")
        pr = ProbeResult(reachable=True, db_online=True, db_kind="mysql")
        physical = RecoveryPlan(strategy="physical", steps=["myscan"])
        plan = RecoveryPlan(strategy="logical", steps=["myflash"],
                            fallback=physical)
        with mock.patch("recovery.orchestrator.probe", return_value=pr), \
             mock.patch("recovery.orchestrator.plan", return_value=plan), \
             mock.patch("recovery.orchestrator._exec_logical",
                        return_value={"error": "no DELETE row events"}):
            res = execute(conn, "delete", os.path.join(self.tmp, "out"))
        self.assertTrue(res.get("fallback_error"),
                        "a failed logical path must not be reported as OK")

    def test_to_file_never_invents_a_db_down_path(self):
        from recovery.orchestrator import DBConn, KIND_MYSQL, _to_file
        self.assertIsNone(_to_file(DBConn(KIND_MYSQL)))


class DmDictionaryRobustnessTest(unittest.TestCase):
    def test_short_catalogue_row_does_not_crash(self):
        from dmrec.dict import _u16, _u32
        self.assertEqual(0, _u16(b"\x00" * 10, 9))
        self.assertEqual(0, _u32(b"\x00" * 10, 8))
        self.assertEqual(0, _u16(b"\x00" * 10, -1))
        self.assertEqual(0x0102, _u16(b"\x01\x02", 0))


if __name__ == "__main__":
    unittest.main()
