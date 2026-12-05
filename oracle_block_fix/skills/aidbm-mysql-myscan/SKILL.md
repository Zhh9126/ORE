---
name: aidbm-mysql-myscan
description: ".ibd 离线扫描。当用户需要MySQL 表被 drop，只剩 .ibd 文件；需要从 .ibd 抽回误删行时使用。AIDBM 单能力技能，配套 MCP 工具与 CLI 等价命令，输出可逐行比对的 CSV/JSON 证据。"
description_zh: ".ibd 离线扫描。当用户需要MySQL 表被 drop，只剩 .ibd 文件；需要从 .ibd 抽回误删行时使用。AIDBM 单能力技能，配套 MCP 工具与 CLI 等价命令，输出可逐行比对的 CSV/JSON 证据。"
description_en: "AIDBM mysql.myscan capability on the mysql engine. Use it when data must be recovered from a copy of the data files; it runs the same engine as the AIDBM CLI and Web console and emits row-comparable CSV."
version: 2.3.0
author: AIDBM
license: Proprietary
platforms: [linux, macos]
metadata:
  hermes:
    tags: [AIDBM, MySQL, InnoDB, 数据恢复, 取证, 灾难恢复]
    category: database-recovery
display_name: "AIDBM MySQL/InnoDB .ibd 离线扫描"
display_name_en: "AIDBM Mysql · mysql.myscan"
visibility: "public"
---

# AIDBM MySQL/InnoDB .ibd 离线扫描

> 能力 `mysql.myscan`（MySQL/InnoDB）。实现范围见 `references/params.md` 的「能力说明」，不可逾越的边界见下文「失败与降级语义」。

| 属性 | 值 |
|------|----|
| 能力 ID | `mysql.myscan` |
| 引擎 | MySQL/InnoDB |
| 离线可用 | 是 |
| 需要日志 | 否 |
| MCP 工具 | `aidbm_mysql_scan` |
| CLI 命令 | `aidbm myscan <t.ibd> [DICT=1 | COLS=... | RAW=1] [ALL=1]` |

## 何时使用（When to Use）

- MySQL 表被 drop，只剩 .ibd 文件
- 需要从 .ibd 抽回误删行
- 8.4 没有内嵌 SDI，需要原始记录取证

关键词：mysql ibd 恢复、myscan、innodb 删除恢复

## 前置条件

- 目标必须是**取证副本**；写类能力先镜像，禁止直接对生产数据文件操作。
- 运行环境：Python 3.9+，或使用自包含单文件 `dist/aidbm`（目标机无需装 Python）。
- 离线能力：不依赖数据库实例、网络与日志。

## 调用方式

### 方式一：MCP 工具（推荐）

工具名：`aidbm_mysql_scan`

```json
{
  "name": "aidbm_mysql_scan",
  "arguments": {
    "file": "/evidence/t1.ibd",
    "dict": true,
    "all": true
  }
}
```

### 方式二：CLI 等价命令

```bash
aidbm myscan <t.ibd> [DICT=1 | COLS=... | RAW=1] [ALL=1]
```

### 方式三：技能内置执行器

```bash
python scripts/aidbm_call.py mysql.myscan <位置参数> [KEY=VALUE ...]
```

## 参数

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `file` | string | 是 | 目标文件 / 数据目录 / 连接串（取证副本优先） |
| `dict` | boolean | 否 | 从内嵌 SDI 读列定义（免手写 cols） |
| `cols` | string | 否 | 手写列定义，如 id:int4,name:varchar |
| `raw` | boolean | 否 | 无 SDI/无 cols 时输出原始记录字节取证 |
| `all` | boolean | 否 | 扫描全部页 |
| `out` | string | 否 | 输出 CSV 路径 |
| `pk` | integer | 否 | 主键列序号（默认 1） |
| `pagesize` | integer | 否 | 页大小（0=按 SDI/默认 16384） |
| `limit` | integer | 否 | 最多输出行数 |
| `uniq` | boolean | 否 | 按主键去重 |
| `args` | object | 否 | 未固化参数以 KEY=VALUE 放入（键名不区分大小写） |

## 标准输出契约

```
CSV: id,cols...,_page,_deleted（RAW=1: _page,_origin,_heap_no,_deleted,_format,_length,_text,_hex）
```

所有恢复类输出为 CSV，首行为稳定表头；行级结果保留 `_page` / `_state` 等取证列。机器可读字段与恢复台账（`manifest.json`）一致。

## 工作流

1. 停写并复制 .ibd（及其 .cfg/表结构）到取证目录。
2. 有 SDI 用 `DICT=1`；没有就 `COLS=`；两者都没有用 `RAW=1` 取证。
3. 输出 CSV 后按主键与业务真值比对，再决定是否回灌。

## 失败与降级语义（如实标注，不猜）

- MySQL 8.4+ 的 .ibd 不再内嵌 SDI（官方 ibd2sdi 同样失败），必须给 COLS 或 DDL。
- 未 FLUSH/checkpoint 的脏拷贝可能扫出 0 行（数据还在 buffer pool）。
- RAW=1 输出原始字节，不可直接导入。
- 退出码：0 成功 / 1 IO / 2 参数 / 3 保护拒绝；非 0 时读 stderr，不要假设有数据产出。

## 安全与合规

- 先镜像后恢复；输出写到外部介质，不回写源盘。
- 写类能力必须显式确认（CLI `--yes --force`，MCP `confirm="1"`）。
- 每次成功恢复自动写 `manifest.json` / `ledger.jsonl`，可审计溯源。
- 恢复出的数据可能含个人信息，按客户数据合规要求处置。

## 相关能力

- `mysql.flashback` → 技能 `aidbm-mysql-flashback`
- `fs.carve` → 技能 `aidbm-fs-carve`
