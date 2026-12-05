---
name: aidbm-pg-pgtables
description: "离线目录自举。当用户需要PostgreSQL 数据目录还在，catalog 读不出表结构；需要库列表/OID/表 filenode 才能继续恢复时使用。AIDBM 单能力技能，配套 MCP 工具与 CLI 等价命令，输出可逐行比对的 CSV/JSON 证据。"
description_zh: "离线目录自举。当用户需要PostgreSQL 数据目录还在，catalog 读不出表结构；需要库列表/OID/表 filenode 才能继续恢复时使用。AIDBM 单能力技能，配套 MCP 工具与 CLI 等价命令，输出可逐行比对的 CSV/JSON 证据。"
description_en: "AIDBM pg.pgtables capability on the pg engine. Use it when data must be recovered from a copy of the data files; it runs the same engine as the AIDBM CLI and Web console and emits row-comparable CSV."
version: 2.3.0
author: AIDBM
license: Proprietary
platforms: [linux, macos]
metadata:
  hermes:
    tags: [AIDBM, PostgreSQL, WAL, 数据恢复, 取证, 灾难恢复]
    category: database-recovery
display_name: "AIDBM PostgreSQL 离线目录自举"
display_name_en: "AIDBM Pg · pg.pgtables"
visibility: "public"
---

# AIDBM PostgreSQL 离线目录自举

> 能力 `pg.pgtables`（PostgreSQL）。实现范围见 `references/params.md` 的「能力说明」，不可逾越的边界见下文「失败与降级语义」。

| 属性 | 值 |
|------|----|
| 能力 ID | `pg.pgtables` |
| 引擎 | PostgreSQL |
| 离线可用 | 是 |
| 需要日志 | 否 |
| MCP 工具 | `aidbm_pg_tables` |
| CLI 命令 | `aidbm pgtables --pgdata <数据目录> [--db 库名|oid]` |

## 何时使用（When to Use）

- PostgreSQL 数据目录还在，catalog 读不出表结构
- 需要库列表/OID/表 filenode 才能继续恢复

关键词：postgresql 目录自举、pgtables、pg_class

## 前置条件

- 目标必须是**取证副本**；写类能力先镜像，禁止直接对生产数据文件操作。
- 运行环境：Python 3.9+，或使用自包含单文件 `dist/aidbm`（目标机无需装 Python）。
- 离线能力：不依赖数据库实例、网络与日志。

## 调用方式

### 方式一：MCP 工具（推荐）

工具名：`aidbm_pg_tables`

```json
{
  "name": "aidbm_pg_tables",
  "arguments": {
    "file": "/evidence/pgdata"
  }
}
```

### 方式二：CLI 等价命令

```bash
aidbm pgtables --pgdata <数据目录> [--db 库名|oid]
```

### 方式三：技能内置执行器

```bash
python scripts/aidbm_call.py pg.pgtables <位置参数> [KEY=VALUE ...]
```

## 参数

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `file` | string | 是 | 目标文件 / 数据目录 / 连接串（取证副本优先） |
| `pgdata` | string | 否 | PostgreSQL/金仓 数据目录 |
| `db` | string | 否 | 库名或 OID |
| `args` | object | 否 | 未固化参数以 KEY=VALUE 放入（键名不区分大小写） |

## 标准输出契约

```
databases(oid,name) + tables(oid,schema.name,filenode,kind,cols) + 每列 sql_type
```

所有恢复类输出为 CSV，首行为稳定表头；行级结果保留 `_page` / `_state` 等取证列。机器可读字段与恢复台账（`manifest.json`）一致。

## 工作流

1. 复制整个 PGDATA（或至少 base/ 与 global/）到取证目录。
2. 用 `--pgdata` 列出库、表、filenode 与列类型。
3. 把 filenode 交给 `pg.pgrecover` 精确恢复。

## 失败与降级语义（如实标注，不猜）

- catalog 页被毁时表清单会缺失，需改用 `pg.pgcarve` 从裸文件雕刻。
- 退出码：0 成功 / 1 IO / 2 参数 / 3 保护拒绝；非 0 时读 stderr，不要假设有数据产出。

## 安全与合规

- 先镜像后恢复；输出写到外部介质，不回写源盘。
- 写类能力必须显式确认（CLI `--yes --force`，MCP `confirm="1"`）。
- 每次成功恢复自动写 `manifest.json` / `ledger.jsonl`，可审计溯源。
- 恢复出的数据可能含个人信息，按客户数据合规要求处置。

## 相关能力

- `pg.pgrecover` → 技能 `aidbm-pg-pgrecover`
- `pg.pgwal` → 技能 `aidbm-pg-pgwal`
