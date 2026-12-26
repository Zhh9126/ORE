---
name: aidbm-dm-recover
description: "行级恢复。当用户需要达梦误删行找回；需要按字典联表恢复 DM 表时使用。AIDBM 单能力技能，配套 MCP 工具与 CLI 等价命令，输出可逐行比对的 CSV/JSON 证据。"
description_zh: "行级恢复。当用户需要达梦误删行找回；需要按字典联表恢复 DM 表时使用。AIDBM 单能力技能，配套 MCP 工具与 CLI 等价命令，输出可逐行比对的 CSV/JSON 证据。"
description_en: "AIDBM dm.recover capability on the dm engine. Use it when data must be recovered from a copy of the data files; it runs the same engine as the AIDBM CLI and Web console and emits row-comparable CSV."
version: 2.3.0
author: AIDBM
license: Proprietary
platforms: [linux, macos]
metadata:
  hermes:
    tags: [AIDBM, 达梦, DM8, 数据恢复, 取证, 灾难恢复]
    category: database-recovery
display_name: "AIDBM 达梦 DM 行级恢复"
display_name_en: "AIDBM Dm · dm.recover"
visibility: "public"
---

# AIDBM 达梦 DM 行级恢复

> 能力 `dm.recover`（达梦 DM）。实现范围见 `references/params.md` 的「能力说明」，不可逾越的边界见下文「失败与降级语义」。

| 属性 | 值 |
|------|----|
| 能力 ID | `dm.recover` |
| 引擎 | 达梦 DM |
| 离线可用 | 是 |
| 需要日志 | 否 |
| MCP 工具 | `aidbm_dm_recover` |
| CLI 命令 | `aidbm dmrecover <MAIN.DBF> [COLS=... | DICT=<SYSTEM.DBF> TABLE=<TAB> | DICT=<SYSTEM.DBF> AUTO=1] [LAYOUT=real|dmdul] [CHARSET=gbk]（默认 gbk，real 与 dmdul 两条解码路径共用同一 charset）` |

## 何时使用（When to Use）

- 达梦误删行找回
- 需要按字典联表恢复 DM 表
- 只有 MAIN.DBF 没有实例

关键词：达梦恢复、dmrecover、dm8 误删

## 前置条件

- 目标必须是**取证副本**；写类能力先镜像，禁止直接对生产数据文件操作。
- 运行环境：Python 3.9+，或使用自包含单文件 `dist/aidbm`（目标机无需装 Python）。
- 离线能力：不依赖数据库实例、网络与日志。

## 调用方式

### 方式一：MCP 工具（推荐）

工具名：`aidbm_dm_recover`

```json
{
  "name": "aidbm_dm_recover",
  "arguments": {
    "file": "/evidence/MAIN.DBF",
    "dict": "/evidence/SYSTEM.DBF",
    "auto": true,
    "charset": "gbk"
  }
}
```

### 方式二：CLI 等价命令

```bash
aidbm dmrecover <MAIN.DBF> [COLS=... | DICT=<SYSTEM.DBF> TABLE=<TAB> | DICT=<SYSTEM.DBF> AUTO=1] [LAYOUT=real|dmdul] [CHARSET=gbk]（默认 gbk，real 与 dmdul 两条解码路径共用同一 charset）
```

### 方式三：技能内置执行器

```bash
python scripts/aidbm_call.py dm.recover <位置参数> [KEY=VALUE ...]
```

## 参数

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `file` | string | 是 | 目标文件 / 数据目录 / 连接串（取证副本优先） |
| `cols` | string | 否 | 手写列定义 |
| `dict_file` | string | 否 | 离线 SYSTEM.DBF 字典路径 |
| `table` | string | 否 | 字典中的表名 |
| `auto` | boolean | 否 | 按段自动归属表并输出置信度 |
| `layout` | string | 否 | 解码布局 |
| `charset` | string | 否 | 库编码（默认 gbk） |
| `out` | string | 否 | 输出目录 |
| `format` | string | 否 | 输出格式 |
| `args` | object | 否 | 未固化参数以 KEY=VALUE 放入（键名不区分大小写） |

## 标准输出契约

```
CSV 按 seg 分文件（AUTO=1 按字典表名分文件 + 置信度）
```

所有恢复类输出为 CSV，首行为稳定表头；行级结果保留 `_page` / `_state` 等取证列。机器可读字段与恢复台账（`manifest.json`）一致。

## 工作流

1. 先 `dm.scan` 确认页大小与段布局。
2. 有字典用 `DICT=SYSTEM.DBF TABLE=`；没有用 `AUTO=1` 自动归属；或手写 `COLS=`。
3. `CHARSET=gbk`（默认）与 `LAYOUT=real|dmdul` 两条解码路径保持一致。

## 失败与降级语义（如实标注，不猜）

- AUTO=1 的置信度只衡量列布局拟合度，不代表表名归属正确。
- 被删行的 id 可能被 undo 指针覆盖，属页内物理事实。
- 退出码：0 成功 / 1 IO / 2 参数 / 3 保护拒绝；非 0 时读 stderr，不要假设有数据产出。

## 安全与合规

- 先镜像后恢复；输出写到外部介质，不回写源盘。
- 写类能力必须显式确认（CLI `--yes --force`，MCP `confirm="1"`）。
- 每次成功恢复自动写 `manifest.json` / `ledger.jsonl`，可审计溯源。
- 恢复出的数据可能含个人信息，按客户数据合规要求处置。

## 相关能力

- `dm.scan` → 技能 `aidbm-dm-scan`
- `platform.recoveries` → 技能 `aidbm-platform-recoveries`
