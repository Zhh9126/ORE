# ORE 多引擎数据恢复平台

ORE 从数据库文件、事务日志和磁盘镜像中提取数据，支持离线分析、修复副本、导出记录，以及用独立基线核对恢复结果。工程目录沿用 `oracle_block_fix`，命令帮助和部分界面仍使用历史名称 `aidbm`。

**先保留原件，再操作副本。** 对源文件制作只读快照，记录数据库版本、文件清单和摘要。将恢复结果写到另一块介质，在隔离实例中验证后再决定是否导入。修改块、重建文件头和执行回放前，先检查目标路径。

## 从哪里开始

| 手头的材料 | 第一步 | 可以得到什么 |
|---|---|---|
| 数据目录、备份和日志混放，尚不清楚哪些可用 | `recovery-probe` 盘点，`recovery-plan` 评估 | 候选材料、缺失条件和恢复建议。探测不会启动恢复 |
| 只剩磁盘或分区镜像 | [识别分区并预览文件](#磁盘镜像恢复) | 文件候选、导出副本和校验报告 |
| 有数据文件、表结构或日志 | [按数据库选择入口](#数据库恢复) | 根据格式提取记录、重建历史值、生成 SQL 或修复副本 |
| 有损坏前的 SQL 导出或独立摘要 | [核对恢复结果](#验收与复现) | 检查缺行、多行、重复次数、字段值或大对象字节 |

## 快速开始

在仓库根目录执行。建议使用 Python 3.11。下文所有 Python 命令和测试脚本均从 `oracle_block_fix/` 目录运行。

```bash
cd oracle_block_fix
python3 oracle_block_fix.py help
python3 oracle_block_fix.py capabilities
python3 oracle_block_fix.py disk-recover -h
```

按需选择以下入口。将示例路径替换为现场副本路径。

```bash
# 只读盘点本地 MySQL 材料
python3 oracle_block_fix.py recovery-probe mysql /mnt/evidence/mysql

# 查看统一调度参数。recover-any 可以实际执行恢复
python3 oracle_block_fix.py recover-any -h

# 查看 MCP 工具目录
python3 oracle_block_fix.py mcp --list-tools
```

启动本机 Web 控制台，按终端输出的地址访问。

```bash
python3 oracle_block_fix.py web --host 127.0.0.1 --port 8080
```

CLI、Web 和 MCP 的覆盖范围有差异。下表中带 `-m` 的入口是独立 Python 模块，例如 `python3 -m mssql_table --help`。在线查询、SSH 采集和实库回放需要相应的连接条件、权限或数据库工具。

## 数据库恢复

| 引擎 | 主要入口 | 能力与限制 |
|---|---|---|
| Oracle | `info`、`dbv`、`-m core.verified_dbf`、`-m recovery.securefile_inode` | DBF 检查、坏块副本修复、行卸载。SecureFile 可遍历多级桶候选，跨文件组合压缩片段并按摘要查找共享块。完整原生索引和跨 LOBID 去重字典仍待验证 |
| MySQL | `mysql-recover`、`mybinlog`、`myflash`、`-m mysqlrec.pagezip_table`、`-m mysqlrec.pagezip_sql` | InnoDB 记录提取、Page-Zip 修改日志回放、外置字段恢复、按已提交行事件生成回滚 SQL。压缩表导出要求受支持的列布局和显式主键 |
| PostgreSQL | `pgrecover`、`pgcarve`、`pgwal`、`pgrec.cross_pitr` | 堆元组提取、WAL 解析、跨时间线按恢复点暂停并导出。PITR 需要基础备份、连续 WAL 和时间线历史，由 PostgreSQL 实例执行回放 |
| 金仓 KingbaseES | `kbdiagnose`、`kbrecover`、`kbwal`、`-m pgrec.kes_segments` | 关系页与 WAL 联合分析。可用整页镜像或受支持的增量记录修复主表和 TOAST 页，按事务区分复用同一外置编号的历史值 |
| openGauss | `ogrecover`、`-m pgrec.ustore` | Astore 行解码。实验性 Ustore 路径可发现行目录和事务描述符，读取二进制 UNDO 段并回放原地更新差量。历史元组本身不能证明事务已提交 |
| SQL Server | `-m mssql_table`、`mssql_heap`、`mssql_forward` | 处理指定的未压缩 MDF/NDF 堆表页，核对转发行双向 RID 和重复次数。需要分配页清单、物理列定义、损坏前页摘要和同快照 SQL 导出 |
| 达梦 DM8 | `dmscan`、`dmtables`、`dmrecover` | 数据文件扫描、表定位和记录导出。部分损坏页可在记录边界及数量可验证时提取连续行，无法确认的槽号标为未知 |

### Oracle 坏块修复

以下示例针对离线小文件表空间。用实际相对文件号、块大小和字节序替换示例值。`trusted.json` 以十进制物理块号字符串为键，值为损坏前完整块的 SHA-256。镜像须与源文件来自同一快照。

```bash
python3 -m core.verified_dbf source.dbf recovered.dbf trusted.json \
  --rfile 3 --size 8192 --order little --mirror same_snapshot.dbf
```

此入口只处理指定的 2 号及以后物理块。选中块验证失败时不发布副本，未选中的块原样复制。修复报告只覆盖选中块，仍需检查其他块和业务数据。

## 磁盘镜像恢复

`disk-recover` 支持 GPT、MBR 和整卷镜像，可识别 NTFS、ext4、XFS。先查看分区列表，再用实际分区 ID 预览。扇区大小有歧义时指定 `SECTOR=512` 或 `SECTOR=4096`。

```bash
python3 oracle_block_fix.py disk-recover partitions /mnt/evidence/disk.img
python3 oracle_block_fix.py disk-recover preview /mnt/evidence/disk.img PARTITION=1
```

用预览返回的文件 ID 选择导出对象。下面以 NTFS 为例。最后一条命令使用恢复结果中 `report_path` 的实际值。

```bash
python3 oracle_block_fix.py disk-recover recover /mnt/evidence/disk.img \
  PARTITION=1 IDS=ntfs:42 OUT=/mnt/output
python3 oracle_block_fix.py disk-recover verify /mnt/output/disk_RUN_ID/recovery-report.json
```

`DB_ONLY=1` 按扩展名筛选，可能漏掉无扩展名的关系文件或已丢失文件名的记录。RAID/LVM 需要先准备可读取的逻辑镜像。文件摘要复验只核对导出字节，无法证明被覆盖的数据已恢复或数据库事务一致。

## 验收与复现

以下是仓库[离线复验记录](oracle_block_fix/OFFLINE_RECOVERY.md)覆盖的具体场景。构造样本、真实文件恢复和实库一致性分别记录。

| 专项 | 算法与测试范围 | 真实文件恢复 | 实库一致性 |
|---|---|---|---|
| MySQL 压缩表 | 5.7.29，两个 INT 列，4 KiB 压缩页，6 个叶页 | 原件与叶链损坏副本各恢复 900 行 | 回导后逐字节一致。未覆盖 MySQL 8、外置字段和并发写入 |
| PostgreSQL 跨时间线 PITR | 16.2，时间线 1 → 2，正常回放及两种中断接续 | 从基础备份和 WAL 恢复至命名恢复点 | 三次均核对两表共 1,000,002 行，无缺行或多行 |
| Oracle SecureFile | 多级桶、压缩片段与共享块构造样本 | 待验证真实 DBF 和定位器 | 待对比源端完整 BLOB |
| openGauss Ustore | UNDO 续页、历史版本和差量构造样本 | 待分版本验证 UHeap 与 UNDO 段 | 待核对更新前后 SQL 值 |
| 金仓主表与历史 TOAST | 跨段 WAL 与损坏关系页构造样本 | 待验证同批关系文件和 WAL | 待核对独立事务清单 |
| SQL Server 多文件堆表 | 双文件损坏、转发行和重复行构造样本 | 待验证真实损坏 MDF/NDF | 待按同快照 SQL 导出核对整表 |

### 运行测试

```bash
python3 -m unittest discover -s tests
```

在安装了对应数据库工具的隔离 Linux 环境中，以普通用户按需执行实库测试。缺少前置条件导致的跳过不计为通过。

```bash
bash tests/integration/mysql57_zip_bootstrap.sh
bash tests/integration/cross_timeline_pitr.sh
```

已有损坏文件时，用 `--as-received` 直接核对采集副本。以下命令读取独立基线，不连接源数据库。清单格式及其他复验命令见[离线恢复与复验](oracle_block_fix/OFFLINE_RECOVERY.md)。

```bash
python3 tests/integration/damaged_files.py kes kes.json changes.json --as-received
python3 tests/integration/damaged_files.py mssql table.json source.jsonl --as-received
```

## 参考资料

- [命令注册与参数](oracle_block_fix/cli/commands.py) · [Web API](oracle_block_fix/web/api.py) · [MCP 工具定义](oracle_block_fix/mcp/spec.py)
- [镜像恢复流程](oracle_block_fix/disk_recovery/workflow.py) · [集成测试](oracle_block_fix/tests/integration/)
- [能力验收台账](docs/recovery_acceptance_ledger.md) · [历史实测报告](docs/recovery_report.md)
