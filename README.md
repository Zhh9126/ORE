# ORE 多引擎数据恢复平台

ORE 从数据库文件、事务日志和磁盘镜像中提取数据，支持离线分析、修复副本、导出记录，以及用独立基线核对恢复结果。工程目录沿用 `oracle_block_fix`，命令帮助和部分界面仍使用历史名称 `aidbm`。

**先保留原件，再操作副本。** 对源文件制作只读快照，记录数据库版本、文件清单和摘要。将恢复结果写到另一块介质，在隔离实例中验证后再决定是否导入。修改块、重建文件头和执行回放前，先检查目标路径。

## 从哪里开始

| 手头的材料 | 第一步 | 可以得到什么 |
|---|---|---|
| 数据目录、备份和日志混放，尚不清楚哪些可用 | `recovery-probe` 盘点，`recovery-plan` 评估 | 候选材料、缺失条件和恢复建议。探测不会启动恢复 |
| 误删行，有历史快照、日志或残留记录 | [按数据库选择在线或离线入口](#误删行恢复) | 删除前的候选行和核对依据 |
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

## 误删行恢复

先判断有没有删除前的行值。能取得前后两份完整表时，用 `recover-deleted` 按稳定主键导出缺失行。只有一份损坏文件时，先从下表右栏提取残留记录。只连到删除后的普通表，无法凭空还原已经清除的字段值。

| 数据库与引擎参数 | 在线读取删除前的值 | 离线提取删除痕迹 |
|---|---|---|
| Oracle `oracle` | `recover-any --scenario delete` 走 Flashback，或用 `--scn` 查询仍在 UNDO 窗口内的旧版本 | `unload` 加 `DELETED=1`，检查 DBF 内保留的行 |
| MySQL `mysql` | `recover-any --scenario delete` 或 `myflash`，需要已提交事务及完整 ROW 前镜像 | `mysql-recover recover` 加 `RECOVER_DELETED=1` 查找未清除记录，也可分析留存的 Binlog |
| PostgreSQL `postgresql` | 连接删除前的 PITR 隔离实例或使用旧导出 | `pgrecover --deleted 1` 提取堆元组，结合 `pgwal` 分析事务 |
| 金仓 `kingbase` | 读取删除前隔离副本或旧导出 | `kbrecover --deleted 1`、`kbwal`，结合主表和历史 TOAST |
| openGauss `opengauss` | 读取删除前隔离副本或旧导出 | Astore 用 `ogrecover --dead`，Ustore 可用 `pgrec.ustore` 追踪受支持的 UNDO 链 |
| SQL Server `mssql` | 已启用系统版本控制且历史仍保留的表可用 `--as-of`，普通表需旧副本 | `python3 -m mssql_heap --ghosts` 包含尚未清理的 Ghost 记录 |
| 达梦 `dm8` | 读取删除前隔离副本或旧导出 | `dmrecover --deleted-only` 提取带删除标记的候选记录 |

死元组也可能来自 UPDATE，Ghost 记录可能已被后台清理。物理标志不能单独证明用户提交了 DELETE。主键变更会表现为一条缺失和一条新增，同键删除后重插也无法仅凭两次快照识别。

### MySQL Web 隔离重建

在实例管理中登记源端 Binlog 目录和不同地址的隔离副本。副本必须处于目标事务刚提交后的状态且无并发写入或 DDL，需人工核实快照时点与实例身份。服务端安装 PyMySQL，副本填写默认库，账号需有 SELECT 和 CREATE TEMPORARY TABLES 权限。使用静态单文件 Binlog，留空表名预览，选择 GTID 和副本，点击“重建并导出”。

仅支持 CRC32、显式 BEGIN、完整 ROW 镜像和 FULL 列元数据。当前限 InnoDB、有符号整数主键、有符号整数及 utf8mb4 VARCHAR 列，不支持自增等 EXTRA 属性。请预留临时表、日志副本和整表导出空间。输出目录包含 manifest.json 和按列顺序排列的 JSONL 数组，每张表记录行数和 SHA-256。行数包含未修改行。仅操作会话临时表，永久表保持原样。

接口变更见 `/api/online/mysql/apply`。请传入 id、target_id、log、gtid 和预览返回的 binlog_sha256。旧 sql_file、limit 请求会报错。表过滤仅用于生成 SQL。导出校验不代表实库回导验收通过。

### Windows 和 Linux 用法

命令均在 `oracle_block_fix` 目录运行。Linux 使用 `python3`，Windows PowerShell 可用 `py -3`。带空格的路径请加引号。以下示例假设删除前有 100 行、删除后有 98 行，请使用独立核对的实际行数和未占用的输出路径。

**离线比对**只需两份 UTF-8 JSONL，每行一个完整对象，字段名和取值编码必须一致。无需安装数据库客户端。

```bash
python3 oracle_block_fix.py recover-deleted postgresql missing.jsonl --pk id --before before.jsonl --after after.jsonl --before-count 100 --after-count 98
```

```powershell
py -3 oracle_block_fix.py recover-deleted mssql "D:\ORE\missing.jsonl" --pk id --before "D:\ORE\before.jsonl" --after "D:\ORE\after.jsonl" --before-count 100 --after-count 98
```

**在线比对**需安装 `pyodbc` 和对应厂商驱动。Windows 在 ODBC 数据源管理器中配置匹配 Python 位数的 DSN，Linux 在 ODBC 驱动管理器中配置。使用只读账号，命令只接受数据源名称。确保两侧指向同一业务表、读取范围一致且快照稳定，避免并发写入和行级权限造成误判。

```bash
# 任一支持的引擎均可指定两个 DSN，分别指向历史副本与事后快照
python3 oracle_block_fix.py recover-deleted kingbase kes.jsonl --pk tenant_id,id --before-dsn PRE_DELETE --dsn CURRENT_COPY --table public.orders --before-count 100 --after-count 98

# 也可用 --before before.jsonl 替换 --before-dsn PRE_DELETE
python3 oracle_block_fix.py recover-deleted oracle ora.jsonl --pk ID --dsn ORA_READ --table HR.ORDERS --scn 123456 --before-count 100 --after-count 98
python3 oracle_block_fix.py recover-deleted mssql sql.jsonl --pk id --dsn MSSQL_READ --table dbo.orders --as-of 2026-12-20T08:30:00 --before-count 100 --after-count 98
```

- 表名使用两段简单标识符，大小写按库中定义填写。SQL Server 时间为 UTC。两次查询各自读取整表，不自动创建一致性快照。
- 主键支持整数、文本及组合键，按精确值比较。ODBC 二进制和定点数分别用 `$binary_base64` 和 `$decimal` 对象保存，日期时间用 ISO 文本。先确认驱动的类型转换及时间精度。
- 空键、重复键、字段集合不一致、行数不符或输出已存在时停止。输出目录要能容纳临时 SQLite 索引和恢复文件，Linux 输出文件系统需支持硬链接。
- 默认输出 JSONL 只含先前存在、事后缺失的行。终端显示候选数、同键变更数、新增数、未变化数及文件 SHA-256。命令不会回写数据库。先在隔离库核对事务、外键和业务语义。

**验证范围**：Linux 已跑通七种引擎参数的离线 CLI。在线查询路径使用 SQLite 只读连接测试。七库真实 ODBC 驱动、历史查询和 Windows 实机恢复仍待分版本验收。后文 Bash 实库脚本适用于 Linux。

### 按核准的旧行重建新副本

默认导出候选后，结合事务日志或业务审计确认哪些行确属误删。将核准行的完整原始对象单独保存为 `approved.jsonl`，不要只填主键。保持前后快照不变，另选一个新输出文件。

```bash
python3 oracle_block_fix.py recover-deleted postgresql rebuilt.jsonl --pk id --before before.jsonl --after after.jsonl --before-count 100 --after-count 98 --restore-reviewed approved.jsonl
```

新文件先写入事后表的所有行，再追加核准的旧行。若两个缺失键中只核准一个，且没有新增键，输出应为 99 行。核准文件为空、重复、旧值不一致或键已存在时不发布。输出报告中 `restored` 为补回行数，`excluded` 为未补回的候选数，`snapshot_rows` 为新副本总行数。此模式需要额外临时空间保存事后表。核准文件不能证明事务归属，仍须检查数据来源。结果是 JSONL 文件，`applied=false` 表示未写入数据库。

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

- [逐项开发计划和真实恢复验收标准](docs/recovery_delivery_plan.md)

- [命令注册与参数](oracle_block_fix/cli/commands.py) · [Web API](oracle_block_fix/web/api.py) · [MCP 工具定义](oracle_block_fix/mcp/spec.py)
- [镜像恢复流程](oracle_block_fix/disk_recovery/workflow.py) · [集成测试](oracle_block_fix/tests/integration/)
- [能力验收台账](docs/recovery_acceptance_ledger.md) · [历史实测报告](docs/recovery_report.md)
