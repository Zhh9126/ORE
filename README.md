# ORACLE BLOCK FIX

> **数据库文件级灾难恢复平台** —— 在没有备份的现场，把数据捞回来。
> 不管数据库在不在在线、在本地还是远程，一个入口自动选路径。

纯 Python 3.8+ 标准库实现，**零第三方运行时依赖**（现场无需联网/装包），CLI + Web 双模式，可打包为单文件投送。

## 支持什么

| 层 | 对象 | 能力 |
|----|------|------|
| **Oracle** | 9i–23ai 数据文件（4K/8K/16K/32K，大小端） | 坏块修复 / SCN 修正 / 行级卸载（含已删行）/ TRUNCATE 段恢复 / DROP 回收站 / 字典重建 / 勒索头重构 / ASM 解析 / BBED 交互 |
| **MySQL** | 5.6–8.0 InnoDB .ibd | 表空间直读抢救 / 误删行恢复 / binlog 闪回 / PITR / 坏页修复 / SDI 字典 / REDUNDANT+COMPACT+Instant DDL / 40+ 字符集 |
| **PostgreSQL** | 9.5–17 数据目录 / 堆文件 / WAL | 死元组恢复（DELETE/UPDATE 旧值）/ TOAST 重组+pglz 解压 / pg_class·pg_attribute 运行时版本探测 / WAL 跨页解析+行提取 / 裸设备页雕刻 |
| **达梦 DM** | DM8/DM9 数据文件（*.DBF，4/8/16/32K 页） | 页大小自动探测 / 数据页·LOB 页识别 / 行级恢复（BE 长度字+0x8000 删除标志、2-bit 列元数据、19B 事务尾）/ CSV·SQL 导出（蒸馏 dmdul/bic-dmdul 逆向成果并修正字节序缺陷） |
| **金仓 KingBase** | V6–V9 数据目录（PG 内核衍生） | 目录诊断与版本识别（V8=PG12 / V9=PG14·15）；恢复复用 PostgreSQL 引擎全能力（死元组/TOAST/WAL） |
| **Linux** | ext4 文件系统 / 裸设备 | inode 扫描 / JBD2 journal 回放 / 内容雕刻（30 种签名）/ lsof 已删打开文件 / 只读冻结 |
| **统一调度** | 在线 DB / 离线文件 / 远程主机 | `recover-any` 自动探测目标状态并选逻辑/物理/远程路径 |
| **联网学习** | 文件签名/规则知识库 | `kb update` 在线拉取签名包，离线缓存使用，持续支持新格式 |

## 快速开始

```bash
cd oracle_block_fix
python oracle_block_fix.py web                    # Web UI（默认 8080）
python oracle_block_fix.py help                   # CLI 帮助（50+ 命令）
python oracle_block_fix.py recover-any <target>   # 统一恢复调度
python -m unittest discover -s tests              # 327 个测试
```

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

## 真实验证

- **Oracle**：真实 ORCL11G（11.2.0.4）端到端验证 9 类场景（行卸载/误删/truncate/drop/坏块/SCN/中文/字典），修复 2 个真实缺陷（空块 rdba 误报、GBK 字符集乱码）
- **MySQL**：真实 8.0.46 / 5.7.44 验证；蒸馏 ibd2sql v2.x 算法（REDUNDANT 行格式 / Instant DDL / FIRST_BLOB / ZBLOB / TIME2 fsp / 40+ 字符集），修复 3 个缺陷
- **Linux**：JBD2 journal superblock 偏移修复（2 个真实 rm 测试转通过）；文件类型签名 17→30 种
- **测试**：327 个自动化测试全绿（1 expected failure：JBD2 精确 inode 溯源，数据已可恢复）

## 版本演进

| 版本 | 重点 |
|------|------|
| v1.5 | DSI 块结构对齐（tailchk/checksum/type-frmt 修正） |
| v1.6 | 真实块结构扫描 + Oracle 11g 深度测试 + MySQL binlog 闪回 |
| v1.7 | ibd2sql v2.x 蒸馏（REDUNDANT/Instant DDL/LOB/类型/字符集） |
| v1.8 | 真实 Oracle 11g 深度测试 + dbv 空块 rdba 修复 + GBK 字符集 |
| v1.9 | 远程/离线统一调度 + SSH 采集 + JBD2 修复 + 30 种文件签名 + 联网学习知识库 |
| v2.0 | 软件授权平台：机器码硬件绑定 + RSA-2048 离线签名验证 + 过期/特性开关 + Web 激活页与 API 网关强制 |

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
- 非 ext4 文件系统（XFS/Btrfs/NTFS）：carve 内容签名可用（FS 无关），inode/journal 级 undelete 仍仅 ext4
- 加密表空间需 keyring（提供 `is_encrypted` 检测但无 keyring 时明确报错而非虚报）

---

*所有能力声明均配套可复现的自动化测试与故障演练；*
*恢复操作请务必先复制副本 / 冻结源介质，并在外部介质上输出结果。*
