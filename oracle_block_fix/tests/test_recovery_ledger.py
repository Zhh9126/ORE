"""Regression guard for the detailed recovery ledger.

Two user-visible defects are frozen here:

* a *successful* recovery used to leave no durable, detailed record - only a
  result file and an in-memory job.  Now CLI / Web / background jobs all feed
  one ledger with source evidence, output checksums, row counts and params;
* the internal "双入口 · v2.2k" panels were not understandable on the page.
  They are gone from the navigation while every underlying /api/dual* and CLI
  capability must keep working ("底层支持就行").
"""
from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from core import constants as C
from core import recovery_store as RS


class _LedgerEnv(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = tmp.name
        self.root = os.path.join(self.tmp, "recovery")
        self.ledger = os.path.join(self.root, "ledger.jsonl")
        env = mock.patch.dict(os.environ, {
            "AIDBM_RECOVERY_DIR": self.root,
            "AIDBM_RECOVERY_LEDGER": self.ledger})
        env.start()
        self.addCleanup(env.stop)

    def _bytes(self, name: str, data: bytes) -> str:
        p = os.path.join(self.tmp, name)
        Path(p).write_bytes(data)
        return p

    def _text(self, name: str, text: str) -> str:
        p = os.path.join(self.tmp, name)
        Path(p).write_text(text, encoding="utf-8")
        return p


class LedgerStoreTest(_LedgerEnv):
    def test_success_writes_full_manifest_and_ledger_entry(self):
        src = self._bytes("users01.dbf", b"ORA-11g datafile evidence")
        run = RS.new_run_dir("oracle", "ORCL", "T1", "unload_table")
        out = self._text(os.path.join(run, "rows.csv"),
                         "ID,NAME\n1,alice\n2,bob\n")
        rec = RS.record_recovery(
            "oracle", "/api/unload", origin="web", user="admin",
            db="ORCL", table="T1", source_files=[src], outputs=[out],
            run_dir=run, rows=2,
            params={"file": src, "OUTPUT": out, "OBJ": "90751",
                    "PASSWORD": "must-not-leak", "DB_PASSWORD": "nor-this"},
            detail={"blocks_hit": 3, "deleted_skipped": 1},
            started=time.time() - 1.25)

        self.assertNotIn("ledger_error", rec)
        self.assertEqual(rec["status"], "success")
        self.assertEqual(rec["engine"], "oracle")
        self.assertEqual(rec["action"], "/api/unload")
        self.assertEqual(rec["origin"], "web")
        self.assertEqual(rec["db"], "ORCL")
        self.assertEqual(rec["table"], "T1")
        self.assertEqual(rec["rows"], 2)
        self.assertEqual(rec["params"]["PASSWORD"], "***")
        self.assertEqual(rec["params"]["DB_PASSWORD"], "***")
        self.assertEqual(rec["params"]["OBJ"], "90751")
        self.assertEqual(rec["detail"]["blocks_hit"], 3)
        self.assertGreaterEqual(rec["elapsed"], 1.0)

        info = rec["outputs"][0]
        self.assertEqual(info["md5"],
                         hashlib.md5(Path(out).read_bytes()).hexdigest())
        self.assertEqual(info["md5_scope"], "full")
        self.assertEqual(info["lines"], 3)
        self.assertEqual(info["size"], len(Path(out).read_bytes()))
        self.assertEqual(rec["source_files"][0]["head_md5"],
                         hashlib.md5(b"ORA-11g datafile evidence").hexdigest())
        self.assertEqual(rec["bytes"], info["size"])

        mj = Path(run, "manifest.json")
        mt = Path(run, "manifest.txt")
        self.assertTrue(mj.exists())
        self.assertTrue(mt.exists())
        self.assertEqual(json.loads(mj.read_text(encoding="utf-8"))["id"],
                         rec["id"])
        text = mt.read_text(encoding="utf-8")
        for needle in ("恢复行数", "源文件 / evidence", "输出文件 / recovered data",
                       "PASSWORD = ***", info["md5"], rec["id"]):
            self.assertIn(needle, text)
        self.assertNotIn("must-not-leak", text)

        lines = Path(self.ledger).read_text(encoding="utf-8").strip().splitlines()
        self.assertEqual(len(lines), 1)
        self.assertEqual(json.loads(lines[0])["id"], rec["id"])

    def test_list_get_and_summary_filters(self):
        for engine, action, status, rows in (
                ("oracle", "unload", "success", 10),
                ("mysql", "myflash", "success", 20),
                ("pg", "pgrecover", "preview", 0)):
            RS.record_recovery(engine, action, status=status, rows=rows)
            time.sleep(0.001)
        self.assertEqual(len(RS.list_records(10)), 3)
        self.assertEqual(RS.list_records(10)[0]["engine"], "pg")
        self.assertEqual([r["engine"] for r in RS.list_records(10, engine="mysql")],
                         ["mysql"])
        self.assertEqual([r["status"] for r in
                          RS.list_records(10, action="pgre")], ["preview"])
        self.assertEqual(len(RS.list_records(10, status="success")), 2)
        rid = RS.list_records(1)[0]["id"]
        self.assertEqual(RS.get_record(rid)["id"], rid)
        self.assertIsNone(RS.get_record("no-such-id"))
        s = RS.summary()
        self.assertEqual(s["total"], 3)
        self.assertEqual(s["success"], 2)
        self.assertEqual(s["rows"], 30)
        self.assertEqual(s["by_engine"]["oracle"], 1)

    def test_big_evidence_uses_head_hash_without_full_scan(self):
        p = self._bytes("big.dbf", b"x" * 64)
        info = RS.file_info(p, hash_limit=8, scan_limit=16)
        self.assertEqual(info["md5"], "")
        self.assertEqual(info["md5_scope"], "head-1MiB")
        self.assertEqual(info["head_md5"], hashlib.md5(b"x" * 64).hexdigest())
        self.assertNotIn("lines", info)
        self.assertEqual(info["size"], 64)
        missing = RS.file_info(os.path.join(self.tmp, "nope"))
        self.assertFalse(missing["exists"])

    def test_result_extractors_never_treat_source_as_output(self):
        data = {"output": "/tmp/a.csv", "ctl": "/tmp/a.ctl", "rows": 12,
                "written": True, "file": "/evidence/u.dbf",
                "tables": [{"output": "/tmp/t1.csv"}]}
        paths = RS.outputs_from_result(data, {"OUTPUT": "/tmp/form.csv"})
        for p in ("/tmp/a.csv", "/tmp/a.ctl", "/tmp/t1.csv", "/tmp/form.csv"):
            self.assertIn(p, paths)
        self.assertNotIn("/evidence/u.dbf", paths)
        self.assertEqual(len(paths), len(set(paths)))
        self.assertEqual(RS.rows_from_result(data), 12)
        self.assertEqual(RS.rows_from_result(
            {"stats": {"insert": 2, "update": 1, "delete": 3}}), 6)
        self.assertEqual(RS.rows_from_result({"rows": ["a", "b"]}), 2)
        self.assertIsNone(RS.rows_from_result({"written": True}))
        stats = RS.result_stats({"rows": 5, "preview": [1, 2, 3],
                                 "blocks_hit": 7, "warnings": ["bad utf16"]})
        self.assertEqual(stats["blocks_hit"], 7)
        self.assertEqual(stats["preview"], "3 item(s)")

    def test_backfill_indexes_legacy_runs_without_inventing_facts(self):
        legacy = os.path.join(self.root,
                              "20261010-235522_oracle_ORCL_T1_unload_segment")
        os.makedirs(legacy, exist_ok=True)
        out = self._text(os.path.join(legacy, "rows.csv"),
                         "ID,NAME\n1,a\n2,b\n")
        dry = RS.backfill_run_dirs(dry_run=True)
        self.assertEqual(dry["would_add"], 1)
        self.assertEqual(dry["added"], [])
        self.assertEqual(RS.list_records(10), [])
        res = RS.backfill_run_dirs()
        self.assertEqual(len(res["added"]), 1)
        rec = RS.get_record(res["added"][0])
        self.assertEqual(rec["origin"], "backfill")
        self.assertEqual(rec["status"], "legacy")
        self.assertTrue(rec["backfill"])
        self.assertIsNone(rec["rows"])
        self.assertEqual(rec["source_files"], [])
        self.assertEqual(rec["params"], {})
        self.assertEqual(rec["outputs"][0]["md5"],
                         hashlib.md5(Path(out).read_bytes()).hexdigest())
        self.assertIn("回溯补录", rec["detail"]["note"])
        self.assertTrue(Path(legacy, "manifest.json").exists())
        self.assertIn("回溯补录",
                      Path(legacy, "manifest.txt").read_text(encoding="utf-8"))
        again = RS.backfill_run_dirs()          # idempotent
        self.assertEqual(again["added"], [])
        self.assertEqual(again["skipped"], 1)

    def test_cli_backfill_switch(self):
        from cli.handlers import cmd_recoveries
        legacy = os.path.join(self.root,
                              "20260928-152323_mysql_db_T_del_flashback")
        os.makedirs(legacy, exist_ok=True)
        self._text(os.path.join(legacy, "flashback.sql"),
                   "INSERT INTO t VALUES (1);\n")
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = cmd_recoveries(SimpleNamespace(
                id="", format="table", limit=10, engine="", action="",
                status="", backfill=True, kwargs=[]))
        self.assertEqual(code, C.EXIT_OK)
        self.assertIn("backfill", buf.getvalue())
        self.assertEqual(len(RS.list_records(10)), 1)


class WebAutoLedgerTest(_LedgerEnv):
    """One central hook in ApiHandler.handle() covers every recovery route."""

    def test_success_injects_recovery_id_and_records_evidence(self):
        from web.api import ApiHandler
        src = self._bytes("users01.dbf", b"evidence")
        run = RS.new_run_dir("oracle", "ORCL", "T1", "unload_table")
        out = self._text(os.path.join(run, "rows.csv"), "ID,NAME\n1,alice\n")
        fake = lambda self, form: {"rows": 1, "output": out,  # noqa: E731
                                   "run_dir": run}
        with mock.patch.object(ApiHandler, "handle_unload", fake):
            res = ApiHandler().handle("/api/unload",
                                      {"file": [src], "OUTPUT": [out],
                                       "TABLE": ["T1"]})
        self.assertTrue(res["ok"], res["message"])
        rid = res["data"]["recovery_id"]
        self.assertTrue(rid)
        self.assertTrue(res["data"]["manifest"])
        rec = RS.get_record(rid)
        self.assertEqual(rec["origin"], "web")
        self.assertEqual(rec["action"], "/api/unload")
        self.assertEqual(rec["table"], "T1")
        self.assertEqual(rec["rows"], 1)
        self.assertEqual(rec["outputs"][0]["path"], os.path.abspath(out))
        self.assertEqual(rec["source_files"][0]["path"], os.path.abspath(src))
        self.assertTrue(Path(run, "manifest.json").exists())

    def test_preview_is_recorded_without_fake_outputs(self):
        from web.api import ApiHandler
        fake = lambda self, form: {"rows": 3, "written": False,  # noqa: E731
                                   "preview": [1, 2, 3]}
        with mock.patch.object(ApiHandler, "handle_oracle_workflow", fake):
            res = ApiHandler().handle("/api/oracle/workflow",
                                      {"PREVIEW": ["1"]})
        rec = RS.get_record(res["data"]["recovery_id"])
        self.assertEqual(rec["status"], "preview")
        self.assertEqual(rec["outputs"], [])
        self.assertEqual(rec["rows"], 3)

    def test_failure_and_queries_do_not_pollute_the_ledger(self):
        from web.api import ApiHandler

        def boom(self, form):
            raise ValueError("bad file")

        with mock.patch.object(ApiHandler, "handle_unload", boom):
            res = ApiHandler().handle("/api/unload", {})
        self.assertFalse(res["ok"])
        self.assertEqual(RS.list_records(50), [])
        empty = ApiHandler().handle("/api/recoveries", {"SUMMARY": ["1"]})
        self.assertTrue(empty["ok"])
        self.assertEqual(empty["data"]["summary"]["total"], 0)
        ver = ApiHandler().handle("/api/version", {})
        self.assertTrue(ver["ok"])
        self.assertNotIn("recovery_id", ver["data"])
        self.assertEqual(RS.list_records(50), [])

    def test_query_endpoint_returns_records_and_full_detail(self):
        from web.api import ApiHandler
        out = self._text("rows.csv", "ID\n1\n")
        rec = RS.record_recovery("dm", "dm.recover", origin="job",
                                 outputs=[out], rows=1,
                                 params={"CHARSET": "gbk"})
        listed = ApiHandler().handle("/api/recoveries", {"ENGINE": ["dm"]})
        self.assertEqual(listed["data"]["count"], 1)
        self.assertEqual(listed["data"]["records"][0]["id"], rec["id"])
        one = ApiHandler().handle("/api/recoveries", {"ID": [rec["id"]]})
        self.assertEqual(one["data"]["record"]["id"], rec["id"])
        self.assertIn("rows.csv", one["data"]["manifest"])
        bad = ApiHandler().handle("/api/recoveries", {"ID": ["missing"]})
        self.assertFalse(bad["ok"])


class CliAndJobLedgerTest(_LedgerEnv):
    def test_cli_command_and_cli_hook(self):
        from cli import commands as CMDS
        from cli.handlers import cmd_recoveries
        out = self._text("rows.csv", "ID,NAME\n1,alice\n2,bob\n")
        rec = RS.record_recovery("oracle", "unload table", origin="web",
                                 outputs=[out], rows=2)
        ns = SimpleNamespace(id="", format="table", limit=10, engine="",
                             action="", status="")
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = cmd_recoveries(ns)
        self.assertEqual(code, C.EXIT_OK)
        self.assertIn(rec["id"], buf.getvalue())
        self.assertIn("AIDBM recovery ledger", buf.getvalue())
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            cmd_recoveries(SimpleNamespace(id=rec["id"], format="json",
                                           limit=10, engine="", action="",
                                           status=""))
        self.assertEqual(json.loads(buf.getvalue())["id"], rec["id"])

        self.assertIn("recoveries", CMDS.CliRunner.HANDLERS)
        runner = CMDS.CliRunner(argv=[])
        runner._t0 = time.time() - 0.5
        src = self._bytes("u.dbf", b"evidence")
        args = SimpleNamespace(cmd="unload", mode="table", file=src,
                               kwargs=["OUTPUT=" + out, "OBJ=90751"],
                               out=None, force=False, yes=False)
        runner._ledger(args, C.EXIT_OK)
        cli = [r for r in RS.list_records(10) if r["origin"] == "cli"]
        self.assertEqual(len(cli), 1)
        self.assertEqual(cli[0]["action"], "unload table")
        self.assertEqual(cli[0]["engine"], "oracle")
        self.assertEqual(cli[0]["outputs"][0]["path"], os.path.abspath(out))
        self.assertEqual(cli[0]["source_files"][0]["path"],
                         os.path.abspath(src))
        self.assertEqual(cli[0]["params"]["OBJ"], "90751")
        runner._ledger(args, C.EXIT_IO)          # failed run is not recorded
        self.assertEqual(len(RS.list_records(10)), 2)

    def test_finished_job_is_persisted_with_its_job_id(self):
        from web.jobs import JobManager
        src = self._bytes("u.dbf", b"evidence")
        out = self._text("rows.csv", "ID\n1\n")
        mgr = JobManager()
        job = mgr.submit("unload", {"file": src, "OUT": out},
                         lambda j: {"output": out, "rows": 1})
        for _ in range(200):
            if job.status in ("done", "error", "cancelled"):
                break
            time.sleep(0.01)
        self.assertEqual(job.status, "done", job.error)
        recs = [r for r in RS.list_records(10) if r.get("job_id") == job.id]
        self.assertEqual(len(recs), 1)
        self.assertEqual(recs[0]["origin"], "job")
        self.assertEqual(recs[0]["action"], "job:unload")
        self.assertEqual(recs[0]["rows"], 1)
        self.assertEqual(recs[0]["engine"], "oracle")


class DualBridgeLedgerTest(_LedgerEnv):
    """Registered in core.dual is not enough - its args must really work."""

    def test_bridge_query_honours_filters_and_id(self):
        from core import dual as D
        out = self._text("rows.csv", "ID\n1\n")
        rec = RS.record_recovery("oracle", "unload", outputs=[out], rows=1)
        RS.record_recovery("dm", "dm.recover", rows=2)
        listing = D.invoke("platform.recoveries", {"FORMAT": "json"})
        self.assertEqual(listing["code"], C.EXIT_OK)
        payload = json.loads(listing["output"])
        self.assertTrue(any(r["id"] == rec["id"]
                            for r in payload["records"]))
        filtered = D.invoke("platform.recoveries",
                            {"ENGINE": "dm", "FORMAT": "json"})
        self.assertEqual([r["engine"] for r in
                          json.loads(filtered["output"])["records"]], ["dm"])
        one = D.invoke("platform.recoveries",
                       {"ID": rec["id"], "FORMAT": "json"})
        self.assertEqual(json.loads(one["output"])["id"], rec["id"])


class UiAndCapabilityAlignmentTest(unittest.TestCase):
    """Bottom-layer support stays; only the confusing UI entry disappears."""

    def test_internal_dual_panels_hidden_but_all_apis_kept(self):
        from web.api import ApiHandler
        from web.static_index import HTML_INDEX
        self.assertNotIn("{n:'双入口'", HTML_INDEX)
        self.assertNotIn("grp:'双入口 · v2.2k'", HTML_INDEX)
        for pid in ("dualist", "dualparity", "dualrun"):
            self.assertNotIn("id:'%s'" % pid, HTML_INDEX)
        for path in ("/api/dual", "/api/dual/list", "/api/dual/parity",
                     "/api/info", "/api/recover-any", "/api/oracle/workflow"):
            self.assertIn(path, ApiHandler.ROUTES)
        self.assertIn("{n:'恢复调度'", HTML_INDEX)
        for pid in ("odir", "recoverany", "oworkflow"):
            self.assertIn("id:'%s'" % pid, HTML_INDEX)

    def test_recovery_panel_is_exposed_and_wired(self):
        from web.api import ApiHandler
        from web.static_index import HTML_INDEX
        self.assertIn("id:'recoveries'", HTML_INDEX)
        self.assertIn("renderRecoveries()", HTML_INDEX)
        self.assertIn("loadHomeRec()", HTML_INDEX)
        self.assertIn("/api/recoveries", HTML_INDEX)
        self.assertEqual(ApiHandler.ROUTES["/api/recoveries"],
                         "handle_recoveries")
        self.assertNotIn("/api/recoveries", ApiHandler.LEDGER_ROUTES)
        self.assertIn("/api/unload", ApiHandler.LEDGER_ROUTES)

    def test_capability_and_cli_are_registered(self):
        from cli import commands as CMDS
        from core.capabilities import CAPABILITIES
        cap = next(c for c in CAPABILITIES if c["id"] == "platform.recoveries")
        self.assertEqual(cap["engine"], "platform")
        self.assertIn("aidbm recoveries", cap["cmd"])
        self.assertIn("/api/recoveries", cap["cmd"])
        self.assertIn("manifest.json", cap["desc"])
        dual = next(c for c in CAPABILITIES if c["id"] == "platform.dual")
        self.assertIn("不在工作台导航暴露", dual["desc"])
        for cmd in ("dual", "admin", "workflow", "recoveries"):
            self.assertIn(cmd, CMDS.CliRunner.HANDLERS)
        parser = CMDS.CliRunner(argv=[]).build_parser()
        args = parser.parse_args(["recoveries", "--limit", "5",
                                  "--format", "json"])
        self.assertEqual(args.cmd, "recoveries")
        self.assertEqual(args.limit, 5)
        self.assertEqual(args.format, "json")
        self.assertTrue(parser.parse_args(["recoveries", "--backfill"]).backfill)


if __name__ == "__main__":
    unittest.main()
