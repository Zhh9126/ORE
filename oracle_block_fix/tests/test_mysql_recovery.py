"""Tests for mysqlrec.recover (FGMDU-style MySQL salvage).

Unit tests run anywhere.  The live tests spin up a real MySQL 8.0 server from the
locally installed binary (/usr/local/mysql) and exercise the full path:
create table -> insert -> delete -> copy .ibd -> unload / recover.  They are
SkipTest'd automatically if mysqld cannot be started in the sandbox; the real
5.6/5.7 / MariaDB / Percona runs happen on the environments you designate later.
"""
import os
import shutil
import subprocess
import tempfile
import time
import unittest

from mysqlrec.innodb import parse_columns
from mysqlrec.recover import (
    MysqlVersion, detect_page_size, resolve_columns, rows_to_sql,
)
from mysqlrec.innodb import Column, InnodbScanner


# ---------------------------------------------------------------------------
# unit tests (no server required)
# ---------------------------------------------------------------------------
class TestVersionCompat(unittest.TestCase):
    def test_version_parse(self):
        v = MysqlVersion.parse("8.0.46")
        self.assertEqual((v.major, v.minor), (8, 0))
        self.assertTrue(v.has_sdi)
        self.assertTrue(v.supports_instant)

        v57 = MysqlVersion.parse("5.7.44")
        self.assertFalse(v57.has_sdi)
        self.assertTrue(v57.has_frm)
        self.assertFalse(v57.supports_instant)

        vm = MysqlVersion.parse("10.6.12-mariadb")
        self.assertEqual(vm.family, MysqlVersion.FAMILY_MARIADB)
        self.assertTrue(vm.has_sdi)          # MariaDB 10.6+ has SDI

    def test_capability_matrix(self):
        # 5.5 used 8-byte DATETIME; everything we target (>=5.6) uses 5 bytes
        self.assertEqual(MysqlVersion(5, 5).datetime_bytes, 8)
        self.assertEqual(MysqlVersion(5, 6).datetime_bytes, 5)
        self.assertEqual(MysqlVersion(8, 0).datetime_bytes, 5)


class TestFrmParse(unittest.TestCase):
    """5.6/5.7 dictionary path.

    The fixtures are real ``.frm`` files written by a MySQL 5.7.44 server (the
    live harness below copied them out), so this pins the parser's column /
    NULL / PRIMARY-key decoding without needing a server.
    """

    FIXTURES = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                            "fixtures")

    def _parse(self, name):
        from mysqlrec.frm import parse_frm
        return parse_frm(os.path.join(self.FIXTURES, name))

    def test_basic_table(self):
        # id INT PRIMARY KEY, name VARCHAR(50), age INT
        cols, pk, _db, _table = self._parse("mysql57_basic.frm")
        self.assertEqual(pk, 1)
        self.assertEqual([(c.name, c.kind, c.size) for c in cols],
                         [("id", "int", 4), ("name", "varchar", 50),
                          ("age", "int", 4)])
        # NOT NULL on the key only; the other two stay nullable
        self.assertEqual([c.nullable for c in cols], [False, True, True])

    def test_composite_primary_key(self):
        # x INT NOT NULL, y INT NOT NULL, z INT NULL, PRIMARY KEY(x, y)
        cols, pk, _db, _table = self._parse("mysql57_composite_pk.frm")
        self.assertEqual(pk, 2)
        self.assertEqual([c.name for c in cols], ["x", "y", "z"])
        self.assertEqual([c.nullable for c in cols], [False, False, True])

    def test_unique_key_without_primary(self):
        # a INT NOT NULL, b INT NULL, UNIQUE KEY uq(a)
        cols, pk, _db, _table = self._parse("mysql57_unique_only.frm")
        self.assertEqual(pk, 0, "a UNIQUE key is not the clustered key")
        self.assertEqual([c.name for c in cols], ["a", "b"])
        self.assertEqual([c.nullable for c in cols], [False, True])


class TestHelpers(unittest.TestCase):
    def test_detect_page_size(self):
        # a zero-filled 16K buffer is not a valid FSP_HDR; fallback to 16384
        self.assertEqual(detect_page_size(b"\x00" * 16384), 16384)
        # build a tiny fake FSP_HDR page 0
        pg = bytearray(16384)
        pg[24:26] = (0x0008).to_bytes(2, "big")          # FIL page type FSP_HDR
        # a stored == calculated checksum would need a real crc; instead use the
        # fact that detect falls back to 16384 when no size validates.
        self.assertEqual(detect_page_size(bytes(pg)), 16384)

    def test_rows_to_sql_roundtrip(self):
        cols = [Column("id", "int", 4, nullable=False),
                Column("name", "varchar", 20, nullable=True),
                Column("note", "blob", 0, nullable=True)]
        rows = [
            {"id": 1, "name": "alice", "note": b"hello"},
            {"id": 2, "name": None, "note": None, "_deleted": True},
        ]
        sql = rows_to_sql(rows, cols, "db", "t", rows_per_txn=1000)
        # INSERT IGNORE: replaying an already-(partially-)restored table must
        # not abort on duplicate primary keys (M6 idempotency)
        self.assertIn("INSERT IGNORE INTO `db`.`t`", sql)
        # Values decoded as bytes keep their binary representation in SQL.
        self.assertIn("(1, 'alice', x'68656c6c6f')", sql)
        # NULLs render as NULL, not the python string 'None'
        self.assertIn("(2, NULL, NULL)", sql)
        # deleted row is kept but commented out
        self.assertIn("-- [DELETED]", sql)
        self.assertIn("-- [DELETED] (2, NULL, NULL)", sql)


# ---------------------------------------------------------------------------
# live MySQL integration tests
# ---------------------------------------------------------------------------
def _mysql_home():
    """Install root of the mysqld under test.

    Set MYSQL_HOME=/path/to/mysql-5.7.44 to run the same live scenarios against
    another version (bin/ is expected below it).  Defaults to /usr/local/mysql.
    """
    return os.environ.get("MYSQL_HOME") or "/usr/local/mysql"


def _find(name):
    p = os.path.join(_mysql_home(), "bin", name)
    if os.path.exists(p):
        return p
    return shutil.which(name)


class MysqlHarness:
    """Spin up a throwaway MySQL instance, lay down a schema, then hand back
    a frozen copy of a table's .ibd for salvage testing.

    ``--no-defaults`` is passed on purpose: a system /etc/my.cnf may force a
    different ``user=``/datadir and break the sandboxed instance (observed as a
    spurious EACCES during --initialize when mysqld drops to an unintended OS
    user).  Point MYSQL_HOME at another MySQL version to repeat the scenarios
    against it.
    """

    def __init__(self, port=33077, log_bin=False):
        self.tmp = tempfile.mkdtemp(prefix="mysql_rec_")
        self.datadir = os.path.join(self.tmp, "data")
        os.makedirs(self.datadir)
        self.socket = os.path.join(self.tmp, "m.sock")
        self.port = port
        self.log_bin = log_bin
        self.binlog_dir = os.path.join(self.tmp, "bin")
        self.base = _mysql_home()
        self.mysqld = _find("mysqld")
        self.mysql = _find("mysql")
        self.mysqladmin = _find("mysqladmin")
        if not (self.mysqld and self.mysql and self.mysqladmin):
            raise unittest.SkipTest("MySQL binaries not found")
        self._init()
        self._start()

    def _init(self):
        r = subprocess.run(
            [self.mysqld, "--no-defaults", "--initialize-insecure",
             "--user=root", "--basedir=" + self.base,
             "--datadir=" + self.datadir],
            capture_output=True, text=True)
        if r.returncode != 0:
            raise unittest.SkipTest("mysqld --initialize failed: %s" % r.stderr[-500:])

    def _start(self):
        args = [self.mysqld, "--no-defaults", "--user=root",
                "--basedir=" + self.base, "--datadir=" + self.datadir,
                "--socket=" + self.socket, "--port=" + str(self.port),
                "--innodb_buffer_pool_size=128M"]
        if self.log_bin:
            # ROW binlog with FULL row metadata so the flashback engine can
            # resolve column names straight from the TABLE_MAP event
            os.makedirs(self.binlog_dir, exist_ok=True)
            args += ["--log-bin=" + os.path.join(self.binlog_dir, "binlog"),
                     "--log-bin-index=" + os.path.join(self.binlog_dir, "index"),
                     "--server-id=742057",
                     "--binlog-format=ROW",
                     "--binlog-row-metadata=FULL",
                     "--binlog-row-image=FULL"]
        self.proc = subprocess.Popen(args, stdout=subprocess.DEVNULL,
                                     stderr=subprocess.DEVNULL)
        for _ in range(120):
            if os.path.exists(self.socket):
                return
            if self.proc.poll() is not None:
                raise unittest.SkipTest("mysqld exited on start")
            time.sleep(0.5)
        raise unittest.SkipTest("mysqld did not open socket in time")

    def sql(self, stmt):
        r = subprocess.run(
            [self.mysql, "-uroot", "--socket=" + self.socket, "-e", stmt],
            capture_output=True, text=True)
        if r.returncode != 0:
            raise RuntimeError("SQL failed [%s]: %s" % (stmt, r.stderr[-300:]))
        return r.stdout

    def query_rows(self, sql):
        """Run a SELECT and return parsed tab-separated rows (``-B`` mode)."""
        r = subprocess.run(
            [self.mysql, "-uroot", "--socket=" + self.socket, "-B", "-e", sql],
            capture_output=True, text=True)
        if r.returncode != 0:
            raise RuntimeError("SQL failed [%s]: %s" % (sql, r.stderr[-300:]))
        lines = r.stdout.rstrip("\n").split("\n")
        if not lines or lines == [""]:
            return []
        return [ln.split("\t") for ln in lines[1:]]

    def latest_binlog(self):
        """Path of the newest binlog file (``FLUSH BINARY LOGS`` first when
        the events of interest must be isolated in their own segment)."""
        files = sorted(f for f in os.listdir(self.binlog_dir)
                       if f.startswith("binlog."))
        if not files:
            raise RuntimeError("no binlog files under %s" % self.binlog_dir)
        return os.path.join(self.binlog_dir, files[-1])

    def ibd_of(self, db, table):
        return os.path.join(self.datadir, db, table + ".ibd")

    def snapshot_ibd(self, db, table):
        """Copy a quiesced .ibd while the instance keeps running.

        ``FLUSH TABLES ... FOR EXPORT`` forces the table's dirty pages out of
        the buffer pool, then blocks further writes until ``UNLOCK TABLES`` -
        so the copied file is consistent on disk.  Keeping the server alive is
        important: a *clean shutdown* would run the purge thread and remove
        delete-marked records before they can be salvaged.

        For MySQL <= 5.7 (and MariaDB <= 10.5) the column layout is *not* in
        the .ibd: the sibling ``<table>.frm`` is copied next to the frozen
        file so the engine's .frm fallback can resolve the schema.
        """
        self.sql("FLUSH TABLES `%s`.`%s` FOR EXPORT" % (db, table))
        src = self.ibd_of(db, table)
        outdir = os.path.join(self.tmp, db)
        os.makedirs(outdir, exist_ok=True)
        dst = os.path.join(outdir, table + ".ibd")
        shutil.copy(src, dst)
        frm = os.path.join(self.datadir, db, table + ".frm")
        if os.path.exists(frm):
            # 5.6/5.7: the engine looks for a .frm sharing the .ibd's base name
            shutil.copy(frm, os.path.join(outdir, table + ".frm"))
        self.sql("UNLOCK TABLES")
        return dst

    def hold_read_view(self, db, table):
        """Open a REPEATABLE-READ snapshot in a background client session and
        keep it alive.  While any old read view exists, InnoDB's purge thread
        cannot remove records that were delete-marked *after* the snapshot - a
        faithful emulation of 'rows deleted under a long-running report'.
        Returns the Popen handle; the caller must terminate it.
        """
        sql = ("SET SESSION TRANSACTION ISOLATION LEVEL REPEATABLE READ; "
               "START TRANSACTION; "
               "SELECT COUNT(*) FROM `%s`.`%s`; SELECT SLEEP(3600);"
               % (db, table))
        p = subprocess.Popen([self.mysql, "-uroot",
                              "--socket=" + self.socket, "-e", sql],
                             stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL)
        time.sleep(1.5)
        if p.poll() is not None:
            raise RuntimeError("read-view holder exited early")
        return p

    @staticmethod
    def release_read_view(proc):
        if proc and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except Exception:
                proc.kill()

    def _shutdown(self):
        subprocess.run([self.mysqladmin, "-uroot", "--socket=" + self.socket,
                       "shutdown"], capture_output=True, text=True)
        if self.proc.poll() is None:
            try:
                self.proc.wait(timeout=30)
            except Exception:
                self.proc.kill()

    def cleanup(self):
        try:
            self._shutdown()
        except Exception:
            pass
        shutil.rmtree(self.tmp, ignore_errors=True)


@unittest.skipUnless(_find("mysqld"), "MySQL not installed")
class TestMysqlRecoveryLive(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.h = MysqlHarness()

    @classmethod
    def tearDownClass(cls):
        if hasattr(cls, "h"):
            cls.h.cleanup()

    def _make_table(self, n=20):
        # every sql() is a fresh session, so fully qualify the table names
        self.h.sql("CREATE DATABASE IF NOT EXISTS recovtest")
        self.h.sql("DROP TABLE IF EXISTS recovtest.t")
        self.h.sql("CREATE TABLE recovtest.t (id INT PRIMARY KEY, "
                   "name VARCHAR(50), age INT)")
        for i in range(1, n + 1):
            self.h.sql("INSERT INTO recovtest.t VALUES (%d, 'name%d', %d)"
                       % (i, i, 20 + i))

    def test_unload_via_sdi(self):
        """No manual columns: the dictionary comes from the file itself -
        embedded SDI on 8.0+, the sibling .frm on 5.6/5.7."""
        from mysqlrec.recover import unload
        self._make_table(20)
        ibd = self.h.snapshot_ibd("recovtest", "t")
        out = os.path.join(self.h.tmp, "t_unload.sql")
        r = unload(ibd, out, fmt="sql")
        self.assertEqual(r["rows"], 20, "expected 20 live rows")
        content = open(out, "r", encoding="utf-8").read()
        for i in range(1, 21):
            self.assertIn("name%d" % i, content)

    def test_recover_deleted_rows(self):
        """DELETE marks records but leaves them on disk until purge.  With a
        long-running read view blocking the purge thread, they must still be
        salvageable via the deleted-record path."""
        from mysqlrec.recover import recover
        self._make_table(20)
        holder = self.h.hold_read_view("recovtest", "t")   # block purge
        try:
            self.h.sql("DELETE FROM recovtest.t WHERE id <= 5")  # 5 deleted
            ibd = self.h.snapshot_ibd("recovtest", "t")
        finally:
            self.h.release_read_view(holder)
        out = os.path.join(self.h.tmp, "t_recover.sql")
        r = recover(ibd, out, recover_deleted=True, recover_corrupt=True)
        # 15 live + 5 deleted = 20
        self.assertEqual(r["rows"], 20,
                         "live+deleted should total 20, got %d" % r["rows"])
        self.assertEqual(r["confidence"][50], 5,
                         "expected 5 deleted (confidence 50)")

    def test_scan_report(self):
        from mysqlrec.recover import scan
        self._make_table(10)
        ibd = self.h.snapshot_ibd("recovtest", "t")
        rep = scan(ibd)
        self.assertEqual(rep["page_size"], 16384)
        self.assertGreater(rep["index_pages"], 0)


if __name__ == "__main__":
    unittest.main()
