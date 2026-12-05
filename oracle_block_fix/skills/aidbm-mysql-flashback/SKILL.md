---
name: aidbm-mysql-flashback
description: "binlog 闪回。当用户需要误删/误改行，binlog 还在；需要生成回滚 SQL 立刻恢复时使用。AIDBM 单能力技能，配套 MCP 工具与 CLI 等价命令，输出可逐行比对的 CSV/JSON 证据。"
description_zh: "binlog 闪回。当用户需要误删/误改行，binlog 还在；需要生成回滚 SQL 立刻恢复时使用。AIDBM 单能力技能，配套 MCP 工具与 CLI 等价命令，输出可逐行比对的 CSV/JSON 证据。"
description_en: "AIDBM mysql.flashback capability on the mysql engine. Use it when data must be recovered from a copy of the data files; it runs the same engine as the AIDBM CLI and Web console and emits row-comparable CSV."
version: 2.3.0
author: AIDBM
license: Proprietary
platforms: [linux, macos]
metadata:
  hermes:
    tags: [AIDBM, MySQL, InnoDB, 数据恢复, 取证, 灾难恢复]
    category: database-recovery
display_name: "AIDBM MySQL/InnoDB binlog 闪回"
display_name_en: "AIDBM Mysql · mysql.flashback"
visibility: "public"
---

# AIDBM MySQL/InnoDB binlog 闪回

> 能力 `mysql.flashback`（MySQL/InnoDB）。实现范围见 `references/params.md` 的「能力说明」，不可逾越的边界见下文「失败与降级语义」。

| 属性 | 值 |
|------|----|
| 能力 ID | `mysql.flashback` |
| 引擎 | MySQL/InnoDB |
| 离线可用 | 否（需在线实例） |
| 需要日志 | 是 |
| MCP 工具 | `aidbm_mysql_flash` |
| CLI 命令 | `aidbm myflash --binlog <binlog> --table t` |

## 何时使用（When to Use）

- 误删/误改行，binlog 还在
- 需要生成回滚 SQL 立刻恢复

关键词：mysql binlog、闪回、myflash、回滚 sql

## 前置条件

- 目标必须是**取证副本**；写类能力先镜像，禁止直接对生产数据文件操作。
- 运行环境：Python 3.9+，或使用自包含单文件 `dist/aidbm`（目标机无需装 Python）。
- 需要可连接的目标实例；连接串中的特殊字符需转义。
- 需要对应日志（binlog / WAL / redo）且未被回收。

## 调用方式

### 方式一：MCP 工具（推荐）

工具名：`aidbm_mysql_flash`

```json
{
  "name": "aidbm_mysql_flash",
  "arguments": {
    "file": "/evidence/mysql-bin.000029",
    "table": "t1",
    "format": "sql"
  }
}
```

### 方式二：CLI 等价命令

```bash
aidbm myflash --binlog <binlog> --table t
```

### 方式三：技能内置执行器

```bash
python scripts/aidbm_call.py mysql.flashback <位置参数> [KEY=VALUE ...]
```

## 参数

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `file` | string | 是 | 目标文件 / 数据目录 / 连接串（取证副本优先） |
| `table` | string | 否 | 目标表名 |
| `schema` | string | 否 | 库名 |
| `cols` | string | 否 | 手写列定义 |
| `out` | string | 否 | undo SQL 输出文件 |
| `pos` | integer | 否 | 起始 binlog 位点 |
| `end` | integer | 否 | 结束位点 |
| `mode` | string | 否 | 闪回模式 |
| `charset` | string | 否 | 字符集覆盖 |
| `args` | object | 否 | 未固化参数以 KEY=VALUE 放入（键名不区分大小写） |

## 标准输出契约

```
undo SQL
```

所有恢复类输出为 CSV，首行为稳定表头；行级结果保留 `_page` / `_state` 等取证列。机器可读字段与恢复台账（`manifest.json`）一致。

## 工作流

1. 确认 binlog_format=ROW 且目标时间段日志完整。
2. 解析 binlog 生成 DELETE→INSERT 回滚语句。
3. 先在影子库演练回滚 SQL，再在主库执行。

## 失败与降级语义（如实标注，不猜）

- binlog 被清理或为 STATEMENT 格式时无法精确回滚。
- 闪回不校验外键/触发器副作用，回灌前须复核。
- 退出码：0 成功 / 1 IO / 2 参数 / 3 保护拒绝；非 0 时读 stderr，不要假设有数据产出。

## 安全与合规

- 先镜像后恢复；输出写到外部介质，不回写源盘。
- 写类能力必须显式确认（CLI `--yes --force`，MCP `confirm="1"`）。
- 每次成功恢复自动写 `manifest.json` / `ledger.jsonl`，可审计溯源。
- 恢复出的数据可能含个人信息，按客户数据合规要求处置。

## 相关能力

- `mysql.myscan` → 技能 `aidbm-mysql-myscan`
