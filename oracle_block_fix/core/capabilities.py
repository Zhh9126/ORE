"""AIDBM standardized capability registry.

Single source of truth for what the platform can do, how to invoke it and
what the standard output looks like.  Surfaced by:

  * ``aidbm capabilities``            - CLI self-check
  * ``GET /api/capabilities``         - Web portal matrix
  * ``tests/test_capabilities.py``    - regression guard (every capability
    must stay invocable with its documented standard arguments)

A capability is "standard" only when: fixed command, fixed argument names,
fixed output contract (CSV with a stable header), documented offline/no-log
behaviour and a passing regression case.
"""

from __future__ import annotations

from typing import Any, Dict, List

# ---------------------------------------------------------------------------
# Standard output contracts
# ---------------------------------------------------------------------------
# Every recovery command emits CSV with these columns (stable, documented):
STD_ROW_HEADER = ("id", "values...", "_page", "_state")

CAPABILITIES: List[Dict[str, Any]] = [
    # --- Oracle -----------------------------------------------------------
    {"id": "oracle.unload", "engine": "oracle", "offline": True, "needs_log": False,
     "desc": "数据文件级表卸载（字典/OBJ 定位，含删除行跳过；SYSTEM= 分离字典源、SCN=min-max 块头区间过滤；ALL=1 无字典全块扫描并标注 _OBJD；DDL= 解析 CREATE TABLE 还原列名+类型、COLS= 手写列名、TYPES= 手写类型码、CHARSET= 强制数据库字符集、NCHARSET= 单独指定 NCHAR/NVARCHAR2 国家字符集（未指定时显式告警而非静默乱码）、BLOBMAX= 截断 BLOB、SEGMENTS=1 按 dataobj# 分段登记与样本、列数不一致告警）；workflow 的 INFER=1 在连 DDL 都没有时按原始列字节推断 NUMBER/DATE/TIMESTAMP/VARCHAR2/RAW 布局并给置信度，MATCH=1 用类型形状增强段归属建议，PREVIEW=1/FORMAT=json|txt 做纯预览与证据导出；133 真机 11g 字节校准后 DDL= 可精确解 BINARY_FLOAT/BINARY_DOUBLE/INTERVAL 与真实 in-row LOB locator（AL16UTF16 为大端），并支持 out-of-row BASICFILE CLOB/BLOB 重组（20 字节 locator + LOB 索引取长度 + 0x28 数据片交叉校验；仅限单数据文件 11.2.0.4 BASICFILE 且索引完整，SECUREFILE/跨文件/坏索引仍回退 hex）",
     "cmd": "aidbm unload table <file.dbf> [NAME=<TAB> [SYSTEM=system01.dbf] | OBJ=<id> | ALL=1] [DDL=t.sql | COLS=... | TYPES=...] [CHARSET=ZHS16GBK] [NCHARSET=AL16UTF16] [BLOBMAX=n] [SEGMENTS=1] [SCN=min-max] | aidbm workflow FILE=<file> OBJ=<id> [DDL=t.sql] [INFER=1] [PREVIEW=1] [PREVIEWLIMIT=n] [MATCH=1] [FORMAT=json|txt]",
     "std_out": "CSV: ROWID,cols... [,_OBJD] + .segments.csv/.samples.csv（SEGMENTS=1）"},
    {"id": "oracle.dicttables", "engine": "oracle", "offline": True, "needs_log": False,
     "desc": "SYSTEM 字典离线自举：用户表清单（系统 Schema 过滤、BIN$ 回收站标记、tab$ 行数）+ 库字符集",
     "cmd": "aidbm dict tables <system01.dbf> [ALL=1] [RECYCLEBIN=1]",
     "std_out": "charset + owner.name obj#/dataobj#/rows/ts/file 清单"},
    {"id": "oracle.ctlparse", "engine": "oracle", "offline": True, "needs_log": False,
     "desc": "控制文件离线解析：DBID/库名/数据文件/日志组/临时文件/表空间清单；DIR= 与磁盘实存文件对照出 MISSING/EXTRA；info <目录> 按文件头批量盘点业务 .dbf",
     "cmd": "aidbm ctl parse <control01.ctl> [DIR=<镜像目录>] | aidbm info <镜像目录>",
     "std_out": "dbid/dbname + #file 路径清单 + ts# 表空间清单 + 缺失/多余对照"},
    {"id": "oracle.scantab", "engine": "oracle", "offline": True, "needs_log": False,
     "desc": "全文件表扫描（字典损坏时按内容找块）",
     "cmd": "aidbm scantab <file.dbf>",
     "std_out": "rows found"},
    {"id": "oracle.online", "engine": "oracle", "offline": False, "needs_log": False,
     "desc": "在线闪回（Flashback Versions Query，误删行找回 + undo SQL）",
     "cmd": "aidbm recover-any oracle://user:pwd@host:1521/svc --scenario delete --table t",
     "std_out": "CSV + undo SQL"},
    # --- MySQL ------------------------------------------------------------
    {"id": "mysql.myscan", "engine": "mysql", "offline": True, "needs_log": False,
     "desc": ".ibd 离线扫描（DICT=1 从内嵌 SDI 读列，免手写 COLS；无 SDI/无 COLS 时 RAW=1 输出原始记录字节取证，不推断类型）",
     "cmd": "aidbm myscan <t.ibd> [DICT=1 | COLS=... | RAW=1] [ALL=1]",
     "std_out": "CSV: id,cols...,_page,_deleted（RAW=1: _page,_origin,_heap_no,_deleted,_format,_length,_text,_hex）"},
    {"id": "mysql.flashback", "engine": "mysql", "offline": False, "needs_log": True,
     "desc": "binlog 闪回（误删/误改行级回滚）",
     "cmd": "aidbm myflash --binlog <binlog> --table t",
     "std_out": "undo SQL"},
    # --- PostgreSQL / Kingbase / GaussDB 系 --------------------------------
    {"id": "pg.pgtables", "engine": "pg", "offline": True, "needs_log": False,
     "desc": "离线目录自举（借鉴 pgder）：库列表+OID → 表列表+OID/filenode → 列名/类型/NOT NULL，免手写 COLS",
     "cmd": "aidbm pgtables --pgdata <数据目录> [--db 库名|oid]",
     "std_out": "databases(oid,name) + tables(oid,schema.name,filenode,kind,cols) + 每列 sql_type"},
    {"id": "pg.pgrecover", "engine": "pg", "offline": True, "needs_log": False,
     "desc": "数据文件离线恢复（页头毁自动页雕刻兜底，删除行/死元组保留）；裸盘/无 catalog/无 COLS 时 pgcarve 省略 --cols 输出原始元组取证（_hex/_text，不推断类型）",
     "cmd": "aidbm pgrecover <base/oid/rel> --cols 'id:int4,...' [--pgdata D] | aidbm pgcarve <dev/img> [--cols ...]",
     "std_out": "CSV: id,cols...,_page,_state(live/deleted/carved)（raw: _page,_page_offset,_offset,_state,_natts,_length,_text,_hex）"},
    {"id": "pg.pgwal", "engine": "pg", "offline": True, "needs_log": True,
     "desc": "WAL 行级挖掘（INSERT/DELETE 事件，TRUNCATE 按旧 relfilenode，DROP 全段扫描）",
     "cmd": "aidbm pgwal <sys_wal段> --cols '...' [--rnode spc,db,rel]",
     "std_out": "CSV: id,cols...,_page,_state(INSERT/DELETE/xid)"},
    {"id": "kingbase.auto", "engine": "kingbase", "offline": True, "needs_log": True,
     "desc": "金仓 V9 自动适配（WAL magic 0xD101 / heap rmgr 13，命令同 pg）；KES 专属类型按真机 pg_type oid 归一化，int16(4659, 16B/align d) 经 171 真机堆页校准为 16 字节小端有符号 128 位整数并精确解码，不再回退 hex",
     "cmd": "同 pg.pgwal / pg.pgrecover（自动识别 KES）",
     "std_out": "同 pg"},
    # --- 达梦 ---------------------------------------------------------------
    {"id": "dm.scan", "engine": "dm", "offline": True, "needs_log": False,
     "desc": "MAIN.DBF 页扫描（页大小自适应、行区双序 walk）；SYSTEM.DBF 离线字典表目录用 dmtables 浏览",
     "cmd": "aidbm dmscan <MAIN.DBF> | aidbm dmtables <SYSTEM.DBF>",
     "std_out": "rows/live/deleted 统计；字典表名/列名/置信度清单"},
    {"id": "dm.recover", "engine": "dm", "offline": True, "needs_log": False,
     "desc": "行级恢复（int/varchar/DEC=Oracle NUMBER，删除行 trx roll 判定，--charset 按库编码）；无手写 COLS 时用 DICT=SYSTEM.DBF+TABLE= 离线字典联表，或 AUTO=1 按段自动归属表并输出置信度",
     "cmd": "aidbm dmrecover <MAIN.DBF> [COLS=... | DICT=<SYSTEM.DBF> TABLE=<TAB> | DICT=<SYSTEM.DBF> AUTO=1] [LAYOUT=real|dmdul] [CHARSET=gbk]（默认 gbk，real 与 dmdul 两条解码路径共用同一 charset）",
     "std_out": "CSV 按 seg 分文件（AUTO=1 按字典表名分文件 + 置信度）"},
    # --- 文件系统 ------------------------------------------------------------
    {"id": "fs.scan", "engine": "fs", "offline": True, "needs_log": False,
     "desc": "ext4 + XFS 自动路由（XFS：live 字节精确、freed inode 如实报告）",
     "cmd": "aidbm linux-recover scan <img> OUT=<dir>",
     "std_out": "恢复文件 + 报告表"},
    {"id": "fs.carve", "engine": "fs", "offline": True, "needs_log": False,
     "desc": "内容雕刻（30 种签名，FS 无关）",
     "cmd": "aidbm linux-recover carve <img> OUT=<dir>",
     "std_out": "carve_*.ext 文件"},
    {"id": "fs.lsof", "engine": "fs", "offline": False, "needs_log": False,
     "desc": "已删但被进程持有的文件（/proc fd 恢复）",
     "cmd": "aidbm linux-recover lsof",
     "std_out": "恢复文件"},
    {"id": "fs.image", "engine": "fs", "offline": True, "needs_log": False,
     "desc": "证据镜像（只读 dd，恢复前止血）",
     "cmd": "aidbm linux-recover image <dev> OUT=<file>",
     "std_out": "镜像文件 + md5"},
    # --- 平台 ----------------------------------------------------------------
    {"id": "platform.web", "engine": "platform", "offline": False, "needs_log": False,
     "desc": "Web 界面（同一内核，激活/能力矩阵/各引擎页面）",
     "cmd": "aidbm web  (0.0.0.0:8080)",
     "std_out": "HTTP"},
    {"id": "platform.dual", "engine": "platform", "offline": True, "needs_log": False,
     "desc": "同一能力 Web + CLI 双入口：core.dual 注册表登记 CLI 命令 / Web 端点 / 同一个 handlers 函数，两侧共用 invoke；Web 管理类能力由 admin 命令镜像；FORMAT=json|txt 证据导出、PREVIEW=1 不写盘、MATCH=1 按列数建议表名。能力对照表 / 一致性自检 / 通用命令台属于内部自检，仅保留 /api/dual* 与 aidbm dual|admin parity 底层入口，不在工作台导航暴露；业务侧的目录盘点 / 统一恢复调度 / 无字典直挖归入「恢复调度」分组",
     "cmd": "aidbm dual list | aidbm dual <id> FILE=... KEY=VALUE | aidbm admin audit|license|instances|jobs|parity | aidbm workflow FILE=... [PREVIEW=1] [MATCH=1] [FORMAT=json]",
     "std_out": "CLI stdout / Web JSON 封装 (同一 handler 输出)"},
    {"id": "platform.recoveries", "engine": "platform", "offline": True, "needs_log": False,
     "desc": "恢复结果详细台账：CLI / Web / 后台任务每次成功恢复自动写 <run_dir>/manifest.json + manifest.txt 与 ledger.jsonl，逐笔登记源文件(path/size/mtime/head_md5)、每个输出文件(path/size/行数/md5)、引擎/动作/入口/库表/恢复行数/参数(敏感项打码)/耗时/任务ID/稳定记录ID；成功响应回带 recovery_id 与 manifest 路径，支持按引擎/动作/状态检索与单笔完整明细；aidbm recoveries --backfill 可把台账建立前的历史运行目录回溯补录(status=legacy / origin=backfill，只登记仍存在文件的大小/行数/md5，不编造源文件/参数/行数)",
     "cmd": "aidbm recoveries [--engine oracle] [--action unload] [--status success] [--limit 100] [--format json] | aidbm recoveries --id <ID> | aidbm recoveries --backfill | POST /api/recoveries [ID= | ENGINE= | ACTION= | STATUS= | SUMMARY=1]",
     "std_out": "台账表(时间/id/状态/引擎/动作/行数/输出路径) + manifest.json / manifest.txt / ledger.jsonl"},
    # --- 生态分发（MCP / Skills）---------------------------------------------
    {"id": "platform.mcp", "engine": "platform", "offline": True, "needs_log": False,
     "desc": "MCP 服务出口：core.dual 注册的每个能力各对应一个 MCP 工具（aidbm_<id>），"
             "由同一 invoke() 执行，参数契约来自 mcp.spec（照 CLI KEY=VALUE 白名单固化，"
             "未固化参数走 args）。stdio 供桌面客户端，HTTP 供托管连接器（streamable POST + 旧版 SSE，"
             "可选 Bearer 鉴权）；另有 aidbm_capabilities / aidbm_tool_schema / aidbm_parity "
             "三个元工具用于自描述与三端一致性自检",
     "cmd": "aidbm mcp [--transport stdio|http] [--host 127.0.0.1] [--port 8765] [--path /mcp] [--token T] | aidbm mcp --list-tools | aidbm mcp --selftest",
     "std_out": "JSON-RPC 2.0（initialize / tools/list / tools/call）；工具结果 content[].text + structuredContent{code,output,cli,web}"},
    {"id": "platform.skills", "engine": "platform", "offline": True, "needs_log": False,
     "desc": "Skills 出口：按 core.capabilities 的标准化能力逐个生成 SKILL.md 技能包"
             "（触发词/前置条件/参数表/输出契约/降级语义/安全边界），配套 scripts/aidbm_call.py "
             "统一执行器（优先走 MCP 工具，回退 CLI），可直接打包为 WorkBuddy 技能市场资产",
     "cmd": "python tools/gen_skills.py [--check]  → skills/<aidbm-*>/SKILL.md",
     "std_out": "每个技能目录：SKILL.md + scripts/aidbm_call.py + references/params.md"},
]


def capabilities() -> List[Dict[str, Any]]:
    return CAPABILITIES


def capability_matrix() -> Dict[str, Any]:
    """Grouped view for the Web portal / CLI table."""
    engines: Dict[str, List[Dict[str, Any]]] = {}
    for cap in CAPABILITIES:
        engines.setdefault(cap["engine"], []).append(cap)
    from core import dual as D
    caps = D.describe()
    bridged = sum(1 for c in caps if c["web"] == D.BRIDGE_ENDPOINT)
    return {"count": len(CAPABILITIES),
            "engines": engines,
            "std_header": list(STD_ROW_HEADER),
            "dual": {"total": len(caps),
                     "web_dedicated": len(caps) - bridged,
                     "web_bridge": bridged,
                     "cli": "aidbm dual list | aidbm dual <id> KEY=VALUE",
                     "web": "POST /api/dual | POST /api/dual/list",
                     "parity": "/api/dual/parity | aidbm admin parity"}}
