---
name: aidbm-platform-dual
description: "同一能力 Web + CLI 双入口：core.dual 注册表登记 CLI 命令 / Web 端点 / 同一个 handlers 函数，两侧共用 invoke。当用户需要需要确认某能力同时有 CLI 与 Web 入口；怀疑两端参数漂移时使用。AIDBM 单能力技能，配套 MCP 工具与 CLI 等价命令，输出可逐行比对的 CSV/JSON 证据。"
description_zh: "同一能力 Web + CLI 双入口：core.dual 注册表登记 CLI 命令 / Web 端点 / 同一个 handlers 函数，两侧共用 invoke。当用户需要需要确认某能力同时有 CLI 与 Web 入口；怀疑两端参数漂移时使用。AIDBM 单能力技能，配套 MCP 工具与 CLI 等价命令，输出可逐行比对的 CSV/JSON 证据。"
description_en: "AIDBM platform.dual capability on the platform engine. Use it when data must be recovered from a copy of the data files; it runs the same engine as the AIDBM CLI and Web console and emits row-comparable CSV."
version: 2.3.0
author: AIDBM
license: Proprietary
platforms: [linux, macos]
metadata:
  hermes:
    tags: [AIDBM, AIDBM, 平台, 运维, 取证, 灾难恢复]
    category: database-recovery
display_name: "AIDBM 平台 同一能力 Web + CLI 双入口：core.dual 注册表登记 CLI 命令 / Web 端点 / 同一个 handlers 函数，两侧共用 invoke"
display_name_en: "AIDBM Platform · platform.dual"
visibility: "public"
---

# AIDBM 平台 同一能力 Web + CLI 双入口：core.dual 注册表登记 CLI 命令 / Web 端点 / 同一个 handlers 函数，两侧共用 invoke

> 能力 `platform.dual`（平台）。实现范围见 `references/params.md` 的「能力说明」，不可逾越的边界见下文「失败与降级语义」。

| 属性 | 值 |
|------|----|
| 能力 ID | `platform.dual` |
| 引擎 | 平台 |
| 离线可用 | 是 |
| 需要日志 | 否 |
| MCP 工具 | — |
| CLI 命令 | `aidbm dual list | aidbm dual <id> FILE=... KEY=VALUE | aidbm admin audit|license|instances|jobs|parity | aidbm workflow FILE=... [PREVIEW=1] [MATCH=1] [FORMAT=json]` |

## 何时使用（When to Use）

- 需要确认某能力同时有 CLI 与 Web 入口
- 怀疑两端参数漂移

关键词：dual、双入口、parity、一致性

## 前置条件

- 目标必须是**取证副本**；写类能力先镜像，禁止直接对生产数据文件操作。
- 运行环境：Python 3.9+，或使用自包含单文件 `dist/aidbm`（目标机无需装 Python）。
- 离线能力：不依赖数据库实例、网络与日志。

## 调用方式

### 方式一：MCP 工具（推荐）

本能力为平台级入口，通过 CLI 或 Web 使用（MCP 侧由 `aidbm_capabilities` 自描述）。

### 方式二：CLI 等价命令

```bash
aidbm dual list | aidbm dual <id> FILE=... KEY=VALUE | aidbm admin audit|license|instances|jobs|parity | aidbm workflow FILE=... [PREVIEW=1] [MATCH=1] [FORMAT=json]
```

### 方式三：技能内置执行器

```bash
python scripts/aidbm_call.py platform.dual <位置参数> [KEY=VALUE ...]
```

## 参数

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `args` | object | 否 | 未固化参数以 KEY=VALUE 放入（键名不区分大小写） |

## 标准输出契约

```
CLI stdout / Web JSON 封装 (同一 handler 输出)
```

所有恢复类输出为 CSV，首行为稳定表头；行级结果保留 `_page` / `_state` 等取证列。机器可读字段与恢复台账（`manifest.json`）一致。

## 工作流

1. `aidbm dual list` 列出全部能力与两端入口。
2. `aidbm admin parity` 或 MCP 工具 `aidbm_parity` 做一致性自检。
3. `parameter_drift` 非空即说明某侧漏转发参数，先修再上架。

## 失败与降级语义（如实标注，不猜）

- 双入口自检只证明入口存在且参数一致，不证明结果正确；结果正确性靠 tests 与真机矩阵。
- 退出码：0 成功 / 1 IO / 2 参数 / 3 保护拒绝；非 0 时读 stderr，不要假设有数据产出。

## 安全与合规

- 先镜像后恢复；输出写到外部介质，不回写源盘。
- 写类能力必须显式确认（CLI `--yes --force`，MCP `confirm="1"`）。
- 每次成功恢复自动写 `manifest.json` / `ledger.jsonl`，可审计溯源。
- 恢复出的数据可能含个人信息，按客户数据合规要求处置。

## 相关能力

- `platform.mcp` → 技能 `aidbm-platform-mcp`
- `platform.recoveries` → 技能 `aidbm-platform-recoveries`
