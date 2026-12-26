# MySQL 恢复能力（mysql-recover / FGMDU 风格）测试报告

- 生成日期：2026-09-10
- 被测模块：`oracle_block_fix/mysqlrec/recover.py`、`mysqlrec/frm.py`、`mysqlrec/sdi.py`、`mysqlrec/innodb.py`；集成入口 `cli/handlers.py::cmd_myrecover`、`cli/commands.py`
- 测试文件：`oracle_block_fix/tests/test_mysql_recovery.py`（fixture：`tests/fixtures/*.frm`）
- 结论：**MySQL 8.0.46 与 5.7.44 两个版本端到端实跑全部通过（各 10/10），全仓库测试套件 281 项全部通过。**

---

## 1. 运行环境

| 项目 | 值 |
|------|-----|
| 操作系统 | CentOS Linux 7 (Core)，glibc 2.17 |
| Python | 3.14.3（`/root/.workbuddy/binaries/python/versions/3.14.3/bin/python3`） |
| MySQL 8.0.46 | `/usr/local/mysql`（RPM 安装，走 SDI 字典路径） |
| MySQL 5.7.44 | `/opt/mysql57`（glibc2.12 二进制发行包，走 `.frm` 字典路径；验证完成后已删除） |

> glibc 2.17 决定了可运行的版本范围：8.4 / 9.x 需要 glibc ≥ 2.28，本机无法运行；5.7.x / 8.0.x（glibc2.12 构建）与 MariaDB 10.x（glibc2.17 构建）可运行。

---

## 2. 多版本逐个实跑方法

live 测试通过 `MYSQL_HOME` 指向任意版本安装根目录（其下需有 `bin/mysqld|mysql|mysqladmin`），默认 `/usr/local/mysql`：

```bash
cd oracle_block_fix
PY=/root/.workbuddy/binaries/python/versions/3.14.3/bin/python3

# 8.0.46（SDI 字典）
$PY -m unittest tests.test_mysql_recovery -v

# 5.7.44（.frm 字典）；测完即可删除该版本目录，再装下一个版本
MYSQL_HOME=/opt/mysql57 $PY -m unittest tests.test_mysql_recovery -v
```

harness 会在临时目录里起一个一次性实例，`--initialize-insecure` + `--no-defaults` 建库，
`FLUSH TABLES ... FOR EXPORT` 在线快照 `.ibd`（8.0 额外内嵌 SDI；5.6/5.7 同时拷出 `.frm`），
再用 `unload` / `recover` / `scan` 做恢复，最后关停并清理。

---

## 3. 实跑结果

| 版本 | 字典来源 | 用例 | 结果 |
|------|----------|------|------|
| MySQL 8.0.46 | `.ibd` 内嵌 SDI | `test_unload_via_sdi` / `test_recover_deleted_rows` / `test_scan_report` | 3/3 PASS |
| MySQL 5.7.44 | 同名 `.frm` | `test_unload_via_sdi` / `test_recover_deleted_rows` / `test_scan_report` | 3/3 PASS |

- `test_unload_via_sdi`：零手工字典，20 行全部还原（列名/类型来自 SDI 或 `.frm`）。
- `test_recover_deleted_rows`：持旧读视图阻止 purge，15 活行 + 5 已删行 = 20，`confidence[50] == 5`。
- `test_scan_report`：`page_size == 16384`、`index_pages > 0`。
- 全仓库：`python -m unittest discover -s tests -t . -p 'test_*.py'` → **Ran 281 tests, OK**。

---

## 4. 为支持多版本实跑所做的修复

**harness（`tests/test_mysql_recovery.py`）**

1. `--no-defaults`：系统 `/etc/my.cnf` 的 `user=mysql` 会让 `--initialize` 落到非预期属主而 EACCES。
2. `MYSQL_HOME` 版本切换；`--innodb_buffer_pool_size=128M` 适配小内存沙箱。
3. `_make_table` 全限定表名（每条 `-e` 都是独立会话，`USE` 不跨语句）。
4. 快照改为 `FLUSH TABLES ... FOR EXPORT` + 实例保持存活（干净关闭会触发 purge 抹掉已删行）。
5. 新增 `hold_read_view()`：后台 REPEATABLE-READ 事务阻止 purge，确定性保留 delete-marked 记录。
6. 快照按 `<tmp>/<db>/<table>.ibd`（5.6/5.7 另加 `<table>.frm`）落盘，库名/表名可从路径自然解析。

**引擎**

| 文件 | 问题 | 修复 |
|------|------|------|
| `sdi.py` | 普通列 `hidden:1` 被当成系统列丢弃 | 仅跳过 `hidden >= 2` 与 `DB_*` |
| `sdi.py` | `schema_ref` 为字符串时未解析 | `schema_name` / `schema_ref`（str 或 dict）三种形态都接受 |
| `sdi.py` | `_primary_key_count` 把隐藏附加列也计入（得到 5） | 只计非 hidden 的主键列 |
| `recover.py` | `scan()` 契约缺 `index_pages` | 输出 `index_pages`（`verbose` 时附样本） |
| `frm.py` | `.frm` 解析为未验证的占位实现（`col0..colN`） | 重写为真实 5.6/5.7 解析器（见下） |

---

## 5. `.frm` 解析器（5.6 / 5.7 字典）

基于真实 5.7.44 `.frm` 校准（先写探针 dump 字节，再逐字段验证）：

- 头部：`frm_type`(0x01FE 表) + 64 字节 header（`IO_SIZE` / `tmp_key_length` / `rec_length` / `key_info_length`）。
- record 块起点为推导值：
  `block = ((IO_SIZE + tmp_key_length + rec_length + key_info_length) // IO_SIZE + 1) * IO_SIZE + 258`
- `rec_header`(26B) 给出列数；其后 54B 之后是**列名块**（`[len][name][NUL]`，非末项补齐到 4 字节）。
- 列元数据每列 17B：`d[2]` 字段长度、`d[8]` field flags、`d[9]` flags_extra、`d[13]` 类型码、`d[14]` 字符集。
- **NULL 判定**：`flags_extra` 0x40 = NOT NULL、0x80 = 可空（已用「NOT NULL 但非主键」「仅 UNIQUE 键」等 8 张对照表验证，该字节不表示主键）。
- **主键判定**：解析 `IO_SIZE` 处的 KEY 区（`field_num` 为 1-based，索引名以 `0xFF` 分隔），只有名为 `PRIMARY` 的索引计入 `pk_count`；无显式主键时为 0（聚簇在隐藏 `DB_ROW_ID`）。
- 类型码映射到引擎的 `Column(kind, size)`：整型取定长字节宽（1/2/3/4/8），`varchar/char` 取字段长度（字节数），并识别 `UNSIGNED`。

回归保障：`tests/fixtures/` 内置 3 个真实 5.7 `.frm`（基础表 / 复合主键 / 仅 UNIQUE 键），
`TestFrmParse` 无需服务器即可校验列、NULL 与主键解析。

---

## 6. 已知缺口

- **MyISAM（`.MYD`）** 静态 / 动态行格式尚未实现（FGMDU 规范包含，待补）。
- **8.4 / 9.x** 需 glibc ≥ 2.28，当前 CentOS 7 环境无法实跑；MariaDB / Percona 尚未实跑。
- **`varchar` 变长长度前缀**按「字段最大字节长度 > 255 用 2 字节」判断，多字节字符集的大 `varchar` 需以字节长度为准。
- 对 `ibdata1`（系统表空间、含多表）目前只解码最小 `index_id`（第一张表）；多表需后续按 `index_id` 分组。
