---
name: aidbm-kingbase-auto
description: "金仓 V9 自动适配。当用户需要金仓 KingBase V9 数据文件恢复；KES WAL 挖掘时使用。AIDBM 单能力技能，配套 MCP 工具与 CLI 等价命令，输出可逐行比对的 CSV/JSON 证据。"
description_zh: "金仓 V9 自动适配。当用户需要金仓 KingBase V9 数据文件恢复；KES WAL 挖掘时使用。AIDBM 单能力技能，配套 MCP 工具与 CLI 等价命令，输出可逐行比对的 CSV/JSON 证据。"
description_en: "AIDBM kingbase.auto capability on the kingbase engine. Use it when data must be recovered from a copy of the data files; it runs the same engine as the AIDBM CLI and Web console and emits row-comparable CSV."
version: 2.3.0
author: AIDBM
license: Proprietary
platforms: [linux, macos]
metadata:
  hermes:
    tags: [AIDBM, KingBase, 金仓, 数据恢复, 取证, 灾难恢复]
    category: database-recovery
display_name: "AIDBM 金仓 KingBase 金仓 V9 自动适配"
display_name_en: "AIDBM Kingbase · kingbase.auto"
visibility: "public"
---

# AIDBM 金仓 KingBase 金仓 V9 自动适配

> 能力 `kingbase.auto`（金仓 KingBase）。实现范围见 `references/params.md` 的「能力说明」，不可逾越的边界见下文「失败与降级语义」。

| 属性 | 值 |
|------|----|
| 能力 ID | `kingbase.auto` |
| 引擎 | 金仓 KingBase |
| 离线可用 | 是 |
| 需要日志 | 是 |
| MCP 工具 | `aidbm_kb_recover` |
| CLI 命令 | `aidbm 同 pg.pgwal / pg.pgrecover（自动识别 KES）` |

## 何时使用（When to Use）

- 金仓 KingBase V9 数据文件恢复
- KES WAL 挖掘
- 需要识别 KES 专属类型（int16 等）

关键词：金仓、kingbase、kes、人大金仓 恢复

## 前置条件

- 目标必须是**取证副本**；写类能力先镜像，禁止直接对生产数据文件操作。
- 运行环境：Python 3.9+，或使用自包含单文件 `dist/aidbm`（目标机无需装 Python）。
- 离线能力：不依赖数据库实例、网络与日志。
- 需要对应日志（binlog / WAL / redo）且未被回收。

## 调用方式

### 方式一：MCP 工具（推荐）

工具名：`aidbm_kb_recover`

```json
{
  "name": "aidbm_kb_recover",
  "arguments": {
    "file": "/evidence/kesdata/base/12896/122980",
    "pgdata": "/evidence/kesdata"
  }
}
```

### 方式二：CLI 等价命令

```bash
aidbm 同 pg.pgwal / pg.pgrecover（自动识别 KES）
```

### 方式三：技能内置执行器

```bash
python scripts/aidbm_call.py kingbase.auto <位置参数> [KEY=VALUE ...]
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
同 pg
```

所有恢复类输出为 CSV，首行为稳定表头；行级结果保留 `_page` / `_state` 等取证列。机器可读字段与恢复台账（`manifest.json`）一致。

## 工作流

1. 先 `kbdiagnose` 确认版本与是否 TDE 加密。
2. 命令与 PG 一致（`pgrecover`/`pgwal` 会自动识别 KES）。
3. KES 专属类型按真机 pg_type oid 归一化后再比对真值。

## 失败与降级语义（如实标注，不猜）

- SM4 整库 TDE 实例物理恢复不可行，工具明确拒绝而非产出猜测行。
- V6–V8 未实测，其余构建需自行验证。
- 退出码：0 成功 / 1 IO / 2 参数 / 3 保护拒绝；非 0 时读 stderr，不要假设有数据产出。

## 安全与合规

- 先镜像后恢复；输出写到外部介质，不回写源盘。
- 写类能力必须显式确认（CLI `--yes --force`，MCP `confirm="1"`）。
- 每次成功恢复自动写 `manifest.json` / `ledger.jsonl`，可审计溯源。
- 恢复出的数据可能含个人信息，按客户数据合规要求处置。

## 相关能力

- `pg.pgrecover` → 技能 `aidbm-pg-pgrecover`
- `pg.pgwal` → 技能 `aidbm-pg-pgwal`
