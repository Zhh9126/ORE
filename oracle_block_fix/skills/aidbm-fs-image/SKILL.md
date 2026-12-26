---
name: aidbm-fs-image
description: "证据镜像。当用户需要恢复前必须先止血；需要可复现的证据镜像与 md5时使用。AIDBM 单能力技能，配套 MCP 工具与 CLI 等价命令，输出可逐行比对的 CSV/JSON 证据。"
description_zh: "证据镜像。当用户需要恢复前必须先止血；需要可复现的证据镜像与 md5时使用。AIDBM 单能力技能，配套 MCP 工具与 CLI 等价命令，输出可逐行比对的 CSV/JSON 证据。"
description_en: "AIDBM fs.image capability on the fs engine. Use it when data must be recovered from a copy of the data files; it runs the same engine as the AIDBM CLI and Web console and emits row-comparable CSV."
version: 2.3.0
author: AIDBM
license: Proprietary
platforms: [linux, macos]
metadata:
  hermes:
    tags: [AIDBM, Linux, ext4, XFS, 文件恢复, 取证, 灾难恢复]
    category: database-recovery
display_name: "AIDBM Linux 文件系统 证据镜像"
display_name_en: "AIDBM Fs · fs.image"
visibility: "public"
---

# AIDBM Linux 文件系统 证据镜像

> 能力 `fs.image`（Linux 文件系统）。实现范围见 `references/params.md` 的「能力说明」，不可逾越的边界见下文「失败与降级语义」。

| 属性 | 值 |
|------|----|
| 能力 ID | `fs.image` |
| 引擎 | Linux 文件系统 |
| 离线可用 | 是 |
| 需要日志 | 否 |
| MCP 工具 | `aidbm_fs_image` |
| CLI 命令 | `aidbm linux-recover image <dev> OUT=<file>` |

## 何时使用（When to Use）

- 恢复前必须先止血
- 需要可复现的证据镜像与 md5

关键词：dd 镜像、证据镜像、只读取证

## 前置条件

- 目标必须是**取证副本**；写类能力先镜像，禁止直接对生产数据文件操作。
- 运行环境：Python 3.9+，或使用自包含单文件 `dist/aidbm`（目标机无需装 Python）。
- 离线能力：不依赖数据库实例、网络与日志。

## 调用方式

### 方式一：MCP 工具（推荐）

工具名：`aidbm_fs_image`

```json
{
  "name": "aidbm_fs_image",
  "arguments": {
    "file": "/dev/sdb1",
    "out": "/evidence/sdb1.img"
  }
}
```

### 方式二：CLI 等价命令

```bash
aidbm linux-recover image <dev> OUT=<file>
```

### 方式三：技能内置执行器

```bash
python scripts/aidbm_call.py fs.image <位置参数> [KEY=VALUE ...]
```

## 参数

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `file` | string | 是 | 目标文件 / 数据目录 / 连接串（取证副本优先） |
| `out` | string | 否 | 输出目录或文件 |
| `format` | string | 否 | 输出格式 |
| `args` | object | 否 | 未固化参数以 KEY=VALUE 放入（键名不区分大小写） |
| `confirm` | string | 是 | 写类能力必须显式传 "1"，表示已知会改盘 |

## 标准输出契约

```
镜像文件 + md5
```

所有恢复类输出为 CSV，首行为稳定表头；行级结果保留 `_page` / `_state` 等取证列。机器可读字段与恢复台账（`manifest.json`）一致。

## 工作流

1. 确认为只读 dd，不写源设备。
2. 记录镜像 md5 并归档，后续所有恢复只对镜像操作。

## 失败与降级语义（如实标注，不猜）

- 大容量盘镜像耗时长，先评估空间与时限。
- 退出码：0 成功 / 1 IO / 2 参数 / 3 保护拒绝；非 0 时读 stderr，不要假设有数据产出。

## 安全与合规

- 先镜像后恢复；输出写到外部介质，不回写源盘。
- 写类能力必须显式确认（CLI `--yes --force`，MCP `confirm="1"`）。
- 每次成功恢复自动写 `manifest.json` / `ledger.jsonl`，可审计溯源。
- 恢复出的数据可能含个人信息，按客户数据合规要求处置。

## 相关能力

- `fs.scan` → 技能 `aidbm-fs-scan`
- `fs.carve` → 技能 `aidbm-fs-carve`
