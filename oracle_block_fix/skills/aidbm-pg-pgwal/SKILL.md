---
name: aidbm-pg-pgwal
description: "WAL 行级挖掘。当用户需要表被 drop/truncate，需要从 WAL 找删除前镜像；只想挖某个 relfilenode 的 INSERT/DELETE 事件时使用。AIDBM 单能力技能，配套 MCP 工具与 CLI 等价命令，输出可逐行比对的 CSV/JSON 证据。"
description_zh: "WAL 行级挖掘。当用户需要表被 drop/truncate，需要从 WAL 找删除前镜像；只想挖某个 relfilenode 的 INSERT/DELETE 事件时使用。AIDBM 单能力技能，配套 MCP 工具与 CLI 等价命令，输出可逐行比对的 CSV/JSON 证据。"
description_en: "AIDBM pg.pgwal capability on the pg engine. Use it when data must be recovered from a copy of the data files; it runs the same engine as the AIDBM CLI and Web console and emits row-comparable CSV."
version: 2.3.0
author: AIDBM
license: Proprietary
platforms: [linux, macos]
metadata:
  hermes:
    tags: [AIDBM, PostgreSQL, WAL, 数据恢复, 取证, 灾难恢复]
    category: database-recovery
display_name: "AIDBM PostgreSQL WAL 行级挖掘"
display_name_en: "AIDBM Pg · pg.pgwal"
visibility: "public"
---

# AIDBM PostgreSQL WAL 行级挖掘

> 能力 `pg.pgwal`（PostgreSQL）。实现范围见 `references/params.md` 的「能力说明」，不可逾越的边界见下文「失败与降级语义」。

| 属性 | 值 |
|------|----|
| 能力 ID | `pg.pgwal` |
| 引擎 | PostgreSQL |
| 离线可用 | 是 |
| 需要日志 | 是 |
| MCP 工具 | `aidbm_pg_wal` |
| CLI 命令 | `aidbm pgwal <sys_wal段> --cols '...' [--rnode spc,db,rel]` |

## 何时使用（When to Use）

- 表被 drop/truncate，需要从 WAL 找删除前镜像
- 只想挖某个 relfilenode 的 INSERT/DELETE 事件

关键词：pg wal、wal 解析、pgwal、row-level wal

## 前置条件

- 目标必须是**取证副本**；写类能力先镜像，禁止直接对生产数据文件操作。
- 运行环境：Python 3.9+，或使用自包含单文件 `dist/aidbm`（目标机无需装 Python）。
- 离线能力：不依赖数据库实例、网络与日志。
- 需要对应日志（binlog / WAL / redo）且未被回收。

## 调用方式

### 方式一：MCP 工具（推荐）

工具名：`aidbm_pg_wal`

```json
{
  "name": "aidbm_pg_wal",
  "arguments": {
    "file": "/evidence/pg_wal/000000010000000000000001",
    "cols": "id:int4,v:numeric"
  }
}
```

### 方式二：CLI 等价命令

```bash
aidbm pgwal <sys_wal段> --cols '...' [--rnode spc,db,rel]
```

### 方式三：技能内置执行器

```bash
python scripts/aidbm_call.py pg.pgwal <位置参数> [KEY=VALUE ...]
```

## 参数

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `file` | string | 是 | 目标文件 / 数据目录 / 连接串（取证副本优先） |
| `cols` | string | 否 | 手写列定义 |
| `rnode` | string | 否 | relfilenode 三元组 spc,db,rel |
| `table` | string | 否 | 目录模式：schema.table 过滤 |
| `out` | string | 否 | 输出文件 |
| `pgdata` | string | 否 | 数据目录（目录模式） |
| `db` | string | 否 | 库名或 OID（目录模式） |
| `start_lsn` | string | 否 | 起始 LSN |
| `end_lsn` | string | 否 | 结束 LSN |
| `xid` | string | 否 | 只取指定事务 |
| `format` | string | 否 | 输出格式 |
| `args` | object | 否 | 未固化参数以 KEY=VALUE 放入（键名不区分大小写） |

## 标准输出契约

```
CSV: id,cols...,_page,_state(INSERT/DELETE/xid)
```

所有恢复类输出为 CSV，首行为稳定表头；行级结果保留 `_page` / `_state` 等取证列。机器可读字段与恢复台账（`manifest.json`）一致。

## 工作流

1. 收集 pg_wal 完整段（含跨段记录）。
2. 给 `--cols` 与可选 `--rnode spc,db,rel`。
3. 用 `_state` 列区分 INSERT/DELETE/xid，再与真值比对。

## 失败与降级语义（如实标注，不猜）

- WAL 段被回收后无法回溯；FPI 缺失的记录只能部分解码。
- 退出码：0 成功 / 1 IO / 2 参数 / 3 保护拒绝；非 0 时读 stderr，不要假设有数据产出。

## 安全与合规

- 先镜像后恢复；输出写到外部介质，不回写源盘。
- 写类能力必须显式确认（CLI `--yes --force`，MCP `confirm="1"`）。
- 每次成功恢复自动写 `manifest.json` / `ledger.jsonl`，可审计溯源。
- 恢复出的数据可能含个人信息，按客户数据合规要求处置。

## 相关能力

- `pg.pgrecover` → 技能 `aidbm-pg-pgrecover`
- `kingbase.auto` → 技能 `aidbm-kingbase-auto`
