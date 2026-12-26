---
name: aidbm-oracle-dicttables
description: "SYSTEM 字典离线自举：用户表清单。当用户需要不知道 .dbf 里有哪些用户表；需要确认库字符集时使用。AIDBM 单能力技能，配套 MCP 工具与 CLI 等价命令，输出可逐行比对的 CSV/JSON 证据。"
description_zh: "SYSTEM 字典离线自举：用户表清单。当用户需要不知道 .dbf 里有哪些用户表；需要确认库字符集时使用。AIDBM 单能力技能，配套 MCP 工具与 CLI 等价命令，输出可逐行比对的 CSV/JSON 证据。"
description_en: "AIDBM oracle.dicttables capability on the oracle engine. Use it when data must be recovered from a copy of the data files; it runs the same engine as the AIDBM CLI and Web console and emits row-comparable CSV."
version: 2.3.0
author: AIDBM
license: Proprietary
platforms: [linux, macos]
metadata:
  hermes:
    tags: [AIDBM, Oracle, 数据恢复, Database Recovery, 取证, 灾难恢复]
    category: database-recovery
display_name: "AIDBM Oracle SYSTEM 字典离线自举：用户表清单"
display_name_en: "AIDBM Oracle · oracle.dicttables"
visibility: "public"
---

# AIDBM Oracle SYSTEM 字典离线自举：用户表清单

> 能力 `oracle.dicttables`（Oracle）。实现范围见 `references/params.md` 的「能力说明」，不可逾越的边界见下文「失败与降级语义」。

| 属性 | 值 |
|------|----|
| 能力 ID | `oracle.dicttables` |
| 引擎 | Oracle |
| 离线可用 | 是 |
| 需要日志 | 否 |
| MCP 工具 | `aidbm_oracle_dict_tables` |
| CLI 命令 | `aidbm dict tables <system01.dbf> [ALL=1] [RECYCLEBIN=1]` |

## 何时使用（When to Use）

- 不知道 .dbf 里有哪些用户表
- 需要确认库字符集
- SYSTEM 表空间文件还在，想先重建表目录

关键词：oracle 字典自举、dict tables、system01.dbf

## 前置条件

- 目标必须是**取证副本**；写类能力先镜像，禁止直接对生产数据文件操作。
- 运行环境：Python 3.9+，或使用自包含单文件 `dist/aidbm`（目标机无需装 Python）。
- 离线能力：不依赖数据库实例、网络与日志。

## 调用方式

### 方式一：MCP 工具（推荐）

工具名：`aidbm_oracle_dict_tables`

```json
{
  "name": "aidbm_oracle_dict_tables",
  "arguments": {
    "file": "/evidence/system01.dbf"
  }
}
```

### 方式二：CLI 等价命令

```bash
aidbm dict tables <system01.dbf> [ALL=1] [RECYCLEBIN=1]
```

### 方式三：技能内置执行器

```bash
python scripts/aidbm_call.py oracle.dicttables <位置参数> [KEY=VALUE ...]
```

## 参数

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `file` | string | 是 | 目标文件 / 数据目录 / 连接串（取证副本优先） |
| `all` | boolean | 否 | 包含系统 Schema |
| `recyclebin` | boolean | 否 | 标记 BIN$ 回收站对象 |
| `args` | object | 否 | 未固化参数以 KEY=VALUE 放入（键名不区分大小写） |

## 标准输出契约

```
charset + owner.name obj#/dataobj#/rows/ts/file 清单
```

所有恢复类输出为 CSV，首行为稳定表头；行级结果保留 `_page` / `_state` 等取证列。机器可读字段与恢复台账（`manifest.json`）一致。

## 工作流

1. 对 `system01.dbf` 做只读副本。
2. 先跑本能力拿表清单（obj#/dataobj#/rows/ts/file）与库字符集。
3. 把拿到的 `dataobj#` 交给 `oracle.unload` 精确卸载，字符集直接复用。

## 失败与降级语义（如实标注，不猜）

- 字典块被覆盖或半写时清单会不完整，缺失项要回退 scantab/ALL=1。
- 退出码：0 成功 / 1 IO / 2 参数 / 3 保护拒绝；非 0 时读 stderr，不要假设有数据产出。

## 安全与合规

- 先镜像后恢复；输出写到外部介质，不回写源盘。
- 写类能力必须显式确认（CLI `--yes --force`，MCP `confirm="1"`）。
- 每次成功恢复自动写 `manifest.json` / `ledger.jsonl`，可审计溯源。
- 恢复出的数据可能含个人信息，按客户数据合规要求处置。

## 相关能力

- `oracle.unload` → 技能 `aidbm-oracle-unload`
- `oracle.ctlparse` → 技能 `aidbm-oracle-ctlparse`
