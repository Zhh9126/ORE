# 离线恢复与复验

在 oracle_block_fix 目录运行。请保留只读源副本，输出使用新文件。以下为构造样本的结果。真实引擎集成测试尚未通过。

## MySQL 压缩表

```sh
python3 -m mysqlrec.pagezip_table table.ibd recovered.sqlite \
  --size 4096 --logical 16384 --space 12 --index 135 \
  --columns 'id:int4!,v:int4!' --pk 1 --count 900
```

替换示例页大小、空间号、聚簇索引号、物理列顺序、主键列数与预期行数。要求单表空间、显式主键、完整的双向叶链和支持的列布局。SQLite 中 recovered 按 seq 保存行值、原始记录体和来源，external_fields 保存外置字段原字节，evidence 保存摘要。默认排除删除标记。行数一致不能证明事务可见性。可用 --expected 校验源端按键序排列、逐行紧凑 UTF-8 JSON 加换行的 SHA-256，键顺序与列定义一致。不要将物理行导出视为已经导入 MySQL 的实例。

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

## 本轮离线复验

| 测试 | 构造样本与结果 |
|---|---|
| test_pagezip_table | 两条含外置字段的 INSERT 在 SQLite 临时表执行后逐字节读回，第二条为 ff006f6e656d6964646c65656e64。未执行 MySQL 专属会话语句 |
| test_securefile_routes | 4、16、32 KiB 块的三层地址候选遍历。三个文件中拆分的压缩成员与重复原始片段组合得到 1006 字节。仍需已知目标摘要，不代表完整原生索引解析 |
| test_cross_pitr | 可传 restore_point 选择命名恢复点，同时要求回放末尾 LSN 精确一致。集成脚本包含已回滚记录 99 和目标之后的记录 3，期望仅剩 1 和 2 |
| test_mssql_forward | mssql_forward --discover 从目标行反查源 RID。两个文件的槽位均为 0xffff 时恢复 77 和 abc。仍需每页的原始摘要和字段布局，空结果不能证明没有转发行 |
| test_dmrec | 构造六行页的水位、首尾行、两个内部槽同时损坏，提取中间四行并保留删除标记。仅在 salvage 模式尝试 |

GitHub Actions 运行 52676087286 显示失败，未返回执行步骤或产物。以上结果均未通过真实数据库验收。
