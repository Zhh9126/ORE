# AIDBM 多引擎数据恢复平台 · 白皮书

## 数据库文件级灾难恢复平台 —— 在没有备份的现场，把数据捞回来

> **一句话定位**：纯 Python 标准库实现的 Oracle / MySQL / PostgreSQL（含金仓/达梦/GaussDB 系）/ 文件系统（ext4/XFS）
> 多引擎灾难恢复工具集。面向**没有可用备份**的真实事故现场：**故障发生后再投送工具**，
> 支持**离线与在线**两种方式，以字节级精度把数据抢救出来，并对原始介质**只读不篡改**。
>
> （工程目录沿用历史名 `oracle_block_fix`，产品名 **AIDBM**，CLI 入口 `aidbm`）

| 项 | 说明 |
|---|---|
| 产品 | **AIDBM 多引擎数据恢复平台**（oracle_block_fix 引擎集） |
| 版本 | **v2.2.3**（`python oracle_block_fix.py version` 查看） |
| 形态 | CLI 命令行 + Web 界面（同一套内核）；离线可构建自包含**单文件** `dist/aidbm` |
| 依赖 | 运行时**仅标准库、零第三方依赖**；源码已在 Python 3.9 / 3.11 / 3.14 完成全量回归，自包含包内置 Python 3.14.3 |
| 平台 | Linux 实测 **CentOS 7 / Oracle Linux 8.8 / 麒麟 V10** 全量通过；Windows 本轮未真机验证，且 ext4/XFS 恢复为 Linux 专用 |
| 支持对象 | Oracle（9i–23ai，4K/8K/16K/32K，大小端）、MySQL/InnoDB（5.6–8.x）、PostgreSQL（9.5–17）、达梦 DM8、金仓 KingBase V9、ext4 + XFS 文件系统；**代码声明的支持面不等于已实测**，真机版本见 §18 与 `docs/recovery_report.md` |
| 质量基线 | **580 个自动化测试全绿**（skipped=10 环境项；含真实实例 e2e，见 §18） |
| 取证特性 | 分析/雕刻过程对源介质**只读**（已用镜像 md5 前后比对验证） |

> 📖 **授权激活操作手册**（机器码获取 / 激活 / 签发 / 续期 / 特性矩阵 / 故障排查）：见 [`docs/LICENSING_GUIDE.md`](docs/LICENSING_GUIDE.md)

---

## 目录

**第一部分 · 白皮书**

1. [摘要](#1-摘要)
2. [行业现实：没有备份才是常态](#2-行业现实没有备份才是常态)
3. [产品定位：为"事后投送"而生](#3-产品定位为事后投送而生)
4. [能力全景（Oracle / MySQL / PG / 金仓 / 达梦 / 文件系统）](#4-能力全景)
5. [技术架构](#5-技术架构)
6. [核心算法与保护机制](#6-核心算法与保护机制)
7. [差异化优势](#7-差异化优势)
8. [故障演练实录（多引擎真实场景）](#8-故障演练实录oraclemysqlpg金仓达梦文件系统多引擎真实场景)
9. [应急投送与部署](#9-应急投送与部署)
10. [环境依赖与移植清单](#10-环境依赖与移植清单)
11. [路线图](#11-路线图)

**第二部分 · 详细使用手册**

12. [快速开始](#12-快速开始)
13. [完整命令参考](#13-完整命令参考)
14. [Web 界面与 API](#14-web-界面与-api)
15. [端到端实战场景](#15-端到端实战场景)
16. [安全与保护机制](#16-安全与保护机制)
17. [常见问题](#17-常见问题)
18. [开发与测试](#18-开发与测试)
19. [已知限制](#19-已知限制)

---

# 第一部分 · 白皮书

## 1. 摘要

数据库灾难恢复领域存在一个普遍错配：**绝大多数恢复方案的前提是"你有一个可用的备份"**，
而真实事故现场恰恰相反——正是因为**没有备份、备份过期、备份不可用**，才需要数据恢复。
与此同时，恢复工具往往被要求"提前部署在生产环境里"，但现实中**故障总是先发生，工具才被临时投送进来**，
而投送动作本身还会向故障盘写入数据，进一步破坏待救数据。

AIDBM 针对上述两个现实约束设计：

- **零备份恢复**：不依赖 RMAN / 全备 / 归档。直接从损坏的数据文件、残存的数据块、extent 映射、
  InnoDB 页面或裸磁盘镜像中重建数据。
- **事后投送**：零第三方运行时依赖，两种单文件形态 —— stdlib `zipapp` `.pyz` **0.56 MB**
  （需目标机已有 Python，见 §9；早期实测，本轮未重新构建复验）；离线构建的 PyInstaller
  自包含 `dist/aidbm` **68 MB**（内置 Python 3.14.3，授权/审计/DM 核心经 Cython 编译，
  目标机免装 Python；本轮已 scp 到 170/171 实测）。拷入 U 盘或 scp 到内网主机即可运行；
  工具、输出均置于 **外部介质**，对故障盘只读取证（真机复验源文件 md5 前后未变）。
- **离线 + 在线**：既支持卸载/冷拷贝后的离线取证，也支持**不卸载盘直接在线扫描块设备**恢复。

标注为「实测」的能力均附**可复现的实测证据**：故障演练（注入真实故障 → 执行恢复 → 校验数据）、
170/171 内网逐能力矩阵与 **626 项自动化测试**（skipped=14），全部通过（v2.2k++++++++ 基线）；
未测项（真实 ASM 盘、需外网的 `kb update`）在 §19 明确标注。

## 2. 行业现实：没有备份才是常态

### 2.1 三类典型事故与"备份神话"的破灭

| 事故类型 | 备份能否救 | 现实情况 |
|---|---|---|
| 误 `DELETE` / 误 `UPDATE` | 需闪回或 PITR | 多数库未开闪回，或已过闪回窗口 |
| `TRUNCATE` / `DROP` | 需 DDL 之前的全备 | DDL 常发生在备份周期之间；binlog 只有 DDL、无行映像 |
| 坏块 / 文件头损坏 / 勒索加密 | 备份会**一起损坏**或同版本不可用 | 勒索软件常同时加密备份；坏块会被备份忠实复制 |
| 误 `rm` 数据文件 | 备份不含最新数据 | 备份与故障之间的数据全部丢失 |
| 实例起不来 | 需可启动的备份 | 往往是备份也起不来，或没做过恢复演练 |

**结论**：当"没有可用备份"时，唯一的出路是**面向介质本身的恢复**——
即绕开数据库实例，直接解析数据文件/页/块的二进制结构，把行数据抽取出来。这正是本工具的核心能力。

### 2.2 恢复的两大杀手：二次破坏与窗口关闭

1. **二次破坏**：在故障盘上安装工具、解压、运行、把恢复结果写回同一块盘——每一步都在覆盖尚未抢救的空闲块。
2. **窗口关闭**：文件系统持续写入、InnoDB purge 线程异步回收已删行、数据库继续 checkpoint，
   都会让可恢复的数据逐步消失。

本工具的设计因此把"**不写盘**"和"**尽快冻结**"作为第一原则（见第 3、9 章）。

## 3. 产品定位：为"事后投送"而生

### 3.1 三条设计红线

| 红线 | 具体约束 | 保障手段 |
|---|---|---|
| **不依赖备份** | 全部恢复路径从数据文件/裸盘/页出发 | 块级修复、行级卸载、段扫描、页级抢救、内容雕刻 |
| **可事后投送** | 单文件、零依赖、免安装 | 纯标准库；`zipapp` 单文件 0.56 MB；PyInstaller 单文件免 Python |
| **不破坏证据** | 对源介质只读 | 分析/雕刻全程只读；FORCE 保护；修改前自动备份；镜像 md5 可验证 |

### 3.2 事故现场的标准处置顺序

```
       故障发生（误删 / 坏块 / 勒索 / 实例起不来）
                    │
        ┌───────────┴────────────┐
        │ ① 立刻止血（冻结写入）    │  ← 头 10 分钟，最关键
        │   linux-recover ro      │
        │   或停库 / 只读挂载       │
        └───────────┬────────────┘
                    │
        ┌───────────┴────────────┐
        │ ② 外置投送工具           │  ← 拷到 U 盘 / 另一块盘，绝不放在故障盘
        │   单文件 0.56 MB         │
        └───────────┬────────────┘
                    │
        ┌───────────┴────────────┐
        │ ③ 输出到外部介质          │  ← OUT= 必须指向另一块盘
        │   scan / carve / unload  │
        └───────────┬────────────┘
                    │
        ┌───────────┴────────────┐
        │ ④ 校验并回灌             │  ← md5 / 行数比对后再入库
        └────────────────────────┘
```

> **为什么顺序不能颠倒**：先投送工具会在故障盘上写数据；先恢复而不冻结则会边救边被覆盖。
> 演练已证明：按此顺序执行，恢复结果与原始文件 **md5 逐字节一致**，且故障盘镜像 md5 在取证前后不变。

## 4. 能力全景

### 4.1 Oracle 数据文件（核心）

| 能力 | 命令 | 无备份可用 |
|---|---|---|
| 全文件体检（4 类错误统计） | `dbv` | ✅ |
| 坏块修复（rdba + tailchk + checksum） | `repair block` | ✅ |
| 块 SCN 修复 | `repair blkscn` | ✅ |
| 26 个头/块字段修改 | `modify` + 6 个快捷命令 | ✅ |
| SCN 修正（检查点/创建/resetlogs） | `ckpscn` `crsscn` `rlsscn` `copyscn` | ✅ |
| 文件头伪造 / **完整重建**（勒索） | `initfake` `rebuildhdr` | ✅ |
| **行级数据卸载**（含已删行） | `unload block/table/user/segment` | ✅ |
| **TRUNCATE 恢复**（段 extent 扫描） | `extent scan/list` + `unload segment` | ✅ |
| 数据字典恢复 | `undeltab/undeluser/undelbootstrap/undeldict` | ✅ |
| 裸盘/镜像扫描重建 | `scandev` + `recoverdev` | ✅ |
| 勒索部分加密块跳过 | `recoverdev SKIPENCRYPTED=yes` | ✅ |
| ASM 磁盘只读解析 | `asm disk/scan/extract` | ✅ |
| BBED 兼容交互式块编辑 | `bbed` | ✅ |
| 导出文件解析 | `dumpexp` `dumppump` | ✅ |

### 4.2 MySQL / InnoDB

| 能力 | 命令 | 无备份可用 |
|---|---|---|
| binlog 事件与行映像解析 | `mybinlog` | 需 binlog |
| **DELETE 闪回**（反向 SQL） | `myflash` | 需 binlog |
| PITR 方案生成 | `mypitr` | 需全备；无备份时**自动降级**为页级抢救 |
| 表空间直读抢救（FGMDU 风格） | `mysql-recover unload/scan/desc/recover` | ✅ |
| 残页行数据抽取 | `myscan` | ✅ |
| 原始介质页雕刻 | `mycarve` | ✅ |
| 坏页体检 / 校验和修复 | `mycheck` `myfix` | ✅ |

**v1.7 — ibd2sql v2.x 算法蒸馏增强**（`mysqlrec/decoders.py` `rowfmt.py` `pagereader.py` `lob.py`）：

- **行格式**：新增 **REDUNDANT** 行格式（5.7 系统表/旧表，`PAGE_N_HEAP` bit15 判定）；COMPACT/DYNAMIC 透明页解压（`FIL_PAGE_COMPRESSED` 0x000E，zlib/lz4 纯 Python）。
- **坏页三策略**：页目录快速遍历（fast，记录链断裂但页目录完好）→ 暴力逐字节（try）→ free 链已删行（purged 行抢救），替代旧单一启发式。
- **LOB**：8.0+ **FIRST_BLOB** entry 链 + **ZBLOB** 压缩解压 + 旧式链，修正 20 字节 off-page ref 布局（`>3LQ` = space/page/header/real_size，旧实现错位）。
- **类型补全**：TIME2/DATETIME2/TIMESTAMP2 带 fsp、YEAR、BIT、ENUM/SET（标签映射）、JSON（二进制解析）、GEOMETRY、**40+ 字符集**（按 collation_id 查表，gbk/cp932/latin1…不再退化为 hex）。
- **Instant DDL**：SDI 提取 `version_added`/`version_dropped`，`rowfmt.active_columns_for_version` 按行版本选列布局（8.0.12+ ADD/DROP COLUMN INSTANT）。
- **页链遍历**：`FIL_PAGE_NEXT` 叶子链 + inode root→leaf 定位（只扫活数据页，跳过非叶/二级索引；inode 定位失败自动回退线性扫描）。
- **代码质量**：DECIMAL/时间解码去重到 `decoders`（innodb 与 binlog 不再各持一份且不再漂移——TIME 旧 HHMMSS vs TIME2 错误已修）；SQL 转义统一（标准 `''` + 文本 blob 字符串 / 二进制 `_binary` 智能分流）；`resolve_columns` 不再 catch-all 静默吞 SDI 异常。

### 4.3 PostgreSQL（9.5–17）

| 能力 | 命令 | 无备份可用 |
|---|---|---|
| 死元组恢复（DELETE / UPDATE 旧值，含中文） | `pgrecover --pgdata <dir> --table t` | ✅ |
| TOAST 重组 + pglz 解压（大字段自动装配） | `pgrecover`（自动） | ✅ |
| 数据目录运行时版本探测（pg_class/pg_attribute 字典重建） | `pgtables` + `pgrecover --pgdata` | ✅ |
| **WAL 挖掘行提取**（INSERT/UPDATE/DELETE，numeric/varchar/中文） | `pgwal <wal段> --cols 'id:int4,...' --rnode 1663,<db>,<rel>` | ✅ |
| **TRUNCATE 恢复**（TRUNCATE 换 relfilenode，旧行留在旧 rnode 的 WAL 记录里） | `pgwal --rnode <旧rnode>` | ✅ |
| **DROP 恢复**（字典已无记录 → 全段扫描按值定位） | `pgwal`（不带 --rnode） | ✅ |
| 页头毁 / 中段清零 / 无日志 → 页雕刻兜底 | `pgrecover`（自动 carve） | ✅ |
| 裸设备页雕刻 | `pgcarve` | ✅ |
| Web 界面（pgtables/pgrecover/pgwal 页面） | `aidbm web` | ✅ |

实测基线：PG15.7 / PG16.4 真机（死元组 + TOAST + 中文 + WAL 行提取含 numeric 小数）。

### 4.4 金仓 KingBase ES V9（PG12 内核衍生，自动识别）

KES 专属适配（对上层命令完全透明）：WAL magic `0xD101`、heap rmgr 重编号（10→13）、
无标记尾段记录布局——`pgwal/pgrecover` 读到 KES 实例自动切换。

| 能力 | 命令 | 无备份可用 |
|---|---|---|
| **误删（DELETE）行恢复**（被删行原值 + DELETE 事件标记，含 numeric/中文） | `pgwal --rnode 1663,<db>,<rel>` | ✅ 真机 7/7 字节精确 |
| **TRUNCATE 恢复**（TRUNCATE 换 relfilenode，按旧 rnode 提取） | `pgwal --rnode <旧rnode>` | ✅ 真机 3/3 字节精确 |
| **DROP 恢复**（表删除后字典无记录 → 全段扫描按值定位） | `pgwal`（不带 --rnode） | ✅ 真机 3/3 字节精确 |
| 目录诊断 / 版本精确识别（V9R3=PG12.1，按真实例 `pg_type` 校准） | `pgtables` `kbdiagnose` | ✅ 真机 |
| 数据目录离线恢复（复用 PG 引擎） | `pgrecover --pgdata <KES data>` | ✅（标准页） |
| 页级离线恢复（KES 安全页 30/32 字节头位移、itemid 双编码自适应） | `kbrecover` / `pgcarve` | ✅ 真机 FPI 8/8、离线页×WAL 交叉 5/5；`pgcarve` 位移页 raw 取证 38 页 / 851 行 |
| Web 界面（kbdiagnose/kbtables/kbrecover/kbwal 页面） | `aidbm web` | ✅ |

实测基线：真机 V009R003C011（137/171，WAL 挖掘 + COPY 行提取 + numeric 逐分精确）、
V9R1C1B30（170，FPI 8/8、离线页×WAL 交叉 5/5 含中文）；SM4 整库 TDE 实例如实拒绝。

### 4.5 达梦 DM8（DM9 未验证）

| 能力 | 命令 | 无备份可用 |
|---|---|---|
| 页大小自动探测（4/8/16/32K） | `dmscan <MAIN.DBF>` | ✅ |
| 数据页识别 + 行定位（连续行区 walk，行头字节序自适应） | `dmscan` | ✅ 真机 |
| 行级恢复（int 定长 / varchar GBK / **DEC = Oracle NUMBER 格式**） | `dmrecover --cols 'id:int,...' --layout real` | ✅ 真机 |
| 删除行恢复（数据物理保留，trx roll 指针判删除） | `dmrecover ... ALL` | ✅ 5/5 含删除行 |
| LOB 页识别 / 大字段 | `dmscan` | ✅ |
| CSV / SQL 导出 | `dmrecover --format sql` | ✅ |
| **离线 SYSTEM.DBF 字典表目录**（可疑布局标 `SUSPECT`） | `dmtables <SYSTEM.DBF>` | ✅ 171 真机 259 objects / 15 tables |
| **字典联表恢复**（免手写 `COLS=`） | `dmrecover ... DICT=<SYSTEM.DBF> TABLE=<T>` | ✅ 真机 |
| **按段自动归属字典表**（置信度 + `seg<id>` 分段文件） | `dmrecover ... DICT=... AUTO=1` | ✅ 171 真机 1675 行 / 28 个分段文件 |
| Cython 编译引擎（防反编译，随离线包分发） | 打包内置 | ✅ |

实测基线：真机 DM8（麒麟 V10，32K 页 MAIN.DBF）——活行 3/3 字节精确 + 快照 5/5 含删除行；
170/171 真实 SYSTEM.DBF 32768B / 2368 页 / 30275 行含 211 删除。字典为字节启发式重建，
误归属布局见 §19。
GaussDB / openGauss（PG 内核衍生）：仅设计层面复用 PostgreSQL 引擎，**未真机验证，不列为实现能力**。

### 4.6 文件系统层（Linux ext4 + XFS 误删）

| 能力 | 命令 | 无备份可用 |
|---|---|---|
| 只读冻结（止血） | `linux-recover ro` | ✅ |
| 制作证据镜像 | `linux-recover image` | ✅ |
| inode / journal 扫描（ext4）| `linux-recover scan` | ✅ |
| **删除文件原名/父目录重建**（journal 目录块挖掘，extundelete 级） | `linux-recover scan` / `scan` 输出 `name` 字段 | ✅ |
| **主超级块被毁回退**（sparse_super 备份超级块 + 备份 GDT，文件系统损坏场景） | 自动，无需参数 | ✅ |
| XFS 引擎（live 文件恢复字节精确、freed inode 如实报告、日志挖矿尽力而为） | `linux-recover scan`（magic 自动路由） | ✅ |
| **内容雕刻**（30 种类型；Oracle 数据文件按 rdba 分片重装、**InnoDB .ibd 按 FIL_PAGE_OFFSET 分片重装**） | `linux-recover carve` | ✅ |
| 已删但被进程持有的文件 | `linux-recover lsof` | ✅ |

> **全链路实战能力（实测）**：真 ext4 上 `rm` 掉数据库文件 → `carve` 从空闲块
> 按页号重装出字节一致的 `.ibd`/`.dbf` → 直接交给 mysqlrec/oracle 引擎按行
> 卸载并与真值比对。对应 e2e：`tests/test_linux_fs_deep.py`（5 用例全绿）。

### 4.7 统一恢复调度（v1.9 新增）—— 在线 / 离线 / 远程一个入口

## 5. 技术架构

```
┌──────────────────────────────────────────────────────────────┐
│  CLI 层  cli/（argparse 子命令分发）                            │
│  Web 层  web/（ThreadingHTTPServer + JSON API + 内嵌 UI）       │
├──────────────────────────────────────────────────────────────┤
│  恢复算法层                                                     │
│   repair/     坏块修复、字段/SCN 修改                            │
│   recovery/   磁盘扫描重建、字典恢复、exp/expdp 解析              │
│   core/       kdr 行解析、rowdata、Oracle 块结构                 │
│   mysqlrec/   InnoDB 页/记录解析、binlog、雕刻                   │
│   pgrec/      PostgreSQL/金仓 页·WAL·目录·TOAST·WAL 行提取        │
│   dmrec/      达梦 DM 页/行解析（Cython 编译产物）                │
│   linux_recovery/  ext4 + XFS 解析、inode/journal 扫描、内容雕刻   │
├──────────────────────────────────────────────────────────────┤
│  块 IO 层  core/blockio.py                                      │
│   ★ 统一入口：按块 seek 读写 + FORCE 保护 + 修改前自动备份        │
│   ★ 整文件从不载入内存，支持 TB 级                               │
└──────────────────────────────────────────────────────────────┘
```

**分层理由**

1. `BlockIO` 是安全底线：所有块读写、备份、FORCE 检查收敛在一处，CLI 与 Web 共享同一套引擎，不会双实现漂移。
2. 算法层不感知 UI：Web 只是 JSON 薄壳。
3. 五大恢复域（Oracle / MySQL / PostgreSQL·金仓 / 达梦 / 文件系统）各自独立成包，便于隔离与演进。

## 6. 核心算法与保护机制

### 6.1 关键算法（依据 Oracle DSI 内部教材逐字节校准）

| 项 | 公式 / 规则 |
|---|---|
| tailchk | `tail = (SCN base 低 16 位 << 16) \| (type << 8) \| seq` |
| checksum（bbs） | 块内每 2 字节按**大端**求和，跳过 offset 16–17，取低 16 位；**仅当 `flg & KCBHFCKV` 时校验** |
| RDBA | `rdba = (rfile << 22) \| block` |
| SCN | 64 位 `(wrp << 32) \| bas` |
| kcvfh | `KCCFHACID@0`、`KCCFHBSZ@4`、`KCCFHFSZ@44`（`fitsize` 修正为 `块数-1`） |
| kdrh 行头 | `KDRHFD 0x10` = 已删除行；列数 `cc` 恒 1 字节；`0xFF` = 单个 NULL 列 |
| InnoDB 校验和 | `crc32c(page[4:26]) ^ crc32c(page[38:size-8])`，大端写入头尾 |
| ext4 雕刻 | 只读**空闲块**（按真实块位图）；格式自带长度 > 流式解码到 EOF > footer/游程兜底 |

> v1.5 依据 DSI401/402e/403e 修正了从旧版继承的 type/frmt 颠倒、tailchk 公式错误、
> checksum 未区分 CKV 位等问题，对真实文件不再系统性误报。

### 6.2 五道保护（面向生产数据）

1. **FORCE 保护**：修改类操作默认拒绝"原始"数据文件，返回退出码 3，
   提示 `Refusing to modify an original datafile. Use a copy or add FORCE.`
2. **修改前自动备份**：写入前自动备份原块到 `bakblk/{文件}_blk{块号}_{时间戳}.bin`。
3. **交互确认**：`repair block` 写回前需输入 `Y`/`YES`；`--yes` 可跳过（脚本化）。
4. **整文件不入库**：按块 seek 读写，TB 级文件内存占用恒定。
5. **源介质只读**：分析与雕刻路径全程只读，可用于司法取证。

## 7. 差异化优势

| 维度 | 通用雕刻工具 | 官方工具（dbv/BBED） | 商业恢复服务 | **本工具** |
|---|---|---|---|---|
| 需要备份 | 否 | 部分需要 | 通常需要 | **否** |
| Oracle 块级修复 | ❌ | ✅ | ✅ | ✅ |
| 行级数据卸载（含已删） | ❌ | ❌ | ✅ | ✅ |
| TRUNCATE / DROP 恢复 | ❌ | ❌ | ✅ | ✅ |
| MySQL InnoDB 页级抢救 | ❌ | ❌ | ✅ | ✅ |
| 文件系统误删恢复 | ✅ | ❌ | ✅ | ✅ |
| 事后单文件投送 | 视情况 | ❌ | ❌ | **✅ 0.56 MB** |
| 零第三方依赖 | 视情况 | — | ❌ | **✅** |
| 离线 + 在线 | 视情况 | 多需停库 | 多需停机 | **✅ 两者皆可** |
| 可审计/可自持 | 视情况 | ❌ 闭源 | ❌ 黑盒 | **✅ 纯 Python 可审计** |
| 成本 | 低 | 高（授权） | 极高 | 低 |

**核心差异一句话**：把"块级修复 + 行级卸载 + 段/页抢救 + 文件系统雕刻"四层能力放进一个
**零依赖、可单文件投送、可审计**的工具里，全部路径都**不要求备份**。

## 8. 故障演练实录（Oracle/MySQL/PG/金仓/达梦/文件系统多引擎真实场景）

> 以下均为**注入真实故障 → 执行恢复命令 → 校验数据**的端到端演练，非单元测试。

### 8.1 Oracle（8 项，全部通过）

| # | 故障态 | 注入方式 | 恢复操作 | 校验结果 |
|---|---|---|---|---|
| 1 | 坏块（tailchk+checksum+rdba） | 破坏块尾/校验和/rdba | `dbv` → `repair block` → `dbv` | 错误 1→0，**数据区逐字节完好** |
| 2 | 块 SCN 低于检查点 SCN | 抬高文件 csc | `repair blkscn` | `SCN 4660 -> 99999999` |
| 3 | **文件头被清零**（勒索/介质损坏） | 抹掉 block 1 前 128 字节 | `rebuildhdr ... AUTO=yes` | dbv **13/6/14 → 0/0/0**；捞回活行 1 + 已删行 2 |
| 4 | **误 DELETE** | 行头标记删除 | `unload block ... DELETED=yes` | 活行 2、含已删 4，内容正确 |
| 5 | **TRUNCATE** | 段头+数据块，表逻辑清空 | `extent scan` → `unload segment` | 捞回 3 行 |
| 6 | **分区/文件系统损坏**（裸镜像） | 无文件系统裸盘 | `scandev` → `recoverdev` | 重建 64 KB，与源大小一致 |
| 7 | **勒索部分加密** | 随机数据替换数据块 | `recoverdev SKIPENCRYPTED=yes` | 识别并跳过，缺口零填（不混入密文） |
| 8 | 文件大小与头记录不符 | 物理扩容 | `fitsize` | `fsz=15`，checksum 归零 |

### 8.2 文件系统层（2 项，全部通过）

| # | 故障态 | 恢复操作 | 校验结果 |
|---|---|---|---|
| 9 | ext4 上 `rm` 删除数据文件（**离线**） | `linux-recover carve` | 恢复文件 md5 **与原始一致** |
| 10 | 同上，但**不卸载盘**（**在线**） | 直接扫描块设备 `carve` | 恢复文件 md5 **与原始一致** |

### 8.3 MySQL（5 项，真实 8.0 实例，全部通过）

| # | 故障态 | 恢复操作 | 校验结果 |
|---|---|---|---|
| 11 | 误 DELETE（**有 binlog**） | `myflash` | 生成 4 条反向 INSERT |
| 12 | 误 DELETE（**无 binlog、无备份**） | `mysql-recover RECOVER_DELETED=1` | 抢救回 4 条已删行 |
| 13 | TRUNCATE（**无备份、无 PITR**） | `myscan` 页级抢救 | 表内 0 行 → 抢救回 **5 行** |
| 14 | .ibd 坏页 | `mycheck` → `recover RECOVER_CORRUPT=1` | 检出 bad=1；抢救 **872/900 行（96.9%）** |
| 15 | .ibd 被 `rm` 但仍被进程持有 | `mycarve /proc/<pid>/fd` | 成功雕刻 |

### 8.4 多引擎真机演练（PG / 金仓 / 达梦 / MySQL 8.4 / XFS）

| 场景 | 引擎 | 结果 |
|---|---|---|
| 误删行恢复（含 numeric/中文，WAL 路径） | PG16 + 金仓 V9 真机 | ✅ 7/7 行字节精确（含被删行原值 + DELETE 标记） |
| TRUNCATE 恢复（旧 relfilenode 路径） | 金仓 V9 | ✅ 3/3 字节精确 |
| DROP 恢复（全段扫描按值定位） | 金仓 V9 | ✅ 3/3 字节精确 |
| 死元组 + TOAST + 中文 | PG15.7/16.4 | ✅ |
| 页头毁 + 中段清零 + 无日志 | PG16 | ✅ 页雕刻 72/80 行（清零区物理丢失，0 错行） |
| 离线行卸载（checkpoint 后静止拷贝） | Oracle 19c | ✅ 39/39（无关块损坏同样 39/39） |
| 真实 MAIN.DBF 扫描 | 达梦 DM8 | ✅ 635 行统计；行解码校准中 |

### 8.5 应急投送演练（4 项，通过 3 项 + 1 项环境限制）

| # | 验证项 | 结果 |
|---|---|---|
| 16 | 故障后投送工具到外置介质 → 恢复 → 输出到外置 | ✅ md5 一致 |
| 17 | 雕刻取证过程对故障盘**只读** | ✅ carve 前后故障盘 md5 不变 |
| 18 | 零第三方依赖（现场无需 pip/联网） | ✅ |
| 19 | PyInstaller 单文件（免 Python） | ⚠️ 构建器需**提前安装**；改用 stdlib `zipapp` 单文件（0.56 MB）已验证可用 |

### 8.6 演练暴露的运维铁律

1. **MySQL 删除行抢救存在 purge 竞态**：InnoDB purge 线程会异步回收已删行。
   同一脚本多次执行，抢救数在 0~4 之间波动；需先冻结/停写才能保证窗口。
   → **误删后第一动作是止血，不是跑工具。**
2. **坏页位置决定抢救率**：打坏唯一索引页或 B-tree 内部节点可能救回 0 行；
   打坏 34 个索引页中的 1 个可救回 96.9%。工具按"有多少完好页救多少"如实输出，不伪造。
3. **冻结本身有代价**：`remount,ro` 会写超级块（标记 clean）。这是必要的安全代价；
   但之后的雕刻取证过程严格只读。
4. **在线可行但风险更高**：不卸载可逐字节恢复，但文件系统仍在写入，
   建议先 `ro` 冻结或做镜像后再扫。

## 9. 应急投送与部署

### 9.1 三种形态

本轮 170/171 内网真机部署采用的是 `build_offline.sh` 生成的 **68 MB 自包含包**；
`zipapp` 与源码目录的体积为早期实测，本轮未重新构建复验，据此只作形态说明。

| 形态 | 体积 | 目标机需 Python | 现场装包 | 适用 |
|---|---|---|---|---|
| 源码目录 | 8.8 MB / 223 文件（本轮源码包实测） | 是（3.9 / 3.11 / 3.14 已回归） | 否 | 常规投送 |
| `zipapp` 单文件 `.pyz` | 0.56 MB / 1 文件（早期实测，本轮未复验） | 是 | 否（stdlib 现场打包） | 有 Python 的轻量投送 |
| **PyInstaller 自包含 `dist/aidbm`** | **68 MB / 1 文件（本轮实测）** | **否（内置 Python 3.14.3）** | 否（须离线提前构建） | **内网无 Python 主机；本轮 170/171 实测即此形态** |

### 9.2 现场打包单文件（无需联网、无需 pip）

```bash
# 在任意一台有 Python 3.8+ 的机器上（可以是你的笔记本）
cd oracle_block_fix
python -m zipapp . -m "oracle_block_fix:main" -o oracle_block_fix.pyz

# 拷到 U 盘，在事故机器上直接跑
python /media/usb/oracle_block_fix.pyz version
python /media/usb/oracle_block_fix.pyz linux-recover carve /dev/sdb1 OUT=/media/usb/out
```

> `zipapp` 是 Python 标准库自带模块，**不需要 pip install，不需要联网**。

### 9.3 免 Python 环境（须提前准备）

```bash
pip install pyinstaller                          # 在有网环境提前执行
pyinstaller --onefile --clean build/pyinstaller_linux.spec   # → dist/oracle_block_fix
# Windows: pyinstaller --onefile --clean build/pyinstaller_win.spec
```

产物拷入 U 盘，事故现场无需 Python 即可运行。**请提前准备好，不要指望现场能装。**

### 9.4 投送铁律

| 规则 | 说明 |
|---|---|
| 工具不放故障盘 | 投送到 U 盘 / 另一块盘 / 网络挂载 |
| 输出不放故障盘 | `OUT=` 必须指向外部介质，否则覆盖未救数据 |
| 先冻结后取证 | `linux-recover ro <挂载点>` 或停库 |
| 恢复结果先校验再回灌 | 用 md5 / 行数比对确认后再入库 |

## 10. 环境依赖与移植清单

| 命令 / 能力 | 需要 root | 需要外部命令 | 说明 |
|---|---|---|---|
| 全部 Oracle 命令 | 否 | 无 | 对数据文件副本操作；读裸块设备需 root |
| `mysql-recover` / `myscan` / `mycarve` / `mycheck` / `myfix` | 否 | 无 | **纯离线读 `.ibd`，不需要 mysqld、不需要备份** |
| `mybinlog` / `myflash` / `mypitr` | 否 | 无 | 需要 binlog 文件；无备份时 `mypitr` 自动降级为页级抢救 |
| `linux-recover carve` / `scan` / `types` | 否 | 无 | 对镜像文件操作；`dd` 仅在 `image` 时可选加速 |
| `linux-recover image`（块设备） | 是 | `dd`（可选，缺失自动回退纯 Python） | 读 `/dev/sdX` 需 root |
| `linux-recover ro` | 是 | `mount` / `blockdev` | 冻结需 root |
| `linux-recover lsof` | 否 | `lsof` | 缺失时该模式不可用 |
| Web 模式 | 否 | 无 | 需空闲端口，默认 8080，占用时自动探测 8080–8090 |

**纯 Python 标准库依赖**：`struct` `mmap` `argparse` `http.server` `binascii` `json` `csv`
`pathlib` `re` `datetime` `threading` `urllib.parse` `zipapp`（打包用）——**无需任何第三方包**。

## 11. 路线图

| 方向 | 内容 |
|---|---|
| 长任务可中断续跑 | TB 级扫描的断点续跑与进度持久化 |
| 更广的 MySQL 版本 | 5.6/5.7 `.frm`、MariaDB、Percona 的真实环境验证 |
| Oracle 字典增强 | 更多版本/字符集下的字典启发式校准 |
| ~~TYPES 扩展~~ | ✅ v1.9 已完成（17→30 种：BMP/TIFF/WEBP/WAV/AVI/MP3/MP4/FLAC/OGG/OLE2/InnoDB/HTML/UTF-8） |
| Web 增强 | 大文件分页、进度条、任务队列 |
| 双语 | CLI/UI 中英文 |

<!-- PART2 -->

---

# 第二部分 · 详细使用手册

> 本部分为逐命令的实操参考。所有命令均在真实环境执行验证过。

## 12. 快速开始

### 12.1 环境

- Python 3.8+（Windows / Linux 均可），**不需要安装任何第三方包**
- 入口：`oracle_block_fix.py`

```bash
python oracle_block_fix.py version
```

### 12.2 事故现场三步（推荐顺序）

```bash
# ① 止血：冻结故障盘（需 root）
python oracle_block_fix.py linux-recover ro /data

# ② 做证据镜像，之后只针对镜像操作
python oracle_block_fix.py linux-recover image /dev/sdb1 OUT=/evidence/sdb1.img BS=4M

# ③ 针对镜像恢复（输出到外部介质）
python oracle_block_fix.py linux-recover carve /evidence/sdb1.img OUT=/evidence/out TYPES=oracle,zip
```

### 12.3 八条常用命令（输出为实测样例）

```bash
python oracle_block_fix.py version
# aidbm (AIDBM 多引擎数据恢复平台) v2.1
# 工程目录: oracle_block_fix (历史名) - Python 实现
# Python 3.13.14

python oracle_block_fix.py dbv datafile.dbf
# tailchk error: 0, checksum error: 0, rdba error: 0, soft corrupted: 0

python oracle_block_fix.py info datafile.dbf 3
# File: datafile.dbf
#   size: 65536 bytes, blocks: 8, block size: 8192, endian: big
# datafile header (block 1): ... csc=123456789 ...
# Block 3:
#   frmt=2 type=0x02(data) rdba=0x00400003 scn=100 seq=1 flg=0x00 chkval=0x14AA
#   tailchk: 0x01020FFF (computed 0x01020FFF) OK

python oracle_block_fix.py rdba 0x00400005      # → rfile=1 block=5
python oracle_block_fix.py makerdba 1,5         # → rdba=0x00400005
python oracle_block_fix.py parsenum c202        # → 2.0

# 修坏块（务必先复制副本）
cp datafile.dbf datafile.dbf.copy
python oracle_block_fix.py --yes repair block datafile.dbf.copy 3
python oracle_block_fix.py dbv datafile.dbf.copy
```

### 12.4 启动 Web 界面

```bash
python oracle_block_fix.py                       # 默认 8080，占用时自动探测 8080–8090
python oracle_block_fix.py web --port 9000       # 指定端口
```

浏览器打开 `http://127.0.0.1:8080`，进入**恢复控制台**（工作台 / 能力分组 / 任务中心 / 文件浏览）。
界面完全内嵌、无外部 CDN，可在离线事故现场直接使用。详见 [第 14 章](#14-web-界面与-api)。

## 13. 完整命令参考

### 13.1 信息查询

| 命令 | 参数 | 说明 |
|---|---|---|
| `version` | — | 版本、版权、Python 版本 |
| `help` | — | 全部命令帮助（`--debug help` 含隐藏命令） |
| `info` | `<file> [block]` | block 1 文件头；带 block 时追加该块 kcbh/tailchk/checksum |
| `hexdump` | `<file> <block>` | 十六进制转储 |
| `rdba` | `<hex>` | 解析 RDBA → rfile、block |
| `makerdba` | `<rfile,block>` | 由 rfile、block 拼 RDBA |
| `parsenum` | `<hex>` | 解码 Oracle NUMBER |
| `guess` | `<file>` | 探测块大小与端序 |
| `dbv` | `<file>` | 全文件体检，输出 4 类错误计数 |

### 13.2 坏块修复

| 命令 | 参数 | 说明 |
|---|---|---|
| `repair block` | `<file> [block...]` | 重算 rdba+tailchk+checksum；**不写块号时只扫描不修改** |
| `repair blkscn` | `<file> [block...]` | 修复 SCN 低于文件检查点 CSC 的块 |
| `tailchk` | `<file> <block>` | 强制重算块尾 4 字节 |
| `checksum` | `<file> <block>` | 重算并写回 chkval |

修复顺序保证 **checksum 最后计算**，以覆盖 rdba/tailchk 的改动。

### 13.3 字段修改

| 命令 | 参数 | 说明 |
|---|---|---|
| `modify` | `<file> <block> <field> <value>` | 修改任意字段（26 个，含别名） |
| `cvn` | `<value> <file>` | 兼容版本号 KCCFHCVN |
| `dbname` | `<value> <file>` | 数据库名（≤8） |
| `tsname` | `<value> <file>` | 表空间名（≤30） |
| `tsn` / `fno` / `rfn` | `<value> <file>` | 表空间号 / 文件号 / 相对文件号 |

**26 个字段（含别名）**

```
chk_bas|chkbas、chk_wrp|chkwrp、ccc、cpc、sta|fuzzy、cptime、
seq|seqkcbh、rdba|rdbakcbh、bas_kcbh、wrp_kcbh、rlc、rls_bas|rlsbas、
rls_wrp|rlswrp、crs_bas、crs_wrp、dbname、tsname、dbi、rdb、fsz、
fno、rfn、tsn、crt、cvn、csq
```

### 13.4 SCN 命令

> **注意参数顺序为 `<file> <scn>`**（早期文档的 `<scn> <file>` 已废弃）。

| 命令 | 参数 |
|---|---|
| `ckpscn` | `<file> <scn>` 检查点 SCN |
| `crsscn` | `<file> <scn>` 创建 SCN |
| `rlsscn` | `<file> <scn>` resetlogs SCN |
| `copyscn` | `<src> <dst>` 复制检查点 SCN + 时间 |

### 13.5 文件级操作

| 命令 | 参数 | 说明 |
|---|---|---|
| `copy` | `<src> <src_blk> <dst> <dst_blk>` | 复制块（dst 必须已存在） |
| `backup` | `<file> <block> [output]` | 备份块到 `bakblk/` |
| `restorehdr` | `<backup> <target>` | 从备份恢复 block 1 头 |
| `fill` | `<file> <size>` | 创建/扩展文件（K/M/G/T） |
| `fitsize` | `<file>` | 修正 `kccfhfsz = 块数-1` |
| `initfake` | `<file> [KEY=VALUE...]` | 写伪造文件头（**文件须已存在**，可用 `fill` 先建） |
| `fix block0` | `FILE=<path> BLKSIZE=n` | 重建块 0 OS 头 |

### 13.6 诊断与恢复

| 命令 | 说明 |
|---|---|
| `dumpsys <file>` | 由 block 1 生成 CREATE CONTROLFILE / DSR SQL |
| `dumpexp <file> [OUTPUT=dir]` | 解析经典 exp（`EXPORT:V`）与自定义容器 → CSV |
| `dumppump <file> [OUTPUT=dir]` | 解析 Data Pump（`MPFILE:V`，仅头信息） |
| `scandev <path...> [KEY=VALUE]` | 扫描磁盘/镜像中的 Oracle 块 → scan.json |
| `recoverdev <scan.json> [ID= DBNAME= OUTPUT= SKIPENCRYPTED=]` | 重建数据文件 |
| `scantab / undeltab / undeluser / undelbootstrap / undeldict` | 字典行扫描与恢复 |
| `markcorrupt <file> <block>` | 制造坏块（测试用） |

`scandev` 可选：`BLKSIZE`（默认 8192）、`MAXBLK`、`MINBLKS`、`ENDIAN=BIG|LITTLE`、
`AUSIZE`、`TAIL=STRICT|RELAXED`、`OUTPUT`。

### 13.7 行级卸载与字典扫描

| 命令 | 参数 | 说明 |
|---|---|---|
| `unload block` | `<file> <start> <end> [KEY=VALUE]` | 卸载块区间行数据（**须显式给 end**） |
| `unload table` | `<file> OBJ=<dataobj>` 或 `NAME=<name>` | 按数据对象号/表名卸载 |
| `unload user` | `<file> OWNER=<n> [DIR=]` | 卸载某用户全部表 |
| `unload segment` | `<file> SEGHD=<blk> [OBJ=]` | 按 extent map 卸载整段（**TRUNCATE 恢复**） |
| `dict scan` | `<file> [OUTPUT=csv]` | 启发式解析 obj$/tab$/col$ |
| `dict bootstrap` | `<file> [BLOCKS=]` | 转储 bootstrap$ 区域 |

公共 KEY：`OUTPUT`、`FORMAT=csv|sqlldr`、`TYPES=`（按 Oracle 类型码强制解码）、
`DELETED=yes`（**包含已删除行**）、`LIMIT`、`DIR`。

```
CSV 首列为 18 位扩展 rowid：
ROWID,COL_0,COL_1
AAAAAKAABAAAAAKAAA,12345,HELLO
```

### 13.8 extent（TRUNCATE 恢复）

```bash
python oracle_block_fix.py extent scan TBS.dbf.copy OUTPUT=ext.csv
python oracle_block_fix.py extent list TBS.dbf.copy SEGHD=128
python oracle_block_fix.py unload segment TBS.dbf.copy SEGHD=128 OBJ=18745 OUTPUT=out.csv
```

段头（type `0x0d`）的 extent map 自校验解析，兼容 len/dba 双序与多版本偏移，MSSM/ASSM 通用。

### 13.9 ASM 只读解析

```bash
python oracle_block_fix.py asm disk /dev/sde1
python oracle_block_fix.py asm scan /dev/sde1 OUTPUT=aus.csv
python oracle_block_fix.py asm extract /dev/sde1 AUSTART=2 AUCOUNT=10 OUTPUT=file1.dbf
```

### 13.10 文件头重建（零备份勒索恢复）

```bash
python oracle_block_fix.py rebuildhdr ORCL01.dbf.copy \
    VERS=19c DBNAME=ORCL AUTO=yes BLKSIZE=8192 CSC=888888
```

- `VERS=` 支持 `9i|10g|11g|12c|18c|19c|21c|23ai`
- `AUTO=yes`：扫描前 2000 个幸存数据块，按 `kcbh.rdba` 高 10 位投票推断 fno/rfn
- `BLKSIZE=`：文件头被破坏时自动探测不可靠，**务必显式指定**

### 13.11 BBED 兼容交互模式

```bash
python oracle_block_fix.py bbed FILENAME=SYSTEM01.dbf.copy [BLOCKSIZE=8192] [MODE=BROWSE|EDIT]
```

支持 `SET` / `MAP` / `DUMP` / `PRINT` / `EXAMINE`（含 `/r` 按 Oracle 行渲染）/
`FIND` / `SUM [APPLY]` / `VERIFY` / `MODIFY` / `ASSIGN` / `COPY` / `CORRUPT` /
`PUSH` / `POP` / `UNDO` / `REVERT` / `HELP` / `QUIT`。

与真 BBED 的差异（有意为之）：写操作走 `BlockIO` 安全路径并自动备份前像，
默认 BROWSE 只读，`SET MODE EDIT` 需口令确认。

### 13.12 MySQL 命令组

```bash
# binlog 事件与行映像
python oracle_block_fix.py mybinlog mysql-bin.000005 TYPE=Query,Delete_rows TABLE=emp LIMIT=50
# 可用 KEY：TYPE= TABLE= SCHEMA= LIMIT= POS= END= ROWS= OUT=

# DELETE 闪回
python oracle_block_fix.py myflash mysql-bin.000005 TABLE=emp COLS=id,name OUT=/tmp/undo.sql

# PITR（无备份时会明确告警并指引页级抢救）
python oracle_block_fix.py mypitr mysql-bin.000005 TABLE=emp ACTION=TRUNCATE \
    BACKUP=/tmp/full.sql START=mysql-bin.000005:1079 SCRIPT=/tmp/pitr.sh

# 表空间直读（无备份、无需 mysqld）
python oracle_block_fix.py mysql-recover unload t.ibd OUT=/tmp/t.sql
python oracle_block_fix.py mysql-recover scan  t.ibd
python oracle_block_fix.py mysql-recover desc  t.ibd
python oracle_block_fix.py mysql-recover recover t.ibd OUT=/tmp/t_rec.sql \
    RECOVER_DELETED=1 RECOVER_CORRUPT=1

# DROP 表恢复（v1.9 元数据链路，对齐 ibd2sql --scan-device）：
# 从残留 .ibd 的 SDI 页自动找回 表名/列定义/index_id，输出带表名的 SQL
python oracle_block_fix.py mysql-recover droptab /evidence/dropped.ibd OUT=/tmp/droptab

# 残页/雕刻/体检
python oracle_block_fix.py myscan  t.ibd COLS="id:int4!,name:varchar(50)" OUT=/tmp/s.csv
python oracle_block_fix.py mycarve /dev/sdb1 STEP=512 COLS="id:int4!,name:varchar(20)"
python oracle_block_fix.py mycheck /opt/mysql/data/ OUT=/tmp/check.txt
python oracle_block_fix.py myfix   r1.ibd PAGE=4 --force
```

> **`mysql-recover` 用 `OUT=`（不是 `OUTPUT=`）**；`myscan`/`mycarve` 用 `COLS=`。
> `COLS=` 格式为 `name:type`，`int4!` 的 `!` 表示有符号，主键后加 `!` 更稳妥。

### 13.13 Linux 误删恢复

```bash
# 止血
python oracle_block_fix.py linux-recover ro /data
python oracle_block_fix.py linux-recover ro /dev/sdb1

# 镜像（输出到外部介质）
python oracle_block_fix.py linux-recover image /dev/sdb1 OUT=/evidence/sdb1.img BS=4M

# 恢复：按元数据残留情况选路径
python oracle_block_fix.py linux-recover lsof NAME=ibdata1 OUT=/evidence/lsof   # 仍被进程持有
python oracle_block_fix.py linux-recover scan  /evidence/sdb1.img OUT=/evidence/scan  # inode/journal
python oracle_block_fix.py linux-recover carve /evidence/sdb1.img OUT=/evidence/carve TYPES=dbf,zip

python oracle_block_fix.py linux-recover types     # 查看 30 种支持的雕刻类型
```

可用 KEY：`OUT=` `TYPES=` `MINCONF=` `ALL=`（连"已占用"块一起扫）`NAME=` `BS=` `REPORT=`。

### 13.14 统一恢复调度（v1.9）

不管数据库在不在在线、在本地还是远程，一个命令自动探测并选路径：

```bash
# Oracle 在线（逻辑路径：flashback/logminer）
python oracle_block_fix.py recover-any oracle://sys:pwd@host:1521/orcl --scenario delete

# MySQL 在线（逻辑路径：binlog 闪回）
python oracle_block_fix.py recover-any mysql://root:pwd@host:3306/db --scenario delete --outdir /rec

# 离线文件（自动识别 oracle/mysql/ext4，走物理路径）
python oracle_block_fix.py recover-any /evidence/users01.dbf --scenario drop --outdir /rec

# 远程（SSH 冻结 + 拉镜像 + 本地物理恢复）
python oracle_block_fix.py recover-any ssh://root@host:22:/u01/oradata/users01.dbf --scenario truncate

# 只探测不执行（看路径规划）
python oracle_block_fix.py recover-any <target> --probe-only
```

`--scenario`：`delete|truncate|drop|corrupt|whole_db|fs_undelete|raw_carve`。`--cols` 离线手工指定列定义。详见 §21。

### 13.15 知识库（v1.9 联网学习）

```bash
python oracle_block_fix.py kb update           # 从 URL 拉取签名包到 ~/.ore/kb/ 缓存
python oracle_block_fix.py kb list             # 列出已加载签名(builtin + packs)
python oracle_block_fix.py kb info             # 知识库状态(缓存/包/URL/计数)
python oracle_block_fix.py kb export --out x.json   # 导出内置签名作样例包
```

离线优先：无缓存时用内置 30 种签名基线；有缓存时合并（包覆盖内置同名、新增异名）。`ORE_KB_URL` 或 `--url` 配置源。详见 §21.5。

### 13.16 全局选项与退出码

| 选项 | 说明 |
|---|---|
| `--debug` | 注册并显示隐藏的破坏模拟命令 |
| `--version` | 版本 |
| `-v` / `--verbose` | 冗余输出 |
| `--force` | 允许修改"原始"数据文件 |
| `--yes` | 自动确认交互提示 |

| 退出码 | 含义 |
|---|---|
| 0 | 成功 |
| 1 | IO/运行错误 |
| 2 | 参数错误 |
| 3 | 保护拒绝（未 FORCE / 交互取消） |

### 13.17 离线无字典命令补充（v2.2i）

只剩冷数据文件 / 磁盘残片（无实例、无备份、无日志、无字典）时的降级路径，全部只读，
输出写到 `OUTPUT=` / `--out` 指定位置。`aidbm` 即 `python oracle_block_fix.py` 或
自包含包 `./dist/aidbm` 的 CLI 入口。**原始取证模式不推断列边界与类型，产出不可直接导入**。

```bash
# DM8：离线 SYSTEM.DBF 字典
aidbm dmtables SYSTEM.DBF [--json]                       # 表目录，可疑布局标 SUSPECT
aidbm dmrecover MAIN.DBF DICT=SYSTEM.DBF TABLE=EMP OUTPUT=out.csv
aidbm dmrecover MAIN.DBF DICT=SYSTEM.DBF AUTO=1 OUTPUT=out
#   AUTO=1 按页头 storage id 归属字典表，输出 out.seg<id>.<表名>.csv + 置信度
#   既无 COLS 也无 DICT -> rc=2 并给出指引（保护路径）

# PG / KES：无 catalog、无 COLS 的原始元组取证
aidbm pgcarve <dev|img> --out raw.csv [--align 1]
#   CSV: _page,_page_offset,_offset,_state,_natts,_length,_text,_hex

# MySQL：无 SDI、无 COLS 的原始记录取证
aidbm myscan <t.ibd> RAW=1 OUT=raw.csv [ALL=1]
#   CSV: _page,_origin,_heap_no,_deleted,_format,_length,_text,_hex

# Oracle：无 SYSTEM.dbf / 无 OBJ / 无 NAME 的全表块卸载
aidbm unload table <file.dbf> ALL=1 OUTPUT=all.csv
#   CSV: ROWID,COL_0..COL_n,_OBJD（不声称表名/列名/类型）
```

171 内网真机五库复验（源文件 md5 全程未变）：DM `AUTO=1` 1675 行 / 28 个独立分段文件、
PG raw 413 行、KES raw 851 行（修复前 `pages_hit=0`）、MySQL `RAW=1` 10000 条、
Oracle `ALL=1` 267 行；全量回归 481/481（v2.2i 时点）。证据与缺陷修复记录见
`docs/recovery_report.md` v2.2i 章节；边界见 §19。

### 13.18 Oracle 无 SYSTEM 字典工作流参数（v2.2j）

SYSTEM 全丢、只剩业务 `.dbf` + 建表语句时的完整链路。全部只读，输出写到
`OUTPUT=` / `OUT=` 指定位置。

```bash
# 1. 目录盘点：按文件头 kcvfh 识别，不按扩展名
aidbm info <镜像目录>
#    file# / name / tablespace / blksz / path；出现 SYSTEM 会提示改走字典路径

# 2.（可选）控制文件清单 vs 磁盘实存
aidbm ctl parse <control01.ctl> DIR=<镜像目录>
#    MISSING（清单有、磁盘无）/ EXTRA（磁盘有、清单无）

# 3. 盲扫分段：按 dataobj# 登记 段号/块数/行数/列数/样本/NO_ROWS
aidbm unload table <file.dbf> ALL=1 SEGMENTS=1 OUTPUT=all.csv
#    -> all.segments.csv + all.samples.csv（每段 5 行样本）

# 4. 用建表语句精确解码某一段（填数字 dataobj#，不填表名）
aidbm unload table <file.dbf> OBJ=90751 DDL=<table.sql> \
       CHARSET=ZHS16GBK BLOBMAX=64 OUTPUT=t.csv
#    或手写列名：COLS=ID,CUR_ADDR,SCHOOL
#    或手工类型码（Oracle 内部码）：TYPES=2,1,1,12

# 5. 全量导出 + 回灌
aidbm unload table <file.dbf> OBJ=90751 DDL=<table.sql> \
       FORMAT=sqlldr OUTPUT=t.csv      # .dat + .ctl，含 TRAILING NULLCOLS
```

`DDL=` 解析标准 `CREATE TABLE`（引号列名、schema 前缀、`VARCHAR2(400)` /
`NUMBER(19,2)` / `TIMESTAMP WITH LOCAL TIME ZONE`、表级约束跳过），把列名映射到
Oracle 内部类型码：NUMBER=2、VARCHAR2=1、CHAR=96、DATE=12、TIMESTAMP=180/181/231、
CLOB=112、BLOB=113、RAW=23、LONG RAW=24、BINARY_FLOAT=100、BINARY_DOUBLE=101、
INTERVAL YM=182、INTERVAL DS=183（后四类由 133 真机 11g 校准，见 §13.21）。
XMLTYPE 等仍不支持的类型回落自动探测并逐列警告，不声称精确。`COLS=` / `TYPES=` 可分别覆盖
列名与类型码；`DDL` 中无列定义或 `CHARSET=` 未知名都会明确报错而不是静默继续。

行内列数与 DDL 列数不一致时会打印 `WARNING: ... column count different`，
短行补空、长行保留，必须用主键/样本人工复核后才能导入。

171 真机 `users01.dbf` 复验：`info <目录>` 在 11 个混合文件中按头识别 1 个业务
`.dbf`；`SEGMENTS=1` 登记 **19 个段 / 267 行**（含 78 列段）；`OBJ=63385` 用 4 列
DDL 精确解码；`CHARSET=ZHS16GBK` 强制生效、未知字符集 rc=2 拒绝；`.ctl` 含
`TRAILING NULLCOLS`；源文件 md5 未变。证据 `171:/opt/aidbm_test/out/v22j_run.log`。
171 无控制文件，`ctl parse DIR=` 只有合成回归用例覆盖。全量回归 496/496（skipped=10）。

### 13.19 Web/CLI 双入口与工作流补齐（v2.2k）

**架构**：`core/dual.py` 的 `DUAL` 注册表是唯一契约，每条能力登记
`(id, engine, cli, web, func)`；CLI `aidbm dual` 与 Web `POST /api/dual`
都调用 `core.dual.invoke()` —— 它构造一个 `SimpleNamespace`、执行
`cli.handlers.<func>` 并捕获 stdout。两侧共用同一个函数，因此不可能出现
「Web 有、CLI 没有」或「同一参数两边解码不同」。`aidbm dual list` /
`POST /api/dual/list` 输出对照表；`aidbm admin parity` /
`POST /api/dual/parity` 校验两侧都真实存在，要求 `missing=[]`。
当前 **94 项能力：74 个专用 Web 端点 + 20 个经通用桥可达**。

```bash
# CLI 侧
aidbm dual list                                   # 对照表 + 一致性自检
aidbm dual oracle.unload.table FILE=u.dbf OBJ=90751 DDL=t.sql CHARSET=ZHS16GBK
aidbm admin audit|license|instances|jobs|parity  # Web 管理能力的 CLI 镜像
aidbm admin web PATH=/api/oracle/workflow "ARGS=FILE=u.dbf OBJ=90751 PREVIEW=1"
aidbm workflow FILE=u.dbf OBJ=90751 DDL=t.sql PREVIEW=1     # 纯预览，不写盘
aidbm workflow FILE=u.dbf MATCH=1 DDLS=t1.sql,t2.sql         # 按列数建议表名
aidbm workflow FILE=u.dbf OBJ=90751 FORMAT=json OUTPUT=r.csv # JSON 证据导出
aidbm kbtables --pgdata /opt/Kingbase/ES/V9/data  # 金仓 CLI 别名（对齐 /api/kb/*）

# Web 侧（POST，x-www-form-urlencoded）
POST /api/dual            cmd=fs.carve&file=/dev/sdb1&OUT=/rec
POST /api/dual/list       能力对照表
POST /api/dual/parity     一致性自检
POST /api/info            file=<目录或文件>        目录按 kcvfh 盘点
POST /api/recover-any     TARGET=...&PROBE_ONLY=1  统一调度探针
POST /api/oracle/workflow FILE=...&OBJ=...&PREVIEW=1
POST /api/dm/fixredo      file=...&APPLY=1
```

**Web 侧补齐的既有能力参数**（之前被硬挡或缺失）：

| 端点 | 补齐内容 |
|---|---|
| `/api/unload` | `DDL= / COLS= / CHARSET= / BLOBMAX= / SEGMENTS= / ALL=`（走 `cmd_unload_*`，与 CLI 同一 handler） |
| `/api/ctl` | `DIR=` 控制文件清单 vs 磁盘实存 MISSING/EXTRA |
| `/api/mysql/scan` | `RAW=1` 原始记录字节取证 |
| `/api/pg/carve` | 省略 `cols` = 原始元组取证模式，新增 `align` |
| `/api/dm/recover` | `AUTO=1 / DICT= / LAYOUT= / CHARSET=`（走 `cmd_dmrecover`） |

**Web UI** 新增「双入口」导航组 6 张卡片：能力对照表、一致性自检、通用命令台、
目录盘点、统一恢复调度、Oracle 无字典直挖工作流；原有控制文件/MySQL 预览/
PG 雕刻/达梦挖掘卡片补齐上述参数。

**对照 pgder 文章剩余三项缺口，均做成双入口**：

- `FORMAT=json|txt`：`Unloader.FORMATS` 扩为 `csv/sqlldr/json/txt`；
  `workflow FORMAT=json` 或 `unload ... FORMAT=json` 均可导出（JSON 数组，
  每行 header→value；TXT 为 tab 分隔并转义）。
- `PREVIEW=1`：`Unloader.collect()` 只收集行不写盘，`workflow PREVIEW=1`
  返回结构化 `preview`，输出 `written=false`。
- `MATCH=1`：`workflow` 把每个段的 `cols` 与多个 DDL 的列数比对，输出
  `UNIQUE` / `AMBIGUOUS` / `NO_MATCH` 与候选表名。**列数相等只是建议，
  不证明表名归属**，须按主键/样本复核。

`recovery/workflow.py` 为共享引擎，`cmd_workflow` 与 `handle_oracle_workflow`
调用同一个 `run_workflow()`。全部操作对源 `.dbf` 只读。

**171 真机复验**：投送包 `dist/aidbm`（68 MB，本地/远端 md5 同为 `2463f572…`）
在 171 上由 CLI 与 Web 后端跑同一个 `users01.dbf`：`OBJ=63385` + 4 列 DDL 解出
17 行真实数据，`PREVIEW=1` 不写盘，`SEGMENTS=1` 登记 19 段，`MATCH=1` 输出
UNIQUE/NO_MATCH 候选；CLI 与 Web 的 JSON 产物 md5 同为 `8bb97168…`、CSV 产物
md5 同为 `8e744dfe…`；`md5sum -c` 源文件 `OK`。Web 侧由 `aidbm admin web` 在
同一进程内驱动 `ApiHandler`，验证 handler 语义一致，**未做浏览器登录→授权→POST
的 HTTP 会话端到端**。逐项证据见 `docs/recovery_report.md` v2.2k 章节。

### 13.19.1 持续优化（v2.2k+）

「parity `ok=true`」只证明两侧都存在，不证明语义一致；下列是复验与对照输出的
实测结果暴露出来的真实问题，均已修并配回归用例：

| 发现的问题 | 处置 |
|---|---|
| `admin jobs` / `admin instances` / `linux-recover types` 等模式分发能力经通用桥静默跑成默认模式（前者全跑成 audit） | `invoke()` 从注册表的 CLI 命令把子命令 token 注入 `args.mode`；新增「CLI 原生 vs 桥」逐能力一致性测试，以及 argparse 全部 76 个 dest 的默认值覆盖测试防漂移 |
| `POST /api/dual` 可绕过专用卡片的 danger 确认执行写操作 | 32 项写/破坏性能力要求 `CONFIRM=1`，`PROBE_ONLY=1` 只读探针豁免；`describe()` 暴露 `danger`，能力对照表标注并支持按 id/CLI/Web/引擎过滤 |
| `PREVIEW=1` 会把整表序列化进 Web JSON 响应 | 默认采样 20 行，`PREVIEWLIMIT=` 可调，`preview_truncated` / `note` 如实标注 |
| `FORMAT=json` 先构造全量 list[dict] 再 dump | 改逐行流式写，与 `json.dump(indent=2)` 字节兼容；`_collect_rows` 去掉 `final` 二次全表复制 |
| 真机 3 个 4 列段都报 `UNIQUE → MIME_TYPES`（误导） | 同一 DDL 被多个段命中时全部降级 `AMBIGUOUS`，输出 `reason` / `shared_segments` |
| `ARGS=` 按空格切分会切断含空格的路径 | `core.dual.parse_args_text()` 统一支持 `K=V` 与 JSON 对象，Web 通用命令台与 `aidbm admin web` 共用 |

危险清单是人工保守维护：`dmfixredo` / `mypitr` / `myflash` 的写动作由显式 `APPLY`
或执行参数开启，故不在清单内；专用 Web 端点仍靠授权 + UI 确认。清单不是完整
安全模型，详见 §19。

171 真机复验（`171:/opt/aidbm_test/out/v22k_opt/`，包 md5 `d7c7a57b…`）：修正后
`linux-recover types` / `admin jobs` 的 CLI 原生与通用桥输出 `diff` 一致；写类能力
经桥 rc=2 要求 `CONFIRM=1`、`PROBE_ONLY=1` 探针放行；`PREVIEWLIMIT=5` 只出 5 行并标注
截断；流式 JSON 与改造前 md5 同为 `8bb97168…`；`MATCH=1` 由 3 个误报 UNIQUE 变为
`5 AMBIGUOUS / 0 UNIQUE`；JSON 形式 `ARGS` 无损处理 `my ddl/` 与 `spaced path.csv`；
源文件 md5 未变。逐项证据见 `docs/recovery_report.md` v2.2k+ 章节。

### 13.20 无字典恢复能力补齐（v2.2k++）

「SYSTEM 全丢、连建表语句也没有」是比 §13.18 更坏的事故现场。本轮补三处
此前只能靠人工试错的解码能力，全部为 Web + CLI 双入口。

| 能力 | 之前 | 现在 | CLI | Web |
|---|---|---|---|---|
| 国家字符集 | `NCHAR`/`NVARCHAR2` 被 `CHARSET=`（数据库字符集）解码，ZHS16GBK 库里的 AL16UTF16 中文变乱码 | `NCHARSET=AL16UTF16` 独立 codec；布局含 N 列而未指定时**打印警告**，保持历史行为而不猜测 | `unload table ... NCHARSET=` | `/api/unload`、`/api/oracle/workflow` 的 `NCHARSET` |
| 无 DDL 列布局 | 必须手写 `TYPES=2,1,...` 才能读出可读值 | `INFER=1` 从**原始列字节**推断 NUMBER / DATE / TIMESTAMP / VARCHAR2 / RAW，逐列给置信度与理由，并据此解码导出 | `workflow ... INFER=1` | `/api/oracle/workflow` 的 `INFER` |
| 段→表归属 | 只比列数；共享 DDL 时全部 `AMBIGUOUS`，无任何区分信息 | 增加「推断类型 vs DDL 类型」吻合度 `type_agreement`；同一 DDL 的多个竞争段中若只有一个严格最高分，标 `preferred`（状态仍 AMBIGUOUS） | `workflow MATCH=1 INFER=1` | 同参数 |

```bash
# 连 DDL 都没有：按字节形状推断列类型并直接导出
aidbm workflow FILE=u.dbf OBJ=63385 INFER=1 PREVIEW=1
aidbm workflow FILE=u.dbf OBJ=63385 INFER=1 FORMAT=json OUTPUT=r.csv
# 有 DDL、库里有 NCHAR/NVARCHAR2
aidbm unload table u.dbf OBJ=63385 DDL=t.sql \
       CHARSET=ZHS16GBK NCHARSET=AL16UTF16 OUTPUT=t.csv
# 段归属：列数 + 类型形状双重证据
aidbm workflow FILE=u.dbf MATCH=1 INFER=1 DDLS=t1.sql,t2.sql
```

推断规则（`recovery/layout_infer.py`）刻意保守：可打印 ASCII 优先判文本
（避免把 `b"123"` 当成负数 NUMBER 的指数）；7 字节 DATE 与 7+4 字节 TIMESTAMP
按结构优先；inline LOB 形状与混合二进制留在 AUTO，不猜 CLOB/BLOB；NULL 不参与
计数；每列输出 `confidence` 与 `reason`。样本取单块行片，**链式行不重组**，
显式 `DDL=` / `TYPES=` 永远优先于推断。BINARY_FLOAT/BINARY_DOUBLE/INTERVAL 当时
缺真机字节证据，已在 §13.21 用 133 的 11.2.0.4 校准；`INFER=1` 仍不猜固定宽度
二进制（保持 RAW hex），须显式 `DDL=` / `TYPES=` 才能精确解码。

171 真机复验（`171:/opt/aidbm_test/out/v22k_recover/`，包 md5 `b2826904…`）：
`INFER=1` 一次扫描 19 段，`OBJ=63385` 的 4 列全部推为 VARCHAR2（0.85），与已知
DDL 一致；无 DDL 导出与显式 DDL 导出去掉表头后 `diff` 为 `VALUES_SAME`；标准 DDL
路径 JSON md5 与改造前同为 `8bb97168…`（零回归）；`MATCH=1 INFER=1` 对 3 个 4 列段
给出 `1.00 / 0.75 / 0.50`，1.00 的 63385 正是真机已确认归属的段；`NCHARSET=` 的
CLI/Web CSV md5 同为 `8e744dfe…`；源文件 md5 未变。逐项证据见
`docs/recovery_report.md` v2.2k++ 章节。

### 13.21 133 真机 11g 字节校准（v2.2k+++）

此前 BINARY_FLOAT / BINARY_DOUBLE / INTERVAL 不敢实现，理由是「没有真机字节证据」。
核对 `/etc/hosts` 后发现**本机就是 133**（`ora133` = `192.168.220.133`），运行着
11.2.0.4 `ORCL11G`（`ZHS16GBK` + `AL16UTF16`，1521 在听），无需绕到 171 的 19c。
在隔离表空间 `ORE_CAL_TS` 建 `ORE_CAL_TYPES` 写入 4 行可控值，checkpoint 后拷出
`ore_cal01.dbf`，用 `DUMP(col,1016)` 与块 132 的 row piece 三方对照。**SQL 真值 ↔
DUMP ↔ 块内字节逐字节一致。**

| 类型 | 磁盘 type# | 长度 | 真机字节（例） | 编码 |
|---|---|---|---|---|
| `BINARY_FLOAT` | 100 | 4 | `bf c0 00 00` = 1.5 | 非负：IEEE754 最高位置 1；负：按位取反 |
| `BINARY_DOUBLE` | 101 | 8 | `c0 09 21 f9 f0 1b 86 6e` = 3.14159 | 同上（64 位） |
| `INTERVAL YEAR TO MONTH` | 182 | 5 | `80 00 00 01 3e` = `+01-02` | u32 年加 `0x80000000` 偏移，月加 60 |
| `INTERVAL DAY TO SECOND` | 183 | 11 | `80 00 00 01 3e 3f 40 a1 d9 50 50` = `+01 02:03:04.567890` | 日同上；时/分/秒加 60；纳秒加 `0x80000000` |
| `NCHAR` / `NVARCHAR2` | 109 / 119 | 变长 | `4e 2d 65 87` = 中文 | **AL16UTF16 是大端**；NCHAR 空格补齐定长 |
| in-row `CLOB` / `BLOB` | 112 / 113 | 36 + n | `00 54 ...` | 36 字节 locator，offset 26 大端 u32 长度，offset 36 载荷；CLOB 为 AL16UTF16 |

> `DUMP` 对 SQL **字面量**报的是 PL/SQL 码（TIMESTAMP=187、IYM=189、IDS=190），
> 与磁盘 type# 不同；只有**表列**的 DUMP 才能作证据（另：DUMP 的 DATE=13 / 磁盘=12）。

**本轮修掉的四个真实缺陷**

1. `ddl.py` 把 `BINARY_FLOAT`/`BINARY_DOUBLE` 映射为 `0`（AUTO），且未识别下划线
   的真实写法以及 `INTERVAL ... TO ...` 的两个精度括号。
2. `ORACLE_CHARSETS["AL16UTF16"]` 错为 `utf-16-le`；v2.2k++ 用合成的 LE 字节
   自测，把错误假设固化进了测试。真机是 BE，另补 `AL16UTF16LE` → LE。
3. `decode_column_value()` 把**文件头字节序**传给 TIMESTAMP 小数秒；Linux 11g
   文件探测为 `<`，`.123456` 被解成 `.013261`。Oracle 内部标量是固定网络序。
4. `decode_inline_lob()` 只认合成的 `[u32 len][u32 csid][data]`；真实 11g 是
   36 字节 BASICFILE locator，此前整列回退 hex。

**保守边界**：`INFER=1` 对固定 4/8/5/11 字节仍给 `RAW` + hex，并在 reason 里
提示「可能是 BINARY_FLOAT/…，需 `DDL=`/`TYPES=`」；固定宽度二进制无法与 RAW
可靠区分，绝不凭形状猜业务数据。out-of-row LOB 已在 §13.23 于单文件 11g BASICFILE
范围内支持，XMLTYPE 仍未支持。

**验证**：`tests/test_oracle_11g_type_bytes.py` 15 个用例（真机字节常量 + 可选
`ORE_ORA11G_CAL_DBF` 端到端）；设置该变量后 `workflow OBJ=87970 CHARSET=ZHS16GBK
NCHARSET=AL16UTF16 PREVIEW=1` 解出 4 行全列，与 SQL 真值逐项一致。全量 571/571 OK（v2.2k+++ 当时基线）。

---

### 13.22 PG16 真机字节校准（v2.2k++++）

上一轮只校准了 Oracle；核对后发现**本机 133 就跑着 PG16.2 / MySQL 8 / Redis /
MongoDB**。本节把 Oracle 那套「SQL 真值 → 元数据 → 真实页字节 → 项目自己的解码器」
证据链复用到 PG：隔离表 `ore_pg_cal`（20 列、6 行），CHECKPOINT 后拷出堆页
`base/5/49152`，逐列与 `psql` 真值对照。

| 缺陷 | 真机字节 | 症状 → 修复 |
|---|---|---|
| `HeapTuple.null_bitmap()` 偏移 | `hoff=32`、真实 bitmap 在 offset 23 = `01 80 06` | 旧代码读 `hoff-nbytes` 命中对齐 padding，含 NULL 的元组**整行被判 NULL**；改为固定 offset 23（`HEAP_HASOID_OLD` 时 +4） |
| `decode_numeric` 负 weight | `7e a3 64 00` = `-0.000001`（weight=-2） | 少补 `(-weight-1)` 组零 → `-0.010000`；已补 |
| `char(n)` / bpchar | `61 62 20 20` = `ab  ` | OID 1042 无分支 → hex；登记 `T_BPCHAR` 并按文本解 |
| `inet` | `02 18 c0 a8 01 0a` = `192.168.1.10/24`、`03 40 20 01 0d b8 ...` = `2001:db8::1/64` | 旧分支要求 `len==7` 且索引 `data[7]`（必越界）→ 全部 hex；按 `[family][bits][4/16 地址]` 重写，默认掩码省略 |
| `jsonb` | 6 个真实容器，如 `01 00 00 20 \| 01 00 00 80 \| 03 00 00 00 \| 6b e5 80 bc` | 磁盘**没有 1 字节版本头**，旧解析起点偏移 1 字节产出乱码；按 4 字节容器头 `flags<<28\|count` + JEntry（对象所有 key 在前、value 在后，`typ&0x8` 表示累计结束偏移）重写，结构异常如实回退 hex |

`tests/test_pg_real_bytes.py` 用上述真机字节常量 + `ORE_PG16_CAL_HEAP` 端到端
钉死 6 行全类型解码；全量 580/580 OK。

**本轮未完成**（已在 `docs/recovery_report.md` 逐项列出）：MySQL 字符集方向映射
无字节级回归（本机实例缺 SQL 凭据）、DM `_dm_number` 无真机夹具且两条解码路径
`utf-8`/`gbk` 不一致、KES 专属类型的其他字节路径仍待校准。Oracle out-of-row
LOB 段页重组已在 §13.23 完成、KES `int16`(4659) 已在 §13.24 完成，均不再列为
未完成项。

---

### 13.23 11g out-of-row BASICFILE LOB 真机重组（v2.2k+++++）

承接 §13.22 启动的下一步。校准表 `ORE_CAL_LOB_OUT`（dataobj# 87983，
`lob(...) store as (disable storage in row)`、chunk 8192），SQL 真值
`CL = 5000 个 X / 3000 个 Z`、`CB = 5000 个 0x59 / 空`；副本
`ore_cal_lob01.dbf` md5 `92fbc32a4aab4c45c4021d92b0ec1350`。

| 结构 | 真机字节 | 含义 |
|---|---|---|
| 20 字节 locator | `005400010208800000020000000100000024d5e3` | offset 4 = `0x02` CLOB / `0x01` BLOB；offset 5 = `0x08` out-of-row（in-row 为 `0x0c`）；offset 16..19 = 4 字节 BE LOB id。**无长度、无载荷** |
| LOB 数据块 | kcbh type `0x28`，如 block 140/141/142/156 | offset 30 = LOB id（BE u32）、offset 44 = 片序号（native u32）、offset 56 起为载荷至 `block_size-4`（8K 页 = 8132 字节/片）；CLOB 为 UTF-16 BE，末片补 `00 20`，BLOB 补 `00` |
| LOB 索引块 | kcbh type `0x06`、ktbbh.typ=2，如 block 147/163 | 相对 4 字节 LOB id `p`：`p-31` = 末片有效字节数（u16 BE）、`p-23` 起 = 片 rdba 列表（u32 BE，`0` 结束）。总长 = `(片数-1)*8132 + 末片字节数` |

`recovery/outrow_lob.py` 的 `LobResolver` 惰性扫描当前数据文件，按 LOB id
收集 `0x28` 块、从索引取长度与片顺序，并交叉校验每个 rdba 与片序号；
任一不一致即返回 `None`，`decode_column_value(..., lob_resolver=)` 保持
`0x…` hex，**不靠填充猜长度**（真实值可能就以空格/NUL 结尾）。`Unloader`
一次卸载只扫描一遍，非 LOB 表零开销。

`tests/test_oracle_11g_outrow_lob.py`（13 用例）：真机 locator 常量、
结构回归（片序/缺片/空 LOB/坏 UTF-16/`BLOBMAX`/kind 不符），以及
`ORE_ORA11G_OUTROW_DBF` 端到端 4 个 LOB 与 SQL 真值逐项一致。
全量 593/593 OK（本阶段基线；§13.24 后为 598/598）。

**边界**：仅单数据文件、11.2.0.4 BASICFILE、LOB 索引与全部数据片在同一
文件且完整；SECUREFILE、跨文件 LOB、索引损坏、无 `DDL=`/`TYPES=`（20 字节
locator 不会被自动探测当业务值）仍回退 hex。

---

### 13.24 KES `int16`(4659) 真机字节校准（v2.2k++++++）

按 §13.22 的未完成清单继续推进非 Oracle 库。171 的 KingBaseES V009R003C011
（:54321）可经 PG 协议登录；建隔离表 `ore_kes_cal(id int, v int16)` 插入 6 行
可控值，`pg_attribute` 元数据 `attlen=16 / attalign=d / attbyval=f / atttypid=4659`，
`CHECKPOINT` 后只读复制堆页 `base/12896/122980`（md5
`de59f191bc8ff25ef1062b65b203f890`）。

| SQL 真值 | 真机 16 字节 datum（LE 十六进制） |
|---|---|
| `0` | `00000000000000000000000000000000` |
| `1` | `01000000000000000000000000000000` |
| `-1` | `ffffffffffffffffffffffffffffffff` |
| `170141183460469231731687303715884105727` | `ffffffffffffffffffffffffffffff7f` |
| `-170141183460469231731687303715884105728` | `00000000000000000000000000000080` |
| `123456789012345678901234567890` | `d20a3f4eeee073c3f60fe98e01000000` |

结论：`int16` 是 **16 字节小端有符号 128 位整数**（不是 numeric、不是 varlena）。
此前 `KES_TYPE_NAMES` 只登记了名字，`decode_by_oid()` 没有分支，整列回退
`\\x…` hex。新增 `T_INT16` / `decode_int16()` 与 OID 分派；短于 16 字节的
datum 不补零凑数、保持 hex。`RowDecoder` 用真实 `align='d'` 元数据解 6 行，
与 SQL 真值逐项一致。`tests/test_kes_int16_real_bytes.py`（5 用例，含
`ORE_KES_INT16_HEAP` 真机堆页端到端）；全量 598/598 OK。

**边界**：仅在 KES V9R3C011 的 `int16` 上校准；其他 KES 专属类型（tinyint 等）
沿用既有路径，未逐一真机复验。MySQL / DM / Redis / MongoDB 仍未完成真机字节校准。

---

### 13.25 对齐专项：实现 / 文档 / 双入口一致性（v2.2k+++++++）

「功能已做、但描述或入口没跟上」比缺功能更危险：使用者按文档传参却静默
失效。本轮用只读盘点逐项定位后收敛，并把每一类漂移写成可失败的回归。

| # | 不对齐点 | 修复 |
|---|---|---|
| 1 | `core/capabilities.py` 自称 single source of truth，却只写到 in-row LOB、KES int16 仍回退 hex、DM 示例写 `--charset utf8` 而 CLI 默认 `gbk` | 补齐 out-of-row BASICFILE LOB（含边界）、KES int16、workflow 全套参数；DM 示例改为 `CHARSET=gbk` |
| 2 | `parity_report()` 只校验 CLI 命令 / Web 端点 / handler **是否存在**，`ok=true` 看不见参数丢失；`/api/unload` 少转发 `BLOCKS`/`SEGHD` | 转发键提为 `web.api.UNLOAD_FORWARD_KEYS` / `DM_FORWARD_KEYS` 常量并补齐；新增 `core.dual.parameter_report()`，把 `parameter_drift` / `parameters_ok` 并入 `parity_report()` |
| 3 | DM `LAYOUT=dmdul` 的 `decode_row()` 硬编码 utf-8、无 charset 参数，而 `decode_row_real()` 用 `CHARSET=`（默认 gbk）；Web 直接扫描默认 `dmdul`，CLI 默认 `real` | `decode_row(body, cols, charset)`；`carve.py` 把同一 charset 传给两条路径；Web 直接扫描显式传 `layout=real` / `charset=gbk`；固定 `char(n)` 也统一解码为文本 |
| 4 | MySQL `innodb.py` 按 collation 走 `decoders.decode_text`，`binlog.py` 7 处硬编码 `.decode("utf-8")`；无 `CHARSET=` 入口 | 新增 `decode_text_strict()` 共用同一 codec 表；binlog 文本/列名/JSON 标量全部改走该入口；`CHARSET=` 贯通 `binlog` / `myflash` / Web |
| 5 | `workflow --help` 只列 8 个参数（实际 23 个）；`pgrec/recover.py` 留着与 `att_align_pointer` 语义不同的死 `_align_up` | 帮助补齐全部 `WORKFLOW_KW`；删除死函数并合并重复 import；历史报告中的「边界不变」加「该版本时点」限定 |

`tests/test_alignment.py`（14 用例）覆盖：能力矩阵关键字、CLI 帮助覆盖
`WORKFLOW_KW` 全键、参数漂移自检（含故意删掉 `NCHARSET` 后必须报错）、
DM 两条布局 / Web 直接扫描的 gbk 中文一致、MySQL 严格与宽松解码共用
codec 表、utf16/utf16le 字节序方向、binlog 列值按 `CHARSET=gbk` 解出中文。
全量 612/612 OK（skipped=10）。

**边界**：`parameter_report()` 目前只覆盖两条「专用 Web 端点 → CLI handler」
桥（oracle.unload / dm.dmrecover），其余能力的参数一致性仍靠各 handler
白名单与端点测试；MySQL binlog 的 `CHARSET=` 是 reader 级全局 codec
（ROW 镜像不带列级 collation），不能替代 SDI/collation 推断；DM 的
`decode_row()` 直接调用时仍保留 utf-8 默认以兼容 legacy 契约。

### 13.26 恢复结果详细台账与页面入口收敛（v2.2k++++++++）

**缺陷**：平台成功恢复数据后，只留下结果文件和内存中的 `Job`，没有可追溯的
详细记录 —— 事后无法回答「哪份证据恢复了哪张表、多少行、输出文件校验值是
多少、当时传了什么参数」。`core/recovery_store.py` 原有能力仅 `new_run_dir()`
与 `write_text()`，且只有 Web 的 5 个端点使用；CLI 完全不走标准化运行目录。

**统一落账三入口**（避免某个端点悄悄漏记）：

| 入口 | 位置 | 采集方式 |
|---|---|---|
| CLI | `cli/commands.py::CliRunner.run()` 的 `finally: _ledger()` | 从 argparse namespace + `KEY=VALUE` tokens 取源文件与输出；`KEY=VALUE` 展开成可检索参数 |
| Web | `web/api.py::ApiHandler.handle()` 成功后唯一钩子 | `LEDGER_ROUTES` 白名单；从结果 dict 与 form 提取 `rows` / `output` / `ctl` / `run_dir`，成功响应注入 `recovery_id` + `manifest` |
| 后台任务 | `web/jobs.py::JobManager.submit()` 成功分支 | 在发布 `status=done` **之前**落账（消除轮询竞态），带 `job_id`；纯诊断任务不记 |

**记录内容**：`<run_dir>/manifest.json`（结构化）+ `manifest.txt`（人读）+
`<base>/ledger.jsonl`（全局索引）。字段含稳定记录 ID、时间、状态
（success / preview）、引擎、动作、入口、库/表、源文件 path/size/mtime/
head_md5、每个输出文件 path/size/行数/全量 md5、恢复行数、输出字节、脱敏
参数、引擎统计、耗时、任务 ID。为避免大数据文件阻塞恢复，≤64 MiB 输出做
全量 md5，更大文件只取首 1 MiB 并在 `md5_scope` 明确标注；>256 MiB 不统计
行数。落盘失败只写 `ledger_error`，**绝不中断恢复本身**。

**查询与展示**：`aidbm recoveries [--engine ... --action ... --status ...]
[--format json]` / `aidbm recoveries --id <ID>`；`POST /api/recoveries`
（`ID=` / `ENGINE=` / `ACTION=` / `STATUS=` / `SUMMARY=1`）；Web「总览 →
恢复记录」面板含累计摘要、过滤表格、单笔完整明细弹窗、JSON 导出，工作台
首屏显示最近 5 条。能力登记为 `platform.recoveries` 并同步进 `core.dual`
注册表（95 项 / 75 专用端点 + 20 桥），`/api/dual` 桥接的 `ID`/`ENGINE`/
`ACTION` 从 meta 过滤中例外放行，保证「注册了就真的能用」。

**页面功能项探索结论**：`双入口 · v2.2k` 是内部版本化术语，用户无法理解。
① 能力对照表、② 一致性自检、③ 通用命令台属于内部自检，从工作台导航移除，
**底层 `GET/POST /api/dual*` 与 `aidbm dual list` / `aidbm admin parity`
全部保留**；④ 目录盘点、⑤ 统一恢复调度、⑥ 无字典直挖是真实业务能力，
改名为「数据文件目录盘点 / 自动探测并规划恢复 / Oracle 无字典直挖导出」
并归入「恢复调度」分组。`web/server.py` 的审计豁免同步加入 `/api/recoveries`，
避免查询台账本身产生审计噪声。

`tests/test_recovery_ledger.py`（14 用例）覆盖 manifest/JSONL 字段与 md5、
参数脱敏、大文件 head-hash、结果提取器不把源文件当输出、CLI/Web/Job 三条
入口自动落账、预览不伪造输出、失败与查询不污染台账、CLI 命令与桥接查询
过滤真实生效、底层 API 保留而 UI 分组移除。全量 **626/626 OK
（skipped=14）**。

**历史回溯**：台账建立前平台已经产出过大量标准化运行目录，但没有明细。
`aidbm recoveries --backfill`（`core.recovery_store.backfill_run_dirs()`）扫描
`~/aidbm/recovery/<ts>_<engine>_...`、跳过已有 `manifest.json` 的目录、为空目录
跳过，按**现存文件**登记 size/行数/md5，并明确写 `status=legacy`、
`origin=backfill`、`rows=null`、`source_files=[]`、`params={}` 与
「当时平台未记录源文件与参数；恢复行数未推断」的说明 —— 不把猜测包装成
事实。幂等，可重复执行；`--dry-run` 由函数参数 `dry_run` 提供。

**边界**：台账只记录「产生恢复数据」的白名单端点，诊断/授权/轮询不记；
CLI handler 只打印 stdout 不返回结构化结果，故 CLI 记录的 `rows` 可能为空，
精确行数以输出文件的 `lines` 为准；`PREVIEW=1` / `PROBE_ONLY=1` 记为
`status=preview` 且不带输出文件。

---

## 14. Web 界面与 API

统一 JSON 壳：`{"ok": bool, "code": int, "data": ..., "message": str}`。
v2.2k 起的全部新端点、Web/CLI 双入口注册表与通用命令台见 §13.19；
所有 `POST /api/*` 自动获得认证 + 授权 + 审计（审计中文名在 `web/server.py`）。

### 14.1 界面

单页控制台（内联 CSS + 原生 JS，**无 CDN、无构建**），深色/浅色可切换：

| 区域 | 说明 |
|---|---|
| **工作台** | 事故现场标准流程（止血→镜像→恢复）一键跳转、能力总览、**恢复路径速查表**、最近恢复记录摘要 |
| **恢复记录** | 成功恢复的逐笔台账：累计行数/字节、按引擎/状态/动作过滤、输出文件 MD5、单笔完整明细（源文件·参数·耗时·任务 ID）、JSON 导出 |
| **侧边栏** | 按能力分组：诊断 / 修复 / 数据抢救 / 磁盘与文件 / MySQL |
| **文件栏** | 全局目标文件路径 + 目录浏览选择（`/api/listdir`）+ 一键载入信息 |
| **面板区** | 每个能力一个表单面板，参数带提示；危险操作（写盘）二次确认 + FORCE 开关 |
| **任务中心** | 长任务（扫描/雕刻/镜像）后台执行，**进度条 + 实时日志 + 结果**，可取消 |
| **结果区** | 恢复结果以表格呈现（类型/大小/置信度/段数/碎片/输出路径），其余为 JSON |

> 界面由声明式 `PANELS` 配置驱动，新增能力只需改配置，无需改标记。

### 14.2 端点（共 35 个，除 `/api/version` 为 GET 外均为 POST）

```
GET  /api/version
POST /api/load      /api/listdir   /api/copy      /api/backup
POST /api/repair    /api/tailchk   /api/checksum  /api/modify
POST /api/fixblock0 /api/scandev   /api/recoverdev
POST /api/unload    /api/dict      /api/extent    /api/asm      /api/rebuildhdr
POST /api/linux/types  /api/linux/scan  /api/linux/carve
POST /api/linux/image  /api/linux/lsof  /api/linux/ro
POST /api/mysql/binlog /api/mysql/flash /api/mysql/pitr
POST /api/mysql/recover /api/mysql/scan /api/mysql/carve
POST /api/mysql/check   /api/mysql/fix
POST /api/job/submit  /api/job/status  /api/job/list  /api/job/cancel
```

### 14.3 长任务异步化

磁盘扫描、文件雕刻、镜像制作可能耗时数小时，因此提供任务队列：

```bash
# 提交任务（立即返回 job id，不阻塞）
curl -X POST -d "task=linux.carve&file=/evidence/sdb1.img&OUT=/usb/out" \
     http://127.0.0.1:8080/api/job/submit

# 轮询状态（status: queued|running|done|error|cancelled；progress=-1 表示不定进度）
curl -X POST -d "id=<job_id>" http://127.0.0.1:8080/api/job/status

curl -X POST http://127.0.0.1:8080/api/job/list      # 任务列表
curl -X POST -d "id=<job_id>" http://127.0.0.1:8080/api/job/cancel
```

支持的 `task`：`linux.carve` `linux.scan` `linux.image` `scandev` `recoverdev`
`repair.scanall` `unload` `extent.scan` `dict.scan` `asm.scan`
`mysql.recover` `mysql.scan` `mysql.carve` `mysql.check` `mysql.flash` `mysql.binlog`

> 全部 35 个端点已用真实 HTTP 请求验证：均返回规范 JSON，
> 保护拒绝/缺参数场景返回对应错误码（`3` / `2`）而非崩溃。
> 异步任务已验证「提交 → 轮询 → 完成 → 返回结果」全链路。

## 15. 端到端实战场景

### 场景 A：坏块体检与修复

```bash
cp ORCL01.dbf ORCL01.dbf.copy
python oracle_block_fix.py dbv ORCL01.dbf.copy
# tailchk error: 1, checksum error: 1, rdba error: 0, soft corrupted: 0
python oracle_block_fix.py --yes repair block ORCL01.dbf.copy 5 6 7
python oracle_block_fix.py dbv ORCL01.dbf.copy
# tailchk error: 0, checksum error: 0, rdba error: 0, soft corrupted: 0
```

### 场景 B：文件头被破坏（无备份）

```bash
cp ORCL01.dbf ORCL01.dbf.copy
python oracle_block_fix.py rebuildhdr ORCL01.dbf.copy VERS=19c DBNAME=ORCL BLKSIZE=8192 AUTO=yes
python oracle_block_fix.py dbv ORCL01.dbf.copy
python oracle_block_fix.py unload block ORCL01.dbf.copy 100 200 OUTPUT=salvage.csv DELETED=yes
```

### 场景 C：TRUNCATE 后抢救（无备份）

```bash
python oracle_block_fix.py extent scan TBS.dbf.copy OUTPUT=ext.csv
python oracle_block_fix.py extent list TBS.dbf.copy SEGHD=128
python oracle_block_fix.py unload segment TBS.dbf.copy SEGHD=128 OBJ=18745 OUTPUT=recovered.csv
```

### 场景 D：数据文件被误删（ext4）

```bash
python oracle_block_fix.py linux-recover ro /data                       # ① 止血
python oracle_block_fix.py linux-recover image /dev/sdb1 OUT=/ev.img BS=4M   # ② 镜像
python oracle_block_fix.py linux-recover carve /ev.img OUT=/ev/out TYPES=oracle  # ③ 雕刻
md5sum /ev/out/*                                                        # ④ 校验
```

### 场景 E：MySQL 误删（无备份）

```bash
# 无 binlog：直接页级抢救
python oracle_block_fix.py mysql-recover recover orders.ibd \
    DB=shop TABLE=orders RECOVER_DELETED=1 OUT=/ev/orders.sql

# 有 binlog：闪回
python oracle_block_fix.py myflash mysql-bin.000005 TABLE=orders OUT=/ev/undo.sql
```

### 场景 F：勒索加密（无备份）

```bash
python oracle_block_fix.py scandev /dev/sdb1 BLKSIZE=8192 OUTPUT=scan.json
python oracle_block_fix.py recoverdev scan.json DBNAME=ORCL SKIPENCRYPTED=yes OUTPUT=ORCL01.dbf
python oracle_block_fix.py rebuildhdr ORCL01.dbf VERS=19c DBNAME=ORCL BLKSIZE=8192 AUTO=yes
python oracle_block_fix.py dbv ORCL01.dbf
```

## 16. 安全与保护机制

1. **FORCE 保护**：修改"原始"文件被拒绝（退出码 3）。判定为副本的条件：
   文件名含 `.copy`，或以 `.bak` / `.orig` 结尾，或位于 `bakblk` / `backup` / `bak` 目录。
2. **自动备份**：写入前备份原块到 `bakblk/{文件名}_blk{块号}_{时间戳}.bin`（重名追加 `_1`）。
3. **交互确认**：`Confirm repair block N? (Y/YES to proceed):`；`--yes` 跳过。
   注意**备份在确认之前已写入**，取消也能保留原块。
4. **大文件安全**：按块 seek 读写，整文件不入库。

## 17. 常见问题

| 现象 | 处理 |
|---|---|
| `Refusing to modify an original datafile...`（退出码 3） | 先 `cp` 副本，或加 `--force` |
| `Confirm repair block N?` 卡住 | 输入 `Y`/`YES`，或加 `--yes` |
| `Error: file not found` | 路径错误；`copy` 要求目标文件已存在；`initfake` 要求文件已存在（先用 `fill`） |
| `block 1 is not a datafile header` | 头损坏：先 `fix block0`，再 `restorehdr`/`initfake`/`rebuildhdr` |
| `unload block ... invalid int value` | `unload block` 必须显式给 `end`（如 `4 4`） |
| `unknown option: OUTPUT=` | `mysql-recover` 用 `OUT=`；`myscan`/`mycarve` 用 `COLS=` |
| 8080 被占用 | 自动探测 8080–8090，或用 `web --port` |
| MySQL 已删行抢救数量不稳定 | purge 线程竞态：**先冻结实例/停写**再抢救 |

## 18. 开发与测试

```bash
cd oracle_block_fix
python -m unittest discover -s tests -v
# Ran 580 tests → OK (skipped=10)
```

样例数据由测试代码程序化构造，无需真实 Oracle 文件；MySQL 用例在真实 8.0 实例上运行。

**真实性 e2e（真机真数据，无 mock）**

| 文件 | 链路 |
|---|---|
| `test_oracle_offline_e2e.py` | **Oracle 离线**：真 11g 建表插 20 行（含 GBK 中文）→ CHECKPOINT + SUSPEND 拷数据文件 → Unloader 离线卸载（OBJ= 过滤，无需字典）→ 与 SELECT 真值逐行比对；DELETE 3 行 → DELETED=1 卸回 20 行（死元组找回） |
| `test_pg_recovery_e2e.py` | **PG 离线**：自动 initdb 起真 PG16 → 建表 20 行（含中文）→ DELETE 3 → 干净停库 → decode_file 死元组恢复（17 live + 3 deleted 状态逐行校验）== 真值；pgcarve 对齐网格/字节级扫描均与真值一致 |
| `test_block_scan_deep.py` | **纯块扫描（零挂载）**：合成原始 blob——InnoDB 表空间散落 → 按页号重装字节一致 → 行级卸载；丢一页 → 前缀重装保留；Oracle 16K 数据文件按 rdba 重装字节一致；校验和损坏页行抢救；PG 非对齐页字节级扫描；scandev 自动块大小 + 重建文件带回文件头 |
| `test_linux_fs_deep.py` | 真 ext4：主超级块毁/组描述符毁 → 备份回退恢复；真 rm → journal 重建**原文件名+inode**；真 MySQL .ibd 删除 → 雕刻重装（md5 一致）→ mysqlrec 按行卸载 == 真值；Oracle .dbf 分片重装字节一致 |
| `test_mysql_binlog_e2e.py` | 连真实 MySQL 8.0（ROW binlog）→ 挖 binlog → **undo 回放恢复基线 / forward 回放复现真值（互逆闭环）**；误删行找回；中文/NULL/特殊字符字节一致 |
| `test_oracle_online_e2e.py` | 连真实 11g 实例（sys/sysdba）→ 真实误删 → Flashback 挖 undo → 回放 → 全表与真值严格比对；probe 识别在线实例 |
| `test_mysql_recovery.py` | 真实 8.0 实例：SDI 字典直读卸载、已删行抢救（读视图阻塞 purge）、页扫描报告 |

> e2e 前置：`mkfs.ext4/mount/losetup`（root）、`/usr/local/mysql`、sqlplus +
> `oracle://sys@//127.0.0.1:1521/orcl11g`；缺环境自动 skip。
> Oracle e2e 的验证表 `SYS.ORE_E2E_DEL` 首次创建后需等待 SCN<->TIME 映射窗口
> （~6 分钟，一次性），表持久保留供后续运行复用。

**项目结构**

```
oracle_block_fix/
├── oracle_block_fix.py     入口（argv → CLI / Web）
├── core/                   块解析层（blockio / oracle / header / constants / rowdata）
├── repair/                 修复算法层（engine / modify）
├── recovery/               扫描重建层（scandev / recoverdev / dictrec / expparse / asm /
│                           unloader / extent + v1.9 orchestrator / remote）
├── mysqlrec/               MySQL/InnoDB（innodb / binlog / recover / carve / frm / sdi /
│                           pitr / flashback + v1.7 decoders / rowfmt / pagereader / lob）
├── linux_recovery/         ext4 恢复（ext4_undelete / carve / lsof_recover / safety）
├── cli/                    命令行（commands / handlers / bbed）
├── web/                    Web（server / api / static_index）
├── tests/                  自动化测试（580 用例，含真机 e2e）
└── build/                  PyInstaller 双平台 spec
```

## 19. 已知限制

- **`dumpexp` / `dumppump`**：经典 exp 提供头/元数据与 per-table CSV；
  Data Pump 格式私有，仅识别头/版本（行数据需 impdp 或挂库）。
- **`undel*` 字典恢复**：基于行头启发式，真实生产字典可能需按版本校准。
- **`fix block0`**：重建的 OS 头为最佳努力实现，非官方格式。
- **`repair blkscn`**：`wrp` 仅 2 字节，超大 CSC 的 wrap 会被截断。
- **`recoverdev`**：重建文件缺 block 1 头，需 `restorehdr` / `initfake` / `rebuildhdr` 补头。
- **雕刻重组**：仅带块内标识符的格式（Oracle rdba、InnoDB 页号）支持碎片重组；
  png / zip 等流式格式只恢复首个连续段。
- **未落盘即删除**（无 fsync）物理上无法恢复。
- **`info` 对损坏头**会打印 `Error:` 但退出码为 0（脚本判失败需注意）。
- **长任务**：TB 级扫描暂不支持断点续跑（见路线图）。
- **无字典降级**（`pgcarve` 省略 `--cols`、`myscan RAW=1`、`unload table ALL=1` 不带 `DDL=`）：
  只输出原始行/元组字节、页偏移与属性数，**不推断列边界和类型**，产出不可
  直接导入；拿到列布局后须用 `--cols` / `COLS=` / `DDL=` 重跑。MySQL 每页最后一条
  记录因堆链终止使用有界字节窗口，输出列已如实标注。
- **DM 离线字典**（`dmtables` / `DICT=`）：从 SYSTEM.DBF 字节启发式重建，
  相邻 cluster 链可能合并成 78 列这类 `SUSPECT` 布局；`AUTO=1` 会跳过可疑
  候选，`TABLE=` 会打印警告。`confidence` 只代表行与布局的拟合度，不代表
  表名归属正确；生产库字典仍可能需按版本校准。
- **KES V9 安全页**：`pgcarve` 默认 8K 网格扫描支持 30/32 字节头位移页；
  `--align 1` 字节级预过滤按标准 PG 布局版本字节定位，对位移页不保证。
- **PG/DM 碎片重装**：页内无全局页号，只能按偏移雕刻 + 行级 brute scan；
  按块内标识符重装仍仅支持 Oracle rdba 与 InnoDB `FIL_PAGE_OFFSET`。
- **Oracle DDL 绑定**（`DDL=` / `COLS=`）：DDL 不是最终版时列数不匹配会告警并
  补空/保留长行，但工具**不判断哪一列属于哪一段**，须按 `dataobj#` + 主键/样本
  人工复核后导入；XMLTYPE 等仍不支持的类型回落自动探测并逐列警告，不声称精确；
  out-of-row LOB 仅在单文件 11.2.0.4 BASICFILE 且 LOB 索引完整时重组
  （见 §13.23；SECUREFILE / 跨文件 / 索引损坏仍回退 hex）。
- **国家字符集 / 推断布局（§13.20–13.21）**：`NCHARSET=` 不自动猜测，未给时保留
  历史行为并告警；`AL16UTF16` 在真机是 **UTF-16 大端**，NCLOB 与 CLOB 共用类型码，
  真实 11g in-row CLOB 载荷按 AL16UTF16 解。`INFER=1` 只按字节形状给出带置信度的
  建议，样本取单块行片、链式行不重组，inline LOB 与混合二进制留 AUTO；固定
  4/8/5/11 字节虽提示可能是 BINARY_FLOAT/INTERVAL，仍保持 RAW hex 不猜；
  `MATCH=1` 的 `preferred` 只是形状提示，不证明段归属。
- **控制文件对照**（`ctl parse DIR=`）：171 无控制文件，只有合成回归用例；
  `info <目录>` 目录盘点已在 171 用 11 个混合文件真机验证。
- **对照 pgder 文章剩余未实现**：SQL Server / openGauss 引擎、Oracle 归档日志挖掘、
  原生桌面 GUI（当前是 HTTP 单页 Web 控制台）。JSON/TXT 导出、纯预览不写盘、
  按「段列数 == DDL 列数」建议表名已在 v2.2k 补齐为 Web + CLI 双入口（§13.19），
  列数相等只给候选，不证明表名归属。
- **双入口边界**：94 项能力中 74 个有专用 Web 端点、20 个经 `POST /api/dual` 通用桥；
  `--debug` 破坏性钩子（`damage1`/`damage2`/`testmarkdel`）与 `dual` 桥自身刻意不暴露
  到 Web；`session/login/logout/upload` 是 HTTP 协议层能力，无 CLI 等价；Web 的会话/
  授权/上传/异步任务/实例纳管/审计由 `aidbm admin` 给出 CLI 镜像。`admin web` 是同进程
  反向桥，用于无浏览器环境校验 Web handler，**不等于** 通过 HTTP 的端到端会话测试。
- **桥确认清单与采样边界（§13.19.1）**：32 项写/破坏性能力经通用桥需 `CONFIRM=1`
  （`PROBE_ONLY=1` 只读探针豁免）；清单为人工保守维护，`dmfixredo`/`mypitr`/`myflash`
  由显式 `APPLY` 把关故不在其中，专用端点仍靠授权 + UI 确认。`PREVIEW=1` 默认只采样
  20 行（`PREVIEWLIMIT=` 可调），不是全量；`MATCH=1` 的 `UNIQUE` 只表示列数层面的
  唯一候选，同一 DDL 被多段命中会降级 `AMBIGUOUS`。

---

## 20. 真实 Oracle 11g 深度测试（v1.8）

在主机真实 ORCL11G（11.2.0.4，`ZHS16GBK`，noarchivelog）上对全部 Oracle 恢复能力做端到端真实验证，并修复 2 个真实缺陷：

### 20.1 验证通过的场景（全部真实库实测）

| 场景 | 真实操作 | 结果 |
|------|---------|------|
| 行卸载 | `t_recover` 20 行（id/name/age/created） | ✓ 20 行全还原，ROWID/日期/数值与库内一致 |
| 误删行恢复 | `delete from t_recover where id<=5`（剩 15） | ✓ `unload DELETED=yes` 恢复全部 20 行含已删 id 1-5（fb=0x3c 标志正确识别） |
| truncate 恢复 | `truncate table t_recover`（→0 行） | ✓ `unload block 132` 恢复 15 行（id 6-20，旧块内容仍在）；`extent scan` 定位段头 blk=130 |
| drop 恢复（回收站） | `drop table t_recover`（进 BIN$） | ✓ `unload DELETED=yes` 恢复 20 行 |
| drop purge | `purge recyclebin` | ✓ 旧块字节未清（空间未重用前仍可恢复 20 行） |
| 坏块修复 | `markcorrupt 150`→`dbv` 检出 tailchk+checksum 各 1→`repair block 150` | ✓ tailchk 0xDEADBEEF→OK、checksum 0x0000→OK，`dbv` 复检 0 错误 |
| SCN 修改 | `ckpscn 3000000` / `crsscn 1234` | ✓ checkpoint SCN 1606537→3000000、creation SCN 1605966→1234，`dbv` 0 错误，数据仍可卸载 |
| 中文 VARCHAR2 | `t_zh` 插 `测试中文`/`数据恢复`（GBK 库） | ✓ unload 正确显示中文（gbk 字符集回退） |
| 字典扫描 | `dict scan system01.dbf` | ✓ 276256 行 obj$/tab$/col$ 结构还原 |

### 20.2 修复的真实缺陷

| # | 缺陷 | 根因 | 修复 | 文件 |
|---|------|------|------|------|
| 1 | `dbv` 对真实文件报 **rdba error 1141**（实际健康） | `analyze_block` 对所有非 block 1 的块校验 rdba，未跳过 `type==0`（ALLOCATED 空块）；真实 8K 数据文件含上千空块，全被误报 | rdba 校验增加 `ob.type != 0` 前置条件（Oracle dbv 同样不校验空块） | `repair/engine.py` |
| 2 | 中文 VARCHAR2 / 字典 name 列乱码（U+FFFD） | 库字符集 `ZHS16GBK`，但 `decode_column_value`/`_txt`/`_extract_name` 硬编码 `utf-8` 解码，GBK 中文→replacement char | 新增 `decode_text`：utf-8 strict → gbk strict → utf-8 replace 回退；接入 VARCHAR2/CHAR/CLOB/auto-detect/`_txt`/dict scan 六处 | `core/rowdata.py`、`recovery/unloader.py` |

### 20.3 已知限制（真实测试发现）

- **`dict scan` name 启发式**：`system01.dbf` 扫描能还原 obj$/tab$/col$ 结构与 obj#（276256 行），但部分行的 `name` 列因启发式列顺序识别偏差仍显示乱码（非字符集问题——中文 VARCHAR2 卸载已正确）。字典 `obj#`/`tab#`/`col#` 结构恢复不受影响，`name` 为 best-effort。
- **noarchivelog 热备**：`alter tablespace begin backup` 需 archivelog 模式；noarchivelog 下采用 `checkpoint` 后直接拷贝（单文件行卸载足够，块撕裂由 `dbv` 检出）。

修复后 365 测试全绿（含真实 8.0.46/5.7.44 MySQL + 合成 Oracle 用例），无回归。

---

## 21. 远程 / 离线统一恢复架构（v1.9）

v1.9 引入**统一恢复调度层**——不管数据库在不在在线、在本地还是远程，一个入口自动选路径。

### 21.1 在线 / 离线 / 远程三态自动选择

```bash
# 一个命令，自动探测目标状态并选最优路径
python oracle_block_fix.py recover-any <target> --scenario delete --outdir recovered
```

`target` 形式决定路径：

| target | 探测结果 | 路径 |
|--------|---------|------|
| `oracle://sys:pwd@host:1521/sid` | DB 在线 | 逻辑：flashback query / logminer |
| `mysql://root:pwd@host:3306/db` | DB 在线 | 逻辑：binlog 闪回 / mysqldump |
| `/local/t.ibd` | 文件离线 | 物理：块级卸载 / 字典扫描 |
| `ssh://root@host:22:/path/file.dbf` | 远程 | SSH 冻结 + dd 拉镜像 + 本地物理 |

**自动降级**：DB 在线但逻辑路径失败（如无 binlog）→ 自动降级到物理路径；DB 离线 → 直接物理。`--probe-only` 只探测不执行。

实测（真实 ORCL11G 文件）：
```
$ recover-any recovertest01.dbf.base --scenario delete --outdir /tmp/rec
=== probe ===
file: 10493952 bytes  (oracle-datafile)    # 自动识别 Oracle block1 头
=== plan (strategy=physical) ===
rationale: oracle offline -> block-level salvage
  1. unload block DELETED=yes
=== execute ===
executed: True
  path: /tmp/rec/oracle_rows.csv
  rows: 20                                 # 真实恢复 20 行
```

### 21.2 远程 SSH 采集（`recovery/remote.py`）

远程事故场景（DB 在远端，不能登录写盘）的完整采集链：

1. **`remote_freeze`**：远程冻结源盘（remount ro / `blockdev --setro`），止血防覆盖
2. **`pull_image`**：`ssh dd if=... | local file` 流式拉镜像，**远程不落临时文件**
3. **`remote_list_deleted_open`**：`lsof +L1` 列远程"已删但仍打开"文件（100% 完整恢复路径）
4. **`recover_remote_open_fd`**：从 `/proc/<pid>/fd/<fd>` 拉字节级完整副本

零第三方依赖——用系统 `ssh` 二进制（subprocess），气隔主机可用。

### 21.3 Linux 底层恢复优化

**JBD2 journal 修复（P0）**：superblock 字段偏移全错位 4 字节（`s_blocksize@12` 应为 `@8`…）+ tag_size 启发式不可靠。修正为直接读 `JBD2_FEATURE_INCOMPAT_64BIT`（@36）确定 v1(8B)/v2(12B) tag + ESCAPE XOR 还原。修复后 journal 数据恢复可用（2 个真实 rm 测试从 expectedFailure 转通过；精确 inode 号匹配仍为 expectedFailure，但数据已可恢复）。

**文件类型签名 17→30 种**（`linux_recovery/carve.py`）：新增 BMP / TIFF / WEBP / WAV / AVI / MP3 / MP4 / FLAC / OGG / OLE2(Office doc/xls/ppt) / InnoDB page / UTF-8 文本 / HTML。覆盖图片/音视频/Office 文档/数据库/文本主流格式。

### 21.3b 文件系统层与在线恢复深化（v2.2）

**ext4 损坏鲁棒性（对照 ext4magic）**：主超级块被毁时自动回退 sparse_super 备份超级块（按 1K/2K/4K/8K 候选几何探测组 1/3^k/5^k/7^k）；主组描述符表（GDT）被毁时回退备份 GDT（描述符越界校验触发）。真实镜像注入破坏实测恢复。

**删除文件原名重建（对照 extundelete --restore-file）**：JBD2 journal 保留父目录块的已提交副本——把 journal 内容块按 ext4 线性目录项解析（inode>10 且名字合法），恢复被删文件的**原文件名+inode 号+父目录**；输出文件命名 `rec_<inode>_<原名>`，结果字典带 `name`/`parent`。journal tag 解码不可靠时用 payload 槽位探测把内容精确归位到 inode（inode 表块内槽位确定）。

**InnoDB .ibd 雕刻重装（对照 Oracle rdba 路径）**：`.ibd` 页自带 FIL_PAGE_OFFSET（大端 @4，@0 是校验和）+ 页 0 的 FSP_SIZE（实测校准：大端 @46，随页数增长）。给 innodb 签名接上 sizer（页大小从 FSP_SPACE_FLAGS 位 6-9 解码）+ block_head/block_id 回调——碎片化的表空间按页号重装，重建文件字节一致（真实 MySQL 8.0 .ibd 删除→雕刻→mysqlrec 行级卸载 e2e 全绿）。

**纯块扫描深化（v2.2b，全部无挂载、合成原始 blob 实测，`tests/test_block_scan_deep.py`）**：
1. **InnoDB 校验和损坏页抢救**（`mysqlrec/carve.py`）：`iter_pages` 不再把校验和不匹配的页直接丢弃——FIL 头结构完好（页号/链指针合法）即保留并标记 `damaged`，行仍可解码（旧校验和算法/半页写坏的真实场景）。`recover_rows` 默认包含 damaged 页并带 `_damaged` 溯源，`include_damaged=False` 回到严格模式。
2. **PG 雕刻三项**（`pgrec/carve.py`）：修 `Page()` 异常时使用未定义变量的隐患；页号改为块号（`offset//8192`，不再随 step 漂移）；新增 `align=1` **字节级预过滤扫描**（以 pd_pagesize_version 布局版本字节为锚）——找回非扇区对齐的堆页（重装错位/搬移场景），普通对齐扫描默认不变。
3. **scandev/recoverdev 关闭"重建文件无文件头"已知缺口**：scandev 捕获 kcvfh（block 1）到 `scan.json` 的 `file_headers`；recoverdev 重建时回置文件头——重建文件自带块大小（不再退化 4096），且 `BLKSIZE=0` 自动探测（2K/4K/8K/16K/32K 候选按文件头自洽性验证）。
4. **分片重装增强**（`linux_recovery/carve.py`）：缺失块占位只接受**整块全零**（原来仅校验前 64 字节，会把 junk 头块拼进重装文件）；无 bitmap 的 raw blob 上，多段非连续放置本身就是碎片证据——**部分重装保留**（原来直接放弃回退连续乱读）。

**Oracle 在线恢复三项修复（真实 11g 实测发现）**：
1. `_parse_recovery_target`：密码含 `@`（如 `Oracle@123`）时 URL 解析错位 → host 变 `123@127.0.0.1` → 假 ORA-12154。改用 rpartition 从最后一个 `@` 分割（oracle/mysql 两路）。
2. `_sqlplus_cmd`：DSN 已带 `//` 前缀时二次拼接产生 `@////` → ORA-12154。归一化处理。
3. Flashback 快照探测两处：锚点从 `TIMESTAMP_TO_SCN(SYSTIMESTAMP)`（SMON_SCN_TIME 粗粒度，空闲库上会落到建表之前 → 全部 ORA-01466）改为精确的 `v$database.current_scn`；SCN 回退从粗步进（1,2,3,5,8…）改为**逐 SCN 细步进**（1..60 再放宽）——空闲库 SCN ~1/秒，建表到误删之间的可寻址窗口只有几个 SCN 宽，粗步进会整个跳过并谎报"0 行"。ORA-01466 单调越过建表边界后提前停止。**undo 回放幂等**：rowid 重放加 `ROWID NOT IN (SELECT ROWID ...)`，UNDO 窗口内历史 delete/restore 残留不再让整条 INSERT..SELECT 中止。

### 21.4 诚实边界

- **"什么数据都可以恢复"是目标非承诺**：已覆写的数据物理上不可恢复（磁盘只存当前磁态）。工具恢复的是"仍在盘上但索引/目录已断链"的数据。
- **远程 DB 在线逻辑路径**：Oracle 需 sqlplus（OS 认证需 dba 组身份）；MySQL 需 mysql 客户端 + binlog。
- **达梦 DM / 金仓 KES 真机 e2e（192.168.220.137，v2.2d）**：DM8（PROD 实例）真值全链已自动化（`test_dm_kes_remote_e2e.py`，ssh 可达即运行）——造数→停服刷盘拷 MAIN.DBF→dmrec 行恢复→17 live 逐行==真值 + 3 deleted 按 (name/note/amt) 匹配；实测修复两个真实缺陷：decode 回退路径缺 `trx` 键整页崩溃、deleted 行 clu_rowid 回填把完好主键改坏（undo 指针地址 > 小主键的判定启发式）。**被删行主键在页上已被 undo 指针顶掉**（页内无真值），恢复被删行 id 需 undo 链解析（rlog 路径），诚实边界。KES V9 实例为 **SM4 整库 TDE**——数据页是密文，物理行恢复不可行；已实现 `kb_encryption()` 检测（initdb.conf）并在 pgrecover/kbdiagnose 给出明确拒绝提示（--force 可强扫）。
- **金仓 KES 版本兼容（v2.2e，借鉴 PGDER 的衍生库兼容路径）**：① KES 专属类型表按**真实实例 pg_type 实测 oid** 落地（V9R3C011/server 12.1：blob=8013 clob=8014 nclob=8015 bpcharbyte=8016 varcharbyte=8018 tinyint=8100 tinytext=7020 tinyblob=7023 int1=7014 int16=4659），解码前语义归一化（varlena 专属类型与 PG text/bytea 物理格式一致）；修复 KES oid 不在 catalog 门控导致 KES 表结构整批拒绝的缺口。② kb_version 实测精确化（V9R3=PG12.1，"12"=V8R6/V9R1-R3）。③ WAL 兼容：KES V9R3 真机 WAL（sys_wal，明文）实测可挖掘；修复 rmid 门控——仅 HEAP/HEAP2 记录做 block-ref 解析，其他 rmgr（KES info=0xB0 家务记录）不再产生 past-end 丢弃。④ 遗留：KES 的 xl_heap 记录头含 RAC 扩展字段（main_data 14B vs PG12 标准），被删/插入行的元组精提取待专场校准；TDE 实例堆文件为密文（WAL 明文可挖）。
- **非 ext4 文件系统**（XFS/Btrfs/NTFS）：carve 内容签名雕刻可用（FS 无关），但 inode/journal 级 undelete 仍仅 ext4。
- **JBD2 精确 inode 匹配**：已修复（payload 槽位探测精确归位 inode；仅当 journal 环已覆写且内核未截断 inode 时才走 carve 兜底，内容不丢）。

### 21.5 联网学习进步（v1.9 知识库）

恢复引擎**离线优先**（零依赖、气隔主机可用），同时具备**联网学习**能力——类似杀毒软件病毒库更新模式：

```bash
python oracle_block_fix.py kb update           # 从 URL 拉取签名包到 ~/.ore/kb/
python oracle_block_fix.py kb list             # 列出已加载签名(builtin + packs)
python oracle_block_fix.py kb info             # 知识库状态(缓存/包/URL)
python oracle_block_fix.py kb export --out x.json   # 导出内置签名为样例包
```

- **签名包格式**（JSON，声明式）：`{version, source, signatures:[{name,ext,magic(hex),footer(hex),magic_offset,strength,validator,sizer}], rules:[...]}`
- **安全**：包是纯声明式（magic/footer/offset/strength），validator/sizer 按名字引用内置 registry——**不执行任意代码**；schema 校验失败拒绝缓存。
- **离线可用**：更新后的包缓存 `~/.ore/kb/`，carve 引擎运行时 `effective_signatures()` 合并内置+缓存包（包覆盖内置同名、新增异名），断网时用缓存，无缓存用内置基线。
- **可配置**：`ORE_KB_URL` 环境变量或 `--url` 指向项目源/社区镜像/企业私有 URL。
- **贡献**：`kb export` 导出内置签名作样例，社区可在此基础上加新格式（webm/mkv/heic/pst/edb...）提 PR，用户 `kb update` 即获新能力，无需改代码/重新部署。

当前内置基线 30 种签名（oracle/png/jpeg/gif/pdf/zip/gzip/bz2/xz/7z/tar/sqlite/elf/bmp/tiff/webp/wav/avi/mp3/mp4/flac/ogg/ole2/innodb/utf8text/html）。

---

## §22 生态分发：MCP 服务与 Skills 技能（v2.3）

目标：把已经存在的能力**原样**交到 AI 客户端与市场手里，而不是再造一套实现。
三条出口（CLI / Web / MCP）与技能包全部由同一注册表驱动：

```
core.capabilities.CAPABILITIES  ──►  tools/gen_skills.py  ──►  skills/<skill>/SKILL.md
        │                                     ▲
        └── core.dual.DUAL（95 项） ──► mcp.spec.build_tools() ──► 98 个 MCP 工具
                     │
                     └── core.dual.invoke()（CLI / Web / MCP 共用的唯一执行器）
```

### §22.1 MCP 服务

```bash
aidbm mcp                                   # stdio：桌面客户端（mcpServers.command）
aidbm mcp --transport http --port 8765      # streamable HTTP + 旧版 SSE：托管连接器
aidbm mcp --list-tools                      # 98 个工具的 JSON Schema（上架材料）
aidbm mcp --selftest                        # initialize + tools/list 自检
```

- **协议**：JSON-RPC 2.0，`2025-06-18`（兼容 `2025-03-26` / `2024-11-05`）；
  方法 `initialize` / `ping` / `tools/list` / `tools/call`，可选原语（resources/prompts/
  logging）返回空结果，避免客户端探测报错。
- **传输**：`POST /mcp`（streamable，单请求单响应）、`GET /sse` + `POST /messages`
  （旧版 SSE）、`GET /healthz`；`--token` 开启 Bearer 鉴权。全部标准库实现。
- **工具命名**：`oracle.unload.table` → `aidbm_oracle_unload_table`；引擎前缀不重复
  （`dm.dmrecover` → `aidbm_dm_recover`，`pg.pgwal` → `aidbm_pg_wal`）。
- **参数契约**：信封固定 `file` / `args` / `confirm`；已固化选项作为一级属性
  （`obj` / `ddl` / `charset` / `preview` …），未固化的一律放 `args`，键名不区分大小写。
- **安全**：`annotations.destructiveHint` 与 `_WRITE_CAPABILITIES` 同源；
  写类工具未传 `confirm="1"` 直接返回 `isError`，不会因为"换了个入口"就绕过确认。
- **降级**：`code` 为 CLI 退出码，非 0 时 `isError=true` 且 `content[].text` 保留原始错误，
  不做二次包装。

### §22.2 Skills 技能包

`tools/gen_skills.py` 按 `CAPABILITIES` 逐项生成，`--check` 用于 CI：

| 生成物 | 作用 |
|--------|------|
| `SKILL.md` | frontmatter（name/description/version/tags）+ 何时使用 / 前置 / 三种调用方式 / 参数表 / 输出契约 / 工作流 / 降级语义 / 安全 |
| `scripts/aidbm_call.py` | 统一执行器：按 `AIDBM_BIN` → `AIDBM_HOME` → 仓库相对路径 → `PATH` 解析引擎 |
| `references/params.md` | 参数全表、输出列、CLI/Web/MCP 入口对照、自检命令 |

目前 22 个能力技能 + 1 个路由技能（`aidbm-recovery`）。技能正文里出现的 `aidbm_*`
工具名由回归测试校验，必须存在于 `tools/list`——杜绝"文档写了、工具没有"。

### §22.3 上架打包

```bash
python tools/gen_skills.py     # 生成/更新 skills/
python tools/pack_assets.py    # dist/marketplace/{skills/*.zip, mcp.json, connector-meta.json, INDEX.md, manifest.json}
```

连接器硬性要求（HTTPS / SSE 或 streamableHttp / 单次调用 30s / 一个连接器一个 MCP
Server / Bearer 鉴权）与技能 frontmatter 字段、审核清单、常见驳回修复，见
[`../docs/AIDBM_WorkBuddy_上架指导.md`](../docs/AIDBM_WorkBuddy_上架指导.md)。

### §22.4 回归

`tests/test_mcp_server.py`（28 例）守护：工具目录与 `core.dual` 一一对应、命名合法且不
重复、schema 信封、写类标注、参数与 CLI 白名单一致、**参数落点（curated 属性必须是
handler 真实 dest，只传 `file` 不得出现 unknown option / arguments are required）**、
initialize/通知/批量/解析错误、写类未确认、未知工具、`NAME=` 透传、HTTP
healthz/initialize/405/401、以及技能树与能力注册表的一致性。
`tests/test_wal_magic.py`（3 例）守护 WAL 页 magic 接受列表。

### §22.5 真机验证（v2.3.0，192.168.220.171）

| 引擎 | 真值（SQL/SAI） | AIDBM | 结论 |
|------|-----------------|-------|------|
| Oracle 19c PDB | 1500 插 / 300 删 → 1200 活行、sum(id)=900000 | 字典、`OBJ=`、`DDL=` 三路均 1200 行；`DELETED=1` → 1500 行 | 一致 |
| 金仓 V9R3C011 | 1000 行 / 删 142 → 858 活、sum(id)=429429 | live=858, deleted=142（含删除行 sum=500500） | 一致 |
| PostgreSQL 16.9 | 1200 行 / 删 109 → 1091 活 | live=1091, deleted=109；WAL 解出 1200 条插入 | 一致 |
| MySQL 8.0.46 | `ibd2sdi`：id/name(varchar50)/amt(decimal) | `DICT=1` 3 列 3 行，值与中文一致 | 一致 |
| 达梦 DM8 | 实例未启动，无在线真值 | `dmtables` 545 对象/303 表；`dmscan` 32768B 页/53 行 | 结构自洽 |

同轮修掉两个真实缺口：

1. `pgrec/wal.py` 未收录 PG16 页 magic `0xD118` —— 真实 16.9 段被整段跳过（`records: 0`），
   补齐后同一段解出 1303 条 HEAP 插入 / 1200 行；实测 rmgr 编号在 16.x 未位移
   （用 PG15 的 8/9 映射反而 0 行），因此只补 magic、不改 rmgr。
2. `kbdiagnose` / `pgrecover` 仅凭 `initdb.conf --encrypt-algorithm=sm4` 判定 TDE 不可恢复，
   且漏认 KES 的 `sys_wal` —— 该实例声明 sm4 但页面可解（858 行逐字节吻合），新增
   `kb_page_probe()` 页探针后按证据判定，`sys_wal` 也在诊断中回显。

MCP 层同样用真实数据远程跑通（`aidbm mcp --transport http` 起在 171，本地 JSON-RPC 调用）：
98 工具、Oracle 1500/1200 行、PG 1091/109、MySQL 3 行、DM 545 对象、`parity=OK`、
写类未确认被拒（`isError`）。

---

*本白皮书所有能力声明均配套可复现的自动化测试与故障演练；*
*恢复操作请务必先复制副本 / 冻结源介质，并在外部介质上输出结果。*
