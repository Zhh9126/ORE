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
- myscan / mycheck / mycarve / myfix
- mybinlog / myflash / mypitr

PostgreSQL、Oracle、达梦和其他引擎命令会被独立入口拒绝。完整 ORE CLI 不受影响。

## 验收边界

- 独立入口的命令 allow-list 有单元测试。
- 底层恢复能力仍以各引擎专属测试和真实数据库验收为准。
- 源数据文件保持只读；不要把候选修复或解析报告当作已经写回修复。
- PyInstaller 构建、Linux 目标机运行、真实 MySQL 5.7/8.0 表空间和 Binlog
  端到端验收均需单独执行并记录结果。
