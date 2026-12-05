"""MCP / Skills distribution-surface regression guard (v2.3).

Guards the promise behind the marketplace listing: every registered AIDBM
capability is reachable (a) as an MCP tool and (b) as a generated skill, and
both go through the *same* ``core.dual.invoke`` execution path.  A drift here
means an agent calling ``aidbm_oracle_unload_table`` silently does something
different from ``aidbm unload table`` - the failure mode this file exists to
prevent.
"""
import json
import os
import re
import threading
import unittest
import urllib.error
import urllib.request

from mcp import spec as S
from mcp.server import (AidbmMcpServer, JsonRpcError, build_params,
                        handle_line)


def _tools():
    return {t["name"]: t for t in S.build_tools()}


class ToolCatalogueTest(unittest.TestCase):
    def test_one_tool_per_capability(self):
        from core.dual import DUAL
        names = set(_tools())
        expected = {S.tool_name(c) for c in DUAL} | set(S.META_TOOLS)
        self.assertEqual(names, expected)
        self.assertEqual(len(names), len(DUAL) + len(S.META_TOOLS))

    def test_names_are_protocol_legal(self):
        for name in _tools():
            self.assertRegex(name, S.NAME_RE, "illegal MCP tool name %r" % name)
            self.assertLessEqual(len(name), 64)

    def test_schema_envelope(self):
        for name, tool in _tools().items():
            schema = tool["inputSchema"]
            self.assertEqual(schema["type"], "object")
            self.assertFalse(schema["additionalProperties"])
            if name in S.META_TOOLS:
                continue
            self.assertIn("args", schema["properties"])
            self.assertIn("confirm", schema["properties"])
            for req in schema["required"]:
                self.assertIn(req, schema["properties"])

    def test_write_capabilities_are_flagged(self):
        from core.dual import _WRITE_CAPABILITIES
        tools = _tools()
        for cap_id in _WRITE_CAPABILITIES:
            tool = tools[S.tool_name(cap_id)]
            self.assertTrue(tool["annotations"]["destructiveHint"], cap_id)
            self.assertFalse(tool["annotations"]["readOnlyHint"], cap_id)
            self.assertIn("confirm", tool["inputSchema"]["properties"])

    def test_no_file_capabilities_do_not_require_file(self):
        tools = _tools()
        for cap_id in ("platform.version", "platform.capabilities",
                       "platform.machineid", "platform.audit", "fs.types"):
            self.assertNotIn("file",
                             tools[S.tool_name(cap_id)]["inputSchema"]["required"],
                             cap_id)
        self.assertIn("file",
                      tools[S.tool_name("oracle.unload.table")]["inputSchema"]["required"])

    def test_curated_params_match_cli_whitelist(self):
        """Curated MCP options must be accepted by the CLI handler whitelist."""
        from cli.handlers import _UNLOAD_KW, _DM_KW
        unload = _tools()[S.tool_name("oracle.unload.table")]["inputSchema"]
        allowed = {k.lower() for k in _UNLOAD_KW}
        for prop in unload["properties"]:
            if prop in ("file", "args", "confirm", "preview", "previewlimit",
                        "infer", "match"):
                continue
            self.assertIn(prop, allowed, "unload option %r not in _UNLOAD_KW" % prop)
        dm = _tools()[S.tool_name("dm.dmrecover")]["inputSchema"]
        dm_allowed = {k.lower() for k in _DM_KW} | {"dict_file"}   # --dict-file
        for prop in dm["properties"]:
            if prop in ("file", "args", "confirm", "format"):
                continue
            self.assertIn(prop, dm_allowed, "DM option %r not in _DM_KW" % prop)


class ProtocolTest(unittest.TestCase):
    def setUp(self):
        self.srv = AidbmMcpServer()

    def call(self, method, params=None, msg_id=1):
        return self.srv.handle({"jsonrpc": "2.0", "id": msg_id,
                                "method": method, "params": params or {}})

    def test_initialize_negotiates_version(self):
        res = self.call("initialize", {"protocolVersion": "2025-03-26",
                                       "capabilities": {}})
        self.assertEqual(res["result"]["protocolVersion"], "2025-03-26")
        self.assertEqual(res["result"]["serverInfo"]["name"], "aidbm")
        self.assertIn("tools", res["result"]["capabilities"])
        unknown = self.call("initialize", {"protocolVersion": "1999-01-01"})
        self.assertEqual(unknown["result"]["protocolVersion"], S.PROTOCOL_VERSION)

    def test_notifications_get_no_response(self):
        self.assertIsNone(self.srv.handle({"jsonrpc": "2.0",
                                           "method": "notifications/initialized"}))
        self.assertIsNone(handle_line(self.srv, ""))

    def test_ping_and_unknown_method(self):
        self.assertEqual(self.call("ping")["result"], {})
        err = self.call("does/not/exist")
        self.assertEqual(err["error"]["code"], -32601)

    def test_tools_list_matches_catalogue(self):
        res = self.call("tools/list")
        self.assertEqual(len(res["result"]["tools"]), len(S.build_tools()))

    def test_call_readonly_capability(self):
        res = self.call("tools/call", {"name": "aidbm_platform_version",
                                       "arguments": {}})
        result = res["result"]
        self.assertFalse(result.get("isError"))
        self.assertIn("aidbm v", result["content"][0]["text"])
        self.assertEqual(result["structuredContent"]["code"], 0)
        self.assertIn("capability", result["structuredContent"])

    def test_write_capability_needs_confirm(self):
        res = self.call("tools/call", {"name": "aidbm_oracle_repair",
                                       "arguments": {"file": "/tmp/x.dbf"}})
        self.assertTrue(res["result"]["isError"])
        self.assertIn("CONFIRM", res["result"]["content"][0]["text"])

    def test_missing_file_is_reported(self):
        res = self.call("tools/call", {"name": "aidbm_oracle_unload_table",
                                       "arguments": {"obj": "42"}})
        self.assertTrue(res["result"]["isError"])
        self.assertIn("file", res["result"]["content"][0]["text"])

    def test_unknown_tool_is_protocol_error(self):
        # The transport wraps JsonRpcError into the response's error member.
        res = self.call("tools/call", {"name": "aidbm_nope", "arguments": {}})
        self.assertEqual(res["error"]["code"], -32602)
        with self.assertRaises(JsonRpcError):
            self.srv._dispatch("tools/call",
                               {"name": "aidbm_nope", "arguments": {}})

    def test_meta_tools(self):
        caps = self.call("tools/call", {"name": "aidbm_capabilities",
                                        "arguments": {}})["result"]
        self.assertEqual(caps["structuredContent"]["count"],
                         len(caps["structuredContent"]["capabilities"]))
        schema = self.call("tools/call", {"name": "aidbm_tool_schema",
                                          "arguments": {
                                              "capability": "oracle.unload.table"}})
        self.assertIn("inputSchema", schema["result"]["structuredContent"]["tool"])
        parity = self.call("tools/call", {"name": "aidbm_parity",
                                          "arguments": {}})["result"]
        self.assertEqual(parity["structuredContent"]["mcp_tools"],
                         len(S.build_tools()))

    def test_batch_and_parse_error(self):
        batch = self.srv.handle([
            {"jsonrpc": "2.0", "id": 1, "method": "ping"},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
        ])
        self.assertEqual(len(batch), 2)
        err = json.loads(handle_line(self.srv, "{bad json"))
        self.assertEqual(err["error"]["code"], -32700)


class ArgumentBridgeTest(unittest.TestCase):
    def test_flatten(self):
        params = build_params({"file": "/mnt/a b/u.dbf", "obj": 42,
                               "segments": True, "deleted": False,
                               "args": {"CHARSET": "ZHS16GBK"}})
        self.assertEqual(params["file"], "/mnt/a b/u.dbf")
        self.assertEqual(params["OBJ"], "42")
        self.assertEqual(params["SEGMENTS"], "1")
        self.assertEqual(params["DELETED"], "0")
        self.assertEqual(params["CHARSET"], "ZHS16GBK")

    def test_name_passthrough_reaches_handler(self):
        """NAME= is a real unload option, not bridge meta - it must survive."""
        from cli import handlers as H
        from core import dual as D
        seen = {}
        original = H.cmd_unload_table

        def spy(ns):
            seen.update(vars(ns))
            return 0

        H.cmd_unload_table = spy
        try:
            result = D.invoke("oracle.unload.table",
                              {"file": "x.dbf", "NAME": "T1", "OBJ": "42"})
        finally:
            H.cmd_unload_table = original
        self.assertEqual(result["code"], 0)
        self.assertEqual(seen.get("name"), "T1")
        self.assertEqual(str(seen.get("obj")), "42")
        self.assertIn("NAME=T1", seen.get("kwargs"))


class ArgumentPlumbingTest(unittest.TestCase):
    """Curated MCP options must reach the handler, not die in argparse.

    A curated property that the handler does not accept shows up as
    "unknown option" / "the following arguments are required" - a silent
    drift that only surfaces when a real client calls the tool.
    """

    CAPS = ("pg.pgtables", "pg.pgrecover", "pg.pgwal", "pg.pgcarve",
            "kb.diagnose", "kb.tables", "kb.recover", "kb.wal",
            "dm.dmscan", "dm.dmtables", "dm.dmrecover",
            "mysql.myscan", "mysql.myflash",
            "oracle.unload.table", "fs.scan")

    def _call(self, cap_id, arguments):
        from mcp.server import call_tool
        name = S.tool_name(cap_id)
        return call_tool(name, arguments)

    def test_only_file_never_produces_argument_errors(self):
        bad_markers = ("unknown option", "the following arguments are required",
                       "unrecognized arguments", "invalid choice")
        for cap in self.CAPS:
            res = self._call(cap, {"file": "/tmp/aidbm-does-not-exist"})
            text = res["content"][0]["text"]
            for marker in bad_markers:
                self.assertNotIn(marker, text,
                                 "%s does not accept 'file': %s" % (cap, text[:200]))

    def test_pgdata_alias_for_datadir_capabilities(self):
        """kb.diagnose/pgtables take a datadir; MCP callers pass it as `file`."""
        params = build_params({"file": "/opt/Kingbase/ES/V9/data"},
                              "kb.diagnose")
        self.assertEqual(params["PGDATA"], "/opt/Kingbase/ES/V9/data")
        params = build_params({"file": "/data/pg"}, "pg.pgtables")
        self.assertEqual(params["PGDATA"], "/data/pg")
        # explicit pgdata wins over the alias
        params = build_params({"file": "/x", "pgdata": "/data/pg"},
                              "pg.pgtables")
        self.assertEqual(params["PGDATA"], "/data/pg")

    def _dests_for(self, tokens):
        """Walk ``aidbm a b`` sub-parsers and return the deepest dest set."""
        from cli.commands import CliRunner
        parser = CliRunner([]).build_parser(False)
        dests = set()
        for token in tokens:
            dests = {a.dest for a in parser._actions}
            sub = None
            for action in parser._actions:
                if hasattr(action, "choices") and isinstance(action.choices, dict):
                    sub = action.choices.get(token)
            if sub is None:
                break
            parser = sub
        return dests | {a.dest for a in parser._actions}

    def test_curated_props_are_real_handler_dests(self):
        from cli.handlers import _DM_KW
        from core.dual import DUAL
        kwargs_based = {"mysql.myscan", "mysql.myflash"}
        extra = {"dm.dmrecover": {k.lower() for k in _DM_KW}}
        for cap in self.CAPS:
            if cap in kwargs_based:
                continue
            tool = _tools()[S.tool_name(cap)]
            props = set(tool["inputSchema"]["properties"]) - {"file", "args",
                                                             "confirm"}
            dests = self._dests_for(DUAL[cap]["cli"].split())
            if "kwargs" in dests:
                # KEY=VALUE handlers carry their whitelist inside the handler;
                # test_curated_params_match_cli_whitelist checks those.
                continue
            dests |= extra.get(cap, set())
            self.assertTrue(props <= dests,
                            "%s exposes %s but handler dests are %s"
                            % (cap, sorted(props - dests), sorted(dests)))


class HttpTransportTest(unittest.TestCase):
    def setUp(self):
        from mcp.transports import make_http_server
        self.httpd = make_http_server(port=0)
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever,
                                       daemon=True)
        self.thread.start()

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=5)

    def _post(self, path, payload, headers=None):
        req = urllib.request.Request(
            "http://127.0.0.1:%d%s" % (self.port, path),
            data=json.dumps(payload).encode("utf-8"),
            headers=dict({"Content-Type": "application/json"}, **(headers or {})))
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))

    def test_healthz(self):
        with urllib.request.urlopen("http://127.0.0.1:%d/healthz" % self.port,
                                    timeout=10) as resp:
            body = json.loads(resp.read().decode("utf-8"))
        self.assertTrue(body["ok"])
        self.assertEqual(body["tools"], len(S.build_tools()))

    def test_initialize_over_http(self):
        status, body = self._post("/mcp", {
            "jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {"protocolVersion": S.PROTOCOL_VERSION}})
        self.assertEqual(status, 200)
        self.assertEqual(body["result"]["serverInfo"]["name"], "aidbm")

    def test_get_on_endpoint_is_405(self):
        req = urllib.request.Request("http://127.0.0.1:%d/mcp" % self.port)
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            urllib.request.urlopen(req, timeout=10)
        self.assertEqual(ctx.exception.code, 405)

    def test_bearer_token_enforced(self):
        from mcp.transports import make_http_server
        httpd = make_http_server(port=0, token="secret")
        port = httpd.server_address[1]
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        try:
            req = urllib.request.Request(
                "http://127.0.0.1:%d/mcp" % port,
                data=json.dumps({"jsonrpc": "2.0", "id": 1,
                                 "method": "ping"}).encode(),
                headers={"Content-Type": "application/json"})
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                urllib.request.urlopen(req, timeout=10)
            self.assertEqual(ctx.exception.code, 401)
            req.add_header("Authorization", "Bearer secret")
            with urllib.request.urlopen(req, timeout=10) as resp:
                self.assertEqual(resp.status, 200)
        finally:
            httpd.shutdown()
            httpd.server_close()
            thread.join(timeout=5)


class SkillPackageTest(unittest.TestCase):
    """The generated skill tree must stay in sync with the capability registry."""

    ROOT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        "skills")

    def setUp(self):
        if not os.path.isdir(self.ROOT):
            self.skipTest("skills/ not generated yet")

    def test_every_standard_capability_has_a_skill(self):
        from core.capabilities import CAPABILITIES
        dirs = [d for d in os.listdir(self.ROOT)
                if os.path.isfile(os.path.join(self.ROOT, d, "SKILL.md"))]
        for cap in CAPABILITIES:
            short = cap["id"].replace(".", "-")
            self.assertTrue(any(short in d for d in dirs),
                            "no skill for capability %s" % cap["id"])

    def test_frontmatter_is_valid(self):
        for entry in sorted(os.listdir(self.ROOT)):
            path = os.path.join(self.ROOT, entry, "SKILL.md")
            if not os.path.isfile(path):
                continue
            with open(path, encoding="utf-8") as fh:
                text = fh.read()
            self.assertTrue(text.startswith("---\n"), entry)
            head = text.split("---", 2)[1]
            self.assertRegex(head, r"(?m)^name:\s*\S")
            self.assertRegex(head, r"(?m)^description:\s*\S")
            self.assertRegex(head, r"(?m)^version:\s*\d+\.\d+\.\d+")
            name = re.search(r"(?m)^name:\s*(\S+)", head).group(1)
            self.assertEqual(name, entry, "frontmatter name != directory")

    def test_scripts_reference_existing_tools(self):
        from core.dual import DUAL
        valid = {S.tool_name(c) for c in DUAL} | set(S.META_TOOLS)
        for entry in sorted(os.listdir(self.ROOT)):
            path = os.path.join(self.ROOT, entry, "SKILL.md")
            if not os.path.isfile(path):
                continue
            with open(path, encoding="utf-8") as fh:
                text = fh.read()
            for tool in re.findall(r"aidbm_[a-z0-9_]+", text):
                if tool == "aidbm_call":       # the bundled executor script
                    continue
                self.assertIn(tool, valid,
                              "%s references unknown MCP tool %s" % (entry, tool))


if __name__ == "__main__":
    unittest.main()
