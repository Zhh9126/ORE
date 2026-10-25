"""Tests for dmrec.rlog: DM online redo log analysis and tail repair.

The synthetic fixture reproduces the exact incident shape observed on the
live DM8 (2026-10-25): the rlog header claims more packages than reached
the disk, crash recovery dies in PWR collection (-723) and the header
must be rewound to the physical tail.
"""
from __future__ import annotations

import os
import struct
import tempfile
import unittest

from dmrec.rlog import (HEADER_SIZE, OFF_APPLY_LSN, OFF_CHKSUM, OFF_C_LSN,
                        OFF_C_SEQNO, OFF_CLSN, OFF_CLSN_OFF, OFF_DB_MAGIC,
                        OFF_FREE, OFF_G_NEXT_SEQ, OFF_LEN, OFF_NEXT_SEQ,
                        PKG_MAGIC, SLOT_SIZE, analyze, parse_header, repair)


DB_MAGIC = 0x6483F062
CLSN_OFF = HEADER_SIZE          # packages start right after the header
N_PKGS = 6                      # physically present packages
N_LOST = 2                      # slots claimed by the header but zeroed


def _header(free: int, next_seq: int, c_seqno: int, c_lsn: int,
            clsn: int = 500) -> bytearray:
    h = bytearray(HEADER_SIZE)
    h[0:10] = b"DMRLOG7007"
    struct.pack_into("<I", h, OFF_CHKSUM, 0xDEADBEEF)
    struct.pack_into("<H", h, 14, 0)
    struct.pack_into("<I", h, 18, 7)
    struct.pack_into("<I", h, OFF_DB_MAGIC, DB_MAGIC)
    struct.pack_into("<Q", h, OFF_CLSN, clsn)
    struct.pack_into("<I", h, OFF_CLSN_OFF, CLSN_OFF)
    struct.pack_into("<Q", h, OFF_LEN, 268435456)
    struct.pack_into("<Q", h, OFF_FREE, free)
    struct.pack_into("<Q", h, OFF_NEXT_SEQ, next_seq)
    struct.pack_into("<Q", h, OFF_G_NEXT_SEQ, next_seq)
    struct.pack_into("<Q", h, OFF_APPLY_LSN, 0)
    for off in OFF_C_SEQNO:
        struct.pack_into("<Q", h, off, c_seqno)
    for off in OFF_C_LSN:
        struct.pack_into("<Q", h, off, c_lsn)
    return h


def _pkg(slot: int, seq: int, lsn_first: int) -> bytes:
    p = bytearray(SLOT_SIZE)
    struct.pack_into("<I", p, 0, SLOT_SIZE)
    struct.pack_into("<I", p, 8, PKG_MAGIC)
    struct.pack_into("<I", p, 12, DB_MAGIC)
    struct.pack_into("<Q", p, 22, seq + 1)          # next_seq after package
    struct.pack_into("<Q", p, 96, seq)              # package seqno
    struct.pack_into("<Q", p, 104, lsn_first)       # first LSN
    struct.pack_into("<Q", p, 46, lsn_first + 3)    # last LSN
    return bytes(p)


def _incident_file() -> bytes:
    """Crash scene: 6 valid packages, header claiming 2 more (zero slots),
    i.e. 2 packages / ~6 LSNs of log tail lost at the crash."""
    out = bytearray()
    out += _header(free=CLSN_OFF + (N_PKGS + N_LOST) * SLOT_SIZE,
                   next_seq=100 + N_PKGS + N_LOST,
                   c_seqno=100 + N_PKGS + N_LOST - 1,
                   c_lsn=1000 + (N_PKGS + N_LOST - 1) * 10 + 3)
    for k in range(N_PKGS):
        out += _pkg(CLSN_OFF + k * SLOT_SIZE, 100 + k, 1000 + k * 10)
    out += b"\x00" * (N_LOST * SLOT_SIZE)
    return bytes(out)


def _healthy_file() -> bytes:
    out = bytearray()
    out += _header(free=CLSN_OFF + N_PKGS * SLOT_SIZE,
                   next_seq=100 + N_PKGS,
                   c_seqno=100 + N_PKGS - 1,
                   c_lsn=1000 + (N_PKGS - 1) * 10 + 3)
    for k in range(N_PKGS):
        out += _pkg(CLSN_OFF + k * SLOT_SIZE, 100 + k, 1000 + k * 10)
    return bytes(out)


class HeaderTest(unittest.TestCase):
    # golden bytes: first 160 bytes of a real DM8 rlog header (redo02 of
    # the live PROD instance, freshly switched: free=4096, all counters 0)
    GOLDEN = bytes.fromhex(
        "444d524c4f4737303037198ffed0000000000700000062f083640000000000000000000000000000"
        "00000000000000100000000000100000000000000000000000006c070101000000000000e8036c07"
        "0101000000000000e80318088c6f0100000001010108000000000000000000000000000000000062"
        "f0836404000000000000000000000000000000000040000000000000000000000000000000000000")

    def test_golden_field_offsets(self):
        hdr = bytearray(HEADER_SIZE)
        hdr[:len(self.GOLDEN)] = self.GOLDEN
        h = parse_header(bytes(hdr))
        self.assertEqual("7007", h["version"])
        self.assertEqual(3506343705, h["chksum"])
        self.assertEqual(DB_MAGIC, h["db_magic"])
        self.assertEqual(268435456, h["len"])
        self.assertEqual(4096, h["free"])
        self.assertEqual(0, h["clsn"])
        self.assertEqual(0, h["next_seq"])
        self.assertEqual(0, h["c_seqno"])
        self.assertEqual(0, h["c_lsn"])

    def test_rejects_non_rlog(self):
        with self.assertRaises(ValueError):
            parse_header(b"\x00" * HEADER_SIZE)


class AnalyzeTest(unittest.TestCase):
    def test_incident_diagnosed_and_repair_proposed(self):
        with tempfile.NamedTemporaryFile(suffix=".log", delete=False) as fh:
            fh.write(_incident_file())
            path = fh.name
        try:
            rep = analyze(path)
            self.assertEqual(6, rep["packages"])
            self.assertEqual(105, rep["last_seq"])
            self.assertEqual(1053, rep["last_lsn"])
            self.assertTrue(rep["repair"])
            fix = rep["repair"]
            self.assertEqual(CLSN_OFF + N_PKGS * SLOT_SIZE, fix["free"])
            self.assertEqual(106, fix["next_seq"])
            self.assertEqual(106, fix["g_next_seq"])
            self.assertEqual(105, fix["c_seqno"])
            self.assertEqual(1053, fix["c_lsn"])
            self.assertEqual(2, rep["lost"]["packages"])
        finally:
            os.unlink(path)

    def test_healthy_file_needs_no_repair(self):
        with tempfile.NamedTemporaryFile(suffix=".log", delete=False) as fh:
            fh.write(_healthy_file())
            path = fh.name
        try:
            rep = analyze(path)
            self.assertIsNone(rep["repair"])
        finally:
            os.unlink(path)


class RepairTest(unittest.TestCase):
    def test_repair_rewinds_header_to_physical_tail(self):
        with tempfile.NamedTemporaryFile(suffix=".log", delete=False) as fh:
            fh.write(_incident_file())
            path = fh.name
        try:
            rep = repair(path, dmmdf="/nonexistent/dmmdf", apply=True)
            self.assertTrue(rep["patched"])
            # no dmmdf available -> checksum honestly reported as NOT fixed
            self.assertFalse(rep["chksum_ok"])
            h = parse_header(open(path, "rb").read(HEADER_SIZE))
            self.assertEqual(CLSN_OFF + N_PKGS * SLOT_SIZE, h["free"])
            self.assertEqual(106, h["next_seq"])
            self.assertEqual(106, h["g_next_seq"])
            self.assertEqual(105, h["c_seqno"])
            self.assertEqual(1053, h["c_lsn"])
            # now the header matches the physical tail
            rep2 = analyze(path)
            self.assertIsNone(rep2["repair"])
        finally:
            os.unlink(path)


if __name__ == "__main__":                             # pragma: no cover
    unittest.main()
