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
     "desc": "数据文件级表卸载（字典/OBJ 定位，含删除行跳过；SYSTEM= 分离字典源、SCN=min-max 块头区间过滤）",
     "cmd": "aidbm unload table <file.dbf> NAME=<TAB> [SYSTEM=system01.dbf] [SCN=min-max]",
     "std_out": "CSV: ROWID,cols..."},
    {"id": "oracle.dicttables", "engine": "oracle", "offline": True, "needs_log": False,
     "desc": "SYSTEM 字典离线自举：用户表清单（系统 Schema 过滤、BIN$ 回收站标记、tab$ 行数）+ 库字符集",
     "cmd": "aidbm dict tables <system01.dbf> [ALL=1] [RECYCLEBIN=1]",
     "std_out": "charset + owner.name obj#/dataobj#/rows/ts/file 清单"},
    {"id": "oracle.ctlparse", "engine": "oracle", "offline": True, "needs_log": False,
     "desc": "控制文件离线解析：DBID/库名/数据文件/日志组/临时文件/表空间清单",
     "cmd": "aidbm ctl parse <control01.ctl>",
     "std_out": "dbid/dbname + #file 路径清单 + ts# 表空间清单"},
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
     "desc": ".ibd 离线扫描（DICT=1 从内嵌 SDI 读列，免手写 COLS）",
     "cmd": "aidbm myscan <t.ibd> DICT=1 ALL=1",
     "std_out": "CSV: id,cols...,_page,_deleted"},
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
     "desc": "数据文件离线恢复（页头毁自动页雕刻兜底，删除行/死元组保留）",
     "cmd": "aidbm pgrecover <base/oid/rel> --cols 'id:int4,...' [--pgdata D]",
     "std_out": "CSV: id,cols...,_page,_state(live/deleted/carved)"},
    {"id": "pg.pgwal", "engine": "pg", "offline": True, "needs_log": True,
     "desc": "WAL 行级挖掘（INSERT/DELETE 事件，TRUNCATE 按旧 relfilenode，DROP 全段扫描）",
     "cmd": "aidbm pgwal <sys_wal段> --cols '...' [--rnode spc,db,rel]",
     "std_out": "CSV: id,cols...,_page,_state(INSERT/DELETE/xid)"},
    {"id": "kingbase.auto", "engine": "kingbase", "offline": True, "needs_log": True,
     "desc": "金仓 V9 自动适配（WAL magic 0xD101 / heap rmgr 13，命令同 pg）",
     "cmd": "同 pg.pgwal / pg.pgrecover（自动识别 KES）",
     "std_out": "同 pg"},
    # --- 达梦 ---------------------------------------------------------------
    {"id": "dm.scan", "engine": "dm", "offline": True, "needs_log": False,
     "desc": "MAIN.DBF 页扫描（页大小自适应、行区双序 walk）",
     "cmd": "aidbm dmscan <MAIN.DBF>",
     "std_out": "rows/live/deleted 统计"},
    {"id": "dm.recover", "engine": "dm", "offline": True, "needs_log": False,
     "desc": "行级恢复（int/varchar/DEC=Oracle NUMBER，删除行 trx roll 判定，--charset 按库编码）",
     "cmd": "aidbm dmrecover <MAIN.DBF> --cols '...' --layout real [--charset utf8]",
     "std_out": "CSV 按 seg 分文件"},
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
]


def capabilities() -> List[Dict[str, Any]]:
    return CAPABILITIES


def capability_matrix() -> Dict[str, Any]:
    """Grouped view for the Web portal / CLI table."""
    engines: Dict[str, List[Dict[str, Any]]] = {}
    for cap in CAPABILITIES:
        engines.setdefault(cap["engine"], []).append(cap)
    return {"count": len(CAPABILITIES),
            "engines": engines,
            "std_header": list(STD_ROW_HEADER)}
