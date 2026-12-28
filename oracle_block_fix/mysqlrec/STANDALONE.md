# ORE MySQL 独立入口

该入口将 MySQL 恢复命令与完整 ORE CLI 的命令面隔离，但继续复用
mysqlrec 中现有的 InnoDB、Page-Zip、LOB、Binlog 和 PITR 引擎，不复制恢复算法。

## Python 模块方式

在 oracle_block_fix 目录运行：

```sh
python3 -m mysqlrec help
python3 -m mysqlrec mysql-recover scan ./table.ibd PAGESIZE=16384
python3 -m mysqlrec myflash ./mysql-bin.000001 TABLE=orders SCHEMA=app MODE=committed-undo
```

## Linux 离线可执行文件

构建机需要 Python 3.8+、PyInstaller 6.x，以及仓库运行时源码：

```sh
bash build_mysql_offline.sh
./dist/ore-mysql help
./dist/ore-mysql --version
```

产物为 dist/ore-mysql。此构建脚本只定义独立入口；在实际构建、目标机 smoke test
和依赖扫描完成前，不宣称已生成或验证可交付二进制。

## 暴露的命令

- mysql-recover
- mysql-verify SOURCE.jsonl TARGET.jsonl PK=id[,column...]
- myscan / mycheck / mycarve / myfix
- mybinlog / myflash / mypitr

PostgreSQL、Oracle、达梦和其他引擎命令会被独立入口拒绝。完整 ORE CLI 不受影响。

## 恢复后数据验收

使用 mysql-verify 比较源端和恢复目标端的 JSONL 行导出。每行是包含列名的 JSON 对象，
主键通过 PK 指定；行顺序不影响结果。工具按主键集合比对，并对完整行生成 SHA-256，
报告缺失行、多余行、内容不一致行、行数及表级摘要。二进制值应以稳定的 Base64 JSON
对象表示。验证过程使用临时 SQLite 索引控制内存，不修改源文件或目标文件。

示例：

```sh
ore-mysql mysql-verify source.jsonl recovered.jsonl PK=id
```

该功能验收的是导出数据；连接真实 MySQL、自动导出、对象/权限/索引联合验收仍需后续接入。

## 验收边界

- 独立入口的命令 allow-list 有单元测试。
- 底层恢复能力仍以各引擎专属测试和真实数据库验收为准。
- 源数据文件保持只读；不要把候选修复或解析报告当作已经写回修复。
- PyInstaller 构建、Linux 目标机运行、真实 MySQL 5.7/8.0 表空间和 Binlog
  端到端验收均需单独执行并记录结果。


## Python API

服务或自动化调用方可以直接导入 mysqlrec.api，复用同一套恢复引擎：

\`\`\`python
from mysqlrec.api import (
    recover_pagezip_page,
    recover_external_lob,
    build_binlog_recovery,
    verify_recovery_exports,
)
\`\`\`

API_VERSION 当前为 1。该接口提供 Page-Zip 页恢复、外置 LOB 读取、
事务门控 Binlog 反向 SQL 构建和 JSONL 恢复验收。它是 Python 集成 API，
不是独立 HTTP 服务；REST 服务端点和数据库连接器自动导出仍属于后续工作。
