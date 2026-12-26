---
name: aidbm-oracle-ctlparse
description: "控制文件离线解析：DBID/库名/数据文件/日志组/临时文件/表空间清单。当用户需要控制文件还在，想确认库名/DBID/数据文件清单；恢复前要盘点镜像目录里缺哪些数据文件时使用。AIDBM 单能力技能，配套 MCP 工具与 CLI 等价命令，输出可逐行比对的 CSV/JSON 证据。"
description_zh: "控制文件离线解析：DBID/库名/数据文件/日志组/临时文件/表空间清单。当用户需要控制文件还在，想确认库名/DBID/数据文件清单；恢复前要盘点镜像目录里缺哪些数据文件时使用。AIDBM 单能力技能，配套 MCP 工具与 CLI 等价命令，输出可逐行比对的 CSV/JSON 证据。"
description_en: "AIDBM oracle.ctlparse capability on the oracle engine. Use it when data must be recovered from a copy of the data files; it runs the same engine as the AIDBM CLI and Web console and emits row-comparable CSV."
version: 2.3.0
author: AIDBM
license: Proprietary
platforms: [linux, macos]
metadata:
  hermes:
    tags: [AIDBM, Oracle, 数据恢复, Database Recovery, 取证, 灾难恢复]
    category: database-recovery
display_name: "AIDBM Oracle 控制文件离线解析：DBID/库名/数据文件/日志组/临时文件/表空间清单"
display_name_en: "AIDBM Oracle · oracle.ctlparse"
visibility: "public"
---

# AIDBM Oracle 控制文件离线解析：DBID/库名/数据文件/日志组/临时文件/表空间清单

> 能力 `oracle.ctlparse`（Oracle）。实现范围见 `references/params.md` 的「能力说明」，不可逾越的边界见下文「失败与降级语义」。

| 属性 | 值 |
|------|----|
| 能力 ID | `oracle.ctlparse` |
| 引擎 | Oracle |
| 离线可用 | 是 |
| 需要日志 | 否 |
| MCP 工具 | `aidbm_oracle_ctl_parse` |
| CLI 命令 | `aidbm ctl parse <control01.ctl> [DIR=<镜像目录>] | aidbm info <镜像目录>` |

## 何时使用（When to Use）

- 控制文件还在，想确认库名/DBID/数据文件清单
- 恢复前要盘点镜像目录里缺哪些数据文件

关键词：control file、ctl parse、控制文件解析

## 前置条件

- 目标必须是**取证副本**；写类能力先镜像，禁止直接对生产数据文件操作。
- 运行环境：Python 3.9+，或使用自包含单文件 `dist/aidbm`（目标机无需装 Python）。
- 离线能力：不依赖数据库实例、网络与日志。

## 调用方式

### 方式一：MCP 工具（推荐）

工具名：`aidbm_oracle_ctl_parse`

```json
{
  "name": "aidbm_oracle_ctl_parse",
  "arguments": {
    "file": "/evidence/control01.ctl",
    "dir": "/evidence"
  }
}
```

### 方式二：CLI 等价命令

```bash
aidbm ctl parse <control01.ctl> [DIR=<镜像目录>] | aidbm info <镜像目录>
```

### 方式三：技能内置执行器

```bash
python scripts/aidbm_call.py oracle.ctlparse <位置参数> [KEY=VALUE ...]
```

## 参数

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `file` | string | 是 | 目标文件 / 数据目录 / 连接串（取证副本优先） |
| `dir` | string | 否 | 镜像目录，用于与磁盘实存文件对照 MISSING/EXTRA |
| `args` | object | 否 | 未固化参数以 KEY=VALUE 放入（键名不区分大小写） |

## 标准输出契约

```
dbid/dbname + #file 路径清单 + ts# 表空间清单 + 缺失/多余对照
```

所有恢复类输出为 CSV，首行为稳定表头；行级结果保留 `_page` / `_state` 等取证列。机器可读字段与恢复台账（`manifest.json`）一致。

## 工作流

1. 解析控制文件拿 DBID/库名/文件清单/表空间。
2. 用 `DIR=<镜像目录>` 与磁盘实存对照，输出 MISSING/EXTRA。
3. 对目录里混合文件先用 `aidbm info <目录>` 按文件头识别业务 .dbf。

## 失败与降级语义（如实标注，不猜）

- 工具不重建控制文件，只做只读解析与对照。
- 退出码：0 成功 / 1 IO / 2 参数 / 3 保护拒绝；非 0 时读 stderr，不要假设有数据产出。

## 安全与合规

- 先镜像后恢复；输出写到外部介质，不回写源盘。
- 写类能力必须显式确认（CLI `--yes --force`，MCP `confirm="1"`）。
- 每次成功恢复自动写 `manifest.json` / `ledger.jsonl`，可审计溯源。
- 恢复出的数据可能含个人信息，按客户数据合规要求处置。

## 相关能力

- `oracle.dicttables` → 技能 `aidbm-oracle-dicttables`
