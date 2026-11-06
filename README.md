# AIDBM 多引擎数据恢复平台

> **数据库文件级灾难恢复平台** —— 在没有备份的现场，把数据捞回来。
> 不管数据库在不在线、在本地还是远程，一个入口自动选路径。
> 覆盖 Oracle / MySQL / PostgreSQL / 达梦 DM /（预览）金仓 KingBase，以及 Linux ext4 + XFS 文件系统级恢复。
> （工程目录沿用历史名 `oracle_block_fix`，CLI 入口 `aidbm`，白皮书见 `oracle_block_fix/README.md`）

纯 Python 3.8+ 标准库实现，**零第三方运行时依赖**（现场无需联网/装包），CLI + Web 双模式，可打包为单文件投送。

## 支持什么（能力与实测状态）

| 层 | 对象 | 能力 | 实测状态 |
|

> 📖 **授权激活操作手册**（机器码获取 / 激活 / 签发 / 续期 / 特性矩阵 / 故障排查）：见 [`docs/LICENSING_GUIDE.md`](docs/LICENSING_GUIDE.md)

----|------|------|----------|
| **Oracle** | 9i–23ai 数据文件（4K/8K/16K/32K，大小端） | 坏块修复 / SCN 修正 / 行级卸载（含已删行）/ TRUNCATE 段恢复 / DROP 回收站 / 字典重建 / 勒索头重构（含 ENDIAN 自动投票）/ ASM 解析 / BBED 交互 | ✅ 11.2.0.4 与 19c 离线全场景比对一致；19c 崩溃现场（shutdown abort、文件头被毁）25 行零丢失 |
| **Oracle 在线** | 9i–23ai 活动实例 | `recover-any` 逻辑路径：Flashback Versions Query 精确取删除行（含 10g 前 diff 回退） | ✅ 19c 在线端到端验证：4/4 删除行精确、0 误报、undo SQL 正确、audit 完整 |
| **MySQL** | 5.6–8.0 InnoDB .ibd | 表空间直读抢救 / 误删行恢复 / binlog 闪回 / PITR / 坏页修复 / SDI 字典 / REDUNDANT+COMPACT+Instant DDL / 40+ 字符集 | ✅ 8.0.46/5.7.44/8.4 实测；⚠️ **8.4 起 .ibd 不再内嵌 SDI**（官方 ibd2sdi 同样失败），需 `COLS=` 手工列描述 |
| **PostgreSQL** | 9.5–17 数据目录 / 堆文件 / WAL | 死元组恢复 / TOAST 重组+pglz 解压 / 目录运行时版本探测 / WAL 解析与统计 / 裸设备页雕刻 | ✅ PG15.7/16 实测（死元组+TOAST+中文）；✅ WAL 行提取/redo 回放全链（INSERT/UPDATE/DELETE/多批、FPI 行恢复、numeric 逐分精确，PG16.2 字节级钉死，见 docs/pg_wal_redo_capability.md） |
| **达梦 DM** | DM8/DM9 数据文件（4/8/16/32K 页） | 页大小自动探测 / 数据页·LOB 页识别 / 行级恢复 / CSV·SQL 导出 | ✅ 合成页 10 用例 + Cython 编译产物行为一致 |
| **金仓 KingBase** | V6–V9 数据目录（PG 内核衍生） | 目录诊断与版本识别；恢复复用 PostgreSQL 引擎 | ⚠️ **设计目标，未在真实 KingBase 实例上验证**（列为预览能力） |
| **Linux** | ext4 + XFS 文件系统 / 裸设备 | inode 扫描 / JBD2 journal 回放（ext4）+ **删除文件原名/父目录重建** / **备份超级块+备份 GDT 回退（文件系统损坏场景）** / XFS 日志挖矿（尽力而为）/ 内容雕刻（30 种签名，**Oracle rdba 与 InnoDB 页号分片重装**）/ lsof / 只读冻结 | ✅ ext4 真实镜像 21/21；**v2.2 e2e**：超级块毁/GDT 毁注入恢复、真 rm 恢复原文件名、真 MySQL .ibd 删除→雕刻重装→行级卸载==真值；**XFS 真实镜像实测**：live 字节精确、freed inode 如实、雕刻兼容 |
| **统一调度** | 在线 DB / 离线文件 / 远程主机 | `recover-any` 自动探测并选逻辑/物理/远程路径 | ✅ 19c 在线 + 离线双路径实测；探测/执行 sqlplus 发现一致性已修复 |
| **联网学习** | 文件签名/规则知识库 | `kb update` 在线拉取签名包 | 未复验 |

## 快速开始

```bash
cd oracle_block_fix
python oracle_block_fix.py web                    # Web UI（默认 8080）
python oracle_block_fix.py help                   # CLI 帮助（50+ 命令）
python oracle_block_fix.py recover-any <target>   # 统一恢复调度
python -m unittest discover -s tests              # 438 个测试（含真机 e2e）
```

> 运行环境要求：Python 3.8+（纯标准库，零第三方依赖）。CentOS 7 默认 3.6 不受支持——
> 用 EPEL `python39` 或可移植构建（3.11 glibc2.17 实测通过）。

## 软件授权（v2.0 亮点）

机器绑定 + RSA 离线签名验证，类似 license-manager 的完整流程，但零第三方依赖：

```bash
# 1. 客户机上看机器码
python oracle_block_fix.py machineid
#    → machine code : M1-B37E-0E57-9FFD-9E72

# 2. 供应商侧签发（私钥永远不发给你客户）—— 可绑期限/特性
python oracle_block_fix.py licgen --private vendor_private.pem \
    --licensee "XX公司" --machine M1-B37E-0E57-9FFD-9E72 \
    --days 365 --features oracle,mysql,fs --out license.key

# 3. 客户机验证（纯离线：RSA 验签 → 机器绑定 → 过期检查）
python oracle_block_fix.py licverify license.key
```

- Web 模式未授权时强制进入「激活授权」页，所有业务 API 返回 403；激活后正常使用并在顶栏显示授权信息
- 防篡改：payload 任何字段改动都会导致 RSA 签名失效；防克隆：机器码绑定；防过期：到期自动回到激活页
- 密钥轮换：`lickeygen` 生成新密钥对，替换 `licensing/keys.py` 内嵌公钥即可
- 厂商私钥在 `vendor/vendor_private.pem`（**务必保密**，泄露 = 任何人可签发授权）

## 统一恢复调度（v1.9 亮点）

一个命令，自动探测目标在线/离线/远程并选最优路径：

```bash
# 在线 Oracle（逻辑路径）
python oracle_block_fix.py recover-any oracle://sys:pwd@host:1521/orcl --scenario delete

# 离线文件（自动识别 oracle/mysql/ext4，走物理路径）
python oracle_block_fix.py recover-any /evidence/users01.dbf --scenario drop --outdir /rec

# 远程（SSH 冻结 + 拉镜像 + 本地物理恢复）
python oracle_block_fix.py recover-any ssh://root@host:22:/path/file.dbf --scenario truncate

python oracle_block_fix.py recover-any <target> --probe-only   # 只看路径规划
```

## 真实验证（全部与数据库导出真值逐行比对，非自证）

- **Oracle 11.2.0.4**（真实 ORCL11G 样本）：9 类场景端到端（行卸载/误删/truncate/drop/坏块/SCN/中文/字典），del/trunc/drop/zh 与真值逐字节 diff 一致
- **Oracle 19c**（真实运行实例，RHEL 8.8）：误删 20/20、TRUNCATE 15/15、DROP 10/10、中文 AL32UTF8 全部与 sqlplus 真值 ALL_MATCH；**崩溃现场**（shutdown abort 后纯文件捞数）25/25 零丢失；**文件头被毁**后 `rebuildhdr` 重建（修复 ENDIAN 误判缺陷）再捞 25/25
- **Oracle 19c 在线**：`recover-any` Flashback Versions Query 端到端——删除行 4/4 精确、新插入行 0 误报（修复 diff 语义缺陷）；audit.jsonl 记录完整
- **MySQL**：8.0.46/5.7.44/8.4 真实实例造数验证；binlog 闪回（DELETE→INSERT 回滚 SQL）精确恢复被删行含中文；8.4 发现 SDI 缺失真实兼容性变化
- **PostgreSQL 15.7/16**：死元组恢复、TOAST+pglz 重组、中文、WAL 解析统计、`kill -9` 崩溃现场离线恢复；发现并修复 `pgrecover --db` 库名解析与跨库查找缺陷
- **Linux**：真实 ext4 镜像雕刻 21/21（修复解压炸弹 OOM、mp4/innodb 零洪泛签名）；v2.2 新增损坏注入（超级块/GDT 毁）恢复、真 rm 原文件名重建、真 MySQL .ibd 删除→雕刻重装→行级卸载==真值 的 e2e
- **授权**：修复 `machine_code()` 非确定性缺陷（uuid.getnode 随机回退导致机器码漂移、授权失效），三机实测稳定
- **兼容性**：CentOS 7（glibc 2.17 + Python 3.11）362/362、RHEL 8.8 + python39 全量绿；麒麟/Oracle Linux **未实测**（el 系同构，预期兼容，待真机验证）

## 版本演进

| 版本 | 重点 |
|------|------|
| v1.5 | DSI 块结构对齐（tailchk/checksum/type-frmt 修正） |
| v1.6 | 真实块结构扫描 + Oracle 11g 深度测试 + MySQL binlog 闪回 |
| v1.7 | ibd2sql v2.x 蒸馏（REDUNDANT/Instant DDL/LOB/类型/字符集） |
| v1.8 | 真实 Oracle 11g 深度测试 + dbv 空块 rdba 修复 + GBK 字符集 |
| v1.9 | 远程/离线统一调度 + SSH 采集 + JBD2 修复 + 30 种文件签名 + 联网学习知识库 |
| v2.0 | 软件授权平台：机器码硬件绑定 + RSA-2048 离线签名验证 + 过期/特性开关 + Web 激活页与 API 网关强制 |
| v2.1 | 真机深度测试轮：Oracle 19c 在线/离线/崩溃现场、MySQL 8.4、PG 15/16、dmrec 引擎 Cython 化；修复 machine_code 非确定性、rebuildhdr 字节序、recover-any 凭据/闪回语义、linux 雕刻 OOM 等 10+ 真实缺陷 |
| v2.2 | 文件系统层+在线恢复真实性轮：ext4 备份超级块/GDT 回退（损坏注入）、journal 重建删除文件原名（extundelete 级）、InnoDB .ibd 按页号分片重装+行级卸载全链路 e2e；Oracle 在线修复（密码含 @ 解析、DSN 双斜杠、SCN 锚点/细步进闪回探测、undo 回放幂等）；MySQL binlog undo/forward 互逆闭环 e2e。412 测试全绿 |
| v2.2b | **纯块扫描深化（零挂载）**：InnoDB 校验和损坏页抢救、PG 雕刻修复（未定义变量/页号漂移）+ 字节级非对齐页扫描、scandev 捕获 kcvfh + recoverdev 重建文件自带文件头（关闭 4096 退化缺口）+ BLKSIZE=0 自动探测、分片重装整块零校验 + raw blob 部分重装保留。422 测试全绿 |
| v2.2c | **真实例在线/离线 e2e 补齐**：Oracle 离线（真 11g 热备拷 .dbf → OBJ 过滤卸载 → 真值逐行比对 + DELETED=1 死元组找回，GBK 中文验证）；PG 离线（initdb 自动起真 PG16 → decode_file 死元组恢复 + pgcarve 网格/字节级均与真值一致；顺带修字节级扫描尾部窗口 bug）；MySQL 在线（binlog 闭环）与离线（SDI 卸载/删行抢救/.ibd 雕刻全链）此前已覆盖。DM/金仓本机无实例，真机 e2e 待补（如实标注）。427 测试全绿 |
| v2.2d | **DM/KES 真机 e2e（137 实例）**：DM8 真值全链（disql 造数→停服刷盘拷 MAIN.DBF→dmrec 行恢复→17 live 逐行==真值+3 deleted 匹配；实测修复 decode 缺 trx 键整页崩溃、clu_rowid 回填破坏完好主键两个真实缺陷；被删行 id 被 undo 指针顶掉属页内物理事实，诚实标注）；KES V9 为 SM4 整库 TDE——物理恢复不可行，实现 kb_encryption() 检测 + pgrecover/kbdiagnose 明确拒绝提示（--force 可强扫）。431 测试全绿 |
| v2.2e | **金仓版本兼容（借鉴 PGDER）**：KES 专属类型表按真实例 pg_type 实测 oid 落地（V9R3C011/PG12.1：blob/clob/nclob/bpcharbyte/varcharbyte/tinyint 等），解码语义归一化；修复 catalog 门控拒绝 KES oid 导致表结构整批解析失败的缺口；kb_version 实测精确化（V9R3=PG12.1）；WAL rmid 门控修复（非 HEAP 记录不再 past-end 丢弃）；KES 真机 WAL（明文）实测可挖掘。438 测试全绿 |

## 文档

完整能力白皮书、命令参考、实战场景、深度测试报告见
[oracle_block_fix/README.md](oracle_block_fix/README.md)（§1–§21）。

## 仓库结构

| 路径 | 内容 |
|------|------|
| [`oracle_block_fix/`](oracle_block_fix/) | 工具源码（core / repair / recovery / mysqlrec / linux_recovery / cli / web + 完整白皮书） |
| [`oracle_block_fix/DESIGN.md`](oracle_block_fix/DESIGN.md) | 前端设计系统（Warp-inspired，供 AI 编程工具读取） |
| `docs/` | 项目文档 |

## 诚实边界

- **已覆写的数据物理上不可恢复**——工具恢复的是"仍在盘上但索引/目录已断链"的数据
- 非 ext4/XFS 文件系统（Btrfs/NTFS）：carve 内容签名可用（FS 无关）
- **XFS 删除文件恢复的物理边界（真机实测结论）**：`xfs_ifree` 会清零 inode 的 extent fork，
  且 XFS 干净卸载会清空日志（不同于 ext4/JBD2）——干净卸载后的 rm 只能靠内容雕刻恢复
  （文件名与结构丢失）；**脏日志（崩溃/断电/fsfreeze 冻结）场景**下日志挖矿为尽力而为路径
  （现代内核 checkpoint 后常无删除前镜像），任何产出均经字节校验后才输出
- XFS live 文件（数据写入后、FS 损坏但 inode 完好）恢复字节精确，`linux-recover scan` 按 magic 自动路由 ext4/XFS
- 加密表空间需 keyring（提供 `is_encrypted` 检测但无 keyring 时明确报错而非虚报）
- **PostgreSQL `pgwal --cols`**：行提取/redo 回放全链可用（真实 PG15/16 WAL 验证：INSERT/UPDATE/DELETE/multi_insert、目录与 auto-catalog 模式、FPI 行恢复）；PG15+ 记录布局（FPI hole_length、bimg_info 位、跨页记录头）已按代际自适应仲裁，金仓 V9 逐记录自动择优
- **达梦 DM8**：真机校准完成（麒麟实测：行区游走提取 + GBK + 删除标志 + **DECIMAL 精确解码**，活/删行与真值逐字段一致，受控 8 样本全对；负数暂 hex 兜底）
- **MySQL 8.4+ 无内嵌 SDI**（官方 ibd2sdi 同样失败）：需 `COLS=` 手工列描述或从建表 DDL 提取
- **金仓 KingBase**：引擎路由与目录识别已实现并在 PG 内核衍生目录全链路验证；真实商业版实例实测待安装后补
- **兼容性矩阵（实测）**：CentOS 7（362/362，Python 3.11 便携构建）、Oracle Linux 8.8（python39，全量绿）、麒麟 V10（全量 + Web 复验）——三平台均真机验证
- MySQL 未 FLUSH/checkpoint 的"脏拷贝"可能扫出 0 行（数据尚在 buffer pool）——属拷贝一致性问题，非工具缺陷
- 闪回/versions 恢复受 UNDO 保留期限制（undo 被回收后如实返回 0 行并回退物理路径）

---

*所有能力声明均配套可复现的自动化测试与故障演练；*
*恢复操作请务必先复制副本 / 冻结源介质，并在外部介质上输出结果。*
