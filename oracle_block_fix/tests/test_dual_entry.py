"""v2.2k: every capability must be reachable from both Web and CLI.

The registry ``core.dual.DUAL`` is the contract.  These tests check that
both sides of the contract really exist, that a Web request and a CLI
invocation of the same capability produce the same handler output, and that
the three pgder gaps (JSON/TXT export, preview-without-writing, DDL name
matching by column count) work on a genuine synthetic Oracle block file.
"""
from __future__ import annotations

import contextlib
import io
import json
import shutil
import unittest
from pathlib import Path

from core import constants as C
from core import dual as D
from tests import make_datafile, make_temp_dir
from tests.test_rowdata import build_table_block, put_block
from web.api import ApiHandler


class ParityRegistryTest(unittest.TestCase):
    def test_no_missing_side(self):
        rep = D.parity_report()
        self.assertEqual([], rep["missing"])
        self.assertTrue(rep["ok"])
        self.assertGreater(rep["total"], 80)
        self.assertGreater(rep["web_dedicated"], 60)
        self.assertGreater(rep["web_bridge"], 0)

    def test_every_web_route_has_a_cli_capability(self):
        from web.server import _PUBLIC_GET
        # protocol-only endpoints are deliberately not capabilities
        protocol = {"/", "/index.html", "/favicon.ico", "/api/session",
                    "/api/login", "/api/logout", "/api/upload",
                    "/api/license", "/api/version", "/api/dual",
                    "/api/dual/list", "/api/dual/parity", "/api/capabilities",
                    "/api/audit", "/api/job/submit", "/api/job/status",
                    "/api/job/list", "/api/job/cancel", "/api/listdir",
                    "/api/linux/types", "/api/instances", "/api/instances/add",
                    "/api/instances/del", "/api/instances/test",
                    "/api/license/activate", "/api/license/deactivate",
                    "/api/online/mysql/logs", "/api/online/mysql/flash",
                    "/api/online/mysql/apply", "/api/online/mysql/ibds",
                    "/api/online/mysql/recover",
                    "/api/online/oracle/files",
                    "/api/online/oracle/unload"}
        mapped = {c["web"] for c in D.describe()}
        routes = set(ApiHandler.ROUTES) | set(_PUBLIC_GET)
        unmapped = sorted(r for r in routes
                          if r.startswith("/api/") and r not in mapped
                          and r not in protocol)
        self.assertEqual([], unmapped)

    def test_every_cli_handler_has_a_web_capability(self):
        from cli.commands import CliRunner
        mapped = {c["cli"].split()[0] for c in D.describe()}
        # documented, deliberate CLI-only entries:
        #  * dual         - the bridge itself, not a capability
        #  * mcp          - the MCP transport launcher (it *exposes* every
        #                  capability; it is not one, and must never be
        #                  reachable through the bridge as a capability)
        #  * damage*/testmarkdel - destructive --debug test hooks; exposing
        #                  them on an HTTP surface would be a safety hole
        cli_only = {"dual", "mcp", "damage1", "damage2", "testmarkdel"}
        unmapped = sorted(set(CliRunner.HANDLERS) - mapped)
        self.assertEqual(sorted(cli_only), unmapped)

    def test_dual_list_and_parity_endpoints(self):
        h = ApiHandler()
        listing = h.handle("/api/dual/list", {})
        self.assertTrue(listing["ok"])
        self.assertEqual(D.parity_report(), listing["data"]["parity"])
        self.assertEqual(len(D.describe()),
                         len(listing["data"]["capabilities"]))
        self.assertEqual(D.parity_report(),
                         h.handle("/api/dual/parity", {})["data"])


class DualInvokeTest(unittest.TestCase):
    def setUp(self):
        self.dir = make_temp_dir()
        self.file = make_datafile(self.dir / "cold.dbf", tsname="USERS",
                                  fno=7)
        put_block(self.file, 2, build_table_block(
            sid=555, block_no=2,
            table_rows=[[[b"\xc3\x02\x18\x2e", "中文".encode("gbk")]]]))
        put_block(self.file, 3, build_table_block(
            sid=556, block_no=3, table_rows=[[[b"X", b"Y", b"Z"]]]))
        put_block(self.file, 4, build_table_block(
            sid=557, block_no=4, table_rows=[[]]))

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def _cli(self, argv):
        from cli.commands import CliRunner
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
            code = CliRunner(argv).run()
        return code, buf.getvalue()

    def test_same_output_cli_and_web(self):
        """Bridge output == native CLI output for the very same capability."""
        code, native = self._cli(["info", str(self.file)])
        self.assertEqual(C.EXIT_OK, code)
        res = D.invoke("oracle.info", {"FILE": str(self.file)})
        self.assertEqual(native, res["output"])
        web = ApiHandler().handle("/api/dual",
                                  {"cmd": ["oracle.info"],
                                   "FILE": [str(self.file)]})
        self.assertTrue(web["ok"], web)
        self.assertEqual(native, web["data"]["output"])

    def test_unload_via_bridge_and_web_unload(self):
        out = str(self.dir / "rows.csv")
        params = {"FILE": str(self.file), "ALL": "1", "COLS": "ID,NAME",
                  "OUTPUT": out, "SEGMENTS": "1", "CHARSET": "ZHS16GBK"}
        res = D.invoke("oracle.unload.table", params)
        self.assertIn("unloaded", res["output"])
        self.assertTrue(Path(out).exists())
        self.assertIn("ID,NAME", Path(out).read_text(encoding="utf-8"))
        self.assertTrue(Path(self.dir / "rows.segments.csv").exists())

        web = ApiHandler().handle("/api/unload",
                                  {"file": [str(self.file)],
                                   "mode": ["table"], "DDL": [""],
                                   "COLS": ["ID,NAME"], "ALL": ["1"],
                                   "OUTPUT": [str(self.dir / "web.csv")]})
        self.assertTrue(web["ok"], web)
        self.assertIn("unloaded", web["data"]["output"])
        self.assertTrue(Path(self.dir / "web.csv").exists())

    def test_unknown_capability_and_option_are_rejected(self):
        with self.assertRaises(C.ArgError):
            D.invoke("no.such.capability", {})
        with self.assertRaises(C.ArgError):
            D.invoke("oracle.unload.table",
                     {"FILE": str(self.file), "ALL": "1", "BOGUS": "x"})

    def test_directory_inventory_from_web(self):
        res = ApiHandler().handle("/api/info", {"file": [str(self.dir)]})
        self.assertTrue(res["ok"], res)
        self.assertTrue(res["data"]["is_dir"])
        self.assertIn("physical datafile inventory", res["data"]["inventory"])
        self.assertIn("cold.dbf", res["data"]["inventory"])

    def test_ctl_dir_diff_does_not_break_ctl_info(self):
        # no real control file on the test box: the parse itself must fail
        # cleanly rather than being swallowed by the new DIR= branch
        res = ApiHandler().handle("/api/ctl",
                                  {"file": [str(self.dir / "missing.ctl")],
                                   "DIR": [str(self.dir)]})
        self.assertFalse(res["ok"])

    def test_ctl_dir_diff_is_wired_to_the_cli_handler(self):
        from unittest import mock
        fake = {"datafiles": [], "logfiles": [], "tempfiles": [],
                "tablespaces": []}
        with mock.patch("recovery.ctlfile.ControlFile") as cf, \
                mock.patch("core.dual.invoke",
                           return_value={"code": 0, "output": "DIFF"}) as inv:
            cf.return_value.info.return_value = fake
            res = ApiHandler().handle("/api/ctl",
                                      {"file": ["control01.ctl"],
                                       "DIR": [str(self.dir)]})
        self.assertTrue(res["ok"], res)
        self.assertEqual("DIFF", res["data"]["diff"])
        self.assertIn("DIR", inv.call_args[0][1])

    def test_bridge_reaches_non_oracle_engines(self):
        cap = D.invoke("platform.capabilities", {})
        self.assertIn("standardized capabilities", cap["output"])
        self.assertIn("Web/CLI dual entry", cap["output"])
        mach = D.invoke("platform.machineid", {})
        self.assertTrue(mach["output"].strip())
        dm = D.invoke("dm.dmscan", {"FILE": str(self.file)})
        self.assertTrue(dm["output"].strip())
        kb = D.invoke("kb.diagnose", {"PGDATA": str(self.dir)})
        self.assertTrue(kb["output"].strip())

    def test_mysql_scan_accepts_raw(self):
        res = ApiHandler().handle("/api/mysql/scan",
                                  {"file": [str(self.file)], "RAW": ["1"]})
        self.assertNotIn("unknown option: RAW", res.get("message", ""))

    def test_pg_carve_without_cols_uses_raw_mode(self):
        res = ApiHandler().handle("/api/pg/carve",
                                  {"file": [str(self.file)],
                                   "out": [str(self.dir / "raw.csv")]})
        self.assertNotIn("COLS= required", res.get("message", ""))

    def test_dm_recover_auto_routes_through_cli(self):
        res = ApiHandler().handle("/api/dm/recover",
                                  {"file": [str(self.file)],
                                   "AUTO": ["1"], "DICT": ["missing.dbf"]})
        self.assertNotIn("need COLS=", res.get("message", ""))

    def test_recover_any_probe_only(self):
        res = ApiHandler().handle("/api/recover-any",
                                  {"TARGET": [str(self.file)],
                                   "PROBE_ONLY": ["1"]})
        self.assertTrue(res["ok"], res)
        self.assertIn("=== probe ===", res["data"]["output"])
        self.assertNotIn("=== execute ===", res["data"]["output"])


class WorkflowTest(unittest.TestCase):
    def setUp(self):
        self.dir = make_temp_dir()
        self.file = make_datafile(self.dir / "cold.dbf", tsname="USERS",
                                  fno=7)
        put_block(self.file, 2, build_table_block(
            sid=555, block_no=2,
            table_rows=[[[b"\xc3\x02\x18\x2e", "中文".encode("gbk")]]]))
        put_block(self.file, 3, build_table_block(
            sid=556, block_no=3, table_rows=[[[b"X", b"Y", b"Z"]]]))
        put_block(self.file, 4, build_table_block(
            sid=557, block_no=4, table_rows=[[]]))
        self.ddl2 = self.dir / "t2.sql"
        self.ddl2.write_text("CREATE TABLE T2 (ID NUMBER(10), "
                             "NAME VARCHAR2(50));", encoding="utf-8")
        self.ddl3 = self.dir / "t3.sql"
        self.ddl3.write_text("CREATE TABLE T3 (A NUMBER, B VARCHAR2(5), "
                             "C DATE);", encoding="utf-8")

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def _cli(self, argv):
        from cli.commands import CliRunner
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
            code = CliRunner(argv).run()
        return code, buf.getvalue()

    def _web(self, params):
        form = {k: [v] for k, v in params.items()}
        return ApiHandler().handle("/api/oracle/workflow", form)

    def test_preview_writes_nothing(self):
        before = set(p.name for p in self.dir.iterdir())
        res = self._web({"FILE": str(self.file), "OBJ": "555",
                         "DDL": str(self.ddl2), "PREVIEW": "1"})
        self.assertTrue(res["ok"], res)
        data = res["data"]
        self.assertEqual("preview", data["mode"])
        self.assertFalse(data["written"])
        self.assertEqual("", data["output"])
        self.assertEqual(1, data["rows"])
        self.assertIn("ID", data["header"])
        self.assertEqual(set(before), set(p.name for p in self.dir.iterdir()))

    def test_json_and_txt_export(self):
        for fmt, suffix in (("json", ".json"), ("txt", ".txt"),
                            ("csv", ".csv")):
            out = str(self.dir / ("export_" + fmt + ".csv"))
            res = self._web({"FILE": str(self.file), "OBJ": "555",
                             "DDL": str(self.ddl2), "FORMAT": fmt,
                             "OUTPUT": out})
            self.assertTrue(res["ok"], res)
            self.assertTrue(res["data"]["written"])
            p = Path(res["data"]["output"])
            self.assertTrue(p.exists(), p)
            if suffix != ".csv":
                self.assertEqual(suffix, p.suffix)
            self.assertIn("中文" if fmt != "csv" else "ID",
                          p.read_text(encoding="utf-8"))
        j = json.loads((self.dir / "export_json.json").
                       read_text(encoding="utf-8"))
        self.assertEqual(1, len(j))
        self.assertIn("ID", j[0])

    def test_match_by_column_count(self):
        res = self._web({"FILE": str(self.file), "MATCH": "1",
                         "DDLS": "%s,%s" % (self.ddl2, self.ddl3)})
        self.assertTrue(res["ok"], res)
        data = res["data"]
        self.assertEqual("inspect", data["mode"])
        self.assertFalse(data["written"])
        by_objd = {int(m["objd"]): m for m in data["matches"]}
        self.assertEqual("UNIQUE", by_objd[555]["status"])
        self.assertEqual("T2", by_objd[555]["table"])
        self.assertEqual("UNIQUE", by_objd[556]["status"])
        self.assertEqual("T3", by_objd[556]["table"])
        self.assertEqual("NO_MATCH", by_objd[557]["status"])
        self.assertTrue(any("suggestion" in w for w in data["warnings"]))

    def test_segments_registry_without_export(self):
        res = self._web({"FILE": str(self.file), "SEGMENTS": "1"})
        self.assertTrue(res["ok"], res)
        self.assertEqual(3, len(res["data"]["segments"]))
        self.assertIn("NO_ROWS", [s["status"]
                                  for s in res["data"]["segments"]])

    def test_cli_and_web_workflow_agree(self):
        argv = ["workflow", "FILE=" + str(self.file), "OBJ=555",
                "DDL=" + str(self.ddl2), "PREVIEW=1"]
        code, text = self._cli(argv)
        self.assertEqual(C.EXIT_OK, code, text)
        self.assertIn("rows      : 1", text)
        web = self._web({"FILE": str(self.file), "OBJ": "555",
                         "DDL": str(self.ddl2), "PREVIEW": "1"})
        self.assertEqual(1, web["data"]["rows"])

    def test_admin_web_reverse_bridge(self):
        """CLI can drive the Web API in-process; same JSON envelope."""
        code, text = self._cli(["admin", "web",
                                "PATH=/api/oracle/workflow",
                                "ARGS=FILE=%s OBJ=555 DDL=%s PREVIEW=1"
                                % (self.file, self.ddl2)])
        self.assertEqual(C.EXIT_OK, code, text)
        payload = json.loads(text)
        self.assertTrue(payload["ok"], payload)
        self.assertEqual("preview", payload["data"]["mode"])
        self.assertEqual(1, payload["data"]["rows"])
        self.assertFalse(payload["data"]["written"])

    def test_bad_format_and_missing_file_rejected(self):
        self.assertFalse(self._web({"FILE": str(self.file), "OBJ": "555",
                                    "FORMAT": "xml"})["ok"])
        self.assertFalse(self._web({"FILE": str(self.dir / "nope.dbf"),
                                    "OBJ": "555"})["ok"])


class AdminCliTest(unittest.TestCase):
    def _cli(self, argv):
        from cli.commands import CliRunner
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
            code = CliRunner(argv).run()
        return code, buf.getvalue()

    def test_admin_parity_matches_registry(self):
        code, text = self._cli(["admin", "parity"])
        self.assertEqual(C.EXIT_OK, code, text)
        self.assertEqual(D.parity_report(), json.loads(text))

    def test_dual_list_is_ok(self):
        code, text = self._cli(["dual", "list"])
        self.assertEqual(C.EXIT_OK, code, text)
        self.assertIn("parity: OK", text)

    def test_admin_web_calls_web_handler(self):
        code, text = self._cli(["admin", "web", "PATH=/api/dual/parity"])
        self.assertEqual(C.EXIT_OK, code, text)
        payload = json.loads(text)
        self.assertTrue(payload["ok"], payload)
        self.assertEqual(D.parity_report(), payload["data"])

    def test_admin_audit_matches_web(self):
        code, text = self._cli(["admin", "audit", "LIMIT=3"])
        self.assertEqual(C.EXIT_OK, code, text)
        self.assertIn("entries", json.loads(text))
        web = ApiHandler().handle("/api/audit", {"LIMIT": ["3"]})
        self.assertTrue(web["ok"], web)
        self.assertEqual(json.loads(text), web["data"])


class ContinuousOptimizationTest(unittest.TestCase):
    """v2.2k follow-ups: bridge safety, bounded preview, streaming JSON,
    and honest DDL matching on shared column counts."""

    def setUp(self):
        self.dir = make_temp_dir()
        self.file = make_datafile(self.dir / "cold.dbf", tsname="USERS",
                                  fno=7)
        put_block(self.file, 2, build_table_block(
            sid=555, block_no=2,
            table_rows=[[[b"\xc3\x02\x18\x2e", "中文".encode("gbk")]]]))
        put_block(self.file, 3, build_table_block(
            sid=556, block_no=3, table_rows=[[[b"X", b"Y", b"Z"]]]))

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def _web(self, params):
        return ApiHandler().handle("/api/oracle/workflow",
                                   {k: [v] for k, v in params.items()})

    # --- mode-dispatch capabilities must not silently run the default -----
    def test_mode_dispatch_matches_native_cli(self):
        """parity only checked existence; semantics could still drift."""
        from cli.commands import CliRunner

        def native(argv):
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
                code = CliRunner(argv).run()
            return code, buf.getvalue()

        cases = (
            ("fs.types", ["linux-recover", "types"], {}),
            ("platform.jobs", ["admin", "jobs"], {}),
            ("platform.instances", ["admin", "instances"], {}),
            ("platform.license", ["admin", "license"], {}),
            ("platform.audit", ["admin", "audit"], {}),
        )
        for name, argv, params in cases:
            with self.subTest(name=name):
                code, text = native(argv)
                res = D.invoke(name, params)
                self.assertEqual(code, res["code"], name)
                if text.lstrip().startswith("{"):
                    self.assertEqual(set(json.loads(text)),
                                     set(json.loads(res["output"])), name)
                else:
                    self.assertEqual(text, res["output"], name)

    def test_namespace_defaults_cover_every_argparse_dest(self):
        """Adding a CLI option must not silently break the Web bridge."""
        from cli.commands import CliRunner

        dests = set()

        def walk(parser):
            for action in parser._actions:
                dests.add(action.dest)
                if hasattr(action, "choices") and isinstance(action.choices,
                                                             dict):
                    for sub in action.choices.values():
                        if hasattr(sub, "_actions"):
                            walk(sub)

        walk(CliRunner([]).build_parser(False))
        missing = sorted(d for d in dests
                         if d != "help" and d not in D._DEFAULT_ATTRS)
        self.assertEqual([], missing)

    # --- generic bridge must not bypass the Web danger confirmation -------
    def test_bridge_requires_confirm_for_write_capabilities(self):
        with self.assertRaises(C.ArgError) as cm:
            D.invoke("oracle.repair", {"FILE": str(self.file)})
        self.assertIn("CONFIRM=1", str(cm.exception))
        self.assertIn("on-disk state", str(cm.exception))
        # lowercase is accepted as well; CONFIRM is never forwarded as a
        # handler KEY=VALUE option
        with self.assertRaises(C.ArgError) as cm2:
            D.invoke("recovery.any", {"confirm": "0"})
        self.assertIn("CONFIRM=1", str(cm2.exception))
        # a read-only capability is unchanged
        self.assertTrue(D.invoke("oracle.info",
                                 {"FILE": str(self.file)})["output"])

    def test_danger_flag_is_exposed_to_the_ui(self):
        rep = D.parity_report()
        self.assertGreater(rep["dangerous"], 10)
        caps = {c["id"]: c for c in D.describe()}
        self.assertTrue(caps["oracle.repair"]["danger"])
        self.assertFalse(caps["oracle.info"]["danger"])
        self.assertFalse(caps["oracle.unload.table"]["danger"])
        listing = ApiHandler().handle("/api/dual/list", {})["data"]
        self.assertEqual(rep["dangerous"], listing["parity"]["dangerous"])

    def test_web_bridge_confirm_checkbox_is_honoured(self):
        # the UI sends CONFIRM as its own field, not inside `args`
        res = ApiHandler().handle("/api/dual",
                                  {"cmd": ["oracle.info"],
                                   "CONFIRM": [""],
                                   "file": [str(self.file)]})
        self.assertTrue(res["ok"], res)

    def test_dedicated_recoverany_endpoint_is_not_broken(self):
        from unittest import mock
        h = ApiHandler()
        # executing (not probing) must still be refused without confirmation
        res = h.handle("/api/recover-any", {"TARGET": [str(self.file)]})
        self.assertFalse(res["ok"])
        self.assertIn("CONFIRM=1", res["message"])
        # probe-only stays read-only and needs no confirmation
        probe = h.handle("/api/recover-any",
                         {"TARGET": [str(self.file)], "PROBE_ONLY": ["1"]})
        self.assertTrue(probe["ok"], probe)
        # the dedicated endpoint forwards the UI checkbox to the bridge
        with mock.patch("core.dual.invoke",
                        return_value={"code": 0, "output": "ok"}) as inv:
            h.handle("/api/recover-any",
                     {"TARGET": ["x"], "CONFIRM": ["1"]})
        self.assertEqual("1", inv.call_args[0][1]["CONFIRM"])

    # --- lossless parameter parsing --------------------------------------
    def test_parse_args_text_plain_and_json(self):
        self.assertEqual({"A": "1", "B": "x"},
                         D.parse_args_text("A=1 B=x"))
        self.assertEqual({"A": "1", "B": "x"},
                         D.parse_args_text("A=1,B=x"))
        self.assertEqual({"FILE": "/mnt/my data/u.dbf", "OBJ": "42"},
                         D.parse_args_text(
                             '{"FILE":"/mnt/my data/u.dbf","OBJ":"42"}'))
        self.assertEqual({}, D.parse_args_text(""))
        with self.assertRaises(C.ArgError):
            D.parse_args_text("{bad json")

    def test_web_dual_accepts_json_args(self):
        args = json.dumps({"FILE": str(self.file), "OBJ": "555"})
        res = ApiHandler().handle("/api/dual",
                                  {"cmd": ["oracle.info"], "args": [args]})
        self.assertTrue(res["ok"], res)
        self.assertIn("File", res["data"]["output"])

    def test_admin_web_accepts_json_args(self):
        from cli.commands import CliRunner
        args = json.dumps({"FILE": str(self.file), "OBJ": "555",
                           "PREVIEW": "1"})
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
            code = CliRunner(["admin", "web",
                              "PATH=/api/oracle/workflow",
                              "ARGS=" + args]).run()
        self.assertEqual(C.EXIT_OK, code, buf.getvalue())
        self.assertTrue(json.loads(buf.getvalue())["ok"])

    # --- bounded preview (Web response must not carry a whole table) -----
    def test_preview_is_bounded_and_reports_truncation(self):
        res = self._web({"FILE": str(self.file), "ALL": "1",
                         "PREVIEW": "1", "PREVIEWLIMIT": "1"})
        self.assertTrue(res["ok"], res)
        data = res["data"]
        self.assertEqual(1, data["rows"])
        self.assertEqual(1, len(data["preview"]))
        self.assertEqual(1, data["preview_limit"])
        self.assertTrue(data["preview_truncated"])
        self.assertIn("truncated", data["note"])
        self.assertFalse(data["written"])
        self.assertEqual(set(p.name for p in self.dir.iterdir()),
                         {"cold.dbf"})

    def test_default_preview_limit_does_not_truncate_small_tables(self):
        res = self._web({"FILE": str(self.file), "OBJ": "555",
                         "PREVIEW": "1"})
        self.assertTrue(res["ok"], res)
        self.assertEqual(20, res["data"]["preview_limit"])
        self.assertFalse(res["data"]["preview_truncated"])

    def test_bad_previewlimit_is_rejected(self):
        self.assertFalse(self._web({"FILE": str(self.file), "OBJ": "555",
                                    "PREVIEW": "1",
                                    "PREVIEWLIMIT": "abc"})["ok"])

    # --- streaming JSON stays byte-compatible ----------------------------
    def test_streaming_json_is_byte_compatible(self):
        from recovery.unloader import Unloader
        header = ["ROWID", "A", "B"]
        rows = [["r1", "x", "中文"], ["r2", "", "line\nbreak"]]
        p = self.dir / "stream.json"
        Unloader._write_json(p, header, rows)
        expected = json.dumps([dict(zip(header, r)) for r in rows],
                              ensure_ascii=False, indent=2) + "\n"
        self.assertEqual(expected, p.read_text(encoding="utf-8"))
        loaded = json.loads(p.read_text(encoding="utf-8"))
        self.assertEqual(["r1", "r2"], [x["ROWID"] for x in loaded])
        self.assertEqual("中文", loaded[0]["B"])
        self.assertIn("\n", loaded[1]["B"])
        empty = self.dir / "empty.json"
        Unloader._write_json(empty, header, [])
        self.assertEqual("[]\n", empty.read_text(encoding="utf-8"))

    # --- shared DDL must not be reported as UNIQUE for every segment -----
    def test_match_downgrades_ddl_claimed_by_many_segments(self):
        from recovery.workflow import match_segments
        specs = [{"name": "T", "columns": ["A", "B"],
                  "types": [1, 1], "warnings": []}]
        segs = [{"objd": 1, "cols": 2, "rows": 5},
                {"objd": 2, "cols": 2, "rows": 7}]
        out = match_segments(segs, specs)
        self.assertEqual(["AMBIGUOUS", "AMBIGUOUS"],
                         [m["status"] for m in out])
        self.assertEqual(["", ""], [m["table"] for m in out])
        self.assertTrue(all("also claimed by" in m["reason"] for m in out))
        self.assertEqual([2], out[0]["shared_segments"])

    def test_match_reports_multiple_ddls_and_no_match(self):
        from recovery.workflow import match_segments
        specs = [{"name": "T1", "columns": ["A", "B"],
                  "types": [1, 1], "warnings": []},
                 {"name": "T2", "columns": ["X", "Y"],
                  "types": [1, 1], "warnings": []}]
        out = match_segments([{"objd": 7, "cols": 2, "rows": 1},
                              {"objd": 8, "cols": 9, "rows": 1}], specs)
        self.assertEqual("AMBIGUOUS", out[0]["status"])
        self.assertIn("share", out[0]["reason"])
        self.assertEqual(["T1", "T2"], out[0]["candidates"])
        self.assertEqual("NO_MATCH", out[1]["status"])


if __name__ == "__main__":
    unittest.main()
