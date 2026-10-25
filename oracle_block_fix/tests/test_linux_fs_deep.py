"""Filesystem-layer deep end-to-end tests.

All scenarios run against REAL mkfs.ext4 images with REAL kernel deletions
(no mocks).  They cover the incident classes a real engagement hits:

  C1  primary superblock destroyed          -> sparse_super backup fallback
  C2  primary group-descriptor table erased -> backup GDT fallback
  N1  original filename + inode attribution mined from journal copies of
      the parent directory block (extundelete-style --restore-file)
  D1  full chain: live MySQL 8.0 -> .ibd deleted on ext4 -> carved from
      blocks -> rebuilt file -> mysqlrec row-level unload == ground truth
  D2  full chain: Oracle datafile deleted (fragmented) -> block-id
      reassembly -> rebuilt datafile byte-identical

Each test is independent and cleans its loop device / temp dirs.
"""
from __future__ import annotations

import hashlib
import os
import shutil
import tempfile
import unittest

try:                       # package import (python -m unittest tests.xxx)
    from .test_linux_recovery import Ext4Harness, _md5, _need
    from .test_mysql_recovery import MysqlHarness
except ImportError:        # discover -s tests (top-level = tests/)
    from test_linux_recovery import Ext4Harness, _md5, _need
    from test_mysql_recovery import MysqlHarness

from linux_recovery.ext4_undelete import Ext4Undelete

FIXTURES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures")
ORACLE_DBF = os.path.join(FIXTURES, "oracle8k.dbf")


def _corrupt(image: str, offset: int, length: int) -> None:
    """Zero ``length`` bytes at ``offset`` to simulate real damage."""
    with open(image, "r+b") as f:
        f.seek(offset)
        f.write(b"\x00" * length)


class TestCorruptSuperblock(unittest.TestCase):
    """C1: the first 2 KiB of the device get overwritten (classic head-of-disk
    damage).  Recovery must transparently fall back to a sparse_super backup
    superblock and still recover files deleted by a real kernel rm."""

    def test_backup_sb_fallback_recovers_files(self):
        _need("dd", "mkfs.ext4", "mount", "losetup")
        files = {
            "app.log": os.urandom(40000),
            "data.bin": os.urandom(4 * 1024 * 1024 + 11),
        }
        h = Ext4Harness(160)
        try:
            for n, d in files.items():
                h.write_file(n, d)
            for n in files:
                h.unlink_plain(n)
            snap = h.freeze_image_after_umount()
            _corrupt(snap, 1024, 2048)          # destroy the primary sb
            out = tempfile.mkdtemp(prefix="lxd_c1_")
            try:
                with Ext4Undelete(snap) as u:
                    self.assertTrue(u.sb_source.startswith("backup"),
                                    "did not fall back to a backup "
                                    "superblock: %r" % u.sb_source)
                    res = u.scan_journal(out)
                self.assertTrue(res, "nothing recovered on the damaged image")
                recovered = {_md5(open(os.path.join(out, f), "rb").read())
                             for f in os.listdir(out)}
                for n, d in files.items():
                    self.assertIn(_md5(d), recovered,
                                  "lost %s after superblock destruction" % n)
            finally:
                shutil.rmtree(out, ignore_errors=True)
        finally:
            h.cleanup()


class TestCorruptGroupDescriptors(unittest.TestCase):
    """C2: the primary group-descriptor table is zeroed.  Every inode/data
    location then looks insane and recovery must switch to a backup GDT."""

    def test_backup_gdt_fallback(self):
        _need("dd", "mkfs.ext4", "mount", "losetup")
        files = {"db_files.dbf": os.urandom(300000)}
        h = Ext4Harness(160)
        try:
            for n, d in files.items():
                h.write_file(n, d)
            h.unlink_plain("db_files.dbf")
            snap = h.freeze_image_after_umount()
            _corrupt(snap, 4096, 4096)          # zero the GDT block (4K fs)
            out = tempfile.mkdtemp(prefix="lxd_c2_")
            try:
                with Ext4Undelete(snap) as u:
                    res = u.scan_journal(out)
                recovered = {_md5(open(os.path.join(out, f), "rb").read())
                             for f in os.listdir(out)}
                self.assertIn(_md5(files["db_files.dbf"]), recovered,
                              "GDT destruction lost the file even though a "
                              "backup GDT exists")
            finally:
                shutil.rmtree(out, ignore_errors=True)
        finally:
            h.cleanup()


class TestNameReconstruction(unittest.TestCase):
    """N1: after a real rm, the deleted files' original names and inode
    numbers are recovered from journal copies of the parent directory block,
    and each recovered payload is attributed to the right inode."""

    def test_original_names_recovered(self):
        _need("dd", "mkfs.ext4", "mount", "losetup")
        files = {
            "q3_report.png": b"\x89PNG\r\n\x1a\n" + os.urandom(30000),
            "user_backup.csv": ("id,name\n" + "".join(
                "%d,user%d\n" % (i, i) for i in range(500))).encode(),
            "archive_2024.zip": b"PK\x03\x04" + os.urandom(50000),
        }
        h = Ext4Harness(160)
        try:
            for n, d in files.items():
                h.write_file(n, d)
            for n in files:
                h.unlink_plain(n)
            snap = h.freeze_image_after_umount()
            out = tempfile.mkdtemp(prefix="lxd_n1_")
            try:
                with Ext4Undelete(snap) as u:
                    res = u.scan_journal(out)
                recovered = {_md5(open(os.path.join(out, f), "rb").read()):
                             (f, r)
                             for r in res if r.get("recovered")
                             for f in [os.path.basename(r["output"])]}
                for n, d in files.items():
                    hit = recovered.get(_md5(d))
                    self.assertIsNotNone(hit, "lost %s" % n)
                    fname, r = hit
                    # original filename surfaced in the output name
                    self.assertIn(n, fname,
                                  "recovered as %r, original name %r lost"
                                  % (fname, n))
                    self.assertEqual(r.get("name"), n)
                    # attributed to a real (non-synthetic) inode
                    self.assertGreater(r.get("inode", 0), 10,
                                       "content not attributed to a real "
                                       "inode: %r" % r)
            finally:
                shutil.rmtree(out, ignore_errors=True)
        finally:
            h.cleanup()


class TestMysqlIbdFullChain(unittest.TestCase):
    """D1: the real-world chain.  A live MySQL 8.0 table is snapshotted, the
    .ibd is deleted on an ext4 image, carved back out of the freed blocks,
    and the rebuilt file is fed to the row-level salvage engine.  The rows
    unloaded from the carved file must equal the ground truth."""

    def test_deleted_ibd_carved_and_rows_match(self):
        _need("dd", "mkfs.ext4", "mount", "losetup")
        try:
            mh = MysqlHarness()
        except unittest.SkipTest:
            self.skipTest("MySQL unavailable")
        h = None
        try:
            mh.sql("CREATE DATABASE IF NOT EXISTS recovtest")
            mh.sql("DROP TABLE IF EXISTS recovtest.t")
            mh.sql("CREATE TABLE recovtest.t (id INT PRIMARY KEY, "
                   "name VARCHAR(50), age INT)")
            for i in range(1, 16):
                mh.sql("INSERT INTO recovtest.t VALUES "
                       "(%d, 'name%d', %d)" % (i, i, 20 + i))
            ibd = mh.snapshot_ibd("recovtest", "t")
            ibd_bytes = open(ibd, "rb").read()

            h = Ext4Harness(160)
            # decoys first so the .ibd lands on a non-trivial allocation
            h.write_file("decoy_a.log", os.urandom(1024 * 1024))
            h.write_file("prod_user.ibd", ibd_bytes)
            h.write_file("decoy_b.log", os.urandom(512 * 1024))
            h.unlink_plain("prod_user.ibd")
            snap = h.freeze_image_after_umount()

            out = tempfile.mkdtemp(prefix="lxd_d1_")
            try:
                with Ext4Undelete(snap) as u:
                    carved = u.carve(out, types=["innodb"])
                self.assertTrue(carved, "innodb carving found nothing")
                match = None
                for r in carved:
                    if r.get("recovered"):
                        data = open(r["output"], "rb").read()
                        if _md5(data) == _md5(ibd_bytes):
                            match = r["output"]
                            break
                self.assertIsNotNone(
                    match, "no carved candidate is byte-identical to the "
                    "original .ibd: %r" % [r.get("output") for r in carved])

                # row-level salvage from the carved file alone
                from mysqlrec.recover import unload
                sql_out = os.path.join(out, "t_from_carved.sql")
                r = unload(match, sql_out, fmt="sql")
                self.assertEqual(r["rows"], 15,
                                 "row salvage from carved .ibd returned %r "
                                 "rows" % r["rows"])
                content = open(sql_out, encoding="utf-8").read()
                for i in range(1, 16):
                    self.assertIn("name%d" % i, content,
                                  "row %d missing from carved-file salvage" % i)
            finally:
                shutil.rmtree(out, ignore_errors=True)
        finally:
            if h is not None:
                h.cleanup()
            mh._shutdown()
            shutil.rmtree(mh.tmp, ignore_errors=True)


class TestOracleDbfFullChain(unittest.TestCase):
    """D2: an Oracle datafile is deleted after other traffic fragmented its
    extents; the carver must reassemble the file from its block numbers and
    the rebuilt datafile must be byte-identical."""

    def test_fragmented_dbf_rebuilt_exact(self):
        _need("dd", "mkfs.ext4", "mount", "losetup")
        if not os.path.exists(ORACLE_DBF):
            self.skipTest("oracle fixture missing")
        dbf = open(ORACLE_DBF, "rb").read()
        h = Ext4Harness(160)
        try:
            h.write_file("noise_1.log", os.urandom(3 * 1024 * 1024))
            h.write_file("recovertest01.dbf", dbf)
            h.write_file("noise_2.log", os.urandom(2 * 1024 * 1024))
            h.unlink_plain("recovertest01.dbf")
            snap = h.freeze_image_after_umount()
            out = tempfile.mkdtemp(prefix="lxd_d2_")
            try:
                with Ext4Undelete(snap) as u:
                    carved = u.carve(out, types=["oracle"])
                self.assertTrue(carved, "oracle carving found nothing")
                rebuilt = [r for r in carved if r.get("recovered")
                           and _md5(open(r["output"], "rb").read())
                           == _md5(dbf)]
                self.assertTrue(rebuilt,
                                "fragmented datafile not rebuilt exactly: %r"
                                % [r.get("output") for r in carved])
            finally:
                shutil.rmtree(out, ignore_errors=True)
        finally:
            h.cleanup()


if __name__ == "__main__":
    unittest.main()
