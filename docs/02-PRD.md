# PRD：Oracle 数据文件块级恢复工具（Python 版）

> 产品经理：许清楚（Xu） | 版本：v1.0（简单 PRD） | 日期：2025-09-01
> 依据：`01-原工具侦察报告.md`（oracleKcvfhWeb Go 版反编译分析）

---

## 1. 项目信息

- **Language**: 中文
- **Programming Language**: Python 3.8+（标准库优先：`struct` / `binascii` / `http.server` / `argparse` / `mmap`；零第三方运行时依赖）
- **Project Name**: `oracle_block_fix`
- **打包方案**: PyInstaller（--onefile）分别产出 Windows / Linux 可执行文件
- **原始需求复述**: 根据 Go 编写的 oracleKcvfhWeb 工具（ORACLE BLOCK FIX，双模式：Web UI 默认 8080 + CLI），用 **Python** 重写为跨 **Windows 和 Linux** 的 Oracle 数据文件块级解析、修复与恢复工具，功能与 CLI 命令集完整还原，保留 FORCE 保护与备份机制。

---

## 2. 产品目标与背景

### 背景

原工具 oracleKcvfhWeb（Go 1.22+，statically linked）是单机 Oracle 数据恢复工具，具备块级解析、坏块修复（tailchk/checksum/rdba）、SCN 修复、字典恢复（undel* 系列）、磁盘扫描重建（scandev/recoverdev）等能力，双模式交付（Web UI + CLI）。用户需要 Python 重写版，以支持 Windows/Linux 双平台、便于二次开发与审计分发。

### 产品目标（3 个正交目标）

1. **功能等价**：完整还原 Go 原版 CLI 命令集（7 组）与 Web API/UI 面板能力，命令级兼容，老用户零迁移成本。
2. **跨平台易用**：纯 Python 标准库实现，Windows/Linux 双平台行为一致（路径、权限、mmap 大文件），一键打包分发。
3. **安全可靠**：默认只读分析，修改必须副本/FORCE，修改前自动备份，避免恢复操作造成二次破坏。

---

## 3. 目标用户与使用场景

| 用户 | 场景 |
|------|------|
| DBA / 数据恢复工程师 | Oracle 数据文件坏块定位与修复、SCN/头字段修正、勒索/误删后的字典恢复 |
| 应急响应 / 取证人员 | 磁盘镜像扫描、gap 填补、从裸设备/镜像重建数据文件 |
| 测试 / 教学人员 | dbv 体检、damage 破坏模拟、testmarkdel 标记删除测试 |

---

## 4. 用户故事（核心 10 条）

1. 作为 DBA，我希望用 `dbv` 对数据文件做全文件体检，按 tailchk/checksum/rdba/soft corruption 分类统计坏块，以便快速评估损坏范围。
2. 作为 DBA，我希望用 `repair block <file> <block>` 分析并修复单个坏块（自动重算 tailchk/checksum/rdba），以便在不清除对象的情况下恢复块可读。
3. 作为 DBA，我希望用 `tailchk` / `checksum` 单独强制更新块尾与校验和，以便处理 checksum 不一致的块。
4. 作为恢复工程师，我希望用 `info` / `hexdump` / `rdba` / `makerdba` / `parsenum` 查看块头字段与十六进制转储，以便人工分析块内容。
5. 作为恢复工程师，我希望用 `scandev` 扫描磁盘/镜像并输出 scan.json / copies.tsv / dups.tsv，配合 `recoverdev` 重建数据文件，以便从裸设备/镜像恢复数据。
6. 作为恢复工程师，我希望用 `undeltab` / `undeluser` / `undelbootstrap` / `undeldict` 恢复被删除的字典行，以便勒索/误删后重建数据字典。
7. 作为 DBA，我希望用 `modify` 及 `cvn/dbname/tsname/tsn/fno/rfn` 修改块字段、用 `ckpscn/crsscn/rlsscn/copyscn` 修正 SCN，以便修复打开数据库前的关键头信息。
8. 作为 DBA，我希望修改操作在未提供副本或 FORCE 时被拒绝，并自动在 bakblk 目录备份原始块，以便防止误操作造成二次损坏。
9. 作为管理员，我希望通过 Web UI（8080）加载数据文件、查看信息卡/hex dump、执行修复与扫描，以便无命令行经验的同事也能操作。
10. 作为开发者/交付者，我希望工具在 Windows 和 Linux 上行为一致（路径、权限、mmap 大文件），以便跨平台交付最终用户。

---

## 5. 需求池（P0 / P1 / P2）

### P0 — Must have（第一版必须交付）

- **CLI 全部命令完整还原（7 组）**：
  - 信息查询：`version` `help` `info` `hexdump` `rdba` `makerdba` `parsenum` `guess` `dbv`
  - 坏块修复：`repair block` `repair blkscn` `tailchk` `checksum`
  - 字段修改：`modify`（26 字段含别名）`cvn` `dbname` `tsname` `tsn` `fno` `rfn`
  - SCN 命令：`ckpscn` `crsscn` `rlsscn` `copyscn`
  - 文件级操作：`copy` `backup` `restorehdr` `fill` `fitsize` `initfake` `fix block0`
  - 诊断恢复：`dumpsys` `dumpexp` `dumppump`（基础解析）`scandev` `recoverdev` `scantab` `undeltab` `undeluser` `undelbootstrap` `undeldict` `markcorrupt`
  - 测试辅助：`damage1` `damage2` `testmarkdel`
- **Web UI 基本面板**：info / hex / modify / repair / scandev / tools 六面板 + 全部 `/api/*` 端点（version/listdir/load/copy/repair/tailchk/checksum/modify/backup/scandev/recoverdev/fixblock0）
- **跨平台**：Windows 10+ / Linux x86-64，路径（含空格/中文/UNC）与权限双平台一致；PyInstaller 双平台打包脚本
- **FORCE 保护机制**：修改原始文件需副本或 FORCE 标记，关键操作交互确认（Y/YES）
- **备份机制**：`backup` 命令 + bakblk 目录（命名 `%s_blk%d_%d.bin`）；修改类操作自动备份原始块
- **块级算法正确性**：tailchk / checksum（bbs）/ rdba / SCN bas+wrp 拆分，与 Go 原版算法一致

### P1 — Should have（第二版）

- `dumpexp` / `dumppump` 复杂类型完整解析（LOB/CLOB/嵌套表/分区表）
- Web UI 增强：任务进度展示、大文件 hex 分页虚拟滚动、错误提示 toast
- 分级日志（`--verbose/-v`）、配置文件支持（端口/默认目录等）
- 单元测试与坏块修复 golden data 校验

### P2 — Nice to have（后续）

- 中/英文双语 UI 与帮助
- 插件化块类型解析器
- 批量任务脚本/调度
- 与 Oracle RMAN 集成指引文档
- 图形化安装包（NSIS / AppImage）

---

## 6. 功能优先级与发布范围建议

| 版本 | 范围 | 验收标准 |
|------|------|----------|
| **v1.0（建议首发）** | P0 全部 | 对样例数据文件（4K/8K/16K/32K，大/小端）全部 CLI 命令输出与 Go 原版等价；Web 六面板可完成「加载 → 解析 → 修复 → 扫描 → 重建」闭环；双平台可执行文件可运行 |
| v1.1 | P1 | dumpexp/dumppump 完善、Web 交互增强、日志/测试 |
| v1.2 | P2 | 可选增强 |

**建议**：第一版聚焦 P0，避免范围蔓延；damage1/damage2/testmarkdel 等破坏模拟命令建议默认隐藏（仅 debug 模式暴露），降低误用风险。

---

## 7. UI 设计稿（Web 页面布局）

整体：**单页应用**，Bootstrap 风格，内嵌 HTML/JS（无外部 CDN 依赖），顶部导航 + 主内容区。

```
┌──────────────────────────────────────────────────────────────┐
│  ORACLE BLOCK FIX   [Info] [Hex] [Modify] [Repair] [ScanDev] [Tools] │
├──────────────────────────────────────────────────────────────┤
│  ┌─ 文件加载区（各面板共用）─────────────────────────────┐  │
│  │  文件路径 [输入框] [浏览/listdir]  [加载/load]          │  │
│  │  块大小: 8K │ 端序: Big-endian │ 文件头: OK             │  │
│  └──────────────────────────────────────────────────────────┘  │
│  ┌─ 面板内容区 ────────────────────────────────────────────┐  │
│  │  Info  │ 文件头字段卡片(DBNAME/FNO/TSN/TSNAME/DBID/      │  │
│  │        │ CVN/RDB/RFN/FSZ/CSC/检查点SCN/时间…)            │  │
│  │        │ 块信息表(块号/类型/RDBA/SCN/seq/flg/chkval/     │  │
│  │        │ tailchk/状态) │ dbv 坏块统计                   │  │
│  │  Hex   │ 块号输入 + 十六进制转储表(offset/hex/ASCII,     │  │
│  │        │ 端序切换)                                       │  │
│  │ Modify │ 块号 + 字段下拉(26字段含别名) + 值输入          │  │
│  │        │ 显示当前值 → 修改后值                          │  │
│  │ Repair │ 块号列表(逗号分隔,空=全文件)                    │  │
│  │        │ [Analyze] [Fix] [ScanAll] 结果列表              │  │
│  │        │ (每块修复前/后 tailchk/checksum/rdba 状态)      │  │
│  │ ScanDev│ 路径列表 + BLKSIZE/MAXBLK/MINBLKS/ENDIAN/       │  │
│  │        │ AUSIZE/TAIL 参数 → 扫描结果摘要                 │  │
│  │        │ 重建区: scan.json + ID/DBNAME/OUTPUT → 重建进度 │  │
│  │ Tools  │ backup/copy/tailchk/checksum/fixblock0 独立小表单│  │
│  └──────────────────────────────────────────────────────────┘  │
└──────────────────────────────────────────────────────────────┘
```

**面板与 API 映射**：

| 面板 | 核心操作 | API |
|------|----------|-----|
| 文件加载 | 列目录 / 加载文件解析头 | `/api/listdir` `/api/load` |
| Info | 文件头 + 块信息 + dbv 统计 | `/api/load` `/api/repair?action=analyze` |
| Hex | 十六进制转储 | `/api/load`（按块） |
| Modify | 字段修改（含别名） | `/api/modify` |
| Repair | analyze / fix / scanall | `/api/repair` |
| ScanDev | 扫描 + 重建 | `/api/scandev` `/api/recoverdev` |
| Tools | backup/copy/tailchk/checksum/fixblock0 | `/api/backup` `/api/copy` `/api/tailchk` `/api/checksum` `/api/fixblock0` |

---

## 8. 非功能需求

### 性能
- 大文件（GB ~ TB 级）使用 `mmap` + 按块 seek 读取，**禁止整文件载入内存**
- hexdump / dbv / repair 全文件扫描按块流式处理，支持进度提示
- scandev 支持 MAXBLK 上限限制与增量/摘要输出

### 安全
- **默认只读分析**；所有修改类操作要求副本或 FORCE 标记（保留原版文案 `Refusing to modify an original datafile. Use a copy or add FORCE.`）
- 修改前自动备份原始块到 bakblk 目录（`%s_blk%d_%d.bin`）
- 关键操作交互确认（`Confirm repair block %d? (Y/YES to proceed):`）
- 输入校验：文件至少 2 个块、block 1 必须是数据文件头（type 校验）

### 兼容性
- Windows 10+ / Linux x86-64；路径处理（空格/中文/UNC）与权限双平台一致
- Oracle 块大小 4K / 8K / 16K / 32K；大端 / 小端
- CLI 位置参数风格与原版兼容（`repair block <file> <block>`）
- Python 3.8+；PyInstaller --onefile 产出 win/linux 可执行文件

---

## 9. 待确认问题（Open Questions）

1. **dumpexp/dumppump 解析深度**：是否需要第一版完整复刻复杂类型（LOB/CLOB/嵌套表/分区表）解析？还是 v1.0 仅提供基础表导出 + CLI 入口，复杂类型放 v1.1？
2. **Web UI 美观度优先级**：是否接受"功能优先、朴素 Bootstrap 风格"？更现代美观的 UI 会增加开发成本。
3. **CLI 输出格式一致性**：是否需要与 Go 原版逐字符一致（便于自动化脚本 diff 对比），还是"信息等价即可"？
4. **破坏模拟命令处置**：damage1/damage2/testmarkdel 是否保留在正式版 CLI 中（建议默认隐藏、仅 debug 模式暴露）？
5. **Python 版本与分发形态**：是否接受 Python 3.8+ 无第三方依赖？是否需要同时交付源码包 + PyInstaller 双平台产物？

---

## 10. 完成确认

本 PRD 已基于 `01-原工具侦察报告.md` 完成，覆盖产品目标、用户故事（10 条）、需求池（P0/P1/P2）、发布范围建议、UI 设计稿、非功能需求与待确认问题。**建议架构师据此直接进入技术方案设计；待确认问题（第 9 节）需主理人/用户拍板后细化**。
