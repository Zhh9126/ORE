"""core.dual: one capability, two entry points (Web API + CLI).

The registry below is the single source of truth for *parity*: every entry
names the CLI command, the Web endpoint and the exact ``cli.handlers``
function that implements it.  Both front ends call :func:`invoke`, which
builds one ``SimpleNamespace``, runs the handler and captures stdout, so a
Web request and a CLI invocation of the same capability cannot drift apart.

  * CLI:  ``aidbm dual <name> FILE=... KEY=VALUE ...``
  * Web:  ``POST /api/dual`` with ``cmd=<name>&file=...&KEY=...``
  * Self-check: :func:`parity_report` (also ``aidbm dual list``)

Entries whose ``web`` is ``/api/dual`` have no dedicated card/endpoint; they
are reachable through the generic bridge.  Web-only management capabilities
are mirrored by the ``aidbm admin`` group (see ``cli.handlers.cmd_admin``).
"""
from __future__ import annotations

import contextlib
import io
import json
from types import SimpleNamespace
from typing import Any, Dict, List

from core import constants as C

# ---------------------------------------------------------------------------
# (id, engine, cli command, web endpoint, cli.handlers function)
# Keep the first token of `cli` aligned with cli.commands.CliRunner.HANDLERS
# (or with a mode dispatcher such as "unload table" / "ctl parse").
# ---------------------------------------------------------------------------
_ROWS = (
    # --- platform / self-check -------------------------------------------
    ("platform.version", "platform", "version", "/api/version", "cmd_version"),
    ("platform.capabilities", "platform", "capabilities", "/api/capabilities", "cmd_capabilities"),
    ("platform.audit", "platform", "admin audit", "/api/audit", "cmd_admin"),
    ("platform.license", "platform", "admin license", "/api/license", "cmd_admin"),
    ("platform.instances", "platform", "admin instances", "/api/instances", "cmd_admin"),
    ("platform.jobs", "platform", "admin jobs", "/api/job/list", "cmd_admin"),
    ("platform.machineid", "platform", "machineid", "/api/dual", "cmd_machineid"),
    ("platform.lickeygen", "platform", "lickeygen", "/api/dual", "cmd_lickeygen"),
    ("platform.licgen", "platform", "licgen", "/api/dual", "cmd_licgen"),
    ("platform.licverify", "platform", "licverify", "/api/license", "cmd_licverify"),
    ("platform.kbpack", "platform", "kb", "/api/dual", "cmd_kb"),
    ("platform.recoveries", "platform", "recoveries", "/api/recoveries", "cmd_recoveries"),
    # --- Oracle: diagnostics / repair ------------------------------------
    ("oracle.info", "oracle", "info", "/api/info", "cmd_info"),
    ("oracle.hexdump", "oracle", "hexdump", "/api/load", "cmd_hexdump"),
    ("oracle.rdba", "oracle", "rdba", "/api/dual", "cmd_rdba"),
    ("oracle.makerdba", "oracle", "makerdba", "/api/dual", "cmd_makerdba"),
    ("oracle.parsenum", "oracle", "parsenum", "/api/dual", "cmd_parsenum"),
    ("oracle.guess", "oracle", "guess", "/api/dual", "cmd_guess"),
    ("oracle.dbv", "oracle", "dbv", "/api/repair", "cmd_dbv"),
    ("oracle.repair", "oracle", "repair", "/api/repair", "cmd_repair"),
    ("oracle.tailchk", "oracle", "tailchk", "/api/tailchk", "cmd_tailchk"),
    ("oracle.checksum", "oracle", "checksum", "/api/checksum", "cmd_checksum"),
    ("oracle.modify", "oracle", "modify", "/api/modify", "cmd_modify"),
    ("oracle.cvn", "oracle", "cvn", "/api/modify", "cmd_cvn"),
    ("oracle.dbname", "oracle", "dbname", "/api/modify", "cmd_dbname"),
    ("oracle.tsname", "oracle", "tsname", "/api/modify", "cmd_tsname"),
    ("oracle.tsn", "oracle", "tsn", "/api/modify", "cmd_tsn"),
    ("oracle.fno", "oracle", "fno", "/api/modify", "cmd_fno"),
    ("oracle.rfn", "oracle", "rfn", "/api/modify", "cmd_rfn"),
    ("oracle.ckpscn", "oracle", "ckpscn", "/api/modify", "cmd_ckpscn"),
    ("oracle.crsscn", "oracle", "crsscn", "/api/modify", "cmd_crsscn"),
    ("oracle.rlsscn", "oracle", "rlsscn", "/api/modify", "cmd_rlsscn"),
    ("oracle.copyscn", "oracle", "copyscn", "/api/copy", "cmd_copyscn"),
    ("oracle.copy", "oracle", "copy", "/api/copy", "cmd_copy"),
    ("oracle.backup", "oracle", "backup", "/api/backup", "cmd_backup"),
    ("oracle.restorehdr", "oracle", "restorehdr", "/api/backup", "cmd_restorehdr"),
    ("oracle.fill", "oracle", "fill", "/api/dual", "cmd_fill"),
    ("oracle.fitsize", "oracle", "fitsize", "/api/dual", "cmd_fitsize"),
    ("oracle.initfake", "oracle", "initfake", "/api/rebuildhdr", "cmd_initfake"),
    ("oracle.rebuildhdr", "oracle", "rebuildhdr", "/api/rebuildhdr", "cmd_rebuildhdr"),
    ("oracle.fixblock0", "oracle", "fix block0", "/api/fixblock0", "cmd_fix_block0"),
    ("oracle.dumpsys", "oracle", "dumpsys", "/api/dual", "cmd_dumpsys"),
    ("oracle.dumpexp", "oracle", "dumpexp", "/api/dual", "cmd_dumpexp"),
    ("oracle.dumppump", "oracle", "dumppump", "/api/dual", "cmd_dumppump"),
    ("oracle.scandev", "oracle", "scandev", "/api/scandev", "cmd_scandev"),
    ("oracle.recoverdev", "oracle", "recoverdev", "/api/recoverdev", "cmd_recoverdev"),
    ("oracle.scantab", "oracle", "scantab", "/api/dual", "cmd_scantab"),
    ("oracle.undeltab", "oracle", "undeltab", "/api/dual", "cmd_undeltab"),
    ("oracle.undeluser", "oracle", "undeluser", "/api/dual", "cmd_undeluser"),
    ("oracle.undelbootstrap", "oracle", "undelbootstrap", "/api/dual", "cmd_undelbootstrap"),
    ("oracle.undeldict", "oracle", "undeldict", "/api/dual", "cmd_undeldict"),
    ("oracle.markcorrupt", "oracle", "markcorrupt", "/api/dual", "cmd_markcorrupt"),
    ("oracle.bbed", "oracle", "bbed", "/api/dual", "cmd_bbed"),
    # --- Oracle: no-SYSTEM dictionary workflow ----------------------------
    ("oracle.unload.block", "oracle", "unload block", "/api/unload", "cmd_unload_block"),
    ("oracle.unload.table", "oracle", "unload table", "/api/unload", "cmd_unload_table"),
    ("oracle.unload.user", "oracle", "unload user", "/api/unload", "cmd_unload_user"),
    ("oracle.unload.segment", "oracle", "unload segment", "/api/unload", "cmd_unload_segment"),
    ("oracle.dict.scan", "oracle", "dict scan", "/api/dict", "cmd_dict_scan"),
    ("oracle.dict.bootstrap", "oracle", "dict bootstrap", "/api/dict", "cmd_dict_bootstrap"),
    ("oracle.dict.tables", "oracle", "dict tables", "/api/dict", "cmd_dict_tables"),
    ("oracle.ctl.parse", "oracle", "ctl parse", "/api/ctl", "cmd_ctl_parse"),
    ("oracle.extent.scan", "oracle", "extent scan", "/api/extent", "cmd_extent_scan"),
    ("oracle.extent.list", "oracle", "extent list", "/api/extent", "cmd_extent_list"),
    ("oracle.asm.disk", "oracle", "asm disk", "/api/asm", "cmd_asm_disk"),
    ("oracle.asm.scan", "oracle", "asm scan", "/api/asm", "cmd_asm_scan"),
    ("oracle.asm.extract", "oracle", "asm extract", "/api/asm", "cmd_asm_extract"),
    ("oracle.workflow", "oracle", "workflow", "/api/oracle/workflow", "cmd_workflow"),
    # --- MySQL / InnoDB ----------------------------------------------------
    ("mysql.mybinlog", "mysql", "mybinlog", "/api/mysql/binlog", "cmd_mybinlog"),
    ("mysql.myflash", "mysql", "myflash", "/api/mysql/flash", "cmd_myflash"),
    ("mysql.mypitr", "mysql", "mypitr", "/api/mysql/pitr", "cmd_mypitr"),
    ("mysql.myscan", "mysql", "myscan", "/api/mysql/scan", "cmd_myscan"),
    ("mysql.mycheck", "mysql", "mycheck", "/api/mysql/check", "cmd_mycheck"),
    ("mysql.mycarve", "mysql", "mycarve", "/api/mysql/carve", "cmd_mycarve"),
    ("mysql.myfix", "mysql", "myfix", "/api/mysql/fix", "cmd_myfix"),
    ("mysql.recover", "mysql", "mysql-recover", "/api/mysql/recover", "cmd_myrecover"),
    ("mysql.tables", "mysql", "mysql-recover desc", "/api/mysql/tables", "cmd_myrecover"),
    # --- Linux filesystem --------------------------------------------------
    ("fs.scan", "fs", "linux-recover scan", "/api/linux/scan", "cmd_linuxrecover"),
    ("fs.carve", "fs", "linux-recover carve", "/api/linux/carve", "cmd_linuxrecover"),
    ("fs.lsof", "fs", "linux-recover lsof", "/api/linux/lsof", "cmd_linuxrecover"),
    ("fs.image", "fs", "linux-recover image", "/api/linux/image", "cmd_linuxrecover"),
    ("fs.ro", "fs", "linux-recover ro", "/api/linux/ro", "cmd_linuxrecover"),
    ("fs.types", "fs", "linux-recover types", "/api/linux/types", "cmd_linuxrecover"),
    # --- unified dispatcher ------------------------------------------------
    ("recovery.any", "platform", "recover-any", "/api/recover-any", "cmd_recoverany"),
    # --- PostgreSQL / Kingbase --------------------------------------------
    ("pg.pgtables", "pg", "pgtables", "/api/pg/tables", "cmd_pgtables"),
    ("pg.pgrecover", "pg", "pgrecover", "/api/pg/recover", "cmd_pgrecover"),
    ("pg.pgwal", "pg", "pgwal", "/api/pg/wal", "cmd_pgwal"),
    ("pg.pgcarve", "pg", "pgcarve", "/api/pg/carve", "cmd_pgcarve"),
    ("kb.diagnose", "kingbase", "kbdiagnose", "/api/kb/diagnose", "cmd_kbdiagnose"),
    # KingBase aliases: the Web console has /api/kb/* routes; the CLI now has
    # the matching commands (PG-compatible engine, sys_ naming adapted).
    ("kb.tables", "kingbase", "kbtables", "/api/kb/tables", "cmd_pgtables"),
    ("kb.recover", "kingbase", "kbrecover", "/api/kb/recover", "cmd_pgrecover"),
    ("kb.wal", "kingbase", "kbwal", "/api/kb/wal", "cmd_pgwal"),
    # --- Dameng ------------------------------------------------------------
    ("dm.dmscan", "dm", "dmscan", "/api/dm/scan", "cmd_dmscan"),
    ("dm.dmtables", "dm", "dmtables", "/api/dm/tables", "cmd_dmtables"),
    ("dm.dmrecover", "dm", "dmrecover", "/api/dm/recover", "cmd_dmrecover"),
    ("dm.dmfixredo", "dm", "dmfixredo", "/api/dm/fixredo", "cmd_dmfixredo"),
)

# Capabilities that can modify a datafile, a mount, a key file, or otherwise
# change on-disk state.  Dedicated Web cards for these carry a `danger`
# confirmation; the generic bridge must not become a way around that prompt,
# so invoke() requires an explicit CONFIRM=1 for them.  This is a deliberately
# conservative, hand-reviewed list - read-only capabilities are never here.
_WRITE_CAPABILITIES = frozenset({
    "oracle.repair", "oracle.modify", "oracle.cvn", "oracle.dbname",
    "oracle.tsname", "oracle.tsn", "oracle.fno", "oracle.rfn",
    "oracle.ckpscn", "oracle.crsscn", "oracle.rlsscn", "oracle.copy",
    "oracle.backup", "oracle.restorehdr", "oracle.fill", "oracle.initfake",
    "oracle.rebuildhdr", "oracle.fixblock0", "oracle.markcorrupt",
    "oracle.undeltab", "oracle.undeluser", "oracle.undelbootstrap",
    "oracle.undeldict", "oracle.bbed", "oracle.recoverdev",
    "fs.ro", "fs.image", "fs.lsof",
    "mysql.myfix", "recovery.any",
    "platform.lickeygen", "platform.licgen",
})
# NOTE: dm.dmfixredo / mysql.mypitr / mysql.myflash are intentionally absent:
# their write actions are gated by an explicit APPLY/execute argument, which
# already is the operator's confirmation.  recovery.any is here because it
# executes by default - PROBE_ONLY=1 is exempted in invoke().

DUAL: Dict[str, Dict[str, Any]] = {
    row[0]: {"id": row[0], "engine": row[1], "cli": row[2],
             "web": row[3], "func": row[4],
             "danger": row[0] in _WRITE_CAPABILITIES}
    for row in _ROWS
}

BRIDGE_ENDPOINT = "/api/dual"

# Attributes every argparse Namespace may be asked for.  Individual params
# override these; handlers that use ``getattr(..., default)`` stay happy.
_DEFAULT_ATTRS: Dict[str, Any] = {
    "file": "", "path": "", "paths": "", "hex": "", "value": "", "field": "",
    "size": "", "backup": "", "target": "", "scan_json": "", "src": "",
    "dst": "", "src_blk": 0, "dst_blk": 0, "blocks": [], "block": None,
    "start": 2, "end": 0, "percent": 0, "scn": "", "rfile_block": "",
    "kwargs": [], "args": [], "mode": "", "kbmode": "", "dmode": "",
    "cmode": "", "emode": "", "amode": "", "debug": False, "force": False,
    "yes": False, "verbose": False, "json": False, "auto": False,
    "apply": False, "probe_only": False,
    "cols": "", "out": "", "align": 512, "pgdata": "", "db": "",
    "carve": "",
    "table": "", "format": "csv", "deleted": "1", "stream": "",
    "remote": "", "sshkey": "", "maxmb": 0, "xid": "0", "start_lsn": "",
    "end_lsn": "", "rnode": "", "scenario": "delete", "outdir": "recovered",
    "types": "", "minutes": 5, "url": "", "layout": "real", "charset": "",
    "dict_file": "", "dmmdf": "", "private": "", "pub": "", "priv": "",
    "bits": 2048, "product": "", "licensee": "", "machine": "", "days": 0,
    "expiry": "", "features": "", "limit": "", "action": "", "id": "",
    "cmd": "", "list": False, "name": "", "output": "", "version": False,
    "engine": "", "status": "", "backfill": False,
    # MCP transport launcher (``aidbm mcp``): the bridge must never invoke it,
    # but every argparse dest has to stay in this map so a new CLI option is a
    # visible change here (see tests/test_dual_entry.py).
    "transport": "stdio", "host": "", "port": 0, "token": "",
    "list_tools": False, "selftest": False,
}

_BOOL_KEYS = {"force", "yes", "verbose", "debug", "json", "auto", "apply",
              "probe_only"}
_INT_KEYS = {"align", "maxmb", "block", "start", "end", "percent", "days",
             "bits", "src_blk", "dst_blk", "minutes", "limit"}
# keys consumed by the bridge itself, never forwarded as KEY=VALUE
_META_KEYS = {"cmd", "name", "id", "task", "action", "engine", "confirm"}

# Capabilities whose own parameter contract *is* one of those meta names.
# Without this exception the bridge would silently drop NAME= (unload table)
# or ID/ENGINE/ACTION= (recovery ledger) and the capability would run with
# its defaults - the same class of silent drift v2.2k+ closed elsewhere.
# Keep it hand-reviewed and minimal: only where the handler whitelist
# (cli.handlers._UNLOAD_KW / cmd_recoveries) really accepts the key.
_META_PASSTHROUGH: Dict[str, set] = {
    "platform.recoveries": {"id", "engine", "action"},
    "oracle.unload.table": {"name"},
    "oracle.unload.user": {"name"},
    "oracle.unload.segment": {"name"},
}


def parse_args_text(text: str) -> Dict[str, str]:
    """Parse the free-form parameter box used by both front ends.

    Accepts ``K=V K=V`` / ``K=V,K=V`` and, for paths containing spaces, a
    JSON object (``{"FILE": "/mnt/my data/u.dbf", "OBJ": "42"}``).  A JSON
    object is the only lossless form for whitespace in values.
    """
    s = str(text or "").strip()
    if not s:
        return {}
    if s.startswith("{"):
        try:
            obj = json.loads(s)
        except ValueError as exc:
            raise C.ArgError("Error: invalid ARGS JSON: %s" % exc)
        if not isinstance(obj, dict):
            raise C.ArgError("Error: ARGS JSON must be an object")
        return {str(k): "" if v is None else str(v)
                for k, v in obj.items()}
    out: Dict[str, str] = {}
    for tok in s.replace(",", " ").split():
        if "=" in tok:
            k, v = tok.split("=", 1)
            out[k] = v
    return out


def _coerce(key: str, value: str):
    if key in _BOOL_KEYS:
        return str(value).strip().lower() in ("1", "yes", "true", "on")
    if key in _INT_KEYS:
        try:
            return int(value)
        except (TypeError, ValueError):
            return 0
    return value


def _flatten(params: Dict[str, Any]) -> Dict[str, str]:
    out: Dict[str, str] = {}
    for k, v in (params or {}).items():
        if v is None:
            continue
        if isinstance(v, (list, tuple)):
            if not v:
                continue
            v = v[0]
        out[str(k)] = str(v)
    return out


def names() -> List[str]:
    return sorted(DUAL)


def describe() -> List[Dict[str, str]]:
    """The Web/CLI parity table, one row per capability."""
    return [dict(DUAL[n]) for n in names()]


def parameter_report() -> Dict[str, Any]:
    """Diff CLI ``KEY=VALUE`` whitelists against the Web forwarding keys.

    ``parity_report`` only proves that both *sides* exist; it cannot see a
    parameter that the CLI accepts but the Web endpoint forgets to forward
    (or vice versa).  The two dedicated Web->CLI bridges publish their
    forwarding tuples as module constants in ``web.api`` so this check can
    detect the drift instead of documenting it after the fact.
    """
    from cli import handlers as H
    from web.api import DM_FORWARD_KEYS, UNLOAD_FORWARD_KEYS

    groups = {
        "oracle.unload": (set(H._UNLOAD_KW), set(UNLOAD_FORWARD_KEYS)),
        "dm.dmrecover": (set(H._DM_KW), set(DM_FORWARD_KEYS)),
    }
    detail: Dict[str, Any] = {}
    drift: List[str] = []
    for name, (cli_keys, web_keys) in groups.items():
        only_cli = sorted(cli_keys - web_keys)
        only_web = sorted(web_keys - cli_keys)
        detail[name] = {"cli": sorted(cli_keys), "web": sorted(web_keys),
                        "only_cli": only_cli, "only_web": only_web}
        if only_cli:
            drift.append("%s: CLI-only %s" % (name, ",".join(only_cli)))
        if only_web:
            drift.append("%s: Web-only %s" % (name, ",".join(only_web)))
    return {"groups": detail, "drift": drift, "ok": not drift}


def parity_report() -> Dict[str, Any]:
    """Verify that both sides of every registered capability really exist."""
    from cli import handlers as H
    from cli.commands import CliRunner
    from web.api import ApiHandler

    cli_native = set(CliRunner.HANDLERS)
    # mode-dispatch groups are valid CLI commands too
    cli_native |= {"unload", "dict", "ctl", "extent", "asm", "repair",
                   "fix", "mysql-recover", "linux-recover", "kb",
                   "admin", "dual", "workflow"}
    web_routes = set(ApiHandler.ROUTES)
    # handled directly by web/server.py (session / license / login / upload)
    web_routes |= {"/api/session", "/api/license", "/api/login",
                   "/api/logout", "/api/upload"}
    missing: List[str] = []
    dedicated = 0
    bridged = 0
    for name in names():
        spec = DUAL[name]
        if not hasattr(H, spec["func"]):
            missing.append("%s: no cli.handlers.%s" % (name, spec["func"]))
        if spec["cli"].split()[0] not in cli_native:
            missing.append("%s: cli command %r not registered"
                           % (name, spec["cli"]))
        if spec["web"] == BRIDGE_ENDPOINT:
            bridged += 1
        elif spec["web"] in web_routes:
            dedicated += 1
        else:
            missing.append("%s: web endpoint %s not in ROUTES"
                           % (name, spec["web"]))
    params = parameter_report()
    return {"total": len(DUAL), "web_dedicated": dedicated,
            "web_bridge": bridged, "dangerous": len(_WRITE_CAPABILITIES),
            "cli_commands": len(cli_native),
            "web_routes": len(web_routes), "missing": missing,
            "parameter_drift": params["drift"],
            "parameters_ok": params["ok"],
            "ok": not missing}


def invoke(name: str, params: Dict[str, Any]) -> Dict[str, Any]:
    """Run one registered capability; both CLI and Web call this function.

    Returns ``{name, cli, web, code, output}``.  Handlers validate their own
    ``KEY=VALUE`` options via ``parse_kwargs`` - the bridge deliberately does
    not maintain a second, drifting copy of those whitelists.
    """
    spec = DUAL.get(name)
    if spec is None:
        raise C.ArgError("Error: unknown dual capability: %s "
                         "(see 'aidbm dual list')" % name)
    p = _flatten(params)
    confirm = next((str(v) for k, v in p.items()
                    if k.lower() == "confirm"), "")
    # A probe-only run never executes a recovery: it is read-only by contract
    # and must not be blocked by the write confirmation (the Web card has
    # PROBE_ONLY ticked by default).
    probe = next((str(v) for k, v in p.items()
                  if k.lower().replace("-", "_") == "probe_only"), "")
    _yes = ("1", "yes", "true", "on")
    if name in _WRITE_CAPABILITIES and confirm.strip().lower() not in _yes \
            and probe.strip().lower() not in _yes:
        raise C.ArgError(
            "Error: %s can change on-disk state. The dedicated Web card asks "
            "for confirmation; the generic bridge requires an explicit "
            "CONFIRM=1 (and a backup/copy of the source)." % name)
    ns = dict(_DEFAULT_ATTRS)
    # Mode-dispatching handlers (``admin jobs``, ``linux-recover types``,
    # ``mysql-recover desc`` ...) read ``args.mode``.  Without this, every
    # such capability would silently run its default mode through the bridge
    # - parity said "both sides exist" but the semantics drifted.
    tokens = spec["cli"].split()
    if len(tokens) > 1:
        ns["mode"] = tokens[1]
        ns["kbmode"] = tokens[1]
    kwlist: List[str] = []
    # ID/ENGINE/ACTION are protocol meta keys for every recovery capability,
    # but they are real query filters for the ledger itself.  Without this
    # exception a registered capability would silently ignore its own args.
    meta = _META_KEYS - _META_PASSTHROUGH.get(name, set())
    for k, v in p.items():
        low = k.lower()
        if low in meta or v == "":
            continue
        upper = k.upper()
        if low in ("file", "path", "target"):
            ns[low] = v
            continue
        # every option is both a KEY=VALUE token (parse_kwargs handlers) and a
        # lowercase Namespace attribute (argparse-style handlers)
        kwlist.append("%s=%s" % (upper, v))
        ns[low] = _coerce(low, v)
    ns["file"] = p.get("file") or p.get("FILE") or p.get("path") \
        or p.get("PATH") or p.get("target") or p.get("TARGET") or ""
    ns["kwargs"] = kwlist

    from cli import handlers as H
    func = getattr(H, spec["func"], None)
    if func is None:
        raise C.ArgError("Error: capability %s has no handler %s"
                         % (name, spec["func"]))
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        code = func(SimpleNamespace(**ns))
    return {"name": name, "cli": spec["cli"], "web": spec["web"],
            "engine": spec["engine"], "code": code, "output": buf.getvalue()}
