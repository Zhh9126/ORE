---
name: aidbm-recovery
description: "AIDBM 多引擎数据恢复总入口。当用户描述数据库误删、表被 drop/truncate、数据文件损坏、没有备份、需要从数据文件或日志里捞数据、需要 Linux 文件恢复时先加载本技能，再按路由表进入对应单能力技能。"
description_zh: "AIDBM 多引擎数据恢复总入口：先判断引擎与故障场景，再路由到 Oracle / MySQL / PostgreSQL / 金仓 / 达梦 / 文件系统 的单能力技能。"
description_en: "AIDBM entry skill: triage the engine and failure mode, then route to the per-capability recovery skill (Oracle, MySQL, PostgreSQL, KingBase, DM, Linux filesystem)."
version: 2.3.0
author: AIDBM
license: Proprietary
platforms: [linux, macos]
metadata:
  hermes:
    tags: [AIDBM, 数据恢复, Database Recovery, 灾难恢复, 取证, 误删]
    category: database-recovery
display_name: "AIDBM 数据恢复总入口"
display_name_en: "AIDBM Data Recovery Router"
visibility: "public"
---

# AIDBM 数据恢复总入口

AIDBM 是文件级灾难恢复引擎：在没有备份、没有日志、甚至没有数据字典的现场，
把数据从数据文件里捞回来；捞不到就以原始字节取证，**不猜列、不猜类型**。
覆盖 Oracle / MySQL / PostgreSQL / 金仓 KingBase / 达梦 DM 与 Linux ext4·XFS。

本技能只做**分诊与路由**，具体执行请加载对应单能力技能（每个能力都有独立的
`SKILL.md` + MCP 工具 + CLI 命令）。

## 何时使用

- "数据库误删了数据，能恢复吗"／"没有备份怎么办"
- "表被 drop / truncate 了"／"数据文件坏了打不开"
- "只有 .dbf / .ibd / 数据目录 / binlog / WAL / redo，怎么把数据弄出来"
- "服务器上文件被 rm 了"／"磁盘镜像要取证"
- 任何"抢救数据、且不确定该用哪个工具"的场景

## 三条铁律（先读，再动手）

1. **先止血再操作**：立刻停写、把数据文件/镜像复制成取证副本，后续动作只对副本执行。
   直接对生产数据文件写入是事故，不是恢复。
2. **先取证后解码**：拿不到列定义时（无字典/无 DDL/无 catalog）先用原始字节取证模式
   （`ALL=1` / `RAW=1` / 无 `--cols` 的 `pgcarve`），拿到布局再重跑，不要逼工具猜。
3. **写类必须确认**：任何会改盘的命令（`repair` / `rebuildhdr` / `modify` / `markcorrupt` /
   `recoverdev` / `image` / `ro` / `myfix` / `licgen` …）在 MCP 侧必须传 `confirm="1"`，
   CLI 侧需 `--yes --force`，且只能作用于副本。

## 分诊路由表

| 现场情况 | 先用 | 再进 |
|----------|------|------|
| 有 .dbf，SYSTEM 字典还在 | `aidbm_oracle_dict_tables`（字典自举） | `aidbm_oracle_unload_table` |
| 有 .dbf，字典没了但知道表名/段号 | `aidbm_oracle_unload_table`（`NAME=` / `OBJ=`） | 无列定义时加 `INFER=1` |
| 有 .dbf，什么都不知道 | `aidbm_oracle_unload_table`（`ALL=1 SEGMENTS=1`） | 按 `_OBJD` 挑段重跑 |
| Oracle 实例还活着，只是数据被删 | `aidbm_recovery_any`（`--scenario delete`） | 拿 undo SQL 交 DBA 复核 |
| 有 .ibd | `aidbm_mysql_scan`（`DICT=1` → `COLS=` → `RAW=1`） | `aidbm_fs_carve` 兜底 |
| 有 binlog | `aidbm_mysql_flash` | 影子库演练回滚 SQL |
| 有 PGDATA / base 目录 | `aidbm_pg_tables` | `aidbm_pg_recover` |
| 有 pg_wal 段 | `aidbm_pg_wal` | `aidbm_pg_recover` |
| 金仓 V9 数据目录 | `aidbm_kb_diagnose`（先排 TDE） | `aidbm_kb_recover` / `aidbm_kb_wal` |
| 达梦 MAIN.DBF + SYSTEM.DBF | `aidbm_dm_scan` | `aidbm_dm_recover`（`DICT=`+`AUTO=1`） |
| 达梦只有 MAIN.DBF | `aidbm_dm_recover`（`AUTO=1` 或 `COLS=`） | 按置信度人工复核 |
| Linux 文件被 rm | `aidbm_fs_image`（镜像） | `aidbm_fs_scan` / `aidbm_fs_carve` |
| 文件删了但进程还持有 | `aidbm_fs_lsof`（尽快，重启即失效） | 用对应引擎技能解码 |
| 要证明恢复了什么 | `aidbm_platform_recoveries` | 导出 `manifest.json` 交审计 |

> 完整能力矩阵：MCP 工具 `aidbm_capabilities`，或 `aidbm capabilities`。

## 最小可用示例

```json
{"name": "aidbm_capabilities", "arguments": {}}
```

```json
{"name": "aidbm_oracle_unload_table",
 "arguments": {"file": "/evidence/users01.dbf", "obj": "63385",
               "ddl": "t.sql", "charset": "ZHS16GBK", "preview": true}}
```

```bash
# 同一条能力的 CLI 路径
aidbm mcp --list-tools | grep oracle_unload
aidbm unload table /evidence/users01.dbf OBJ=63385 DDL=t.sql CHARSET=ZHS16GBK PREVIEW=1
```

## 平台能力（不针对单一引擎）

- `platform.mcp`：把 AIDBM 接到 MCP 客户端 / 上架连接器（stdio 或 HTTP+SSE）。
- `platform.dual`：CLI / Web / MCP 三端一致性自检，上架前必跑。
- `platform.recoveries`：恢复台账，逐笔记录源文件、输出 md5、行数与参数。
- `platform.web`：浏览器控制台（与 CLI 同一 handler）。

## 失败与降级语义

- 退出码 0 成功 / 1 IO / 2 参数 / 3 保护拒绝；非 0 时先读 stderr 再判断有没有产出。
- 无字典/无日志/无 catalog 时输出的是**取证字节**，不可直接导入。
- 加密实例（如金仓 SM4 整库 TDE）、已覆写的数据、被 VACUUM FULL 清掉的死元组：
  工具会明确拒绝或返回 0 行，**如实报告而不是编造**。

## 安全与合规

- 全流程只读源介质：先 `fs.image` 镜像，再对副本执行。
- 每次成功恢复自动写 `manifest.json` / `ledger.jsonl`，可作为交付证据。
- 恢复结果可能含个人信息与业务机密，按客户合规要求加密、隔离、限期销毁。
