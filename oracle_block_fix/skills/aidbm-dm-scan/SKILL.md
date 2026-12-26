---
name: aidbm-dm-scan
description: "MAIN.DBF 页扫描。当用户需要达梦 DM8 数据文件诊断；想知道 MAIN.DBF 有多少活行/删除行时使用。AIDBM 单能力技能，配套 MCP 工具与 CLI 等价命令，输出可逐行比对的 CSV/JSON 证据。"
description_zh: "MAIN.DBF 页扫描。当用户需要达梦 DM8 数据文件诊断；想知道 MAIN.DBF 有多少活行/删除行时使用。AIDBM 单能力技能，配套 MCP 工具与 CLI 等价命令，输出可逐行比对的 CSV/JSON 证据。"
description_en: "AIDBM dm.scan capability on the dm engine. Use it when data must be recovered from a copy of the data files; it runs the same engine as the AIDBM CLI and Web console and emits row-comparable CSV."
version: 2.3.0
author: AIDBM
license: Proprietary
platforms: [linux, macos]
metadata:
  hermes:
    tags: [AIDBM, 达梦, DM8, 数据恢复, 取证, 灾难恢复]
    category: database-recovery
display_name: "AIDBM 达梦 DM MAIN.DBF 页扫描"
display_name_en: "AIDBM Dm · dm.scan"
visibility: "public"
---

# AIDBM 达梦 DM MAIN.DBF 页扫描

> 能力 `dm.scan`（达梦 DM）。实现范围见 `references/params.md` 的「能力说明」，不可逾越的边界见下文「失败与降级语义」。

| 属性 | 值 |
|------|----|
| 能力 ID | `dm.scan` |
| 引擎 | 达梦 DM |
| 离线可用 | 是 |
| 需要日志 | 否 |
| MCP 工具 | `aidbm_dm_scan` |
| CLI 命令 | `aidbm dmscan <MAIN.DBF> | aidbm dmtables <SYSTEM.DBF>` |

## 何时使用（When to Use）

- 达梦 DM8 数据文件诊断
- 想知道 MAIN.DBF 有多少活行/删除行
- 需要浏览离线 SYSTEM.DBF 字典表目录

关键词：达梦、dm8、dmscan、dmtables

## 前置条件

- 目标必须是**取证副本**；写类能力先镜像，禁止直接对生产数据文件操作。
- 运行环境：Python 3.9+，或使用自包含单文件 `dist/aidbm`（目标机无需装 Python）。
- 离线能力：不依赖数据库实例、网络与日志。

## 调用方式

### 方式一：MCP 工具（推荐）

工具名：`aidbm_dm_scan`

```json
{
  "name": "aidbm_dm_scan",
  "arguments": {
    "file": "/evidence/MAIN.DBF"
  }
}
```

### 方式二：CLI 等价命令

```bash
aidbm dmscan <MAIN.DBF> | aidbm dmtables <SYSTEM.DBF>
```

### 方式三：技能内置执行器

```bash
python scripts/aidbm_call.py dm.scan <位置参数> [KEY=VALUE ...]
```

## 参数

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `file` | string | 是 | 目标文件 / 数据目录 / 连接串（取证副本优先） |
| `args` | object | 否 | 未固化参数以 KEY=VALUE 放入（键名不区分大小写） |

## 标准输出契约

```
rows/live/deleted 统计；字典表名/列名/置信度清单
```

所有恢复类输出为 CSV，首行为稳定表头；行级结果保留 `_page` / `_state` 等取证列。机器可读字段与恢复台账（`manifest.json`）一致。

## 工作流

1. 复制 MAIN.DBF / SYSTEM.DBF（停服刷盘后拷贝）。
2. `dmscan` 做页扫描统计，确认页大小与行区布局。
3. `dmtables` 浏览字典表目录，拿到列布局后再 `dmrecover`。

## 失败与降级语义（如实标注，不猜）

- 字典是字节启发式重建，`SUSPECT` 布局须人工复核。
- 退出码：0 成功 / 1 IO / 2 参数 / 3 保护拒绝；非 0 时读 stderr，不要假设有数据产出。

## 安全与合规

- 先镜像后恢复；输出写到外部介质，不回写源盘。
- 写类能力必须显式确认（CLI `--yes --force`，MCP `confirm="1"`）。
- 每次成功恢复自动写 `manifest.json` / `ledger.jsonl`，可审计溯源。
- 恢复出的数据可能含个人信息，按客户数据合规要求处置。

## 相关能力

- `dm.recover` → 技能 `aidbm-dm-recover`
