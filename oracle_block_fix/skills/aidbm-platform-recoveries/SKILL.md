---
name: aidbm-platform-recoveries
description: "恢复结果详细台账：CLI / Web / 后台任务每次成功恢复自动写 「run_dir」/manifest.json + manifest.txt 与 ledger.jsonl，逐笔登记源文件(path/size/mtime/head_md5)、每个输出文件(path/size/行数/md5)、引擎/动作/入口/库表/恢复行数/参数(敏感项打码)/耗时/任务ID/稳定记录ID。当用户需要需要审计某次恢复的来源文件与输出 md5；要证明恢复了多少行、参数是什么时使用。AIDBM 单能力技能，配套 MCP 工具与 CLI 等价命令，输出可逐行比对的 CSV/JSON 证据。"
description_zh: "恢复结果详细台账：CLI / Web / 后台任务每次成功恢复自动写 「run_dir」/manifest.json + manifest.txt 与 ledger.jsonl，逐笔登记源文件(path/size/mtime/head_md5)、每个输出文件(path/size/行数/md5)、引擎/动作/入口/库表/恢复行数/参数(敏感项打码)/耗时/任务ID/稳定记录ID。当用户需要需要审计某次恢复的来源文件与输出 md5；要证明恢复了多少行、参数是什么时使用。AIDBM 单能力技能，配套 MCP 工具与 CLI 等价命令，输出可逐行比对的 CSV/JSON 证据。"
description_en: "AIDBM platform.recoveries capability on the platform engine. Use it when data must be recovered from a copy of the data files; it runs the same engine as the AIDBM CLI and Web console and emits row-comparable CSV."
version: 2.3.0
author: AIDBM
license: Proprietary
platforms: [linux, macos]
metadata:
  hermes:
    tags: [AIDBM, AIDBM, 平台, 运维, 取证, 灾难恢复]
    category: database-recovery
display_name: "AIDBM 平台 恢复结果详细台账：CLI / Web / 后台任务每次成功恢复自动写 「run_dir」/manifest.json + manifest.txt 与 ledger.jsonl，逐笔登记源文件(path/size/mtime/head_md5)、每个输出文件(path/size/行数/md5)、引擎/动作/入口/库表/恢复行数/参数(敏感项打码)/耗时/任务ID/稳定记录ID"
display_name_en: "AIDBM Platform · platform.recoveries"
visibility: "public"
---

# AIDBM 平台 恢复结果详细台账：CLI / Web / 后台任务每次成功恢复自动写 「run_dir」/manifest.json + manifest.txt 与 ledger.jsonl，逐笔登记源文件(path/size/mtime/head_md5)、每个输出文件(path/size/行数/md5)、引擎/动作/入口/库表/恢复行数/参数(敏感项打码)/耗时/任务ID/稳定记录ID

> 能力 `platform.recoveries`（平台）。实现范围见 `references/params.md` 的「能力说明」，不可逾越的边界见下文「失败与降级语义」。

| 属性 | 值 |
|------|----|
| 能力 ID | `platform.recoveries` |
| 引擎 | 平台 |
| 离线可用 | 是 |
| 需要日志 | 否 |
| MCP 工具 | `aidbm_platform_recoveries` |
| CLI 命令 | `aidbm recoveries <位置参数> [KEY=VALUE ...]   # 完整语法见 references/params.md` |

## 何时使用（When to Use）

- 需要审计某次恢复的来源文件与输出 md5
- 要证明恢复了多少行、参数是什么

关键词：恢复台账、manifest、审计、recoveries

## 前置条件

- 目标必须是**取证副本**；写类能力先镜像，禁止直接对生产数据文件操作。
- 运行环境：Python 3.9+，或使用自包含单文件 `dist/aidbm`（目标机无需装 Python）。
- 离线能力：不依赖数据库实例、网络与日志。

## 调用方式

### 方式一：MCP 工具（推荐）

工具名：`aidbm_platform_recoveries`

```json
{
  "name": "aidbm_platform_recoveries",
  "arguments": {
    "format": "json",
    "limit": 50
  }
}
```

### 方式二：CLI 等价命令

```bash
aidbm recoveries <位置参数> [KEY=VALUE ...]   # 完整语法见 references/params.md
```

### 方式三：技能内置执行器

```bash
python scripts/aidbm_call.py platform.recoveries <位置参数> [KEY=VALUE ...]
```

## 参数

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `id` | string | 否 | 单笔恢复记录的稳定 ID |
| `engine` | string | 否 | 按引擎过滤 |
| `action` | string | 否 | 按动作过滤 |
| `status` | string | 否 | 按状态过滤 |
| `limit` | integer | 否 | 返回条数上限（默认 100） |
| `format` | string | 否 | 输出格式 |
| `backfill` | boolean | 否 | 回溯补录台账建立前的历史运行目录 |
| `args` | object | 否 | 未固化参数以 KEY=VALUE 放入（键名不区分大小写） |

## 标准输出契约

```
台账表(时间/id/状态/引擎/动作/行数/输出路径) + manifest.json / manifest.txt / ledger.jsonl
```

所有恢复类输出为 CSV，首行为稳定表头；行级结果保留 `_page` / `_state` 等取证列。机器可读字段与恢复台账（`manifest.json`）一致。

## 工作流

1. `aidbm recoveries` 看最近记录（时间/引擎/动作/行数/输出）。
2. `--id <ID>` 看单笔完整明细（源文件 head_md5、每个输出文件 md5）。
3. `--format json` 交审计系统；`--backfill` 补录历史目录。

## 失败与降级语义（如实标注，不猜）

- backfill 只登记仍然存在的文件，不编造源文件/参数/行数。
- 退出码：0 成功 / 1 IO / 2 参数 / 3 保护拒绝；非 0 时读 stderr，不要假设有数据产出。

## 安全与合规

- 先镜像后恢复；输出写到外部介质，不回写源盘。
- 写类能力必须显式确认（CLI `--yes --force`，MCP `confirm="1"`）。
- 每次成功恢复自动写 `manifest.json` / `ledger.jsonl`，可审计溯源。
- 恢复出的数据可能含个人信息，按客户数据合规要求处置。

## 相关能力

- `platform.dual` → 技能 `aidbm-platform-dual`
- `platform.web` → 技能 `aidbm-platform-web`
