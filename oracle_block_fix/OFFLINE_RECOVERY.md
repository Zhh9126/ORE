# 离线恢复与复验

在 oracle_block_fix 目录运行。请保留只读源副本，输出使用新文件。以下标明实库版本与样本范围。

## MySQL 压缩表

```sh
python3 -m mysqlrec.pagezip_table table.ibd recovered.sqlite \
  --size 4096 --logical 16384 --space 12 --index 135 \
  --columns 'id:int4!,v:int4!' --pk 1 --count 900
```

替换示例页大小、空间号、聚簇索引号、物理列顺序、主键列数与预期行数。要求单表空间、显式主键和支持的列布局。默认要求完整的双向叶链。提供独立全表摘要或逐行基线后，可尝试按不重叠的递增整数主键范围恢复失联叶页。SQLite 中 recovered 按 seq 保存行值、原始记录体和来源，external_fields 保存外置字段原字节，evidence 保存摘要。默认排除删除标记。行数一致不能证明事务可见性。可用 --expected 校验源端按键序排列、逐行紧凑 UTF-8 JSON 加换行的 SHA-256，键顺序与列定义一致。不要将物理行导出视为已经导入 MySQL 的实例。

test_pagezip_table.py 的两叶样本按 2、1 的页序回放两次，输出两行，摘要为 aa5421108dd8037775b96c8daecf238db6aa9638ee96c45f0204312484d4160d。另一个样本恢复两个外置字段，第二个为 XYonemiddleend。

## 其他恢复路径

| 模块 | 入口与构造样本结果 | 边界 |
|---|---|---|
| Oracle | recovery.securefile_routes 经 LobResolver 调用。跨文件两层候选路径拼接 zlib 与 gzip，得到 firstsecond | 需独立提供长度和摘要。块尾未验证，地址命中不能证明原生索引语义 |
| PostgreSQL | pgrec.cross_pitr.paused_recovery 内调用 export_at_pause，模拟导出两行，暂停点发生变化时拒绝发布 | 单个普通表，COPY 文本格式，不包含子表。实际 WAL 由 PostgreSQL 重放 |
| SQL Server | mssql_forward.recover 将两文件损坏槽位恢复到偏移 96，解析出 77 和 abc | 每页需原始 SHA-256，单槽位修复仅适用于支持的转发记录 |
| DM8 | dmrec.pages.parse_page 开启 salvage，在水位与中间两槽损坏时读出四行并保留删除标志 | 要求首尾有效、记录数相符且行体连续，中间未知槽号标为 -1 |

## 引擎测试

在装有相应服务端工具的隔离 Linux 环境，以普通用户分别执行。脚本自建临时数据目录。缺少工具退出 77。

```sh
bash tests/integration/mysql_zip_table.sh
bash tests/integration/cross_timeline_pitr.sh
```

MySQL 要求真实 900 行源表逐行相等、至少两张叶页及非空修改日志。PostgreSQL 要求跨 Timeline 恢复后仅出现 1 和 2，排除目标之后写入的 3，并逐字节检查 COPY 文件。

## 从压缩表恢复库生成 MySQL 导入事务

先用新版 pagezip_table 导出，二进制列、BLOB 及按 BLOB 读取的 TEXT 使用单键 hex 对象。列值的 JSON 编码会影响源端摘要，必须由源端按相同编码独立计算预期值。整数按原值记录，NULL 与空字节串分开。旧版恢复库缺少 binary_encoding 标记时需要重新导出。

```sh
python3 -m mysqlrec.pagezip_sql recovered.sqlite restore.sql \
  --table restored --expected "$SOURCE_SHA256"
```

仅生成 INSERT 事务。支持整数、字符和二进制列，其他非空值拒绝生成。目标为预先创建且结构相同的空 InnoDB 表，使用隔离数据库的批处理客户端执行，遇错即停，避免 --force。命令不会连接数据库。只在导出顺序、摘要与行数都一致后发布文件，不覆盖已有输出。集成脚本会在临时库运行导入并逐行对比 900 条源数据。

## 构造样本复验

| 测试 | 构造样本与结果 |
|---|---|
| test_pagezip_table | 两条含外置字段的 INSERT 在 SQLite 临时表执行后逐字节读回，第二条为 ff006f6e656d6964646c65656e64。未执行 MySQL 专属会话语句 |
| test_securefile_routes | 4、16、32 KiB 块的三层地址候选遍历。三个文件中拆分的压缩成员与重复原始片段组合得到 1006 字节。仍需已知目标摘要，不代表完整原生索引解析 |
| test_cross_pitr | 可传 restore_point 选择命名恢复点，同时要求回放末尾 LSN 精确一致。集成脚本包含已回滚记录 99 和目标之后的记录 3，期望仅剩 1 和 2 |
| test_mssql_forward | mssql_forward --discover 从目标行反查源 RID。两个文件的槽位均为 0xffff 时恢复 77 和 abc。仍需每页的原始摘要和字段布局，空结果不能证明没有转发行 |
| test_dmrec | 构造六行页的水位、首尾行、两个内部槽同时损坏，提取中间四行并保留删除标记。仅在 salvage 模式尝试 |

GitHub Actions 运行 52676087286 显示失败，未返回执行步骤或产物。以下实库记录来自独立的 Linux 临时实例。

## 实库复验记录

PostgreSQL 16.2 从时间线 1 的基础备份恢复到时间线 2 的命名恢复点。源库使用 125 个连接、4 个预备事务和每事务 128 把锁。正常回放、回放进程中断重启、控制进程中断接续分别暂停于各次独立生成的 0/5E939B0、0/5E93B00、0/5E934B8。三次均对比两个普通表，匹配 1,000,002 行，缺失和多余各 0。回滚的 99 和恢复点之后的 3 均未导出。回环模式使用临时密码和本机地址。

```sh
ORE_TEST_LOOPBACK=1 bash tests/integration/cross_timeline_pitr.sh
ORE_TEST_LOOPBACK=1 ORE_TEST_INTERRUPT=1 bash tests/integration/cross_timeline_pitr.sh
ORE_TEST_LOOPBACK=1 ORE_TEST_CONTROLLER=1 bash tests/integration/cross_timeline_pitr.sh
```

MySQL Community 5.7.29 使用本地 bootstrap 模式，关闭原生异步 I/O。临时库写入两个 INT 列，压缩页 4 KiB，6 个叶页，9 项修改日志操作。原件和破坏全部叶页前后链接的副本分别对比 900 行成功。副本重建了 10 个链接，重新导入后 SQL 导出与源端逐字节一致。逐行 JSONL 的 SHA-256 为 `e3da5653d26dfc9c0cb0656b4977d8372acde6cac518ed67ff9cd0248725dd46`。未覆盖 MySQL 8、外置字段和并发写入。

```sh
bash tests/integration/mysql57_zip_bootstrap.sh
```

## Oracle 离线修复副本

```sh
python3 -m core.verified_dbf source.dbf recovered.dbf trusted.json --rfile 3 --size 8192 --order little --mirror same_snapshot.dbf
```

使用离线小文件表空间副本。trusted.json 的键为十进制物理块号字符串，值为损坏前对应完整块的 SHA-256。只允许选择 2 号及以后的块。镜像可省略，应与源文件来自同一快照。保留原件，拒绝覆盖已有输出。支持联合修复地址、头尾冗余字段与校验值，并复用已验证的同快照镜像和分片合成路径。选中块需通过块号、块尾、适用的块校验及独立摘要检查。任一失败均不发布副本。未选中块原样复制，报告中的 unchecked_blocks 为未鉴定数量。全文件输出摘要用于回读核对，不能证明未选中块正常或数据库事务一致。未做真实 DBF 挂载验收。

SecureFile 损坏父桶可联合提取多级子桶的连续后缀与相邻子桶前缀。遇环、空分支或不连续的已识别地址时切断候选。仍需独立长度及摘要，不保证完全解释厂商索引。

## 历史行与转发行的构造样本

金仓按历史行 xmin 和删除事务 xmax 隔离旧 TOAST 切片，用提交 WAL 补齐同一版本。相同序号内容冲突、创建事务未确认、版本不匹配均拒绝。SQL Server 非压缩堆转发行可借对端 RID 联合修复页标识、槽偏移及隐藏指针，仍要求可信原页摘要。

openGauss 可配合 --slot、--td-offset 使用 `--undo-chain dump.json RELOID RELFILENODE`。输入为 gs_undo_dump_record 字段组成的 JSON 数组，需 undoptr、xactid、reloid、relfilenode、blockno、uoffset 和 blkprev。使用十进制或带 0x 前缀的整数。匹配行另需从独立证据获取完整旧元组 tuple_hex 及 tuple_sha256。沿同事务同块链跳过别的行，遇缺片、环或身份不符停止。上述 JSON 入口需要已导出的完整旧元组。下文的二进制段入口可独立使用。

## 四项离线复验入口

以下四项使用构造文件做回归。没有真实厂商实例的比对结果。只读源文件，测试损坏请使用单独副本。摘要必须取自未损坏的可信来源。

### openGauss 二进制 UNDO 段

```sh
python3 -m pgrec.ustore heap --page 0 --slot 2 --directory-offset 160 \
  --td-offset 96 --layout id:int4:0 --undo-segment 7 18 segment-a \
  --undo-segment 7 19 segment-b --undo-target 34 55 "$OLD_TUPLE_SHA256" 24
```

参数为演示值。每段依次指定 zone、逻辑起始页和路径。目标参数依次为关系 OID、relfilenode、独立旧元组 SHA-256、续页跳过的页头字节数。按 TD 地址读取 8 KiB 页，沿 blkprev 跳过同事务其他槽，验证事务、块、表和槽。旧元组不需要另存为 JSON。实验布局假定小端、22 字节主头和 14 字节块头紧凑排列。按可选头长度尝试完整旧行或用 oldxactid 减去页基准补回 4 字节短事务号。只有唯一匹配摘要的图像才返回。保留 utype、uinfo 和路径，不判定可见性。差量候选将短事务号、旧行头、当前行体未变前缀、差量中的旧值和未变后缀拼回。旧头可带额外 hoff 字节，标志位 1 和 2 分别指定小端两字节前缀和后缀长度。禁止区间重叠或从当前头部借字节。此布局是待实库验证的假设，不能按版本号推定兼容。字段顺序参考[Ustore 存储结构说明](https://www.modb.pro/db/236025)。

### Oracle SecureFile

行导出在 secure_maps 中以 locator 的 SHA-256 为键，同时提供 length、sha256 和 mine_missing=true，可在缺少直接映射时扫描同对象的桶树。只对所有终端边均能对应短 INODE 的完整根路径尝试严格重读。逐块验证文件、地址、LOBID、高水位、块尾以及启用的校验值，最后匹配整个 BLOB 摘要。构造文件覆盖三级跨文件路径、非对齐叶描述符和多段紧凑向量。裸地址命中不进入这一行导出路径。该方法仅验证候选内容，不能证明任意 Oracle 版本的索引布局。

### 金仓二进制 WAL

```sh
python3 -m pgrec.kes_segments kes.json --xid 42
```

kes.json 含 tables 和 segments 两个数组。每个表使用 name、rnode 和 columns。rnode 为 [表空间号,数据库号,物理文件号]，列按物理顺序提供 [名称,类型 OID,定长字节数或 -1]。外置列可补充 toast_oid、toast_node、toast_path。每段含 name（24 位十六进制文件名）、source（路径）、可选的 mirror 以及 pages（依次列出每个 8192 字节页的 SHA-256 小写字符串）。

仅使用匹配该实验布局的 V9 完整段。段首至段尾须能闭合记录，魔数 0xD101 本身不能区分 KES 和 PG12。每页先校验原件、镜像或组合结果，再验段名、连续地址、系统标识、时间线、24 字节记录头、CRC32C、前向追溯链和提交证据。输出已提交操作的 JSON，保留 UPDATE 的 where 前镜像。遇不完整事务图像、校验失败或空结果拒绝输出。不要把构造样本上的 CRC 兼容性外推至所有版本。

### SQL Server 多文件堆表

```sh
python3 -m mssql_table table.json source.jsonl recovered.sqlite
```

table.json 中 layout 是 mssql_heap 的物理字段布局。files 数组中每项包含整数 file_id、source、可选 mirror、pages。pages 是从页号十进制字符串到可信原页 SHA-256 的映射。对同一快照的同一张未压缩堆表指定全部目标数据页。source.jsonl 每行是源库独立导出的 JSON 数组，按物理列顺序，类型与解码值一致。比较不依赖行序，保留重复次数，区分空串和 NULL。只在全部页面、逐行对比和 SQLite 完整性检查通过后创建新输出。返回的 SQLite 包含 recovered、pages 和 evidence。整表入口还会将 9 字节转发指针与带 10 字节隐藏反向引用的目标行匹配。forward_links 保留两端 RID，recovered 按来源 RID 只计一次，raw_hex 为目标行记录。缺失、孤立、重复或反向不一致的记录阻止发布。构造文件通过不代表真实 MDF/NDF、压缩页或数据库联机恢复已通过。

## 损坏复演和独立比对

所有命令在 oracle_block_fix 目录执行。使用离线、脱敏、同一实例同一快照的副本。当前回归只使用构造文件。工具无法证明文件来自哪个数据库版本，需一并保存厂商版本输出和采集记录。

### Oracle 多级桶扫描

```sh
python3 -m recovery.securefile_inode "$LOCATOR_HEX" recovered.bin \
  --file 2 a.dbf --file 3 b.dbf --scan-inodes 2 "$BLOB_BYTES" --sha256 "$BLOB_SHA256"
```

提供 SQL 独立导出 BLOB 的逻辑长度及 SHA-256。扫描入口只接受完整桶路径，直接短描述符或 LOBMAP 另用原有命令。报告的 trace.offset 是存储流偏移。相同 LOBID 下完整重复的物理范围只读取一次，部分重叠拒绝。尝试按块偏移 100 的候选标志 0x10 解析跨块 zlib 或 gzip 流，要求正常结尾、逻辑长度与摘要一致，存储和解压后各限 16 MiB。重复地址命中只能证明复用，不能证明已解析厂商的跨 LOBID 去重字典。不同压缩级别、独立去重和组合场景均需对照 DBF、源端 BLOB 和段配置实测。

### openGauss 前后页比对

```sh
PYTHONPATH=. python3 tests/integration/verify_ustore.py cases.json
```

每种版本分别采集原地更新前后的关系文件及更新后的 UNDO 段。cases.json 为数组，每项包含 build、before、after、before_sha256、after_sha256、block、slot、directory_offset、td_offset、layout 或 packed、reloid、relfilenode、page_header、segments、sql_before、sql_after。两个摘要分别取对应版本的目标 8192 字节页。segments 每项是 [zone,起始页,路径]。两个 SQL 结果是按列名组织的独立行值。工具从旧页计算旧行摘要，将新页与 UNDO 段送入解码器。回放必须使用差量路径，同时与旧行字节、新旧 SQL 值一致。完整镜像不能代替差量验收。

### 金仓与 SQL Server 损坏复演

```sh
python3 tests/integration/damaged_files.py kes clean-kes.json changes.json
python3 tests/integration/damaged_files.py mssql clean-table.json source.jsonl
```

输入上述对应格式的完好文件清单。脚本在临时目录为所选页面的两份副本注入不同位置的损坏（堆表页相邻，WAL 页分离），将损坏副本交给恢复命令。原件只读，测试结束清理临时文件。金仓所有 WAL 和数据页共享 16384 次组合尝试预算。SQL Server 必须同时给出 MDF 和 NDF 中属于该表的数据页，脚本要求每页都经过重建并通过整表 SQL 多重集比对。文件扩展名不能证明样本真实性。

金仓另需 heap_pages 数组，每项提供 rnode、block、source、sha256。source 为从 0 号块开始的关系文件，sha256 为目标块原始摘要。可选 xid 限制事务。脚本另行破坏堆页头，用 WAL 恢复后逐字节比对完好页。changes.json 为独立核对的操作数组，每项含 qname、xid、op、where、values，缺失字段用 null。正常离线恢复可用同样的 heap_pages 直接指向已损坏文件，运行 pgrec.kes_segments。优先使用所选已提交操作涉及的同关系主分支同块整页镜像，也可将镜像和残存字节组合。输出 recovered_hex 供另存，原页已完好时 repaired 为 false。缺少可信摘要或缺段时拒绝恢复。

### 金仓无整页镜像的 INSERT 恢复

同一入口可读取单行 INSERT 和 HEAP2 批量 INSERT 块数据。要求残存页头、槽目录、行首 18 字节完好。按 WAL 槽号定位并校验行长、xmin、xmax、CTID 和槽区间，只从元组偏移 18 开始覆盖。多条记录可修复不同槽。repair.method 为 wal_insert 时，repair.records 按从新到旧列出参与合成的 LSN、子事务、提交事务和槽号。仅整页 SHA-256 与损坏前基准一致时返回字节。不支持据此重建损毁的页头、槽目录或通用 UPDATE/DELETE 重放。

| 原生算法 | 真实文件恢复 | 实库一致性验收 |
|---|---|---|
| 已实现上述受限 INSERT 路径。构造 WAL 覆盖两种槽编码、乱序批量和跨记录恢复 | 尚缺真实金仓关系文件和配套 WAL | 尚缺同版本 SQL 基准和恢复后比对，未计完成 |

### 金仓无整页镜像的 UPDATE 和 DELETE 行体修复

沿用 `python3 -m pgrec.kes_segments kes.json --xid 42` 和 heap_pages。日志窗口必须能建立可信的已提交历史。普通 UPDATE 可跨块，HOT UPDATE 仅支持同块。沿用现有 WAL 解码器还原包含前后缀的更新后行体。新版本须保留前 18 字节和指向自身的 CTID。旧版本必须有可追溯的创建事务和旧行载荷，保留前 22 字节，验证 xmin、xmax、删除状态和下一版本地址。DELETE 使用自指地址，恢复删除前的行内容并保留已删除状态。

结果中的 repair.method 为 wal_versions 时，repair.records 按尝试顺序记录每个生效的 LSN、来源事务、提交事务、创建事务、槽号和版本角色。可用 UPDATE_OLD、UPDATE_NEW 和 DELETE_OLD 区分。物理数据不写入逻辑操作列表。仅当整个页匹配独立可信的原页 SHA-256 时发布结果。任一请求页无法验证则整批报错。行体回放本身无法修复丢失的页头，部分槽目录损坏可再尝试下述重建，也不执行数据库级事务重放。

| 原生算法 | 真实文件恢复 | 实库一致性验收 |
|---|---|---|
| 已实现受限行体修复。构造二进制 WAL 验证同页更新、跨页更新、HOT 更新、删除、回滚及错误身份拒绝 | 未取得真实金仓关系文件及对应 WAL | 未取得同版本 SQL 对照，未计入完成 |

## 四项恢复的新增路径与验收范围

| 模块 | 原生算法和当前限制 | 真实文件恢复 | 实库一致性 |
|---|---|---|---|
| Oracle | 直接 INODE 或完整多级桶路径与所有者引用一致时验证共享块。未解析去重字典 | 缺共享块 DBF 和定位器 | 缺两个独立 BLOB 导出 |
| openGauss | 同块同槽连续差量回放，支持以残存 TD 追溯旧事务，沿用候选布局 | 缺不同版本 UHeap 和 UNDO 文件 | 缺连续更新各版本行值 |
| 金仓 | 无整页镜像时恢复行体及部分槽目录 | 缺真实关系文件和对应 WAL | 缺事务前后 SQL 结果 |
| SQL Server | 无镜像时修复两端多条转发 RID 和页面标识 | 缺真实 MDF、NDF 及表分配页清单 | 缺同快照整表行值 |

以上均只完成构造文件回归，不计实库验收。保留原文件，只使用隔离输出。

### 直接定位器共享块

```sh
python3 -m recovery.securefile_inode "$TARGET_LOCATOR" target.bin --file 2 a.dbf --file 3 b.dbf \
  --sha256 "$TARGET_SHA256" --shared-lob "$OWNER_LOCATOR" "$OWNER_SHA256"
```

每个共享块所有者提供一个 --shared-lob，最多 32 个。定位器为十六进制。两个定位器必须包含同一物理起点、块数和存储长度。先核验所有者整值，再复读目标引用的块，检查 LOBID 和块摘要，最后核验目标整值。所有者的逻辑与存储长度合计不超过 64 MiB。trace 保留 owner_lob_id 及共享块的 donor_sha256。仅凭内容相似不推断共享。该入口不能与 --lobmap 混用。若目标为不透明定位器，另可结合 --scan-inodes 扫描下述共享桶路径。

### 连续历史元组

在二进制段命令的 --undo-target 后增加一个或多个 --undo-older SHA256。依次给出从近到远的额外旧元组摘要，含首个历史版本共至多 64 个。每一步使用上一步核验过的元组作为差量基准，默认模式下，继续前要求短事务号仍指向相同事务。结果位于 before_image.older_versions，每项保留独立的 UNDO 路径。默认不跨事务。路径循环或任一摘要不符时整次失败。

### 金仓与 SQL Server

金仓多行 INSERT 回放对照残留的槽、创建事务、删除事务、CTID 和较晚版本的修复记录，仅恢复仍有效的槽。已删除行由相应 DELETE 的旧版本路径处理。缺少必要事务时不得发布不完整页。

SQL Server 沿用 mssql_table 接口。常规页面修复失败后，利用清单中转发行和目标行的物理槽作为候选，尝试复原页标识与单条转发指针。两端都丢失 RID 时仍需槽目录和记录类型可辨认。两类候选各限 65536 个，全表至多尝试 65536 次。每页独立摘要、双向引用和整表 SQL 多重集均需通过。

### 多级桶共享块和跨事务回放

Oracle 对目标直接描述符缺失的情况可合用以下参数。

```sh
python3 -m recovery.securefile_inode "$TARGET_LOCATOR" target.bin --file 2 a.dbf --file 3 b.dbf \
  --scan-inodes 2 "$LOGICAL_LENGTH" --sha256 "$TARGET_SHA256" \
  --shared-lob "$OWNER_LOCATOR" "$OWNER_SHA256"
```

扫描同一对象的多级路径，要求所有末端均有完整短描述符，同时出现目标及每个指定所有者的块，最多尝试八条候选路径。校验所有者直接定位器、对应范围和双方整值。在输出检查 inode_root、inode_edges、trace 中的 owner_lob_id。仅支持有独立证据的共享块，不推断去重字典格式。

openGauss 使用 --undo-older 时可显式增加 --undo-follow-td 和 --sha256 PAGE_SHA256。要求采集时独立记录的当前页摘要。遇旧事务时，从已验证的旧元组取得 TD 号，核对同页描述符的完整事务号，从该描述符重新读取 UNDO 链。拒绝描述符复用、空指针、环、摘要错误和跨块跳转。每个版本保留 source_td、transaction_hops 和该事务的 undo_path。不可据此推断事务已提交。

### 无镜像页面的多处损坏

SQL Server 会先尝试唯一反向引用。两端同时缺失多条指针时，每页最多考虑 16384 种候选组合，不重复使用同一端点。还需能识别槽位置和记录类型。repair_json.method 为 multiple_rids 时，repairs 列出每条修复的槽号、原指针、偏移和目标。超出组合预算后可继续尝试原先的单条修复。

金仓在直接行体恢复失败时，可利用已提交 WAL 的槽号、记录长度、创建和修改事务以及物理 CTID 重新定位行。页头、元组身份和受支持的 KES 页几何信息必须保留。同一槽存在多个符合条件的物理位置时停止推断。仅修复目录时 method 为 wal_directory，联合修复时原方法附加 directory 及 encoding。两种情况都必须通过原页摘要。未覆盖混合未知状态位、任意被覆盖的元组头或全部缺失的页。

## 已有损坏文件的直接比对

```sh
python3 tests/integration/damaged_files.py kes kes.json changes.json --as-received
python3 tests/integration/damaged_files.py mssql table.json source.jsonl --as-received
```

该模式直接读取清单指定的离线文件，不再创建第二次损坏。至少一个主数据页的实读摘要须与独立可信的原页摘要不符。仅 WAL 损坏或所有数据页完好时不能算作数据页损坏验收。输入格式沿用前文的两套清单。该命令只输出比对统计，临时验证产物会清理。需要保留恢复结果时使用正常的 pgrec.kes_segments 或 mssql_table 命令。来源与版本由采集方独立记录，as_received 仅说明脚本未再注入损坏。

- 金仓检查每个请求页的源摘要、恢复后字节、目标摘要及修复状态。将修复记录和目录修复所用的 LSN、来源事务、提交事务及关系号与已接受操作核对。matched_changes 按清单顺序核对全部操作。changes.json 需按提交先后、同一事务内按日志先后排列。与旧版无序比对不同，顺序不一致会失败。不能据此外推未选表的一致性。
- SQL Server 要求同时提供 MDF 与 NDF。核对页清单、修复页数量，并重新打开 SQLite 逐行核对 SQL 导出，保留重复次数。matched_rows 是匹配行数。只有源端导出和页清单覆盖同一快照的整表时才可作为整表核对结果。

### Oracle 独立所有者索引

--scan-inodes 配合 --shared-lob 时，若所有者定位器的描述符为空，可在同一对象中寻找独立的完整所有者桶树。其所有叶块须属于该所有者，并通过所有者整值摘要。命中多个完整根、与目标树共享索引节点、仅存在目标子树或摘要冲突均拒绝。结果的 owner_roots 保存发现的根地址。此模式需要已知所有者 LOBID 和独立摘要。缺少定位器时可使用下述摘要反查，仍不提供任意去重字典解析。

### openGauss 续页头候选

--undo-target 的最后一项可以是单个已知字节数，也可用逗号分隔 2 至 16 个不同的候选字节数，例如 24,32,48。verify_ustore.py 的 page_header 同样可用整数数组。只有一个布局能通过请求的整段历史和所有旧行摘要时，才返回该 page_header。记录不跨页时可能无法区分，需提供已知布局。不能从页头长度推断产品版本。

| 模块 | 本次回归 | 真实文件恢复 | 实库一致性 |
|---|---|---|---|
| Oracle | 所有者独立根、缺失与歧义拒绝 | 待取得 DBF 及定位器 | 待提供完整 BLOB 对照 |
| openGauss | 三种续页头构造样本和歧义拒绝 | 待取得分版本 UHeap 及 UNDO | 待核对更新前后 SQL 值 |
| 金仓 | 直接读取预先损坏的构造关系文件和 WAL | 缺真实文件 | 缺独立事务清单 |
| SQL Server | 直接读取预先损坏的构造 MDF/NDF，拒绝完好样本 | 缺真实文件 | 缺同快照全表导出 |

## 离线物理布局发现和回读

### Oracle 按整值摘要反查共享所有者

```sh
python3 -m recovery.securefile_inode "$TARGET_LOCATOR" target.bin --file 2 a.dbf --file 3 b.dbf \
  --scan-inodes 2 "$LOGICAL_LENGTH" --sha256 "$TARGET_SHA256" --owner-sha256 "$OWNER_SHA256"
```

缺少所有者定位器时，每个所有者提供一个独立的完整 BLOB SHA-256，不能同时使用 --shared-lob。目标对象必须唯一，且需保留目标自己的数据块。扫描同对象的候选树，筛选与目标共享物理叶块的单所有者独立树。每个摘要只能命中一棵完整树，找到的 LOBID 和根地址见 owner_roots。拒绝重复摘要和多个根。此方法依赖短描述符和已知摘要，不能解读任意厂商去重字典。

### openGauss 自动发现连续 TD 数组和行目录

```sh
python3 -m pgrec.ustore heap --page 0 --slot 2 --sha256 "$PAGE_SHA256" --discover-offsets \
  --layout id:int4:0 --undo-segment 7 18 segment-a --undo-segment 7 19 segment-b \
  --undo-target 34 55 "$OLD_TUPLE_SHA256" 24,32,48
```

上述数值仅为示例。当前页必须有独立摘要。利用目标槽、元组边界、短事务号、TD 编号和非空 UNDO 指针寻找唯一布局。仅适用 TD 数组紧邻行目录的候选格式。存在间隔时使用原有显式偏移参数。verify_ustore.py 可设 discover_offsets 为 true，前后两页都须能独立定位。输出包含两个目录位置、更新后的 TD 偏移和续页头长度，不据此推断产品版本。

### SQL Server 回读重建字节

mssql_table 增加 --keep-repaired-pages，在 SQLite 的 repaired_pages 表中按 file_id、page 保存经过修复或由镜像替换的完整页面。原始页可能含已删除记录及未用空间，默认不保留。damaged_files.py mssql --as-received 仅在临时库启用，重开后逐页重新计算摘要并检查数量，verified_images 为实际验证页数。

本次仅有构造文件回归。四项真实文件恢复和实库一致性均待验证，需要原始脱敏采集、数据库版本、损坏前可信摘要及同快照 SQL 导出。金仓还需要对应 WAL，openGauss 需要相应 UNDO 段，Oracle 需要源端 BLOB 和定位器，SQL Server 需要完整分配页清单。

## 金仓主表与 TOAST 联合恢复

当外置字段关系文件也受损时，在 kes.json 顶层增加 toast_pages。每项包含 rnode、block、source、sha256，与 heap_pages 的寻址和独立摘要规则相同。tables 中给出对应主表的 toast_node 和 toast_oid，同一关系不同时指定 toast_path。默认表空间号 0 和 1663 按同一位置识别。下列片段只展示新增字段。

```json
{
  "toast_pages": [
    {"rnode":[1663,100,905],"block":7,"source":"905","sha256":"替换为原始第7页摘要"},
    {"rnode":[1663,100,905],"block":8,"source":"905","sha256":"替换为原始第8页摘要"}
  ]
}
```

```sh
python3 -m pgrec.kes_segments kes.json --xid 42
python3 tests/integration/damaged_files.py kes kes.json changes.json --as-received
```

第二条命令的事务过滤值由清单中的 xid 指定。最多选择 1024 个 TOAST 页。损坏页须能从所选已提交操作的 WAL 修复，可使用整页镜像或受支持的增量记录。窗口之前的完好页仅在原始摘要匹配时纳入。请列全恢复所需的历史和当前切片所在页。清单未列出的页面不会作为备用数据源。

工具先验证 TOAST 页摘要、目录、物理关系和事务，再将已验证页写入隔离临时文件用于切片读取。随后解码主表，按创建和删除事务区分同一外置编号的不同版本。临时文件只供解码器读取，不能直接挂载。toast_pages 输出页内容和修复证据，toast_operations 保留所选切片操作的事务标识，主表 operations 不混入切片操作。验收结果中的 damaged_pages 包含两类数据页，toast_repaired 只统计外置字段关系修复页数。

## SQL Server 转发行与重复行复验

使用 mssql 模式的 --as-received 重新打开恢复结果，核对来源 RID、原始转发指针、目标页及目标记录隐藏的反向 RID。verified_forwarded 表示通过回读的转发行数，duplicate_rows 为总行数减去不同值的行数，重复行均保留。独立导出按多重集比较，不能用 DISTINCT 去重后再导出。

| 模块 | 本次构造文件测试 | 真实文件恢复 | 实库比对 |
|---|---|---|---|
| 金仓 | 跨段 WAL、损坏主表、损坏 TOAST 页、完好历史切片联合恢复，旧值 oldval 和新值 newval 使用相同外置编号 | 待取得真实关系文件与日志 | 待取得源端操作序列 |
| SQL Server | MDF、NDF 各 1 页同时损坏，4 条转发行包含 2 条重复值，逐条验证双向指针 | 待取得真实多文件副本 | 待取得同快照全表导出 |
