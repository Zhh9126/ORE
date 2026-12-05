#!/usr/bin/env python3
"""tools/gen_skills.py: generate the WorkBuddy/CodeBuddy skill packages.

One skill per standardized capability in :mod:`core.capabilities` - the same
list the CLI knows as ``aidbm capabilities`` and the MCP server exposes as
``aidbm_<capability>`` tools.  Generating (instead of hand-writing) the skills
is what keeps the three surfaces from drifting:

    core.capabilities  ->  mcp.spec tool  ->  skills/<skill>/SKILL.md

Usage::

    python tools/gen_skills.py            # (re)write skills/
    python tools/gen_skills.py --check    # CI guard: non-zero on drift
    python tools/gen_skills.py --out /tmp/skills

Every generated package contains::

    <skill>/SKILL.md               trigger / procedure / contract / boundaries
    <skill>/scripts/aidbm_call.py  one executor for CLI + MCP-parity
    <skill>/references/params.md   full parameter table + output columns
"""
from __future__ import annotations

import argparse
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from core import constants as C                      # noqa: E402
from core.capabilities import CAPABILITIES           # noqa: E402
from mcp import spec as S                            # noqa: E402

VERSION = C.VERSION
AUTHOR = "AIDBM"
CATEGORY = "database-recovery"

ENGINE_ZH = {
    "oracle": "Oracle",
    "mysql": "MySQL/InnoDB",
    "pg": "PostgreSQL",
    "kingbase": "金仓 KingBase",
    "dm": "达梦 DM",
    "fs": "Linux 文件系统",
    "platform": "平台",
}

ENGINE_TAGS = {
    "oracle": ["Oracle", "数据恢复", "Database Recovery"],
    "mysql": ["MySQL", "InnoDB", "数据恢复"],
    "pg": ["PostgreSQL", "WAL", "数据恢复"],
    "kingbase": ["KingBase", "金仓", "数据恢复"],
    "dm": ["达梦", "DM8", "数据恢复"],
    "fs": ["Linux", "ext4", "XFS", "文件恢复"],
    "platform": ["AIDBM", "平台", "运维"],
}

# ---------------------------------------------------------------------------
# Per-capability editorial content (trigger words, procedure, honest limits).
# The registry supplies desc/cmd/std_out; everything an *agent* needs beyond
# that - when to reach for the capability, in what order, and what it must not
# promise - lives here.
# ---------------------------------------------------------------------------
EXTRA = {
    "oracle.unload": {
        "triggers": ["表数据被误删，需要按行找回", "数据库没有备份，只剩 .dbf 数据文件",
                     "SYSTEM 字典丢失或损坏，仍要解出业务表",
                     "需要从 11g/19c 数据文件导出 CSV 比对真值"],
        "keywords": ["oracle 误删恢复", "unload table", "dbf 行卸载", "无备份恢复"],
        "steps": [
            "先对目标 .dbf 做只读镜像（`fs.image`），后续只操作副本。",
            "定位段：有字典用 `NAME=`+`SYSTEM=`，无字典用 `OBJ=<dataobj#>`，"
            "完全不知道就用 `ALL=1` 全块扫描并读 `_OBJD`。",
            "给列布局：优先 `DDL=<建表语句>`，其次 `COLS=`/`TYPES=`；"
            "连 DDL 都没有时用 `INFER=1` 按原始字节推断并接受置信度。",
            "字符集：`CHARSET=ZHS16GBK|AL32UTF8`；NCHAR/NVARCHAR2 还要 `NCHARSET=AL16UTF16`。",
            "先 `PREVIEW=1` 看样本，确认列对得上再用 `OUTPUT=` 落盘；"
            "`SEGMENTS=1` 可一次登记全部段做候选盘点。",
        ],
        "boundaries": [
            "DDL 不是最终版时列数不一致只告警并补空，工具不判断哪一列属于哪一段。",
            "无字典降级（ALL=1）是取证：输出原始字节与 `_OBJD`，不推断列边界。",
            "out-of-row LOB 仅在单数据文件 11.2.0.4 BASICFILE 且 LOB 索引完整时重组，"
            "SECUREFILE/坏索引如实回退 hex。",
        ],
        "related": ["oracle.dicttables", "oracle.scantab", "platform.recoveries"],
        "examples": [
            {"file": "/evidence/users01.dbf", "obj": "63385", "ddl": "t.sql",
             "charset": "ZHS16GBK", "preview": True},
            {"file": "/evidence/users01.dbf", "all": True, "segments": True,
             "output": "/rec/out"},
        ],
    },
    "oracle.dicttables": {
        "triggers": ["不知道 .dbf 里有哪些用户表", "需要确认库字符集",
                     "SYSTEM 表空间文件还在，想先重建表目录"],
        "keywords": ["oracle 字典自举", "dict tables", "system01.dbf"],
        "steps": [
            "对 `system01.dbf` 做只读副本。",
            "先跑本能力拿表清单（obj#/dataobj#/rows/ts/file）与库字符集。",
            "把拿到的 `dataobj#` 交给 `oracle.unload` 精确卸载，字符集直接复用。",
        ],
        "boundaries": ["字典块被覆盖或半写时清单会不完整，缺失项要回退 scantab/ALL=1。"],
        "related": ["oracle.unload", "oracle.ctlparse"],
        "examples": [{"file": "/evidence/system01.dbf"}],
    },
    "oracle.ctlparse": {
        "triggers": ["控制文件还在，想确认库名/DBID/数据文件清单",
                     "恢复前要盘点镜像目录里缺哪些数据文件"],
        "keywords": ["control file", "ctl parse", "控制文件解析"],
        "steps": [
            "解析控制文件拿 DBID/库名/文件清单/表空间。",
            "用 `DIR=<镜像目录>` 与磁盘实存对照，输出 MISSING/EXTRA。",
            "对目录里混合文件先用 `aidbm info <目录>` 按文件头识别业务 .dbf。",
        ],
        "boundaries": ["工具不重建控制文件，只做只读解析与对照。"],
        "related": ["oracle.dicttables"],
        "examples": [{"file": "/evidence/control01.ctl",
                      "dir": "/evidence"}],
    },
    "oracle.scantab": {
        "triggers": ["字典全毁，只能按块内容找表", "怀疑某个表的数据散落在多个文件"],
        "keywords": ["oracle 扫描", "scantab", "字典损坏"],
        "steps": [
            "对目标文件做副本。",
            "整文件扫描定位含行数据的块。",
            "把命中的块/段交给 `oracle.unload` 做精确解码。",
        ],
        "boundaries": ["只找块，不给列定义；结果必须再用 unload 解码。"],
        "related": ["oracle.unload"],
        "examples": [{"file": "/evidence/users01.dbf"}],
    },
    "oracle.online": {
        "triggers": ["数据库还在运行，只是数据被误删/误改",
                     "想用 Flashback Versions Query 立刻拿回删除行",
                     "需要生成 undo SQL 交给 DBA 复核"],
        "keywords": ["oracle 闪回", "recover-any", "flashback", "undo sql"],
        "steps": [
            "确认实例在线且 UNDO 还在保留期内。",
            "用 `recover-any oracle://user:pwd@host:1521/svc --scenario delete` 自动选逻辑路径。",
            "先 `--probe-only` 看路径规划，再执行。",
            "把生成的 undo SQL 交给 DBA 在业务低峰复核执行。",
        ],
        "boundaries": [
            "UNDO 被回收后如实返回 0 行，并回退物理路径（改用离线 unload）。",
            "在线连接串含 `@` 的密码需要 URL 编码。",
        ],
        "related": ["oracle.unload", "platform.recoveries"],
        "examples": [{"file": "oracle://system:pwd@10.0.0.1:1521/orcl",
                      "scenario": "delete", "probe_only": True}],
    },
    "mysql.myscan": {
        "triggers": ["MySQL 表被 drop，只剩 .ibd 文件", "需要从 .ibd 抽回误删行",
                     "8.4 没有内嵌 SDI，需要原始记录取证"],
        "keywords": ["mysql ibd 恢复", "myscan", "innodb 删除恢复"],
        "steps": [
            "停写并复制 .ibd（及其 .cfg/表结构）到取证目录。",
            "有 SDI 用 `DICT=1`；没有就 `COLS=`；两者都没有用 `RAW=1` 取证。",
            "输出 CSV 后按主键与业务真值比对，再决定是否回灌。",
        ],
        "boundaries": [
            "MySQL 8.4+ 的 .ibd 不再内嵌 SDI（官方 ibd2sdi 同样失败），必须给 COLS 或 DDL。",
            "未 FLUSH/checkpoint 的脏拷贝可能扫出 0 行（数据还在 buffer pool）。",
            "RAW=1 输出原始字节，不可直接导入。",
        ],
        "related": ["mysql.flashback", "fs.carve"],
        "examples": [{"file": "/evidence/t1.ibd", "dict": True, "all": True},
                     {"file": "/evidence/t1.ibd", "raw": True}],
    },
    "mysql.flashback": {
        "triggers": ["误删/误改行，binlog 还在", "需要生成回滚 SQL 立刻恢复"],
        "keywords": ["mysql binlog", "闪回", "myflash", "回滚 sql"],
        "steps": [
            "确认 binlog_format=ROW 且目标时间段日志完整。",
            "解析 binlog 生成 DELETE→INSERT 回滚语句。",
            "先在影子库演练回滚 SQL，再在主库执行。",
        ],
        "boundaries": ["binlog 被清理或为 STATEMENT 格式时无法精确回滚。",
                       "闪回不校验外键/触发器副作用，回灌前须复核。"],
        "related": ["mysql.myscan"],
        "examples": [{"file": "/evidence/mysql-bin.000029", "table": "t1",
                      "format": "sql"}],
    },
    "pg.pgtables": {
        "triggers": ["PostgreSQL 数据目录还在，catalog 读不出表结构",
                     "需要库列表/OID/表 filenode 才能继续恢复"],
        "keywords": ["postgresql 目录自举", "pgtables", "pg_class"],
        "steps": [
            "复制整个 PGDATA（或至少 base/ 与 global/）到取证目录。",
            "用 `--pgdata` 列出库、表、filenode 与列类型。",
            "把 filenode 交给 `pg.pgrecover` 精确恢复。",
        ],
        "boundaries": ["catalog 页被毁时表清单会缺失，需改用 `pg.pgcarve` 从裸文件雕刻。"],
        "related": ["pg.pgrecover", "pg.pgwal"],
        "examples": [{"file": "/evidence/pgdata"}],
    },
    "pg.pgrecover": {
        "triggers": ["PG 表被 drop/truncate，堆文件还在",
                     "需要恢复死元组（未 VACUUM 的删除行）"],
        "keywords": ["postgresql 恢复", "pgrecover", "死元组"],
        "steps": [
            "复制数据目录或单个 base/<db>/<relfilenode> 文件。",
            "有 catalog 用 `--pgdata` 自动取列定义；没有就 `--cols`。",
            "页头损坏时接受自动页雕刻兜底（`_state=carved`）。",
        ],
        "boundaries": ["VACUUM FULL 之后死元组已被物理清除，无法恢复。",
                       "无 catalog 无 cols 时输出原始元组取证，不推断类型。"],
        "related": ["pg.pgtables", "pg.pgcarve"],
        "examples": [{"file": "/evidence/pgdata/base/16384/16601",
                      "pgdata": "/evidence/pgdata",
                      "cols": "id:int4,name:varchar"}],
    },
    "pg.pgwal": {
        "triggers": ["表被 drop/truncate，需要从 WAL 找删除前镜像",
                     "只想挖某个 relfilenode 的 INSERT/DELETE 事件"],
        "keywords": ["pg wal", "wal 解析", "pgwal", "row-level wal"],
        "steps": [
            "收集 pg_wal 完整段（含跨段记录）。",
            "给 `--cols` 与可选 `--rnode spc,db,rel`。",
            "用 `_state` 列区分 INSERT/DELETE/xid，再与真值比对。",
        ],
        "boundaries": ["WAL 段被回收后无法回溯；FPI 缺失的记录只能部分解码。"],
        "related": ["pg.pgrecover", "kingbase.auto"],
        "examples": [{"file": "/evidence/pg_wal/000000010000000000000001",
                      "cols": "id:int4,v:numeric"}],
    },
    "kingbase.auto": {
        "triggers": ["金仓 KingBase V9 数据文件恢复", "KES WAL 挖掘",
                     "需要识别 KES 专属类型（int16 等）"],
        "keywords": ["金仓", "kingbase", "kes", "人大金仓 恢复"],
        "steps": [
            "先 `kbdiagnose` 确认版本与是否 TDE 加密。",
            "命令与 PG 一致（`pgrecover`/`pgwal` 会自动识别 KES）。",
            "KES 专属类型按真机 pg_type oid 归一化后再比对真值。",
        ],
        "boundaries": ["SM4 整库 TDE 实例物理恢复不可行，工具明确拒绝而非产出猜测行。",
                       "V6–V8 未实测，其余构建需自行验证。"],
        "related": ["pg.pgrecover", "pg.pgwal"],
        "examples": [{"file": "/evidence/kesdata/base/12896/122980",
                      "pgdata": "/evidence/kesdata"}],
    },
    "dm.scan": {
        "triggers": ["达梦 DM8 数据文件诊断", "想知道 MAIN.DBF 有多少活行/删除行",
                     "需要浏览离线 SYSTEM.DBF 字典表目录"],
        "keywords": ["达梦", "dm8", "dmscan", "dmtables"],
        "steps": [
            "复制 MAIN.DBF / SYSTEM.DBF（停服刷盘后拷贝）。",
            "`dmscan` 做页扫描统计，确认页大小与行区布局。",
            "`dmtables` 浏览字典表目录，拿到列布局后再 `dmrecover`。",
        ],
        "boundaries": ["字典是字节启发式重建，`SUSPECT` 布局须人工复核。"],
        "related": ["dm.recover"],
        "examples": [{"file": "/evidence/MAIN.DBF"}],
    },
    "dm.recover": {
        "triggers": ["达梦误删行找回", "需要按字典联表恢复 DM 表",
                     "只有 MAIN.DBF 没有实例"],
        "keywords": ["达梦恢复", "dmrecover", "dm8 误删"],
        "steps": [
            "先 `dm.scan` 确认页大小与段布局。",
            "有字典用 `DICT=SYSTEM.DBF TABLE=`；没有用 `AUTO=1` 自动归属；"
            "或手写 `COLS=`。",
            "`CHARSET=gbk`（默认）与 `LAYOUT=real|dmdul` 两条解码路径保持一致。",
        ],
        "boundaries": ["AUTO=1 的置信度只衡量列布局拟合度，不代表表名归属正确。",
                       "被删行的 id 可能被 undo 指针覆盖，属页内物理事实。"],
        "related": ["dm.scan", "platform.recoveries"],
        "examples": [{"file": "/evidence/MAIN.DBF", "dict": "/evidence/SYSTEM.DBF",
                      "auto": True, "charset": "gbk"}],
    },
    "fs.scan": {
        "triggers": ["Linux 上文件被 rm，需要按原名恢复",
                     "ext4/XFS 镜像或裸设备取证"],
        "keywords": ["ext4 恢复", "xfs 恢复", "linux 删除文件"],
        "steps": [
            "先 `fs.image` 做只读镜像，绝不在原盘上操作。",
            "`scan` 自动识别 ext4/XFS 并重建删除文件名与父目录。",
            "核对 md5 后再回写业务目录。",
        ],
        "boundaries": [
            "XFS 干净卸载会清空日志且 xfs_ifree 清零 extent，只能靠内容雕刻（丢文件名）。",
            "Btrfs/NTFS 不在支持范围，仅 carve 可用。",
        ],
        "related": ["fs.carve", "fs.image"],
        "examples": [{"file": "/evidence/disk.img", "out": "/rec/ext4"}],
    },
    "fs.carve": {
        "triggers": ["文件系统结构全毁，只求把内容捞出来", "需要按签名找回图片/压缩包/数据库页"],
        "keywords": ["文件雕刻", "carve", "文件签名"],
        "steps": [
            "对镜像/裸设备执行 carve，输出 `carve_*.ext`。",
            "按签名类型过滤（30 种），剔除明显垃圾。",
            "对数据库页碎片再用对应的 mysql/oracle 能力做行级解码。",
        ],
        "boundaries": ["雕刻结果没有原文件名与目录结构。",
                       "分片文件可能不完整，需按内容校验。"],
        "related": ["fs.scan", "mysql.myscan"],
        "examples": [{"file": "/evidence/disk.img", "out": "/rec/carve"}],
    },
    "fs.lsof": {
        "triggers": ["文件被删但进程还持有句柄", "数据库还在跑，.ibd 已被 rm"],
        "keywords": ["lsof", "proc fd", "已删文件"],
        "steps": [
            "在进程仍存活时执行（重启即丢失）。",
            "按 fd 从 /proc 拷出内容。",
            "对拷出的数据文件再用对应引擎能力解码。",
        ],
        "boundaries": ["进程退出或 fd 关闭后不可恢复，必须现场尽快执行。"],
        "related": ["fs.scan"],
        "examples": [{"file": "", "args": {"NAME": ".ibd"}}],
    },
    "fs.image": {
        "triggers": ["恢复前必须先止血", "需要可复现的证据镜像与 md5"],
        "keywords": ["dd 镜像", "证据镜像", "只读取证"],
        "steps": [
            "确认为只读 dd，不写源设备。",
            "记录镜像 md5 并归档，后续所有恢复只对镜像操作。",
        ],
        "boundaries": ["大容量盘镜像耗时长，先评估空间与时限。"],
        "related": ["fs.scan", "fs.carve"],
        "examples": [{"file": "/dev/sdb1", "out": "/evidence/sdb1.img"}],
    },
    "platform.web": {
        "triggers": ["想在浏览器里点选执行恢复", "需要给非 CLI 用户一个界面"],
        "keywords": ["aidbm web", "控制台", "能力矩阵页面"],
        "steps": [
            "`aidbm web` 启动控制台（默认 8080，自动顺延）。",
            "未授权时先完成激活（机器码 + license.key）。",
            "在「能力矩阵 / 恢复调度 / 恢复记录」页面操作，与 CLI 同源。",
        ],
        "boundaries": ["Web 与 CLI 共用同一 handler，语义一致；仅 HTTP 协议层"
                       "（登录/会话/上传）无 CLI 等价。"],
        "related": ["platform.dual", "platform.recoveries"],
        "examples": [{"args": {"PORT": "8080"}}],
    },
    "platform.dual": {
        "triggers": ["需要确认某能力同时有 CLI 与 Web 入口",
                     "怀疑两端参数漂移"],
        "keywords": ["dual", "双入口", "parity", "一致性"],
        "steps": [
            "`aidbm dual list` 列出全部能力与两端入口。",
            "`aidbm admin parity` 或 MCP 工具 `aidbm_parity` 做一致性自检。",
            "`parameter_drift` 非空即说明某侧漏转发参数，先修再上架。",
        ],
        "boundaries": ["双入口自检只证明入口存在且参数一致，不证明结果正确；"
                       "结果正确性靠 tests 与真机矩阵。"],
        "related": ["platform.mcp", "platform.recoveries"],
        "examples": [{"args": {"ACTION": "parity"}}],
    },
    "platform.recoveries": {
        "triggers": ["需要审计某次恢复的来源文件与输出 md5",
                     "要证明恢复了多少行、参数是什么"],
        "keywords": ["恢复台账", "manifest", "审计", "recoveries"],
        "steps": [
            "`aidbm recoveries` 看最近记录（时间/引擎/动作/行数/输出）。",
            "`--id <ID>` 看单笔完整明细（源文件 head_md5、每个输出文件 md5）。",
            "`--format json` 交审计系统；`--backfill` 补录历史目录。",
        ],
        "boundaries": ["backfill 只登记仍然存在的文件，不编造源文件/参数/行数。"],
        "related": ["platform.dual", "platform.web"],
        "examples": [{"format": "json", "limit": 50}],
    },
    "platform.mcp": {
        "triggers": ["要把 AIDBM 接到 WorkBuddy/CodeBuddy/Claude 等 MCP 客户端",
                     "要上架连接器（Connector）"],
        "keywords": ["mcp", "mcp server", "连接器", "上架"],
        "steps": [
            "桌面客户端用 stdio：`aidbm mcp`（mcpServers 里 command/args 指向它）。",
            "托管连接器用 HTTP：`aidbm mcp --transport http --port 8765`，"
            "对外必须 HTTPS + 鉴权（`--token`）。",
            "`aidbm mcp --selftest` 验证 initialize/tools/list；"
            "`--list-tools` 导出工具目录用于上架材料。",
        ],
        "boundaries": ["一个连接器只能对应一个 MCP Server。",
                       "工具必须在 30 秒内响应：大文件恢复请改用异步任务 + 台账查询。"],
        "related": ["platform.dual", "platform.recoveries"],
        "examples": [{"args": {"TRANSPORT": "http", "PORT": "8765"}}],
    },
    "platform.skills": {
        "triggers": ["要把 AIDBM 能力打包成 WorkBuddy 技能上架",
                     "能力更新后需要同步技能包"],
        "keywords": ["skills", "技能包", "上架", "SKILL.md"],
        "steps": [
            "`python tools/gen_skills.py` 按能力注册表重新生成技能树。",
            "`--check` 在 CI 里拦截技能与能力注册表的漂移。",
            "按上架指导逐个打包 zip 并提交审核。",
        ],
        "boundaries": ["技能文本由生成器产出，手改会在下次生成时被覆盖；"
                       "要改文案请改 tools/gen_skills.py 的 EXTRA。"],
        "related": ["platform.mcp"],
        "examples": [{"args": {"CHECK": "1"}}],
    },
}


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------
def skill_name(capability_id: str) -> str:
    return "aidbm-" + capability_id.replace(".", "-")


def yaml_str(text: str) -> str:
    return '"' + (text.replace("\\", "\\\\").replace('"', '\\"')
                  .replace("\n", " ").strip()) + '"'


def first_clause(desc: str) -> str:
    """Short label for titles: everything before the first parenthetical."""
    head = desc.split("（", 1)[0]
    for sep in ("；", "。", ";"):
        if sep in head:
            head = head.split(sep, 1)[0]
    head = head.strip()
    return head if len(head) >= 4 else desc.strip()


def plain(text: str) -> str:
    """Marketplace descriptions must not contain '<' / '>' (validator rule)."""
    return text.replace("<", "「").replace(">", "」")


def display_name(cap) -> str:
    return "AIDBM %s %s" % (ENGINE_ZH.get(cap["engine"], cap["engine"]),
                            plain(first_clause(cap["desc"])))


def mcp_tool_for(cap) -> str:
    dual = S.STANDARD_TO_DUAL.get(cap["id"], "")
    return S.tool_name(dual) if dual else ""


def param_rows(cap):
    dual = S.STANDARD_TO_DUAL.get(cap["id"], "")
    rows = []
    if dual and cap["engine"] != "platform":
        rows.append(("file", "string", "是", "目标文件 / 数据目录 / 连接串（取证副本优先）"))
    for item in S.PARAMS.get(dual, []):
        rows.append((item[0], item[1], "否", item[3]))
    rows.append(("args", "object", "否",
                 "未固化参数以 KEY=VALUE 放入（键名不区分大小写）"))
    if dual:
        from core.dual import DUAL
        if DUAL[dual]["danger"]:
            rows.append(("confirm", "string", "是",
                         "写类能力必须显式传 \"1\"，表示已知会改盘"))
    return rows


def render_frontmatter(cap) -> str:
    extra = EXTRA.get(cap["id"], {})
    brief = plain(first_clause(cap["desc"]))
    tags = ["AIDBM"] + ENGINE_TAGS.get(cap["engine"], []) + ["取证", "灾难恢复"]
    triggers = [plain(t) for t in (extra.get("triggers") or [])]
    use_when = "；".join(triggers[:2]) or "数据库误删或介质损坏后需要取证恢复"
    description = ("%s。当用户需要%s时使用。AIDBM 单能力技能，配套 MCP 工具与 CLI "
                   "等价命令，输出可逐行比对的 CSV/JSON 证据。" % (brief, use_when))
    lines = [
        "---",
        "name: %s" % skill_name(cap["id"]),
        "description: %s" % yaml_str(description),
        "description_zh: %s" % yaml_str(description),
        "description_en: %s" % yaml_str(
            "AIDBM %s capability on the %s engine. Use it when data must be "
            "recovered from a copy of the data files; it runs the same engine "
            "as the AIDBM CLI and Web console and emits row-comparable CSV."
            % (cap["id"], cap["engine"])),
        "version: %s" % VERSION,
        "author: %s" % AUTHOR,
        "license: Proprietary",
        "platforms: [linux, macos]",
        "metadata:",
        "  hermes:",
        "    tags: [%s]" % ", ".join(tags),
        "    category: %s" % CATEGORY,
        "display_name: %s" % yaml_str(display_name(cap)),
        "display_name_en: %s" % yaml_str(
            "AIDBM %s · %s" % (cap["engine"].capitalize(), cap["id"])),
        'visibility: "public"',
        "---",
        "",
    ]
    return "\n".join(lines)


def render_skill(cap) -> str:
    extra = EXTRA.get(cap["id"], {})
    dual = S.STANDARD_TO_DUAL.get(cap["id"], "")
    tool = mcp_tool_for(cap)
    steps = extra.get("steps") or [
        "对目标做只读副本，确认参数与输出目录。",
        "执行本能力，先预览/小样本验证，再全量。",
        "核对输出与真值，必要时登记到恢复台账。",
    ]
    boundaries = extra.get("boundaries") or [
        "未在真机验证的版本组合不承诺结果，按输出中的告警判断。",
    ]
    related = extra.get("related") or []
    examples = extra.get("examples") or []

    out = [render_frontmatter(cap).rstrip("\n"), "",
           "# %s" % display_name(cap), "",
           "> 能力 `%s`（%s）。实现范围见 `references/params.md` 的「能力说明」，"
           "不可逾越的边界见下文「失败与降级语义」。" % (
               cap["id"], ENGINE_ZH.get(cap["engine"], cap["engine"])), "",
           "| 属性 | 值 |", "|------|----|",
           "| 能力 ID | `%s` |" % cap["id"],
           "| 引擎 | %s |" % ENGINE_ZH.get(cap["engine"], cap["engine"]),
           "| 离线可用 | %s |" % ("是" if cap["offline"] else "否（需在线实例）"),
           "| 需要日志 | %s |" % ("是" if cap["needs_log"] else "否"),
           "| MCP 工具 | %s |" % ("`%s`" % tool if tool else "—"),
           "| CLI 命令 | `aidbm %s` |" % doc_command(cap), "",
           "## 何时使用（When to Use）", ""]
    out += ["- %s" % t for t in (extra.get("triggers") or [first_clause(cap["desc"])])]
    if extra.get("keywords"):
        out += ["", "关键词：%s" % "、".join(extra["keywords"]), ""]

    out += ["## 前置条件", "",
            "- 目标必须是**取证副本**；写类能力先镜像，禁止直接对生产数据文件操作。",
            "- 运行环境：Python 3.9+，或使用自包含单文件 `dist/aidbm`（目标机无需装 Python）。",
            ]
    if cap["offline"]:
        out.append("- 离线能力：不依赖数据库实例、网络与日志。")
    else:
        out.append("- 需要可连接的目标实例；连接串中的特殊字符需转义。")
    if cap["needs_log"]:
        out.append("- 需要对应日志（binlog / WAL / redo）且未被回收。")
    out += ["", "## 调用方式", "",
            "### 方式一：MCP 工具（推荐）", ""]
    if tool:
        out += ["工具名：`%s`" % tool, "", "```json"]
        args = examples[0] if examples else {}
        out.append(json.dumps({"name": tool, "arguments": args},
                              ensure_ascii=False, indent=2))
        out += ["```", ""]
    else:
        out += ["本能力为平台级入口，通过 CLI 或 Web 使用（MCP 侧由 "
                "`aidbm_capabilities` 自描述）。", ""]
    out += ["### 方式二：CLI 等价命令", "", "```bash", "aidbm %s" % doc_command(cap), "```", "",
            "### 方式三：技能内置执行器", "", "```bash",
            "python scripts/aidbm_call.py %s <位置参数> [KEY=VALUE ...]" % cap["id"],
            "```", "",
            "## 参数", "", "| 参数 | 类型 | 必填 | 说明 |", "|------|------|------|------|"]
    for name, ptype, req, desc in param_rows(cap):
        out.append("| `%s` | %s | %s | %s |" % (name, ptype, req, desc))
    out += ["", "## 标准输出契约", "", "```", cap["std_out"], "```", "",
            "所有恢复类输出为 CSV，首行为稳定表头；行级结果保留 `_page` / `_state` "
            "等取证列。机器可读字段与恢复台账（`manifest.json`）一致。", "",
            "## 工作流", ""]
    for idx, step in enumerate(steps, 1):
        out.append("%d. %s" % (idx, step))
    out += ["", "## 失败与降级语义（如实标注，不猜）", ""]
    out += ["- %s" % b for b in boundaries]
    out += ["- 退出码：0 成功 / 1 IO / 2 参数 / 3 保护拒绝；非 0 时读 stderr，不要假设有数据产出。",
            "", "## 安全与合规", "",
            "- 先镜像后恢复；输出写到外部介质，不回写源盘。",
            "- 写类能力必须显式确认（CLI `--yes --force`，MCP `confirm=\"1\"`）。",
            "- 每次成功恢复自动写 `manifest.json` / `ledger.jsonl`，可审计溯源。",
            "- 恢复出的数据可能含个人信息，按客户数据合规要求处置。", ""]
    if related:
        out += ["## 相关能力", ""]
        for rel in related:
            name = skill_name(rel)
            out.append("- `%s` → 技能 `%s`" % (rel, name))
        out.append("")
    return "\n".join(out).rstrip() + "\n"


def render_params_ref(cap) -> str:
    dual = S.STANDARD_TO_DUAL.get(cap["id"], "")
    lines = ["# %s 参数与输出参考" % cap["id"], "",
             "## 能力说明", "", cap["desc"], "",
             "| 属性 | 值 |", "|------|----|",
             "| 引擎 | %s |" % cap["engine"],
             "| 离线可用 | %s |" % ("是" if cap["offline"] else "否"),
             "| 需要日志 | %s |" % ("是" if cap["needs_log"] else "否"), "",
             "## 命令", "", "```bash", cap["cmd"], "```", "",
             "## 参数全表", "",
             "| 参数 | 类型 | 必填 | 说明 |", "|------|------|------|------|"]
    for name, ptype, req, desc in param_rows(cap):
        lines.append("| `%s` | %s | %s | %s |" % (name, ptype, req, desc))
    lines += ["", "## 输出", "", "```", cap["std_out"], "```", ""]
    if dual:
        from core.dual import DUAL
        spec = DUAL[dual]
        lines += ["## 入口对照", "",
                  "| 入口 | 位置 |", "|------|------|",
                  "| CLI | `aidbm %s` |" % spec["cli"],
                  "| Web | `POST %s` |" % spec["web"],
                  "| MCP | `%s` |" % S.tool_name(dual),
                  "| 双入口 ID | `%s` |" % dual,
                  "| 写类 | %s |" % ("是（需 confirm）" if spec["danger"] else "否"), ""]
    lines += ["## 自检", "", "```bash",
              "aidbm mcp --list-tools | grep %s" % (mcp_tool_for(cap) or cap["id"]),
              "aidbm admin parity", "```", ""]
    return "\n".join(lines)


SCRIPT_TEMPLATE = '''#!/usr/bin/env python3
"""Skill executor: run one AIDBM capability with the documented argument order.

Generated by tools/gen_skills.py - keep the logic here, not in the skill body.

Resolution order for the engine:
  1. $AIDBM_BIN                     (explicit launcher, e.g. /opt/aidbm/dist/aidbm)
  2. $AIDBM_HOME/oracle_block_fix.py (source tree)
  3. ../oracle_block_fix.py relative to this script (skill inside the repo)
  4. `aidbm` on PATH

Usage:
    python aidbm_call.py [--json] <位置参数...> [KEY=VALUE ...]
"""
import json
import os
import shutil
import subprocess
import sys

CAPABILITY = "{capability}"
CLI = "{cli}"


def find_engine():
    explicit = os.environ.get("AIDBM_BIN")
    if explicit and os.path.exists(explicit):
        return [explicit]
    home = os.environ.get("AIDBM_HOME")
    if home:
        entry = os.path.join(home, "oracle_block_fix.py")
        if os.path.exists(entry):
            return [sys.executable, entry]
    here = os.path.dirname(os.path.abspath(__file__))
    for up in (here, os.path.dirname(here), os.path.dirname(os.path.dirname(here)),
               os.path.dirname(os.path.dirname(os.path.dirname(here)))):
        entry = os.path.join(up, "oracle_block_fix.py")
        if os.path.exists(entry):
            return [sys.executable, entry]
    found = shutil.which("aidbm")
    if found:
        return [found]
    sys.stderr.write(
        "aidbm engine not found. Set AIDBM_BIN=/path/to/aidbm "
        "or AIDBM_HOME=/path/to/oracle_block_fix\\n")
    raise SystemExit(3)


def main(argv):
    want_json = "--json" in argv
    argv = [a for a in argv if a != "--json"]
    cmd = [cmd for cmd in CLI.split() if cmd]
    return subprocess.call(find_engine() + cmd + argv)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
'''


def cli_tokens(cap) -> str:
    """The real CLI dispatch tokens (``unload table``), not the doc string."""
    dual = S.STANDARD_TO_DUAL.get(cap["id"], "")
    if dual:
        from core.dual import DUAL
        return DUAL[dual]["cli"]
    return cap["cmd"].split("<")[0].split("[")[0].replace("aidbm", "").strip()


def render_script(cap) -> str:
    return SCRIPT_TEMPLATE.format(capability=cap["id"], cli=cli_tokens(cap))


def bare_cmd(cap) -> str:
    """``cap["cmd"]`` without the leading ``aidbm`` (added again at render)."""
    cmd = cap["cmd"].strip()
    return cmd[len("aidbm "):] if cmd.startswith("aidbm ") else cmd


def doc_command(cap) -> str:
    """Keep SKILL.md readable: long syntax dumps live in references/params.md."""
    bare = bare_cmd(cap)
    if len(bare) <= 220:
        return bare
    return ("%s <位置参数> [KEY=VALUE ...]   # 完整语法见 references/params.md"
            % cli_tokens(cap))


def render_readme(caps) -> str:
    lines = ["# AIDBM Skills（自动生成）", "",
             "> 由 `tools/gen_skills.py` 按 `core.capabilities.CAPABILITIES` 生成，"
             "共 %d 个能力技能。**请勿手工编辑**，改文案请改生成器。" % len(caps), "",
             "每个技能 = `SKILL.md`（触发词/流程/参数/输出契约/诚实边界）"
             "+ `scripts/aidbm_call.py`（统一执行器）+ `references/params.md`（参数全表）。", "",
             "## 技能清单", "",
             "| 技能 | 能力 ID | 引擎 | MCP 工具 | CLI |",
             "|------|---------|------|----------|-----|"]
    for cap in caps:
        lines.append("| `%s` | `%s` | %s | `%s` | `%s` |" % (
            skill_name(cap["id"]), cap["id"],
            ENGINE_ZH.get(cap["engine"], cap["engine"]),
            mcp_tool_for(cap) or "—", cli_tokens(cap)))
    lines += ["", "## 安装到本地技能目录", "",
              "```bash",
              "# 用户级（所有工作区可见）",
              "cp -r skills/aidbm-* ~/.codebuddy/skills/",
              "# 或 WorkBuddy",
              "cp -r skills/aidbm-* ~/.workbuddy/skills/",
              "```", "",
              "## 打包上架", "",
              "```bash",
              "cd skills && zip -r ../dist/skills/aidbm-oracle-unload.zip aidbm-oracle-unload",
              "```", "",
              "批量打包见 `docs/AIDBM_WorkBuddy_上架指导.md`。", ""]
    return "\n".join(lines)


def write(path: str, text: str) -> bool:
    old = None
    if os.path.exists(path):
        with open(path, encoding="utf-8") as fh:
            old = fh.read()
    if old == text:
        return False
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
    return True


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="generate AIDBM skill packages")
    ap.add_argument("--out", default=os.path.join(ROOT, "skills"))
    ap.add_argument("--check", action="store_true",
                    help="do not write; exit 1 when the tree is out of date")
    args = ap.parse_args(argv)

    changed, stale = [], []
    for cap in CAPABILITIES:
        base = os.path.join(args.out, skill_name(cap["id"]))
        files = {
            os.path.join(base, "SKILL.md"): render_skill(cap),
            os.path.join(base, "scripts", "aidbm_call.py"): render_script(cap),
            os.path.join(base, "references", "params.md"): render_params_ref(cap),
        }
        for path, text in files.items():
            if args.check:
                current = None
                if os.path.exists(path):
                    with open(path, encoding="utf-8") as fh:
                        current = fh.read()
                if current != text:
                    stale.append(path)
            elif write(path, text):
                changed.append(path)

    readme = os.path.join(args.out, "README.md")
    if args.check:
        current = None
        if os.path.exists(readme):
            with open(readme, encoding="utf-8") as fh:
                current = fh.read()
        if current != render_readme(CAPABILITIES):
            stale.append(readme)
    elif write(readme, render_readme(CAPABILITIES)):
        changed.append(readme)

    manifest = os.path.join(args.out, "manifest.json")
    payload = {
        "generated_by": "tools/gen_skills.py",
        "version": VERSION,
        "count": len(CAPABILITIES),
        "skills": [{
            "capability": cap["id"],
            "skill": skill_name(cap["id"]),
            "engine": cap["engine"],
            "mcp_tool": mcp_tool_for(cap) or "",
            "cli": cli_tokens(cap),
            "offline": cap["offline"],
            "needs_log": cap["needs_log"],
        } for cap in CAPABILITIES],
    }
    text = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    if args.check:
        current = None
        if os.path.exists(manifest):
            with open(manifest, encoding="utf-8") as fh:
                current = fh.read()
        if current != text:
            stale.append(manifest)
    elif write(manifest, text):
        changed.append(manifest)

    if args.check:
        if stale:
            sys.stderr.write("skills out of date (%d):\n" % len(stale))
            for path in stale[:40]:
                sys.stderr.write("  %s\n" % os.path.relpath(path, ROOT))
            return 1
        sys.stdout.write("skills up to date (%d capabilities)\n" % len(CAPABILITIES))
        return 0

    sys.stdout.write("generated %d file(s) for %d capabilities under %s\n"
                     % (len(changed), len(CAPABILITIES),
                        os.path.relpath(args.out, ROOT)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
