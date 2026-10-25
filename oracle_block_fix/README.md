# AIDBM 多引擎数据恢复平台 · 白皮书

## 数据库文件级灾难恢复平台 —— 在没有备份的现场，把数据捞回来

> **一句话定位**：纯 Python 标准库实现的 Oracle / MySQL / PostgreSQL（含金仓/达梦/GaussDB 系）/ 文件系统（ext4/XFS）
> 多引擎灾难恢复工具集。面向**没有可用备份**的真实事故现场：**故障发生后再投送工具**，
> 支持**离线与在线**两种方式，以字节级精度把数据抢救出来，并对原始介质**只读不篡改**。
>
> （工程目录沿用历史名 `oracle_block_fix`，产品名 **AIDBM**，CLI 入口 `aidbm`）

| 项 | 说明 |
|

> 📖 **授权激活操作手册**（机器码获取 / 激活 / 签发 / 续期 / 特性矩阵 / 故障排查）：见 [`docs/LICENSING_GUIDE.md`](docs/LICENSING_GUIDE.md)

---|---|
| 产品 | **AIDBM 多引擎数据恢复平台**（oracle_block_fix 引擎集） |
| 版本 | **v2.1**（`python oracle_block_fix.py version` 查看） |
| 形态 | CLI 命令行 + Web 界面（同一套内核），可打包为**单文件** |
| 依赖 | **仅 Python 3.8+ 标准库**，零第三方运行时依赖，现场无需联网/装包 |
| 平台 | Windows / Linux 行为一致；Linux 实测 **CentOS 7 / RHEL 8.8 / 麒麟 V10** 全量通过 |
| 支持对象 | Oracle（9i–23ai，4K/8K/16K/32K，大小端）、MySQL/InnoDB（5.6–8.4）、PostgreSQL（9.5–17）、达梦 DM8/DM9、（预览）金仓 KingBase V9、ext4 + XFS 文件系统 |
| 质量基线 | **438 个自动化测试全绿**（1 skip 环境项；含真实实例 e2e，见 §18） |
| 取证特性 | 分析/雕刻过程对源介质**只读**（已用镜像 md5 前后比对验证） |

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
- **事后投送**：零第三方依赖，可打成 **0.56 MB 单文件**，拷入 U 盘即可运行；工具、输出均置于
  **外部介质**，对故障盘只读取证（已验证雕刻前后故障盘 md5 不变）。
- **离线 + 在线**：既支持卸载/冷拷贝后的离线取证，也支持**不卸载盘直接在线扫描块设备**恢复。

本文所有能力声明均附**可复现的实测证据**：15 项故障演练（注入真实故障 → 执行恢复 → 校验数据）
与 438 项自动化测试，全部通过（v2.2 基线）。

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
| 目录诊断 / 版本识别（V8=PG12 / V9=PG14 档） | `pgtables` `kbdiagnose` | ✅ |
| 数据目录离线恢复（复用 PG 引擎） | `pgrecover --pgdata <KES data>` | ✅（标准页） |
| 页级离线恢复（BMJ 安全版页头） | `kbrecover` | ⚠️ 页头逆向中 |
| Web 界面（kbdiagnose/kbtables/kbrecover/kbwal 页面） | `aidbm web` | ✅ |

实测基线：真机 V009R003C011（麒麟 V10）。

### 4.5 达梦 DM8 / DM9

| 能力 | 命令 | 无备份可用 |
|---|---|---|
| 页大小自动探测（4/8/16/32K） | `dmscan <MAIN.DBF>` | ✅ |
| 数据页识别 + 行定位（连续行区 walk，行头字节序自适应） | `dmscan` | ✅ 真机 |
| 行级恢复（int 定长 / varchar GBK / **DEC = Oracle NUMBER 格式**） | `dmrecover --cols 'id:int,...' --layout real` | ✅ 真机 |
| 删除行恢复（数据物理保留，trx roll 指针判删除） | `dmrecover ... ALL` | ✅ 5/5 含删除行 |
| LOB 页识别 / 大字段 | `dmscan` | ✅ |
| CSV / SQL 导出 | `dmrecover --format sql` | ✅ |
| Cython 编译引擎（防反编译，随离线包分发） | 打包内置 | ✅ |

实测基线：真机 DM8（麒麟 V10，32K 页 MAIN.DBF）——活行 3/3 字节精确 + 快照 5/5 含删除行。
GaussDB / openGauss（PG 内核衍生）：设计支持，复用 PostgreSQL 引擎，待真机验证（预览）。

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

| 形态 | 体积 | 目标机需 Python | 现场装包 | 适用 |
|---|---|---|---|---|
| 源码目录 | 0.6 MB / 43 文件 | 是 | 否 | 常规投送 |
| **`zipapp` 单文件 `.pyz`** | **0.56 MB / 1 文件** | 是 | **否（stdlib 现场打包）** | **推荐，最快** |
| PyInstaller 单文件 | ~10 MB | **否** | 否（须**提前**构建） | 目标机没有 Python |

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

## 14. Web 界面与 API

统一 JSON 壳：`{"ok": bool, "code": int, "data": ..., "message": str}`。

### 14.1 界面

单页控制台（内联 CSS + 原生 JS，**无 CDN、无构建**），深色/浅色可切换：

| 区域 | 说明 |
|---|---|
| **工作台** | 事故现场标准流程（止血→镜像→恢复）一键跳转、能力总览、**恢复路径速查表** |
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
# Ran 412 tests → OK (skipped=1)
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
├── tests/                  自动化测试（438 用例，含真机 e2e）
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

*本白皮书所有能力声明均配套可复现的自动化测试与故障演练；*
*恢复操作请务必先复制副本 / 冻结源介质，并在外部介质上输出结果。*
