---
name: aidbm-pg-pgrecover
description: "数据文件离线恢复。当用户需要PG 表被 drop/truncate，堆文件还在；需要恢复死元组（未 VACUUM 的删除行）时使用。AIDBM 单能力技能，配套 MCP 工具与 CLI 等价命令，输出可逐行比对的 CSV/JSON 证据。"
description_zh: "数据文件离线恢复。当用户需要PG 表被 drop/truncate，堆文件还在；需要恢复死元组（未 VACUUM 的删除行）时使用。AIDBM 单能力技能，配套 MCP 工具与 CLI 等价命令，输出可逐行比对的 CSV/JSON 证据。"
description_en: "AIDBM pg.pgrecover capability on the pg engine. Use it when data must be recovered from a copy of the data files; it runs the same engine as the AIDBM CLI and Web console and emits row-comparable CSV."
version: 2.3.0
author: AIDBM
license: Proprietary
platforms: [linux, macos]
metadata:
  hermes:
    tags: [AIDBM, PostgreSQL, WAL, 数据恢复, 取证, 灾难恢复]
    category: database-recovery
display_name: "AIDBM PostgreSQL 数据文件离线恢复"
display_name_en: "AIDBM Pg · pg.pgrecover"
visibility: "public"
---

# AIDBM PostgreSQL 数据文件离线恢复

> 能力 `pg.pgrecover`（PostgreSQL）。实现范围见 `references/params.md` 的「能力说明」，不可逾越的边界见下文「失败与降级语义」。

| 属性 | 值 |
|------|----|
| 能力 ID | `pg.pgrecover` |
| 引擎 | PostgreSQL |
| 离线可用 | 是 |
| 需要日志 | 否 |
| MCP 工具 | `aidbm_pg_recover` |
| CLI 命令 | `aidbm pgrecover <base/oid/rel> --cols 'id:int4,...' [--pgdata D] | aidbm pgcarve <dev/img> [--cols ...]` |

## 何时使用（When to Use）

- PG 表被 drop/truncate，堆文件还在
- 需要恢复死元组（未 VACUUM 的删除行）

关键词：postgresql 恢复、pgrecover、死元组

## 前置条件

- 目标必须是**取证副本**；写类能力先镜像，禁止直接对生产数据文件操作。
- 运行环境：Python 3.9+，或使用自包含单文件 `dist/aidbm`（目标机无需装 Python）。
- 离线能力：不依赖数据库实例、网络与日志。

## 调用方式

### 方式一：MCP 工具（推荐）

工具名：`aidbm_pg_recover`

```json
{
  "name": "aidbm_pg_recover",
  "arguments": {
    "file": "/evidence/pgdata/base/16384/16601",
    "pgdata": "/evidence/pgdata",
    "cols": "id:int4,name:varchar"
  }
}
```

### 方式二：CLI 等价命令

```bash
aidbm pgrecover <base/oid/rel> --cols 'id:int4,...' [--pgdata D] | aidbm pgcarve <dev/img> [--cols ...]
```

### 方式三：技能内置执行器

```bash
python scripts/aidbm_call.py pg.pgrecover <位置参数> [KEY=VALUE ...]
```

## 参数

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `file` | string | 是 | 目标文件 / 数据目录 / 连接串（取证副本优先） |
| `pgdata` | string | 否 | 数据目录（用于目录自举） |
| `db` | string | 否 | 库名或 OID |
| `table` | string | 否 | schema.table（目录模式取列定义） |
| `cols` | string | 否 | 手写列定义 |
| `out` | string | 否 | 输出文件/目录 |
| `format` | string | 否 | 输出格式 |
| `deleted` | boolean | 否 | 包含已删除行（默认包含） |
| `stream` | string | 否 | 流式输出文件（多 GB 表） |
| `args` | object | 否 | 未固化参数以 KEY=VALUE 放入（键名不区分大小写） |

## 标准输出契约

```
CSV: id,cols...,_page,_state(live/deleted/carved)（raw: _page,_page_offset,_offset,_state,_natts,_length,_text,_hex）
```

所有恢复类输出为 CSV，首行为稳定表头；行级结果保留 `_page` / `_state` 等取证列。机器可读字段与恢复台账（`manifest.json`）一致。

## 工作流

1. 复制数据目录或单个 base/<db>/<relfilenode> 文件。
2. 有 catalog 用 `--pgdata` 自动取列定义；没有就 `--cols`。
3. 页头损坏时接受自动页雕刻兜底（`_state=carved`）。

## 失败与降级语义（如实标注，不猜）

- VACUUM FULL 之后死元组已被物理清除，无法恢复。
- 无 catalog 无 cols 时输出原始元组取证，不推断类型。
- 退出码：0 成功 / 1 IO / 2 参数 / 3 保护拒绝；非 0 时读 stderr，不要假设有数据产出。

## 安全与合规

- 先镜像后恢复；输出写到外部介质，不回写源盘。
- 写类能力必须显式确认（CLI `--yes --force`，MCP `confirm="1"`）。
- 每次成功恢复自动写 `manifest.json` / `ledger.jsonl`，可审计溯源。
- 恢复出的数据可能含个人信息，按客户数据合规要求处置。

## 相关能力

- `pg.pgtables` → 技能 `aidbm-pg-pgtables`
- `pg.pgcarve` → 技能 `aidbm-pg-pgcarve`
