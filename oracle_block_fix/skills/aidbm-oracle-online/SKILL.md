---
name: aidbm-oracle-online
description: "在线闪回。当用户需要数据库还在运行，只是数据被误删/误改；想用 Flashback Versions Query 立刻拿回删除行时使用。AIDBM 单能力技能，配套 MCP 工具与 CLI 等价命令，输出可逐行比对的 CSV/JSON 证据。"
description_zh: "在线闪回。当用户需要数据库还在运行，只是数据被误删/误改；想用 Flashback Versions Query 立刻拿回删除行时使用。AIDBM 单能力技能，配套 MCP 工具与 CLI 等价命令，输出可逐行比对的 CSV/JSON 证据。"
description_en: "AIDBM oracle.online capability on the oracle engine. Use it when data must be recovered from a copy of the data files; it runs the same engine as the AIDBM CLI and Web console and emits row-comparable CSV."
version: 2.3.0
author: AIDBM
license: Proprietary
platforms: [linux, macos]
metadata:
  hermes:
    tags: [AIDBM, Oracle, 数据恢复, Database Recovery, 取证, 灾难恢复]
    category: database-recovery
display_name: "AIDBM Oracle 在线闪回"
display_name_en: "AIDBM Oracle · oracle.online"
visibility: "public"
---

# AIDBM Oracle 在线闪回

> 能力 `oracle.online`（Oracle）。实现范围见 `references/params.md` 的「能力说明」，不可逾越的边界见下文「失败与降级语义」。

| 属性 | 值 |
|------|----|
| 能力 ID | `oracle.online` |
| 引擎 | Oracle |
| 离线可用 | 否（需在线实例） |
| 需要日志 | 否 |
| MCP 工具 | `aidbm_recovery_any` |
| CLI 命令 | `aidbm recover-any oracle://user:pwd@host:1521/svc --scenario delete --table t` |

## 何时使用（When to Use）

- 数据库还在运行，只是数据被误删/误改
- 想用 Flashback Versions Query 立刻拿回删除行
- 需要生成 undo SQL 交给 DBA 复核

关键词：oracle 闪回、recover-any、flashback、undo sql

## 前置条件

- 目标必须是**取证副本**；写类能力先镜像，禁止直接对生产数据文件操作。
- 运行环境：Python 3.9+，或使用自包含单文件 `dist/aidbm`（目标机无需装 Python）。
- 需要可连接的目标实例；连接串中的特殊字符需转义。

## 调用方式

### 方式一：MCP 工具（推荐）

工具名：`aidbm_recovery_any`

```json
{
  "name": "aidbm_recovery_any",
  "arguments": {
    "file": "oracle://system:pwd@10.0.0.1:1521/orcl",
    "scenario": "delete",
    "probe_only": true
  }
}
```

### 方式二：CLI 等价命令

```bash
aidbm recover-any oracle://user:pwd@host:1521/svc --scenario delete --table t
```

### 方式三：技能内置执行器

```bash
python scripts/aidbm_call.py oracle.online <位置参数> [KEY=VALUE ...]
```

## 参数

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `file` | string | 是 | 目标文件 / 数据目录 / 连接串（取证副本优先） |
| `scenario` | string | 否 | 故障场景 |
| `outdir` | string | 否 | 输出目录（默认 recovered） |
| `probe_only` | boolean | 否 | 只探测路径规划，不执行恢复 |
| `args` | object | 否 | 未固化参数以 KEY=VALUE 放入（键名不区分大小写） |
| `confirm` | string | 是 | 写类能力必须显式传 "1"，表示已知会改盘 |

## 标准输出契约

```
CSV + undo SQL
```

所有恢复类输出为 CSV，首行为稳定表头；行级结果保留 `_page` / `_state` 等取证列。机器可读字段与恢复台账（`manifest.json`）一致。

## 工作流

1. 确认实例在线且 UNDO 还在保留期内。
2. 用 `recover-any oracle://user:pwd@host:1521/svc --scenario delete` 自动选逻辑路径。
3. 先 `--probe-only` 看路径规划，再执行。
4. 把生成的 undo SQL 交给 DBA 在业务低峰复核执行。

## 失败与降级语义（如实标注，不猜）

- UNDO 被回收后如实返回 0 行，并回退物理路径（改用离线 unload）。
- 在线连接串含 `@` 的密码需要 URL 编码。
- 退出码：0 成功 / 1 IO / 2 参数 / 3 保护拒绝；非 0 时读 stderr，不要假设有数据产出。

## 安全与合规

- 先镜像后恢复；输出写到外部介质，不回写源盘。
- 写类能力必须显式确认（CLI `--yes --force`，MCP `confirm="1"`）。
- 每次成功恢复自动写 `manifest.json` / `ledger.jsonl`，可审计溯源。
- 恢复出的数据可能含个人信息，按客户数据合规要求处置。

## 相关能力

- `oracle.unload` → 技能 `aidbm-oracle-unload`
- `platform.recoveries` → 技能 `aidbm-platform-recoveries`
