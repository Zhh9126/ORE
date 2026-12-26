---
name: aidbm-oracle-unload
description: "数据文件级表卸载。当用户需要表数据被误删，需要按行找回；数据库没有备份，只剩 .dbf 数据文件时使用。AIDBM 单能力技能，配套 MCP 工具与 CLI 等价命令，输出可逐行比对的 CSV/JSON 证据。"
description_zh: "数据文件级表卸载。当用户需要表数据被误删，需要按行找回；数据库没有备份，只剩 .dbf 数据文件时使用。AIDBM 单能力技能，配套 MCP 工具与 CLI 等价命令，输出可逐行比对的 CSV/JSON 证据。"
description_en: "AIDBM oracle.unload capability on the oracle engine. Use it when data must be recovered from a copy of the data files; it runs the same engine as the AIDBM CLI and Web console and emits row-comparable CSV."
version: 2.3.0
author: AIDBM
license: Proprietary
platforms: [linux, macos]
metadata:
  hermes:
    tags: [AIDBM, Oracle, 数据恢复, Database Recovery, 取证, 灾难恢复]
    category: database-recovery
display_name: "AIDBM Oracle 数据文件级表卸载"
display_name_en: "AIDBM Oracle · oracle.unload"
visibility: "public"
---

# AIDBM Oracle 数据文件级表卸载

> 能力 `oracle.unload`（Oracle）。实现范围见 `references/params.md` 的「能力说明」，不可逾越的边界见下文「失败与降级语义」。

| 属性 | 值 |
|------|----|
| 能力 ID | `oracle.unload` |
| 引擎 | Oracle |
| 离线可用 | 是 |
| 需要日志 | 否 |
| MCP 工具 | `aidbm_oracle_unload_table` |
| CLI 命令 | `aidbm unload table <位置参数> [KEY=VALUE ...]   # 完整语法见 references/params.md` |

## 何时使用（When to Use）

- 表数据被误删，需要按行找回
- 数据库没有备份，只剩 .dbf 数据文件
- SYSTEM 字典丢失或损坏，仍要解出业务表
- 需要从 11g/19c 数据文件导出 CSV 比对真值

关键词：oracle 误删恢复、unload table、dbf 行卸载、无备份恢复

## 前置条件

- 目标必须是**取证副本**；写类能力先镜像，禁止直接对生产数据文件操作。
- 运行环境：Python 3.9+，或使用自包含单文件 `dist/aidbm`（目标机无需装 Python）。
- 离线能力：不依赖数据库实例、网络与日志。

## 调用方式

### 方式一：MCP 工具（推荐）

工具名：`aidbm_oracle_unload_table`

```json
{
  "name": "aidbm_oracle_unload_table",
  "arguments": {
    "file": "/evidence/users01.dbf",
    "obj": "63385",
    "ddl": "t.sql",
    "charset": "ZHS16GBK",
    "preview": true
  }
}
```

### 方式二：CLI 等价命令

```bash
aidbm unload table <位置参数> [KEY=VALUE ...]   # 完整语法见 references/params.md
```

### 方式三：技能内置执行器

```bash
python scripts/aidbm_call.py oracle.unload <位置参数> [KEY=VALUE ...]
```

## 参数

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `file` | string | 是 | 目标文件 / 数据目录 / 连接串（取证副本优先） |
| `obj` | string | 否 | dataobj# / OBJECT_ID，按段精确定位（优先） |
| `name` | string | 否 | 表名，需配合 system 提供离线字典 |
| `system` | string | 否 | SYSTEM 表空间数据文件路径（离线字典源） |
| `all` | boolean | 否 | 无字典全块扫描，输出标注 _OBJD |
| `ddl` | string | 否 | CREATE TABLE DDL 文件路径，还原列名与类型 |
| `cols` | string | 否 | 手写列名，逗号分隔 |
| `types` | string | 否 | 手写类型码，逗号分隔 |
| `charset` | string | 否 | 强制数据库字符集，如 ZHS16GBK / AL32UTF8 |
| `ncharset` | string | 否 | NCHAR/NVARCHAR2 国家字符集，如 AL16UTF16 |
| `blobmax` | integer | 否 | BLOB 截断长度（字节） |
| `segments` | boolean | 否 | 按 dataobj# 分段登记 segments.csv/samples.csv |
| `scn` | string | 否 | 块头 SCN 区间过滤，形如 min-max |
| `deleted` | boolean | 否 | 包含已删除行（默认 true） |
| `output` | string | 否 | 输出目录或文件 |
| `format` | string | 否 | 证据导出格式 |
| `preview` | boolean | 否 | 只预览不写盘（默认最多 20 行） |
| `previewlimit` | integer | 否 | 预览行数上限 |
| `infer` | boolean | 否 | 无 DDL 时按原始列字节推断布局并给置信度 |
| `match` | boolean | 否 | 按列数/类型形状建议段归属（启发式，不证明归属） |
| `args` | object | 否 | 未固化参数以 KEY=VALUE 放入（键名不区分大小写） |

## 标准输出契约

```
CSV: ROWID,cols... [,_OBJD] + .segments.csv/.samples.csv（SEGMENTS=1）
```

所有恢复类输出为 CSV，首行为稳定表头；行级结果保留 `_page` / `_state` 等取证列。机器可读字段与恢复台账（`manifest.json`）一致。

## 工作流

1. 先对目标 .dbf 做只读镜像（`fs.image`），后续只操作副本。
2. 定位段：有字典用 `NAME=`+`SYSTEM=`，无字典用 `OBJ=<dataobj#>`，完全不知道就用 `ALL=1` 全块扫描并读 `_OBJD`。
3. 给列布局：优先 `DDL=<建表语句>`，其次 `COLS=`/`TYPES=`；连 DDL 都没有时用 `INFER=1` 按原始字节推断并接受置信度。
4. 字符集：`CHARSET=ZHS16GBK|AL32UTF8`；NCHAR/NVARCHAR2 还要 `NCHARSET=AL16UTF16`。
5. 先 `PREVIEW=1` 看样本，确认列对得上再用 `OUTPUT=` 落盘；`SEGMENTS=1` 可一次登记全部段做候选盘点。

## 失败与降级语义（如实标注，不猜）

- DDL 不是最终版时列数不一致只告警并补空，工具不判断哪一列属于哪一段。
- 无字典降级（ALL=1）是取证：输出原始字节与 `_OBJD`，不推断列边界。
- out-of-row LOB 仅在单数据文件 11.2.0.4 BASICFILE 且 LOB 索引完整时重组，SECUREFILE/坏索引如实回退 hex。
- 退出码：0 成功 / 1 IO / 2 参数 / 3 保护拒绝；非 0 时读 stderr，不要假设有数据产出。

## 安全与合规

- 先镜像后恢复；输出写到外部介质，不回写源盘。
- 写类能力必须显式确认（CLI `--yes --force`，MCP `confirm="1"`）。
- 每次成功恢复自动写 `manifest.json` / `ledger.jsonl`，可审计溯源。
- 恢复出的数据可能含个人信息，按客户数据合规要求处置。

## 相关能力

- `oracle.dicttables` → 技能 `aidbm-oracle-dicttables`
- `oracle.scantab` → 技能 `aidbm-oracle-scantab`
- `platform.recoveries` → 技能 `aidbm-platform-recoveries`
