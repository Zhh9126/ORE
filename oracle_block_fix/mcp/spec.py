"""mcp.spec: the MCP tool catalogue for AIDBM.

Every capability registered in :mod:`core.dual` becomes exactly one MCP tool,
so an external agent (WorkBuddy / CodeBuddy / Claude Desktop / any MCP client)
reaches the *same* handler the CLI (``aidbm <cmd>``) and the Web console use.
There is no second implementation here: ``tools/call`` is a thin adapter that
forwards arguments into :func:`core.dual.invoke`.

Design notes
------------
* Tool names must match ``^[a-zA-Z0-9_-]{1,64}$``; ``oracle.unload.table``
  therefore becomes ``aidbm_oracle_unload_table`` (dots are not legal).
* Every tool input schema keeps the same envelope - ``file`` / ``args`` /
  ``confirm`` - and curated capabilities add their documented ``KEY=VALUE``
  options as first-class properties.  ``args`` stays available for options
  that are not curated yet, so a client can never be blocked by a stale
  catalogue (the handlers remain the only whitelist authority).
* ``annotations`` mirror :data:`core.dual._WRITE_CAPABILITIES` so MCP clients
  can warn before running a state-changing recovery.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple

from core import constants as C

SERVER_NAME = "aidbm"
SERVER_TITLE = "AIDBM 多引擎数据恢复平台"
SERVER_VERSION = C.VERSION
SERVER_INSTRUCTIONS = (
    "AIDBM 是数据库文件级灾难恢复引擎，覆盖 Oracle / MySQL / PostgreSQL / "
    "金仓 KingBase / 达梦 DM 与 Linux ext4·XFS。所有能力都先复制取证副本再操作："
    "写类能力（annotations.destructiveHint=true）必须显式传 confirm=\"1\"。"
    "无字典/无日志时如实降级为原始字节取证（不猜列、不猜类型）。"
)

# MCP revision implemented here; the 2025-xx revisions share the same
# JSON-RPC framing, so the older ones are accepted verbatim.
PROTOCOL_VERSION = "2025-06-18"
SUPPORTED_PROTOCOLS = ("2025-06-18", "2025-03-26", "2024-11-05")

NAME_RE = re.compile(r"^[a-zA-Z0-9_-]{1,64}$")

ENGINE_LABELS = {
    "oracle": "Oracle",
    "mysql": "MySQL/InnoDB",
    "pg": "PostgreSQL",
    "kingbase": "金仓 KingBase",
    "dm": "达梦 DM",
    "fs": "Linux 文件系统",
    "platform": "平台",
}

# Tools that are not backed by a recovery capability but by the catalogue
# itself - they let an agent discover what exists before calling anything.
META_TOOLS = ("aidbm_capabilities", "aidbm_tool_schema", "aidbm_parity")


# Engine prefixes that are already implied by the first segment, so the second
# segment should not repeat them: ``dm.dmscan`` -> ``dm.scan`` rather than
# ``dm.dmscan`` (-> ``aidbm_dm_dmscan``), ``mysql.myflash`` -> ``mysql.flash``.
_IMPLIED_PREFIXES = {"mysql": ("mysql", "my"), "dm": ("dm",), "pg": ("pg",)}


def tool_name(capability_id: str) -> str:
    """``oracle.unload.table`` -> ``aidbm_oracle_unload_table``.

    The engine prefix is not repeated: ``dm.dmrecover`` -> ``aidbm_dm_recover``,
    ``pg.pgwal`` -> ``aidbm_pg_wal``, ``mysql.myscan`` -> ``aidbm_mysql_scan``.
    """
    parts = capability_id.split(".")
    if len(parts) >= 2:
        for prefix in _IMPLIED_PREFIXES.get(parts[0], ()):
            if parts[1].startswith(prefix) and len(parts[1]) > len(prefix):
                parts[1] = parts[1][len(prefix):]
                break
    return ("aidbm_" + "_".join(parts).replace("-", "_")).lower()


# ---------------------------------------------------------------------------
# Curated parameter contracts (mirror the CLI ``KEY=VALUE`` whitelists)
# Each item: (name, json_type, required, description, enum_or_None)
# ---------------------------------------------------------------------------
_ORACLE_UNLOAD = [
    ("obj", "string", False, "dataobj# / OBJECT_ID，按段精确定位（优先）", None),
    ("name", "string", False, "表名，需配合 system 提供离线字典", None),
    ("system", "string", False, "SYSTEM 表空间数据文件路径（离线字典源）", None),
    ("all", "boolean", False, "无字典全块扫描，输出标注 _OBJD", None),
    ("ddl", "string", False, "CREATE TABLE DDL 文件路径，还原列名与类型", None),
    ("cols", "string", False, "手写列名，逗号分隔", None),
    ("types", "string", False, "手写类型码，逗号分隔", None),
    ("charset", "string", False, "强制数据库字符集，如 ZHS16GBK / AL32UTF8", None),
    ("ncharset", "string", False, "NCHAR/NVARCHAR2 国家字符集，如 AL16UTF16", None),
    ("blobmax", "integer", False, "BLOB 截断长度（字节）", None),
    ("segments", "boolean", False, "按 dataobj# 分段登记 segments.csv/samples.csv", None),
    ("scn", "string", False, "块头 SCN 区间过滤，形如 min-max", None),
    ("deleted", "boolean", False, "包含已删除行（默认 true）", None),
    ("output", "string", False, "输出目录或文件", None),
    ("format", "string", False, "证据导出格式", ["csv", "json", "txt"]),
    ("preview", "boolean", False, "只预览不写盘（默认最多 20 行）", None),
    ("previewlimit", "integer", False, "预览行数上限", None),
    ("infer", "boolean", False, "无 DDL 时按原始列字节推断布局并给置信度", None),
    ("match", "boolean", False, "按列数/类型形状建议段归属（启发式，不证明归属）", None),
]

_RECOVER_ANY = [
    ("scenario", "string", False, "故障场景", ["delete", "truncate", "drop", "corrupt"]),
    ("outdir", "string", False, "输出目录（默认 recovered）", None),
    ("probe_only", "boolean", False, "只探测路径规划，不执行恢复", None),
]

_MYSCAN = [
    ("dict", "boolean", False, "从内嵌 SDI 读列定义（免手写 cols）", None),
    ("cols", "string", False, "手写列定义，如 id:int4,name:varchar", None),
    ("raw", "boolean", False, "无 SDI/无 cols 时输出原始记录字节取证", None),
    ("all", "boolean", False, "扫描全部页", None),
    ("out", "string", False, "输出 CSV 路径", None),
    ("pk", "integer", False, "主键列序号（默认 1）", None),
    ("pagesize", "integer", False, "页大小（0=按 SDI/默认 16384）", None),
    ("limit", "integer", False, "最多输出行数", None),
    ("uniq", "boolean", False, "按主键去重", None),
]

_MYFLASH = [
    ("table", "string", False, "目标表名", None),
    ("schema", "string", False, "库名", None),
    ("cols", "string", False, "手写列定义", None),
    ("out", "string", False, "undo SQL 输出文件", None),
    ("pos", "integer", False, "起始 binlog 位点", None),
    ("end", "integer", False, "结束位点", None),
    ("mode", "string", False, "闪回模式", None),
    ("charset", "string", False, "字符集覆盖", None),
]

_PGTABLES = [
    ("pgdata", "string", False, "PostgreSQL/金仓 数据目录", None),
    ("db", "string", False, "库名或 OID", None),
]

_PGRECOVER = [
    ("pgdata", "string", False, "数据目录（用于目录自举）", None),
    ("db", "string", False, "库名或 OID", None),
    ("table", "string", False, "schema.table（目录模式取列定义）", None),
    ("cols", "string", False, "手写列定义", None),
    ("out", "string", False, "输出文件/目录", None),
    ("format", "string", False, "输出格式", ["csv", "sql", "json"]),
    ("deleted", "boolean", False, "包含已删除行（默认包含）", None),
    ("stream", "string", False, "流式输出文件（多 GB 表）", None),
]

_PGWAL = [
    ("cols", "string", False, "手写列定义", None),
    ("rnode", "string", False, "relfilenode 三元组 spc,db,rel", None),
    ("table", "string", False, "目录模式：schema.table 过滤", None),
    ("out", "string", False, "输出文件", None),
    ("pgdata", "string", False, "数据目录（目录模式）", None),
    ("db", "string", False, "库名或 OID（目录模式）", None),
    ("start_lsn", "string", False, "起始 LSN", None),
    ("end_lsn", "string", False, "结束 LSN", None),
    ("xid", "string", False, "只取指定事务", None),
    ("format", "string", False, "输出格式", ["csv", "sql", "json"]),
]

_PGCARVE = [
    ("cols", "string", False, "手写列定义（省略则输出原始元组取证）", None),
    ("out", "string", False, "输出文件", None),
    ("align", "integer", False, "对齐粒度（默认 512）", None),
    ("pgdata", "string", False, "数据目录（目录模式）", None),
    ("db", "string", False, "库名或 OID", None),
    ("table", "string", False, "表名（目录模式）", None),
]

_KB_DIAG = [
    ("pgdata", "string", False, "KingBase 数据目录（也可直接传 file）", None),
]

_KBRECOVER = _PGRECOVER
_KBWAL = _PGWAL

_DMSCAN = []

_DMTABLES = [
    ("json", "boolean", False, "输出 JSON", None),
]

_LINUX_OUT = [
    ("out", "string", False, "输出目录或文件", None),
    ("format", "string", False, "输出格式", ["table", "json"]),
]

_RECOVERIES = [
    ("id", "string", False, "单笔恢复记录的稳定 ID", None),
    ("engine", "string", False, "按引擎过滤", None),
    ("action", "string", False, "按动作过滤", None),
    ("status", "string", False, "按状态过滤", None),
    ("limit", "integer", False, "返回条数上限（默认 100）", None),
    ("format", "string", False, "输出格式", ["table", "json"]),
    ("backfill", "boolean", False, "回溯补录台账建立前的历史运行目录", None),
]

_DMRECOVER = [
    ("cols", "string", False, "手写列定义", None),
    ("dict_file", "string", False, "离线 SYSTEM.DBF 字典路径", None),
    ("table", "string", False, "字典中的表名", None),
    ("auto", "boolean", False, "按段自动归属表并输出置信度", None),
    ("layout", "string", False, "解码布局", ["real", "dmdul"]),
    ("charset", "string", False, "库编码（默认 gbk）", None),
    ("out", "string", False, "输出目录", None),
    ("format", "string", False, "输出格式", ["csv", "json", "txt"]),
]

# Capabilities whose "file" argument IS the data directory: an MCP caller
# naturally passes the datadir as `file`, while the CLI parser calls it
# --pgdata.  Without this alias those tools fail with "argument required".
FILE_ALIAS = {
    "kb.diagnose": "pgdata",
    "kb.tables": "pgdata",
    "pg.pgtables": "pgdata",
}

# dual capability id -> curated parameter list
PARAMS: Dict[str, List[Tuple[str, str, bool, str, Optional[List[str]]]]] = {
    "oracle.unload.table": _ORACLE_UNLOAD,
    "oracle.unload.block": _ORACLE_UNLOAD,
    "oracle.unload.segment": _ORACLE_UNLOAD,
    "oracle.workflow": _ORACLE_UNLOAD + [
        ("ddls", "string", False, "多个 DDL 文件路径，逗号分隔（配合 match）", None),
    ],
    "oracle.dict.tables": [
        ("all", "boolean", False, "包含系统 Schema", None),
        ("recyclebin", "boolean", False, "标记 BIN$ 回收站对象", None),
    ],
    "oracle.ctl.parse": [
        ("dir", "string", False, "镜像目录，用于与磁盘实存文件对照 MISSING/EXTRA", None),
    ],
    "oracle.scantab": [
        ("output", "string", False, "输出文件", None),
    ],
    "recovery.any": _RECOVER_ANY,
    "mysql.myscan": _MYSCAN,
    "mysql.myflash": _MYFLASH,
    "pg.pgtables": _PGTABLES,
    "pg.pgrecover": _PGRECOVER,
    "pg.pgwal": _PGWAL,
    "pg.pgcarve": _PGCARVE,
    "kb.diagnose": _KB_DIAG,
    "kb.tables": _PGTABLES,
    "kb.recover": _KBRECOVER,
    "kb.wal": _KBWAL,
    "dm.dmscan": _DMSCAN,
    "dm.dmtables": _DMTABLES,
    "dm.dmrecover": _DMRECOVER,
    "fs.scan": _LINUX_OUT,
    "fs.carve": _LINUX_OUT,
    "fs.image": _LINUX_OUT,
    "fs.lsof": _LINUX_OUT,
    "fs.ro": _LINUX_OUT,
    "fs.types": [],
    "platform.recoveries": _RECOVERIES,
    "platform.capabilities": [],
    "platform.audit": [
        ("limit", "integer", False, "返回条数上限", None),
        ("format", "string", False, "输出格式", ["table", "json"]),
    ],
    "platform.jobs": [
        ("id", "string", False, "任务 ID", None),
        ("status", "string", False, "按状态过滤", None),
    ],
    "platform.license": [],
    "platform.instances": [],
    "platform.machineid": [],
}

# Short, human-facing briefs used as tool titles / first description line.
# Unlisted capabilities fall back to the generated text below.
BRIEF: Dict[str, str] = {
    "oracle.unload.table": "Oracle 离线按表卸载（含已删除行，字典/DDL/段号三种定位）",
    "oracle.unload.block": "Oracle 按块卸载单个数据块的行",
    "oracle.unload.segment": "Oracle 按段（extent 清单）卸载行",
    "oracle.workflow": "Oracle 无字典恢复工作流（推断/预览/段归属建议）",
    "oracle.dict.tables": "离线 SYSTEM 字典自举，列出用户表与库字符集",
    "oracle.ctl.parse": "控制文件离线解析 + 与磁盘实存文件对照",
    "oracle.scantab": "字典损坏时按块内容找表",
    "oracle.info": "数据文件/块信息盘点（目录可批量识别业务 .dbf）",
    "oracle.dbv": "全文件坏块体检（dbv 等价）",
    "oracle.repair": "坏块修复（写类，需 confirm）",
    "oracle.rebuildhdr": "重建损坏的数据文件头（写类，需 confirm）",
    "recovery.any": "统一恢复调度（在线/离线/远程自动选路径）",
    "mysql.myscan": "MySQL .ibd 离线扫描（SDI 字典 / 手写列 / 原始取证）",
    "mysql.myflash": "MySQL binlog 闪回（DELETE→INSERT 回滚 SQL）",
    "mysql.mybinlog": "MySQL binlog 解析与事件统计",
    "mysql.recover": "MySQL .ibd 行级离线恢复",
    "mysql.mycarve": "MySQL 记录级雕刻（页/记录被破坏时的兜底）",
    "mysql.mycheck": "InnoDB 页校验（CRC32C/校验和体检）",
    "pg.pgtables": "PostgreSQL 离线目录自举（库/表/OID/列类型）",
    "pg.pgrecover": "PostgreSQL 堆文件离线恢复（含死元组）",
    "pg.pgwal": "PostgreSQL WAL 行级挖掘（INSERT/DELETE/TRUNCATE）",
    "pg.pgcarve": "PostgreSQL 裸设备页雕刻（无 catalog 无列定义时取证）",
    "kb.diagnose": "金仓目录诊断与版本识别",
    "kb.tables": "金仓离线目录自举（sys_ 命名适配）",
    "kb.recover": "金仓堆文件离线恢复（V9 自动适配）",
    "kb.wal": "金仓 WAL 行级挖掘（含 FPI/安全页）",
    "dm.dmscan": "达梦 MAIN.DBF 页扫描统计（活行/删除行）",
    "dm.dmtables": "达梦离线 SYSTEM.DBF 字典表目录",
    "dm.dmrecover": "达梦行级恢复（字典联表 / 自动归属 / 手写列）",
    "dm.dmfixredo": "达梦 redo 头诊断（--apply 修复）",
    "fs.scan": "ext4/XFS 自动路由的删除文件恢复",
    "fs.carve": "内容雕刻（30 种签名，FS 无关）",
    "fs.lsof": "已删除但仍被进程持有的文件（/proc fd）",
    "fs.image": "只读证据镜像（恢复前止血）",
    "fs.ro": "只读挂载取证",
    "fs.types": "支持的签名/文件类型清单",
    "platform.capabilities": "标准化能力矩阵自检",
    "platform.recoveries": "恢复台账（源文件/输出 md5/行数/参数）",
    "platform.audit": "操作审计流水",
    "platform.jobs": "后台任务列表",
    "platform.license": "授权状态与特性矩阵",
    "platform.instances": "纳管实例清单",
    "platform.machineid": "本机机器码（授权绑定用）",
}


# ---------------------------------------------------------------------------
# Schema construction
# ---------------------------------------------------------------------------
def _envelope(required_file: bool) -> Dict[str, Any]:
    props: Dict[str, Any] = {
        "file": {
            "type": "string",
            "description": "目标文件 / 目录 / 连接串（取证副本优先，切勿直接对生产库操作）",
        },
        "args": {
            "type": "object",
            "description": "额外 KEY=VALUE 参数（未在本 schema 中固化时使用，键名不区分大小写）",
            "additionalProperties": {"type": ["string", "number", "boolean"]},
        },
        "confirm": {
            "type": "string",
            "enum": ["1"],
            "description": "写类能力（destructiveHint=true）必须显式传 \"1\" 才会执行",
        },
    }
    if not required_file:
        del props["file"]
    return props


def input_schema(capability_id: str, required_file: bool) -> Dict[str, Any]:
    props = _envelope(required_file)
    required: List[str] = ["file"] if required_file else []
    for item in PARAMS.get(capability_id, []):
        name, ptype, req, desc = item[0], item[1], item[2], item[3]
        enum = item[4] if len(item) > 4 else None
        spec: Dict[str, Any] = {"type": ptype, "description": desc}
        if enum:
            spec["enum"] = list(enum)
        if ptype == "boolean" and capability_id == "recovery.any" \
                and name == "probe_only":
            spec["default"] = False
        props[name] = spec
        if req:
            required.append(name)
    return {"type": "object", "properties": props, "required": required,
            "additionalProperties": False}


# Capabilities whose arguments are not a single file/dir target.  They still
# accept ``file`` (some of them use it as a filter), but it is not required -
# the handler prints its own, more precise error when something is missing.
_NO_FILE_IDS = frozenset({"fs.types", "fs.lsof", "kb.diagnose"})


def _file_required(capability_id: str) -> bool:
    """Capabilities that operate on a file/dir need ``file``; management
    capabilities (audit / jobs / license / capabilities ...) do not."""
    if capability_id.startswith("platform."):
        return False
    return capability_id not in _NO_FILE_IDS


# ---------------------------------------------------------------------------
# Catalogue
# ---------------------------------------------------------------------------
def _description(cap_id: str, spec: Dict[str, Any], brief: str) -> str:
    lines = ["[AIDBM/%s] %s" % (ENGINE_LABELS.get(spec["engine"], spec["engine"]),
                                brief)]
    lines.append("CLI 等价命令：aidbm %s" % spec["cli"])
    if cap_id == "recovery.any":
        lines.append("场景：delete / truncate / drop / corrupt；支持 oracle:// "
                     "user:pwd@host:1521/svc、/path/file.dbf、ssh://root@host:22:/path")
    if spec["danger"]:
        lines.append("写类能力：会改变磁盘状态，必须传 confirm=\"1\"，且先复制取证副本。")
    else:
        lines.append("默认只读：不修改源文件，输出 CSV/JSON 证据"
                     "（个别能力需显式 APPLY/执行参数才会写盘）。")
    lines.append("参数：file（目标）+ schema 中的 KEY=VALUE；未固化参数放 args。")
    return "\n".join(lines)


def build_tools() -> List[Dict[str, Any]]:
    """One MCP tool per registered dual capability + the 3 catalogue tools."""
    from core.dual import DUAL  # local import: keeps import cycle out of startup

    tools: List[Dict[str, Any]] = []
    for cap_id in sorted(DUAL):
        spec = DUAL[cap_id]
        brief = BRIEF.get(cap_id) or "%s 能力（%s）" % (
            ENGINE_LABELS.get(spec["engine"], spec["engine"]), spec["cli"])
        name = tool_name(cap_id)
        if not NAME_RE.match(name):  # pragma: no cover - guard, not expected
            continue
        tools.append({
            "name": name,
            "title": brief,
            "description": _description(cap_id, spec, brief),
            "inputSchema": input_schema(cap_id, _file_required(cap_id)),
            "annotations": {
                "title": brief,
                "readOnlyHint": not spec["danger"],
                "destructiveHint": bool(spec["danger"]),
                "idempotentHint": not spec["danger"],
                "openWorldHint": False,
            },
        })
    tools.extend(_META_TOOL_DEFS)
    return tools


_META_TOOL_DEFS: List[Dict[str, Any]] = [
    {
        "name": "aidbm_capabilities",
        "title": "能力矩阵与引擎覆盖",
        "description": (
            "[AIDBM/平台] 列出 20 个标准化能力（固定命令/固定参数/固定输出契约）、"
            "引擎覆盖与双入口统计。调用任何恢复能力之前先用它确认能力边界与诚实降级语义。\n"
            "CLI 等价命令：aidbm capabilities"
        ),
        "inputSchema": {"type": "object", "properties": {}, "required": [],
                        "additionalProperties": False},
        "annotations": {"title": "能力矩阵", "readOnlyHint": True,
                        "destructiveHint": False, "idempotentHint": True,
                        "openWorldHint": False},
    },
    {
        "name": "aidbm_tool_schema",
        "title": "单个能力的参数契约",
        "description": (
            "[AIDBM/平台] 查询某个 AIDBM 能力的完整参数契约（JSON Schema + CLI 命令 + "
            "输出契约 + 是否写类）。用于在不确定参数名时先取契约再调用。\n"
            "CLI 等价命令：aidbm dual list"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "capability": {
                    "type": "string",
                    "description": "能力 ID（如 oracle.unload.table）或 MCP 工具名",
                },
            },
            "required": ["capability"],
            "additionalProperties": False,
        },
        "annotations": {"title": "参数契约", "readOnlyHint": True,
                        "destructiveHint": False, "idempotentHint": True,
                        "openWorldHint": False},
    },
    {
        "name": "aidbm_parity",
        "title": "CLI/Web/MCP 一致性自检",
        "description": (
            "[AIDBM/平台] 校验每个能力的 CLI 命令、Web 端点与 handler 是否都存在"
            "（missing 为空 = 三端未漂移），并给出参数漂移报告。\n"
            "CLI 等价命令：aidbm admin parity"
        ),
        "inputSchema": {"type": "object", "properties": {}, "required": [],
                        "additionalProperties": False},
        "annotations": {"title": "一致性自检", "readOnlyHint": True,
                        "destructiveHint": False, "idempotentHint": True,
                        "openWorldHint": False},
    },
]


# ---------------------------------------------------------------------------
# Standard capability -> dual capability (used by the skill generator)
# ---------------------------------------------------------------------------
STANDARD_TO_DUAL: Dict[str, str] = {
    "oracle.unload": "oracle.unload.table",
    "oracle.dicttables": "oracle.dict.tables",
    "oracle.ctlparse": "oracle.ctl.parse",
    "oracle.scantab": "oracle.scantab",
    "oracle.online": "recovery.any",
    "mysql.myscan": "mysql.myscan",
    "mysql.flashback": "mysql.myflash",
    "pg.pgtables": "pg.pgtables",
    "pg.pgrecover": "pg.pgrecover",
    "pg.pgwal": "pg.pgwal",
    "kingbase.auto": "kb.recover",
    "dm.scan": "dm.dmscan",
    "dm.recover": "dm.dmrecover",
    "fs.scan": "fs.scan",
    "fs.carve": "fs.carve",
    "fs.lsof": "fs.lsof",
    "fs.image": "fs.image",
    "platform.web": "",
    "platform.dual": "",
    "platform.recoveries": "platform.recoveries",
}
