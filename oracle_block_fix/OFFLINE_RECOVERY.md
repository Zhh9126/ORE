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

openGauss 可配合 --slot、--td-offset 使用 `--undo-chain dump.json RELOID RELFILENODE`。输入为 gs_undo_dump_record 字段组成的 JSON 数组，需 undoptr、xactid、reloid、relfilenode、blockno、uoffset 和 blkprev。使用十进制或带 0x 前缀的整数。匹配行另需从独立证据获取完整旧元组 tuple_hex 及 tuple_sha256。沿同事务同块链跳过别的行，遇缺片、环或身份不符停止。尚不能直接读取 UNDO 段或回放差量。以上三个模块均未完成本轮实库验收。
