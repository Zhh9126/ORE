#!/usr/bin/env python3
"""逐项验证门禁：在打包/上传前把系统的每一项能力都过一遍。

    python3 testrun/verify_all.py                 # 全部小节
    python3 testrun/verify_all.py cli web        # 只跑指定小节

小节：
  cli         反射 argparse 取出所有命令路径，逐个 --help
  capabilities 20 项标准能力：字段、CLI 清单、Web 清单、矩阵
  web         71 个 API 路由：方法绑定 + 只读端点真实调用 + HTTP 探活
  engines     PG / KES / MySQL / Oracle 真机矩阵 + DM 离线扫描
  platform    双入口一致性、台账、授权状态、打包前置文件
  unit        全量 unittest

有副作用的端点只做注册/签名检查，绝不盲发请求（测试机上有真实数据库）。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import urllib.request

ROOT = "/opt/ORE-master/oracle_block_fix"
PY = sys.executable
VERIFY_PY = "/root/.workbuddy/binaries/python/versions/3.11.9/bin/python3"
if os.path.exists(VERIFY_PY) and sys.prefix.startswith("/usr"):
    PY = VERIFY_PY

RESULTS = []


def record(section, item, ok, detail=""):
    RESULTS.append((section, item, bool(ok), str(detail)[:160]))
    print("  [%s] %-52s %s" % ("PASS" if ok else "FAIL", item,
                                str(detail)[:90]), flush=True)


def run(argv, cwd=ROOT, timeout=900):
    try:
        p = subprocess.run(argv, cwd=cwd, capture_output=True, text=True,
                           timeout=timeout)
        return p.returncode, (p.stdout or "") + (p.stderr or "")
    except subprocess.TimeoutExpired as e:
        return 124, "TIMEOUT %s" % e


def cli_paths():
    code = r'''
import argparse, json
from cli.commands import CliRunner
p = CliRunner([]).build_parser()
out = []
def walk(parser, prefix):
    for a in parser._actions:
        if isinstance(a, argparse._SubParsersAction):
            for name, sub in a.choices.items():
                path = prefix + [name]
                out.append(path)
                walk(sub, path)
walk(p, [])
print(json.dumps(out))
'''
    rc, out = run([PY, "-c", code])
    if rc != 0:
        raise RuntimeError("cannot reflect CLI parser: %s" % out[-400:])
    return json.loads(out.strip().splitlines()[-1])


def section_cli():
    paths = cli_paths()
    print("\n== CLI: %d 命令/子命令 ==" % len(paths))
    for parts in paths:
        name = " ".join(parts)
        rc, out = run([PY, "oracle_block_fix.py"] + parts + ["--help"],
                      timeout=60)
        record("cli", name, rc == 0 and "usage" in out.lower(),
               "rc=%d" % rc if rc else "help ok")


def section_capabilities():
    from core.capabilities import CAPABILITIES, capability_matrix
    print("\n== CAPABILITIES: %d 项 ==" % len(CAPABILITIES))
    m = capability_matrix()
    record("capabilities", "capability_matrix()", m["count"] >= 20,
           "count=%d engines=%d" % (m["count"], len(m["engines"])))
    rc, out = run([PY, "oracle_block_fix.py", "capabilities"], timeout=120)
    from web.api import ApiHandler
    api = ApiHandler()
    web_res = api.handle("/api/capabilities", {})
    web_txt = json.dumps(web_res, ensure_ascii=False, default=str)
    for c in CAPABILITIES:
        cid = c["id"]
        ok = (bool(c["cmd"]) and bool(c["std_out"])
              and isinstance(c["offline"], bool)
              and isinstance(c["needs_log"], bool)
              and cid in out
              and cid in web_txt)
        record("capabilities", cid, ok,
               "offline=%s needs_log=%s" % (c["offline"], c["needs_log"]))


# endpoints that are safe to invoke with an empty form (pure read / self-test)
SAFE_GET = {
    "/api/version", "/api/capabilities", "/api/dual/list",
    "/api/dual/parity", "/api/recoveries", "/api/audit",
    "/api/job/list", "/api/instances", "/api/linux/types",
    "/api/info", "/api/listdir",
}


def section_web():
    from web.api import ApiHandler
    api = ApiHandler()
    routes = dict(api.ROUTES)
    ledger = dict(api.LEDGER_ROUTES)
    print("\n== WEB: %d 路由 / %d 台账路由 ==" % (len(routes), len(ledger)))
    for path, method in sorted(routes.items()):
        fn = getattr(api, method, None)
        ok = callable(fn)
        detail = "-> %s" % method
        if path in SAFE_GET:
            res = api.handle(path, {})
            ok = ok and isinstance(res, dict) and "ok" in res \
                and "code" in res and "data" in res
            ok = ok and "Traceback" not in json.dumps(
                res, default=str, ensure_ascii=False)
            detail += " | real call: ok=%s code=%s" % (res.get("ok"),
                                                       res.get("code"))
        record("web", path, ok, detail)
    for path, engine in sorted(ledger.items()):
        record("web", "ledger:" + path,
               path in routes and engine in
               ("oracle", "mysql", "pg", "kes", "kingbase", "dm", "fs",
                "mixed"),
               "engine=%s" % engine)

    # real HTTP layer: start the server and probe a read-only endpoint
    from web.server import WebServer
    import web.server as WS
    WS._licensed = lambda: True           # test process only, never shipped
    srv = WebServer("127.0.0.1", 28771)
    try:
        srv.start()
        with urllib.request.urlopen(
                "http://127.0.0.1:%d/api/version" % srv.port,
                timeout=10) as r:
            body = json.loads(r.read().decode("utf-8"))
            record("web", "HTTP /api/version",
                   r.status == 200 and body.get("ok") is True,
                   "status=%d" % r.status)
    except Exception as e:
        record("web", "HTTP /api/version", False, repr(e))
    finally:
        srv.stop()


MATRICES = {
    "pg": ("run_pg_matrix.py", "live 111/111, deleted 10/10"),
    "kes": ("run_kes_matrix.py", "live 90/90, deleted 10/10, old 20/20"),
    "mysql": ("run_mysql_matrix.py", "all 100/100"),
    "ora": ("run_ora_matrix.py", "live 90/90, deleted 10/10"),
}


def section_engines():
    ex = "/opt/ORE-master/testrun/extreme"
    print("\n== ENGINES: 4 真机矩阵 + DM 离线 ==")
    for name, (script, needle) in MATRICES.items():
        rc, out = run([PY, script], cwd=ex)
        bad = ("Traceback" in out or "FAIL:" in out
               or "Error: cannot" in out)
        record("engines", script, rc == 0 and needle in out and not bad,
               "rc=%d key=%s" % (rc, "found" if needle in out else "MISSING"))
    dm = os.path.join(ex, "dm/MAIN.DBF")
    if os.path.exists(dm):
        rc, out = run([PY, "oracle_block_fix.py", "dmscan", dm], timeout=600)
        record("engines", "dm8 real MAIN.DBF dmscan",
               rc == 0 and "rows" in out and "deleted" in out,
               [l.strip() for l in out.splitlines() if "rows" in l][:1])
    else:
        record("engines", "dm8 real MAIN.DBF dmscan", False, "no fixture")


def section_platform():
    from web.api import ApiHandler
    api = ApiHandler()
    print("\n== PLATFORM: 双入口 / 台账 / 授权 / 交付件 ==")
    res = api.handle("/api/dual/parity", {})
    record("platform", "/api/dual/parity",
           res.get("ok") is True or res.get("code") == 0,
           str(res.get("message") or "")[:80])
    res = api.handle("/api/dual/list", {})
    record("platform", "/api/dual/list", isinstance(res.get("data"),
                                                     (dict, list)),
           "data=%s" % type(res.get("data")).__name__)
    try:
        from licensing.guard import status
        st = status()
        record("platform", "licensing.status()", isinstance(st, dict)
               and "machine_code" in st, "licensed=%s" % st.get("licensed"))
    except Exception as e:
        record("platform", "licensing.status()", False, repr(e))
    try:
        from core import recovery_store
        record("platform", "core.recovery_store", True,
               "record_recovery=%s" % hasattr(recovery_store,
                                              "record_recovery"))
    except Exception as e:
        record("platform", "core.recovery_store", False, repr(e))
    for f in ("build_offline.sh", "aidbm.spec", "requirements.txt",
              "oracle_block_fix.py"):
        record("platform", "deliverable:" + f,
               os.path.isfile(os.path.join(ROOT, f)), "")


def section_unit():
    print("\n== UNIT: 全量 unittest ==")
    rc, out = run([PY, "-m", "unittest", "discover", "-s", "tests"],
                  timeout=1200)
    m = re.search(r"Ran (\d+) tests", out)
    n = m.group(1) if m else "?"
    record("unit", "unittest discover -s tests",
           rc == 0 and "OK" in out, "rc=%d tests=%s%s" %
           (rc, n, " (skipped)" if "skipped=" in out else ""))


SECTIONS = {"cli": section_cli, "capabilities": section_capabilities,
            "web": section_web, "engines": section_engines,
            "platform": section_platform, "unit": section_unit}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("sections", nargs="*", default=list(SECTIONS))
    a = ap.parse_args()
    sys.path.insert(0, ROOT)
    os.chdir(ROOT)
    for name in a.sections:
        if name not in SECTIONS:
            print("unknown section: %s" % name)
            return 2
        try:
            SECTIONS[name]()
        except Exception as e:
            record(name, "section crashed", False,
                   "%s: %s" % (type(e).__name__, e))
    total = len(RESULTS)
    bad = [r for r in RESULTS if not r[2]]
    print("\n" + "=" * 72)
    print("TOTAL %d  PASS %d  FAIL %d" % (total, total - len(bad), len(bad)))
    for sec, item, _ok, detail in bad:
        print("  FAIL %-14s %-52s %s" % (sec, item, detail))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
