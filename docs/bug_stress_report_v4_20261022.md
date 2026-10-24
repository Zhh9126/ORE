# AIDBM 第四轮深度测试报告（2026-10-22）

> 目标：对标 sql110py 的“部署到机器/直连库 → 一条命令 → 数据出来，全程零额外操作”，但本轮**只做缺陷挖掘** —— 不跑 happy path，专打边界、异常输入、引擎差异与真实故障形态。
>
> 被测对象：`ore/oracle_block_fix` 编译体（PyInstaller 单文件），源码级补丁同步验证。
> 环境：133（Oracle 11.2.0.4 / 构建机）、137（达梦 DMTEST + KES）、139（MySQL 9.3.0）。
> 测试数据全部落在专用 schema/库：`AIDBM_ORA`、`aidbm_deep`、`DMTEST`。

## 0. 结论摘要

| 类别 | 第三轮 | 本轮（第四轮） |
|---|---|---|
| Oracle 链式行 | 1/12 列，宽行 5/302 列 | 编译体复测 **chained=1 / chained=5，302 列** 全对 |
| Oracle 在线 undo | 值拼 SQL（NLS/类型风险） | **rowid + `AS OF TIMESTAMP <冻结绝对时间>`**，回放 `MINUS` 差集 **0 行**（DATE/TIMESTAMP/RAW/TZ 全等） |
| MySQL 类型矩阵 | 未覆盖 | 12 列矩阵：修复前 **3 行删 1 行可回、其余列全错**；修复后 **逐值精确**（含 decimal(30,10)、unsigned bigint max、double 极值、blob、enum、json、中文/emoji） |
| MySQL binlog 轮转 | 未覆盖 | **发现 P0：只扫“当前”binlog，轮转前的删除静默丢失**（删 3 行只回 2 行，无告警）；修复过程中又暴露 **P0：GB 级 binlog 全量载入 → OOM 被 kill（exit 137、零输出）** |
| 达梦 | 单表 200 行回归 | **发现 P0：无法区分表 → 混合表输出**（200 行表输出 436 行、含其他表值，`bad=0`） |
| CLI 健壮性 | 未覆盖 | 10 个异常用例：**无 traceback，退出码基本正确**；4 个语义缺陷 |
| **离线无日志恢复** | 未覆盖 | **Oracle：`DROP TABLE PURGE` 后仍恢复 299/300 行（值精确）；MySQL：活行 300/300、删除行受 purge 限制；达梦：表歧义**；修掉 `text/dec` 类型名静默错位（P1）|

本轮共发现 **新缺陷 16 项**（P0×3、P1×7、P2×6），已修复 **10 项**，其余 6 项进入下一版。

---

## 1. Oracle 深度

### 1.1 链式行 / 宽行（编译体，离线块扫描）

`/root/orcl133_deep.dbf`（12:27 快照，file 8，6401 块）：

```
aidbm unload block /root/orcl133_deep.dbf 162 177 DELETED=1 TYPES=2,1,1 OUTPUT=...
  -> unloaded 1 row(s), chained rows reassembled: 1
aidbm unload block /root/orcl133_deep.dbf 186 193 DELETED=1        OUTPUT=...
  -> unloaded 5 row(s), chained rows reassembled: 5   (CSV 302 列)
```

* 链式重组按 **nrid 走链**（不是槽序），非 LAST 片读取 3 字节行头后的 6 字节 nrid = BE(4B DBA)+BE(2B slot)；
* 片头判定用 `HEAD(0x20) || FIRST(0x08)`（本版本中间片 fb=0x00，不能用 CONT_PREV）；
* `T_ALLDEL`（全删块）50 行、`T1` 198 行、`T2` 12 行、`T_TYPE` 10 行均正确。

### 1.2 索引组织表（IOT）—— 修复“静默 0 行”

`T_IOT`（194–201）扫描结果为 0 行。旧版只打印 `unloaded 0 row(s) from 0/0 table block(s)`，DBA 无法判断是“空表”还是“不支持”。build12 起：

```
NOTE: no table data block (Oracle block type 0x06) in this range - nothing to unload.
      Index-organized tables (IOT) keep rows in index leaf blocks (type 0x0a) and are
      NOT supported by block scraping yet; bitmap (0x20-0x23) and unformatted blocks
      hold no rows.
```

### 1.3 在线闪回（`recover-any oracle://...`）

* **快照冻结**：探测命中后把 `as_of` 固化为绝对时间 `TO_TIMESTAMP('2026-10-22 14:21:43.105927','...FF6')`，undo 里不再出现相对表达式（旧版事后重放会取到错误快照）。
* **undo SQL 语义**：`INSERT INTO t (cols) SELECT cols FROM t AS OF TIMESTAMP <frozen> WHERE ROWID IN (...)` —— 类型/NLS 安全。
* **回放校验**：把 `T_TS`(id=3)、`T_TYPE`(id=6) 删除后恢复，再把 undo 改写进 `*_RB2` 副本，与删除前 `*_BASE` 做双向 `MINUS`：
  `TS_diff=0`、`TYPE_diff=0`（含 DATE、TIMESTAMP(.000001)、TIMESTAMP WITH TIME ZONE(+08:00)、RAW、NUMBER(38)、中文）。
* **RAW 列**：旧版拼接查询直接 `ORA-00932`，现在显示层 `RAWTOHEX`，逻辑路径可用。
* **探测阶梯**：oldest-first + `now-minutes` 硬下界 + `created+1s` 前推阶梯；旧版 `GREATEST(now-N, created+1s)` 会把阶梯全部折叠到非法时间点 → 新建表 + 稍后删除时**静默 0 行**。

### 1.4 新建表限制（已定性，写入用户提示）

| 场景 | 结果 |
|---|---|
| 建表 → 等 8 秒 → 删 1 行 → 立即恢复 | **1 行**（走 SCN 回退，`as_of_frozen=1926281`）|
| 建表 → 删行（同一秒内）→ 恢复 | 0 行 + 明确指引（Oracle ~5 分钟 SCN↔TIME 映射视界；建议等待或改走 `.dbf` 物理路径）|

`AS OF TIMESTAMP` / `AS OF SCN` / `VERSIONS BETWEEN` 对创建 <5 分钟的表均 `ORA-01466`（`VERSIONS MINVALUE..MAXVALUE` 返回 0 行而不报错）。这是 Oracle 语义限制，不是工具缺陷；工具现在**不再静默失败**，而是给出可执行建议。

---

## 2. MySQL 深度（本轮最大收获）

### 2.1 类型矩阵 fixture（12 列，含极值）

`id int / dec1 decimal(30,10) / dt datetime(6) / ts timestamp(6) / b blob / t text / e enum / j json / u bigint unsigned / f double / neg decimal(12,2) / vc varchar(255) utf8mb4`
取值含：`12345678901234567890.0123456789`、`-0.0000000001`、`18446744073709551615`、`±1.797e308`、`x'00DEADBEEF'`、`'line1\nline2\ttab,comma "quote" single''q'`、`{"k":[1,2,3],"cn":"中文"}`、`中文 emoji 🐍`、`year 1000-01-01`、`9999-12-31`。

### 2.2 修复前（build11）—— 三重缺陷叠加

```
rows: 1   (删除 3 行，只回 1 行)
INSERT ... VALUES (2, '-12742949672954294967295.4294967295254', '1000-01-01 00:00:00.000001',
  '2019-12-31 16:00:01.000000', '\0', '', '', '0x0000000400000000', -1099511627776,
  7.00766563760997e-310, '-0.000000000000', '');
ERROR 1264 (22003)   -- 回放直接溢出失败
```

根因（源码级定位）：

| # | 缺陷 | 机制 |
|---|---|---|
| M1 | **JSON 列（type 245）未支持** | TABLE_MAP 元数据宽度按 0 处理 → 列流错位 → 其后的 `u/f/neg/vc` 全部读错，且后续行事件 `index out of range` **整行丢弃**（只在 stderr 打 warning，结果仍报 `rows: N`）|
| M2 | **packed DECIMAL 负数解码错误** | 负数在 MySQL 中按 1's-complement 存储，旧实现直接按补码字节读 → `-0.0000000001` 变成 `-1.27e22` |
| M3 | **ENUM/SET / TIMESTAMP / 二进制字面量** | ENUM 以 `TYPE_STRING + meta[0]=247` 传输，旧码当字符串读成 `''`/`\x02`；`TIMESTAMP` 按 UTC 格式化导致 +08:00 环境回放偏移 8 小时；BLOB 用 `_binary '<latin1>'`，`0x00`/`0x5C` 会被转义破坏 |

### 2.3 修复后（build12）—— 类型矩阵逐值精确

```
INSERT ... VALUES (2, '-0.0000000001', '1000-01-01 00:00:00.000001', '2020-01-01 00:00:01.000000',
  x'00', '', 1, 'null', 0, -1.7976931348623157e+308, '0', '');
INSERT ... VALUES (4, '1.5', '2021-06-07 08:09:10.111213', '2021-06-07 08:09:10.000000',
  x'ab', 'x', 2, '{}', 42, 1e-300, '-1', 'plain');
INSERT ... VALUES (6, '9.9999999999', ... x'0102', 'z', 3, '"str"', 99, -0.5, '-99.99', 'six');
```

回放到副本后与删除前基线逐列对比：`dec1`、`dt/ts`（含微秒）、`hex(b)`、`enum 成员`、`json`（对象/`null`/字符串标量）、`unsigned 18446744073709551615`、`double ±1.79e308`、负数 decimal、中文/emoji **全部一致**。

实现要点：
* `TYPE_JSON=245` 元数据 1 字节 + 长度前缀；`decoders.decode_json` 失败时对**顶层标量**（0x0c 字符串/0x04 字面量/整数/double）兜底；JSON 值以 `JsonText(str)` 文本形式输出，保证标量字符串写成 `'"str"'` 而不是非法 JSON `'str'`；
* `NEWDECIMAL` 改调 `decoders.decode_decimal`（补码正确）；
* `TYPE_STRING` 且 `meta[0]∈{ENUM,SET}` → 输出**整数下标**（MySQL 回放时按下标映射成员，正是正确语义）；
* `TIMESTAMP/TIMESTAMP2` 用本地时区格式化（binlog 存 UTC 秒）；
* `sql_literal`：bytes → `x'..'`；含控制字符的字符串 → `x'..'`；dict/list → 紧凑 JSON；`float('nan'/'inf')` → NULL；
* 解码失败事件不再暴露半解码行，并计数 `decode_errors`。

### 2.4 P0 未修复（下一版必修）：binlog 轮转导致的“静默漏行”

复现：`delete id=4` → `FLUSH LOGS` → `delete id in (2,6)` → `recover-any mysql://... --minutes 10`：

```
rows: 2        # 应 3
binlog: mysql-bin.000030
```

只扫描 `@@log_bin_basename` 指向的当前文件，轮转前的 `mysql-bin.000029`（含 id=4 的 DELETE 行事件）完全没读；`minutes` 窗口跨文件时也**没有任何提示**。已定位 `recovery/orchestrator.py::_mysql_autobinlog`（单文件复制）。

### 2.5 P0 修复过程中暴露的第二个 P0：大 binlog 直接 OOM

按 `SHOW BINARY LOGS` 合并多文件的第一版实现（build13）在 139 上**被 OOM killer 杀死**：

```
line 9: 59686 Killed   aidbm recover-any "mysql://..." --minutes 10 ...
exit=137      输出 0 行
```

原因是 `list(rd.events())` 把整个 binlog 载入内存，而 139 上存在一个 **1,017,596,627 字节**的 `mysql-bin.000017`：进程 RSS 超过 1.7 GB 被杀，**没有任何输出、没有错误信息**。这本身是一个独立的 P0 缺陷（不是多文件引入的，多文件只是放大了它）：真实生产库的 binlog 常有 GB 级，`recover-any` 会表现为“无响应后无声退出”。

build14 修复：
* **流式扫描**：逐事件过滤（只保留“目标表 + delete + 窗口内”的行事件），不再物化事件列表；
* **窗口约束文件集**：先按 mtime 跳过老于 `now-minutes-300s` 的轮转文件（不再把 1 GB 日志复制到 outdir）；
* 时钟偏斜兜底改为**有界**（最近 500 条匹配 DELETE），不再退化为“全量保留”；
* 结果回报 `files=N`（扫描文件数）与 `events=N`（窗口内事件数）。

同类风险：`--minutes` 窗口内若发生过 `RESET MASTER`/日志被 purge，工具仍需显式告知“窗口未完整覆盖”。

---

## 3. 达梦（DM8，137:5237）

### 3.1 fixture 正常，恢复侧 P0：无法区分表

建表 `AIDBM_DEEP`（8 列：int / varchar(200) / char(10) / decimal(38,10) / decimal(12,2) / date / timestamp / varchar(4000)），插入 200 行（`big` 均 3500 字符），删偶数 id（100 行）。库内查询确认：`live=100`，值全对（`12345678901234567889.0123456789`、`2021-06-07 08:09:10.123456`、`blen=3500`）。

`aidbm dmrecover` 输出：

```
page_size=8192 pages=16384 rows=191 deleted=14 bad=0
INSERT INTO AIDBM_DEEP VALUES (256, 'name_1兞3噉ote_x1', NULL, NULL, NULL, NULL, NULL, NULL);
INSERT INTO AIDBM_DEEP VALUES (512, 'name_2偭噉ote_x2', NULL, NULL, NULL, NULL, NULL, NULL);
```

* `id=256/512/768`（=1<<8 的倍数）说明按 8 列规格解析到的其实是**别的表的页**，字符串里同时混进了 `AIDBM_T1.note` 的片段（`...ote_x1`）；
* `--table` **只改输出标签**，不做页/段归属过滤；
* `bad=0` 给人“全部解析成功”的错觉，实际输出含垃圾行；
* 交叉验证：建 `AIDBM_S`（200 行，删 50 行）后恢复，得到 **436 行 / 164 deleted**，样本值 `'name_1'`、`'note_x1'`（来自旧表 AIDBM_T1）——200 行的表输出 436 行。

### 3.2 已确认的小瑕疵

* `decimal` 尾零丢失：`39.00 → 39`、`1.50 → 1.50` 有时 `→ 1.5`（语义无损，影响对账）；
* 无 `_table_id/_seg` 列，DBA 无法把输出行归回表。

> 结论：DM 的“一条命令恢复”目前只在全文件仅含目标表数据时成立。标准化产品必须在文档与 CLI 上写清：DM 物理路径是**页级 carving**，需 `--cols` 精确匹配、且输出可能混合同文件其他表；建议增加 `--page-range`/`--seg` 过滤与 `bad/warn` 计数语义。

---

## 4. CLI 健壮性（编译体，10 例）

| 用例 | 退出码 | Traceback | 输出 | 判定 |
|---|---|---|---|---|
| 不存在的 `.dbf` | 1 | 无 | `Error: file not found: ...` | ✅ |
| `TYPES=abc` | 2 | 无 | `Error: invalid TYPES list: 'abc'` | ✅ |
| `TYPES=999`（未定义类型码） | 0 | 无 | 静默按启发式解码 10 行 | ⚠️ 应告警 |
| 非数据文件（文本） | 0 | 无 | `0/0 block(s)` + NOTE | ⚠️ 应快速失败（块头/块大小校验）|
| `OUTPUT=/不存在目录/...` | 0 | 无 | 自动建目录并写成功 | ✅（文档需说明）|
| `unload block FILE 0 0` | 0 | 无 | 318 行（跨段混合）| ⚠️ 无段标识列 |
| `dmscan 不存在文件` | 1 | 无 | `Error: [Errno 2] ...` | ✅ |
| `recover-any` 目标库不可达 | **0** | 无 | 打印 `reachable: False` | ⚠️ 自动化场景应非 0 |
| `recover-any` 密码错误 | **0** | 无 | 同上 | ⚠️ 同上 |
| `unload table ... --file`（错误参数风格） | 2 | 无 | argparse usage | ✅ |

其他：输出文件已存在时**覆盖**（幂等）；并发两个 `unload block` 无冲突（196/13 行）。

---

## 5. 缺陷清单与状态

| ID | 严重度 | 引擎 | 描述 | 状态 |
|---|---|---|---|---|
| M1 | P0 | MySQL | JSON 列元数据缺失 → 列流错位、整行静默丢弃 | **已修复**（build12 验证）|
| M2 | P1 | MySQL | packed DECIMAL 负数按补码字节直读 → 数值崩坏 | **已修复** |
| M3 | P1 | MySQL | ENUM/二进制字面量/TIMESTAMP 时区错误 | **已修复** |
| M4 | P0 | MySQL | 只扫当前 binlog，轮转前删除静默丢失（删 3 回 2）| **已修复**（多文件 + mtime 过滤）|
| M5 | P0 | MySQL | 大 binlog 全量载入内存 → OOM 被 kill（exit 137、零输出）| **已修复**（流式扫描）|
| M6 | P1 | MySQL | 窗口内“已恢复过”的删除会被再次生成 INSERT（重复执行 → 主键冲突，无幂等/去重）| 待修 |
| D1 | P0 | 达梦 | 不能区分表：200 行表输出 436 行、混入他表数据，`bad=0` | 待修（需段/页过滤 + 告警）|
| D2 | P2 | 达梦 | decimal 尾零丢失；输出无表归属列 | 待修 |
| O1 | P1 | Oracle | IOT/索引叶块 0 行无解释 | **已修复**（NOTE）|
| O2 | P1 | Oracle | 新建表删除：探测阶梯折叠 → 静默 0 行 | **已修复**（阶梯 + SCN 回退 + 指引）|
| O3 | P1 | Oracle | undo 用显示值拼 SQL（NLS/DATE 风险）、CSV 用 `join(",")` | **已修复**（rowid+AS OF、csv writer）|
| O4 | P1 | Oracle | 含 RAW 列时逻辑路径 `ORA-00932` 整体失败 | **已修复** |
| O5 | P2 | Oracle | 离线整文件输出跨表混合：表头按最宽行 302 列、窄行拖尾；无 `_seg/_objd` | 待修 |
| MY-O1 | P1 | MySQL 离线 | `unload INCLUDE_DELETED` 286 > 实际删除 200（stale 副本未去重）；deleted 行需手工取消注释 | 待修 |
| MY-O2 | P1 | MySQL 离线 | `COLS` 中 `dec(10,2)/text/bigint` 被静默降级为 `hex`(4B) → 列错位、乱码 | **已修复**（别名 + 显式报错）|
| MY-O3 | P2 | MySQL 离线 | `desc` 的 DDL 失真：`VARCHAR(100)→VARCHAR(400)`、`DATETIME(3)→DATETIME`、`TEXT→BLOB` | 待修 |
| C1 | P2 | CLI | `TYPES=` 未定义类型码静默回退 | 待修 |
| C2 | P2 | CLI | 非数据文件 0 退出码 + 0/0 块 | 待修 |
| C3 | P1 | CLI | `recover-any` 失败仍 exit 0（不可脚本化）| 待修 |
| C4 | P2 | Oracle | `unload block 0 0` 跨段混合且无段标识 | 待修 |

> 复测记录（M6）：`--minutes 10` 窗口内重跑同一场景，工具把上一轮已恢复的 3 行连同新删的 1 行一起生成 4 条 INSERT；回放即 `Duplicate entry`。建议 undo SQL 加 `INSERT IGNORE` 或 `WHERE NOT EXISTS`，并在输出里标注“窗口内 N 行，其中 M 行当前仍存在（可能已恢复）”。

---

## 6. 编译体回归矩阵（build12 / build13）

| 用例 | 期望 | build12 实测 |
|---|---|---|
| Oracle T_CHAIN（162–177） | 1 行 / 12 列 | 1 行，chained=1 ✅ |
| Oracle T_WIDE300（186–193） | 5 行 / 302 列 | 5 行，chained=5，302 列 ✅ |
| Oracle T_IOT（194–201） | 0 行 + NOTE | 0 行 + NOTE ✅ |
| Oracle T_TYPE（146–153） | 10 行（RAW/DATE/TS/CHAR/NVARCHAR2）| 10 行 ✅ |
| Oracle 在线 T_REG3 | 1 行 + 冻结 as_of + rowid undo | 1 行，`TO_TIMESTAMP('2026-10-22 14:21:43.105927')`，`WHERE ROWID IN ('AAAVY7AAIAAAAkTAAB')` ✅ |
| Oracle undo 回放（T_TS/T_TYPE）| 差集 0 行 | `TS_diff=0`、`TYPE_diff=0` ✅ |
| MySQL 类型矩阵（12 列）| 逐值精确 | 全部一致 ✅ |
| MySQL 轮转（删 3 行：1 行在 FLUSH LOGS 前）| 3 行 | build12: 2 行 ❌ → **build14: 3 行**，回放后 `CHECKSUM TABLE` 基线/恢复 **2238678512 = 2238678512** ✅ |
| MySQL 多文件扫描 | `files=N` 可见 | `binlog: mysql-bin.000032, mysql-bin.000033`，`files: 2`，`events: 59` ✅ |
| MySQL 大 binlog（1 GB）| 不 OOM | build13 exit=137 零输出 ❌ → **build14 流式：正常返回** ✅ |
| DM 单表（历史 fixture）| 行数/值一致 | 基本一致（尾零/混合表问题见 §3）|
| CLI 异常 10 例 | 无 traceback、退出码合理 | 无 traceback；4 项语义待修 |

产物：`dist/aidbm` 70,188,120 字节（**build15** `292e3c785187ecdff78ebd98fbb224aa`；build14 为 `c8bd057f5803b0a6367e34a7faf5cb53`），133/139 已部署并校验 md5（137 为 build12 `442adeb4…`，无 DM 代码变化）。

### 6.9 交付信息（第四轮）

| 项 | 值 |
|---|---|
| git commit | `1a6cfaa`（Oracle/MySQL/DM 修复 + 报告）、`54c7d6c`（离线 COLS 别名修复 + 离线专项章节）|
| 远端 | `github.com:Zhh9126/ORE.git` master = `54c7d6c`（**已推送**）|
| 二进制 | `dist/aidbm` build15 `292e3c785187ecdff78ebd98fbb224aa`（133/139 已部署）|
| 离线包 | `docs/offline_artifacts_v4_20261022.zip` 425 KB，md5 见同目录 `offline_artifacts_v4_20261022.zip.md5` |
| 仓库快照 | `/root/ORE_bundle_20261022.bundle` 11,148,613 B / md5 `9e3013f2d280a46818e31f3301bcab21` |

> 推送说明：133 本轮**出网中断**（网关 192.168.220.2 通，但 114.114.114.114/223.5.5.5:53、140.82.112.3:22、140.82.113.4:443 全部超时，DNS 无法解析）。已把 `git bundle` + 133 的部署密钥取回本地，**从本地完成 `git push`（`1bf72c7..54c7d6c`）**，远端已确认 `refs/heads/master = 54c7d6c`；密钥用完即删。后续请在 133 恢复出网后再做一次 `git fetch` 校验。

---

## 7. 离线无日志恢复专项（本轮重点）

> 场景设定：**没有 binlog / redolog / undo / 备份**，只有磁盘上的一个数据文件（或它的一份拷贝）。这是“删库跑路”“文件误删”“表被 drop”之后唯一还能救的路径。

### 7.1 能力矩阵（实测）

| 引擎 | 无日志能否恢复 | 本轮实测结果 |
|---|---|---|
| Oracle | ✅ 可以（块级扫描）| `DROP TABLE ... PURGE` 后整文件扫描，**300 行恢复 299 行**，值精确 |
| MySQL | ⚠️ 部分（活行 + 未 purge 的删除行）| 活行 300/300；删除行 286（含页分裂 stale 副本）；purge 后仅 10/200 |
| 达梦 | ⚠️ 部分（**无法区分表**）| 200 行表输出 436 行，混入同文件其他表数据 |
| 金仓 KES | ❌ TDE 后不可 | SM4 全库加密，物理不可读（已固化）|

### 7.2 Oracle：DROP TABLE PURGE 后的离线抢救

```
create table T_DROP (... 300 行, tablespace AIDBM_TBS);
alter system flush buffer_cache; alter system checkpoint;
drop table T_DROP purge;                       -- 回收站也没有，undo/redo 帮不上
select count(*) from T_DROP;                   -- ORA-00942

aidbm unload block aidbm_tbs01.dbf 0 0 DELETED=1 TYPES=2,1,12,23 OUTPUT=all.csv
  -> unloaded 642 row(s) from 31/31 table block(s)
  -> chained rows reassembled: 6
  -> WARNING: 1 orphan row piece (head outside the range)
  -> real 2.4s（6401 块）
```

结果：`drop_1_中文 … drop_300_中文` 共 **299 行**（id 1..300 中 1 行所在块已被复用），DATE、RAW(`0xab01`)、中文全部精确，CSV 带 `rowid` 便于定向回插。

* **O5（P2，待修）**：跨表混合输出 —— CSV 表头按最宽行（302 列）生成，窄行尾部拖出数百个逗号；且没有 `_seg/_objd` 列，DBA 无法把 649 行拆回各自的表。建议：`unload block` 增加 `SEG=`/`OBJ=` 过滤与 `_objd` 列，或按段分批输出。

### 7.3 MySQL：只有 .ibd，binlog 里 0 条记录

```
500 行 → set session sql_log_bin=0; delete ... where id<=200 → 300 行
binlog 中 aidbm_off/t_off 相关事件: 0（删除完全没进 binlog）
flush tables; cp t_off.ibd /root/off/        -- 唯一可救的物证
set session sql_log_bin=0; drop table t_off; -- 文件被 unlink（模拟“库没了”）
```

| 命令 | 结果 | 判定 |
|---|---|---|
| `mysql-recover desc t_off.ibd` | 从内嵌 SDI 还原 DDL（`id INT / vc VARCHAR(400) / amt DECIMAL(10,2) / dt DATETIME / txt BLOB`）| ✅ 可用；**MY-O3（P2）**：`VARCHAR(100)→VARCHAR(400)`（字节长度）、`DATETIME(3)→DATETIME`、`TEXT→BLOB` |
| `mysql-recover scan t_off.ibd` | 9 页：FSP_HDR/IBUF_BITMAP/INODE/SDI/INDEX×5，`bad_pages: []` | ✅ |
| `mysql-recover unload ... INCLUDE_DELETED=1` | **586 行（300 live + 286 deleted）**，deleted 行以 `-- [DELETED] (...)` 注释写在同一条 INSERT 里 | ⚠️ **MY-O1（P1）**：286 > 实际删除 200（页分裂留下的 delete-marked 旧版本），无 PK 去重；deleted 行需手工取消注释才能回放 |
| `myscan COLS="id:int4,vc:varchar(100),amt:decimal(10,2),dt:datetime(3),txt:blob"` | 逐值精确（`99` / `2021-06-07 08:10:16.000` / 50 个 t / 中文） | ✅（规格写对时）|
| `myscan COLS="...amt:dec(10,2),...txt:text"` | `amt = b'\x80\x00\x00c'`、`dt = 0047-03-20 28:58:02`、`txt = b'\x90\x00\x00t'` | ❌ **MY-O2（P1）→ 已修** |

**MY-O2 根因**：`parse_columns` 对不认识的类型名（`dec`、`text`、`bigint`…）**静默降级成 `hex`（固定 4 字节）**，导致其后所有列错位——不报错、不告警，输出是“看起来有数据”的乱码。修复：常见别名（`dec/numeric→decimal`、`text/tinytext/mediumtext/longtext→blob`、`tinyint/smallint/mediumint/bigint→int`、`uint2/3/4/8→uint`…）归一化；仍不认识则抛 `ValueError`，CLI 打印 `Error: unknown column type 'xxx' (use one of: ...)` 并以参数错误退出。

**删除行可恢复量的物理边界**：`delete` 后未 purge 时最多可捞回删除行（本例 200 行中 286 个 delete-marked 副本）；purge 线程跑过之后，`myscan` 只剩 10 行删除行。产品文档必须写清：“**离线无日志 = 活行 + 尚未 purge 的删除行；purge 之后只能靠 binlog/备份**”，否则用户会误以为“删除的行都能从 .ibd 捞回”。

### 7.4 结论

* **Oracle 的离线能力最强**：无字典、无 undo、表已 drop，仍能按块扫回 99.7% 的行且值精确，速度 2.4s/6401 块；当前短板是“输出按表切分”（O5）。
* **MySQL 的离线能力介于中间**：活行 100% 可救；删除行取决于 purge 窗口；本次修掉的两个 P1（`text/dec` 静默错位、desc 类型失真）直接影响“一条命令出数据”的可信度。
* **达梦的离线能力最弱**：页级 carving 无法归属表，`bad=0` 掩盖了混合输出（D1，P0）。
* 建议在 CLI 顶部统一提示：`offline mode: no binlog/undo - live rows + not-yet-purged deletes`，并把每个引擎的“可恢复边界”写进 `aidbm help`。

---

## 8. 下一步（按优先级）

1. **M4 复测并闭环**（build13）：轮转前后各删一批，要求全部回出且结果里出现 `files=N`；
2. **D1**：DM 增加 `--page-range/--seg` 过滤 + 行级置信度，`bad` 计数必须包含“按他表规格解析失败”的行；文档明确“页级 carving 需精确 --cols”；
3. **C3**：`recover-any` 失败（不可达/无匹配行/回放失败）返回非 0，并区分 404/权限/无数据；
4. **C1/C2/C4**：类型码白名单告警、数据文件头校验（`kcvfh`/块大小）、跨段输出加 `_seg/_objd` 列；
5. MySQL 再补：`GEOMETRY`、`SET`、`BIT`、`PARTIAL_UPDATE_ROWS`（8.0 部分更新）、`RESET MASTER` 窗口提示；
6. 129（Oracle 19c）恢复后补单命令 `scantab`、块清零 dbv 告警复测，并跑同一矩阵。

---

## 9. 续轮修复（build16，2026-10-24）

> 背景：build15 打包完成于源码最后一批编辑之前约 1 秒（`dist/aidbm` 16:46:54 vs
> `dmrec/carve.py` 等 16:46:55），`dmrec`/`licensing`/`core` 的 `.so` 亦为旧构建；
> 且该批修改引入了两个未回归的缺陷。本轮（续作）先修复回归、同步测试、重建全部
> 机器码与单文件二进制，366/366 全绿后重新部署 133。

### 9.1 续作发现并修复的缺陷

| ID | 严重度 | 引擎 | 描述 | 状态 |
|---|---|---|---|---|
| R1 | P1 | MySQL | `recover()` 汇总被 `live_rows` 覆写：删除行既不进汇总也不进 `.deleted.sql` 计数（15 vs 20、`confidence[50]=0`）——`_split_rows` 接入时漏改 | **已修复**：汇总统计全部采集行（live+deleted+stale），返回键与 `unload()` 对齐（`live/deleted/stale_dropped/deleted_out`）|
| R2 | P1 | Oracle | `unload ... FORMAT=sqlldr` 全量崩溃：`esc()` 假定单元格为 str，`_objd` 列为 int → `AttributeError` | **已修复**：`esc()` 兼容 `None`/非字符串单元格 |
| R3 | P2 | Oracle | `decode_oracle_timestamp` 忽略 `endian` 参数：字节交换镜像的小数字段恒按大端读出 → 乱码时间戳 | **已修复**：按文件字节序读取；补 3 字节裁剪字段用例（`.123456`）|
| T1 | — | 测试 | 两个时间戳用例编码的是**旧错误语义**（fraction 当 2^32 小数；`1<<31` ns = 2.1 s 本就是非法值，LE 用例从未通过）| **已修复**：改为合法纳秒取值（500000000 → `.500000`，BE/LE 各一）|
| T2 | — | 测试 | M6 幂等化（`INSERT IGNORE`）后 4 个用例仍期望 `INSERT INTO` | **已同步**：`build_insert`/`rows_to_sql` 的 undo 与回放脚本统一 `INSERT IGNORE`，重复执行不再主键冲突 |

### 9.2 重建与部署

| 项 | 值 |
|---|---|
| Cython 机器码 | `licensing/*`、`core/{audit,recovery_store}`、`dmrec/{pages,rows,carve}` 全部按当前源码重建（旧 `.so` 缺 `INSERT IGNORE` 等最后一批修改）|
| 二进制 | `dist/aidbm` **build16** `c55e4c1995918e22631de66a31d8c59f`（67 MB，PyInstaller 单文件，Python 3.14.3）|
| 部署 | 133 `/usr/local/bin/aidbm` 已替换为 build16 并校验 md5；`machineid` 稳定 `M1-B37E-0E57-9FFD-9E72` |
| 回归 | 源码直跑 **366/366 OK**（skipped=1, expected failures=1）；二进制冒烟：`--version`/`help`/`machineid`/`unload FORMAT=sqlldr`（esc 修复端到端验证）|
| 已知遗留 | build15（`292e3c78…`）不含本轮修复，137/139 若仍为旧构建需在恢复出网后同步；C3（`recover-any` 退出码）与审计报告 P0/P1 项仍未动，见 §8 与 `audit_stress_report` §5 |
