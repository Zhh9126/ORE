"""Remote mining over SSH: staged catalog / heap / WAL mirrors.

The transport primitives (remote_stat / pull_image / remote_list_dir) are
replaced by local-file fakes, so the "remote host" is this machine and the
full staging pipeline runs against a real PG16 data directory without sshd.
"""
from __future__ import annotations

import os
import shutil
import unittest
from unittest import mock

from recovery import remote as R

PGDATA = "/tmp/pgnw"


def _fake_target():
    from recovery.orchestrator import RemoteTarget
    return RemoteTarget("localhost", "root", 22, None)


class ParseTargetTest(unittest.TestCase):
    def test_forms(self):
        from cli.handlers import _parse_ssh_target
        t, path = _parse_ssh_target("root@10.0.0.5:2222:/var/lib/pgsql/data")
        self.assertEqual("10.0.0.5", t.host)
        self.assertEqual(2222, t.port)
        self.assertEqual("/var/lib/pgsql/data", path)

    def test_defaults(self):
        from cli.handlers import _parse_ssh_target
        t, path = _parse_ssh_target("10.0.0.6:/pgdata")
        self.assertEqual("root", t.user)
        self.assertEqual(22, t.port)
        self.assertEqual("/pgdata", path)

    def test_rejects_pathless(self):
        from cli.handlers import _parse_ssh_target
        from core import constants as C
        with self.assertRaises(C.ArgError):
            _parse_ssh_target("10.0.0.6")


class _FakeTransportMixin:
    """The 'remote host' is this machine: stat/copy/scandir as the transport."""

    @staticmethod
    def _stat(t, path):
        if os.path.exists(path):
            return True, os.path.getsize(path), "regular file"
        return False, 0, ""

    @staticmethod
    def _pull(t, remote_path, local_path, block_size="4M", progress=True):
        os.makedirs(os.path.dirname(local_path) or ".", exist_ok=True)
        shutil.copyfile(remote_path, local_path)
        return local_path

    @staticmethod
    def _list(t, path):
        out = []
        for e in os.scandir(path):
            out.append({"name": e.name, "size": e.stat().st_size,
                        "dir": e.is_dir()})
        return out

    def _patch_transport(self):
        p1 = mock.patch.object(R, "remote_stat", side_effect=self._stat)
        p2 = mock.patch.object(R, "pull_image", side_effect=self._pull)
        p3 = mock.patch.object(R, "remote_list_dir", side_effect=self._list)
        for p in (p1, p2, p3):
            p.start()
            self.addCleanup(p.stop)


@unittest.skipUnless(os.path.isdir(PGDATA),
                     "needs the local PG16 fixture /tmp/pgnw")
class RemoteStageTest(_FakeTransportMixin, unittest.TestCase):
    def setUp(self):
        self.t = _fake_target()
        self._patch_transport()

    def tearDown(self):
        shutil.rmtree(R.stage_cache_dir("localhost", PGDATA),
                      ignore_errors=True)
        shutil.rmtree(R.stage_cache_dir("localhost", PGDATA + "/wal"),
                      ignore_errors=True)

    def test_catalog_mirror_bootstraps(self):
        from pgrec.catalog import Catalog
        local, notes = R.stage_remote_pg_catalog(self.t, PGDATA)
        self.assertTrue(any("staging" in n for n in notes))
        dbs = Catalog.list_databases(local)
        self.assertTrue(dbs)
        dboid = [d for d in dbs if d["name"] == "nw"][0]["oid"]
        cat = Catalog(local, dboid)
        cat.bootstrap()
        names = {t.name for t in cat.tables.values()}
        self.assertIn("t3", names)
        self.assertIn("big_t", names)
        # second run reuses the staged files
        local2, notes2 = R.stage_remote_pg_catalog(self.t, PGDATA)
        self.assertEqual(local, local2)

    def test_table_pull_and_decode(self):
        from pgrec.catalog import Catalog
        from pgrec.recover import decode_file
        local, _ = R.stage_remote_pg_catalog(self.t, PGDATA)
        dbs = Catalog.list_databases(local)
        dboid = [d for d in dbs if d["name"] == "nw"][0]["oid"]
        cat = Catalog(local, dboid)
        cat.bootstrap()
        # the fixture has a dropped+recreated t3 (oid 16386 dead, 16395
        # live) - the live-generation pick must find the storable one
        tab = None
        for t in sorted((t for t in cat.tables.values() if t.name == "t3"),
                        key=lambda x: -x.oid):
            if os.path.exists(os.path.join(PGDATA, "base", str(dboid),
                                           str(t.relfilenode or t.oid))):
                tab = t
                break
        self.assertIsNotNone(tab)
        rfns = [tab.relfilenode]
        tt = cat.tables.get(tab.toast_oid)
        if tt:
            rfns.append(tt.relfilenode)
        local, notes = R.stage_remote_table_files(
            self.t, PGDATA, dboid, rfns, local_pgdata=local)
        heap = tab.file(local, dboid)
        self.assertTrue(heap and os.path.exists(heap))
        res = decode_file(heap, tab.columns)
        self.assertGreaterEqual(len(res["rows"]), 2)

    def test_size_guard_skips(self):
        out = os.path.join(R.stage_cache_dir("localhost", PGDATA), "cap.bin")
        res = R.remote_pull_file(self.t, PGDATA + "/global/pg_control",
                                 out, max_bytes=1)
        self.assertFalse(res.get("ok"))
        self.assertTrue(res.get("skipped"))

    def test_wal_stage(self):
        wdir, notes = R.stage_remote_wal(self.t, PGDATA)
        staged = [f for f in os.listdir(wdir)] if os.path.isdir(wdir) else []
        if not staged:
            self.skipTest("fixture cluster has no archived WAL segments")
        self.assertTrue(all(len(f) == 24 for f in staged))


@unittest.skipUnless(os.path.isdir(PGDATA),
                     "needs the local PG16 fixture /tmp/pgnw")
class RemoteCliWebTest(_FakeTransportMixin, unittest.TestCase):
    """CLI + web layers on top of the staged mirror."""

    def setUp(self):
        self._patch_transport()

    def tearDown(self):
        shutil.rmtree(R.stage_cache_dir("localhost", PGDATA),
                      ignore_errors=True)

    def test_cli_pgtables_remote(self):
        import contextlib
        import io
        from cli import handlers as H
        from types import SimpleNamespace
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = H.cmd_pgtables(SimpleNamespace(
                pgdata="", remote="root@localhost:/tmp/pgnw", sshkey="",
                maxmb=0, db="nw"))
        self.assertEqual(0, code)
        out = buf.getvalue()
        self.assertIn("nw", out)
        self.assertIn("t3", out)

    def test_web_pg_tables_remote(self):
        from web.api import ApiHandler
        res = ApiHandler().handle_pg_tables(
            {"remote": ["root@localhost:/tmp/pgnw"], "db": ["nw"]})
        names = [t["name"] for t in res["tables"]]
        self.assertIn("t3", names)
        self.assertTrue(res["notes"])

    def test_web_pg_recover_remote(self):
        from web.api import ApiHandler
        res = ApiHandler().handle_pg_recover({
            "remote": ["root@localhost:/tmp/pgnw"], "db": ["nw"],
            "table": ["t3"]})
        self.assertGreaterEqual(len(res["rows"]), 2)
        self.assertTrue(any("pulled" in n or "reused" in n
                            for n in res["notes"]))


if __name__ == "__main__":                             # pragma: no cover
    unittest.main()
