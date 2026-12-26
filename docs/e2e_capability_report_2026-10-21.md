# AIDBM 真实端到端能力测试报告（2026-10-21）

> 测试性质：**真实环境、真实破坏、真实恢复**（非模拟数据集），全部结论基于可复核产物（SQL/CSV/时间戳）。
> 测试主机：129（Oracle 19.3 online + 离线文件级）、137（MySQL 8.0.40 + PG14）、139（MySQL 9.3.0 为主力大数据平台 + PG14 + Web）。
> 133 为产品总部（源码 + 构建 + 授权签发），生产五库未动。

---

## 1. 结论摘要

| 维度 | 结果 |
| --- | --- |
| Oracle 真实故障恢复 | ✅ ORA-00742 lost write（redo01 seq10 blk26793）→ AIDBM ckpscn 抬 SCN + 重建控制文件 + until-cancel + resetlogs → **库 OPEN READ WRITE，2207 张表完好** |
| Oracle TRUNCATE 恢复（离线） | ✅ 50 行从快照文件精确卸载（CSV 与 DB 内容一致） |
| Oracle 在线闪回（recover-any） | ✅ 自动探测 → flashback query → 找回 6 行已删数据 + undo SQL |
| MySQL DELETE 闪回 | ✅ 100 万行表破坏后 undo 回放，SUM(id)/抽样 MD5 字节级一致 |
| MySQL 大表 IBD 抢救（myscan） | ✅ 修复后 1M 行全量（39702 页，114s，306MB CSV，SUM 精确）；3M 行含死元组 99.99%（81s） |
| MySQL 字典路径（mysql-recover unload） | ✅ 1.5M 活行 54s；存在 391 行（0.026%）误报，见缺陷表 |
| MySQL PITR 计划（mypitr） | ✅ 多文件 binlog 中 DROP/TRUNCATE 字节级定位 + 现成 mysqlbinlog 命令 |
| PG 离线恢复 | ✅ 修复后三种模式（字典/cols/carve）全部 375/240+60/300 行精确；死元组可见 |
| Web 控制台 | ✅ HTTP 200，中文多引擎界面 |
| 标准化部署 | ✅ 129/137/139 全部 v2.1.0 + 有效授权（2036-10-18，features: fs,mysql,oracle,pg,web） |
| 本次迭代修复缺陷 | **7 处**（表见 §6），三轮重构建重部署闭环 |

---

## 2. Oracle（129）—— 事故恢复与离线/在线能力

### 2.1 已完成的真实事故恢复（回顾）
- 故障：ORA-00742 "Media recovery lost write"（redo01.log，seq=10，blk=26793）。
- 处置：`aidbm --force ckpscn` 将 4 个数据文件头 SCN 抬至 6,000,000（原块自动备份至 bakblk/）→ 重建控制文件 → `RECOVER DATABASE UNTIL CANCEL USING BACKUP CONTROLFILE` → `OPEN RESETLOGS` → **READ WRITE**。
- 验证：BKPTEST.T1（alice/bob）数据完好；全库 2207 张表可查；listener 1521 注册、aidbm_test 探针可连。
- 证据：129:/tmp/redo01_evidence.log、control01_evidence.ctl、/tmp/dbf_backup/*.dbf。

### 2.2 TRUNCATE 离线恢复（本轮实测）
- 场景：`AIDBM_TEST.DROPME2` 插入 50 行（val2_1..50、amt=i×2.331）→ `alter system checkpoint + flush buffer_cache`（oracle 用户 sysdba）→ **先拷贝 users01.dbf 快照** → `TRUNCATE`（live=0）→ 对快照 `aidbm unload table /tmp/dropme_pre.dbf OBJ=76296`。
- 结果：**unloaded 50 rows from 1 block**；CSV 50 行完整、金额 2.33/4.66/6.99 精确、ROWID 带出。
- 经验点：普通用户无 checkpoint 权限（先刷新缓存再拍快照是成败关键）；Oracle 12+ TRUNCATE 会格式化数据块并刷盘，**必须用事故前镜像**，事后镜像只剩 0 行。

### 2.3 在线 recover-any（统一调度）
- `recover-any oracle://aidbm_test:oracle@127.0.0.1:1521/orcl11g --scenario delete`：
  - probe：reachable=True，db_online=True，识别 "Oracle Database 19c Enterprise Edition 19.0.0.0.0"，策略=logical（logminer/flashback query）；
  - 执行：产出 columns.csv + deleted_rows.csv + undo_insert.sql + undo_rows.csv，**找回 6 行**（ids 22/23/25/26/28/29，2 分钟窗口）。
- 观察项：回退窗口梯子（120→…→2 分钟）；窗口过近时仍可能 ORA-01466（表定义在窗口内变过）。建议生产：**纯净 DDL 环境下直接可用；DDL 后需等待窗口梯子跨过 DDL 点**。

### 2.4 离线工具面
- `dbv/guess/info/ckpscn/repair/bbed/unload(segment/table/user)/dict/scantab/undeltab...` 全部可用；`unload segment` 需 `SEGHD=<块号>`（截断场景要先给段头块号，文档已含 truncate recovery 提示）。

---

## 3. MySQL（139 = 9.3.0，137 = 8.0.40）

### 3.1 大数据量闪回（139）
- 破坏链：big1（1,000,000 行 / 723MB ibd）→ DELETE 50 万 → TRUNCATE → DROP；ibd 事前镜像 + binlog mysql-bin.000017（412MB）双现场。
- **myflash**：34.7s 解析，insert=1,006,000 / delete=500,000，undo 287MB；回放重建（5m32s）→ **500,000 行 SUM(id)=124,999,750,000 与 MySQL 真值字节级一致，抽样 50 行 MD5 一致**。
- 结论：产品核心"DELETE 级误删闪回"在千万分位精确成立。

### 3.2 无 binlog 时的大表物理抢救（myscan，本轮修复后）
| 表 | 规模 | 命令 | 结果 | 耗时 |
| --- | --- | --- | --- | --- |
| big1(T1) | 1M 行 / 723MB / 39702 索引页 | `myscan COLS=id:int8!,payload:varchar(300)!,score:decimal(10,4),created:datetime PK=1 OUT=...` | **1,000,000 行全量，SUM(id)=4,999,995,00,000 与真值一致**，CSV 306MB | 114s |
| big2(T1) | 3M 行 / 273MB（3×1M 范围合并，DELETE 半表） | `myscan ALL=1`（含死元组） | **2,999,608 / 3,000,000（99.99%）** | 81s |
| t1(int4)/t2/t3(varchar300)/t4(int8) 小标定 | 100 行级 | 修复验证 | 全部行、列、payload 精确 | 秒级 |

- 修复前：BIGINT 主键与 >255 字节 VARCHAR 全部解析失败（id=0 / payload 空）——**百万行大表直接全损**。修复详见 §6 A1/A2。
- 字典路径 `mysql-recover unload`（big2）：1,500,391 live（真值 1,500,000，**+391 误报 0.026%**）54s 产出 105MB。

### 3.3 PITR 计划（mypitr，139）
- 在 mysql-bin.000010–000017 链上对 DROP/TRUNCATE/DROP 各自给出：
  - 事故语句字节级位置（1715436 / 432369363 / 432369543）；
  - "排除 DDL"的回放窗口（start=000010:4 → stop=事故位置）；
  - 无备份时自动引导到 `myscan <old.ibd>` 页级方案；有备份时 `BACKUP=<dump.sql>` 生成完整 PITR。

### 3.4 137（8.0.40）窗口级闪回
- `myflash`（ROW binlog）默认列名缺失时（**binlog_row_metadata=MINIMAL**）跳过 DELETE undo 并给出明确提示；用 `COLS=id,name,amt` 后产出带列名 INSERT/DELETE undo，回放后库内回到**窗口前状态精确一致**（live={1,3}）。
- `recover-any mysql://root@127.0.0.1:23306` probe：reachable=True，方案=mysql myflash 逻辑路径 ✓。
- 产品要求：采集侧务必设 `binlog_row_metadata=FULL`（现代默认可开）；未开时 COLS= 显式兜底有效。

---

## 4. PostgreSQL（139 与 137 双机验证）

| 场景 | 139 (pg14.12) | 137 (pg14) |
| --- | --- | --- |
| pgrecover 字典模式（修复后） | ✅ 375 行精确（truth 一致） | ✅ 240 live + **60 死元组**（`_state` 标注） |
| pgrecover cols 手工模式 | ✅ 375 行 / SUM(id)=93750 精确 | ✅ 240+60 |
| pgcarve（修复后） | ✅ 4/4 页命中，375 行 | ✅ 2/2 页命中，300 行（含死元组） |
| pgtables | ✅ 库表清单 | ✅ |
| pgwal | ✅ 1424 记录（insert 484/delete 1/罗列 xact） | — |

- 修复前：字典模式 0 列（dropped 全误判）、pgcarve 首块即崩 / 全页拒绝。修复详见 §6 B1–B3。
- 137 额外拿到 **死元组明细**（DELETE 后未 VACUUM），对"误删少量行"业务场景价值高。

---

## 5. 部署 / 授权 / Web
- 三台（129/137/139）统一 `/usr/local/bin/aidbm` v2.1.0 单文件（~67MB），
  `licverify` 全绿：features fs,mysql,oracle,pg,web，到期 2036-10-18，绑定各自 machineid。
- Web 控制台（139 冒烟）：`:18080` HTTP 200，"AIDBM · 多引擎数据恢复平台"单页。
- Mongo：**产品当前无 Mongo 通道（CLI 无命令、Web 无入口）**；139 Mongo 无鉴权仅作存储环境。可列入路标。

---

## 6. 本轮发现并修复的引擎缺陷（7 项，均已发布到三台）

| # | 缺陷 | 级别 | 根因 | 修复 |
| --- | --- | --- | --- | --- |
| A1 | myscan 将 BIGINT 主键行全解析为 id=0、后续列错位 | P0 | `parse_columns` 只按前缀匹配类型，`int8/int4/...` 数字后缀丢失 → int8 被按 4 字节读 | 数字后缀映射 1/2/3/4/6/8 真宽（`mysqlrec/innodb.py`） |
| A2 | myscan 对 >255 字节 VARCHAR（2 字节长度）产出空/截断 → 723MB 表全不可用 | P0 | 变长块长度按 big-endian 读 2 字节；真实编码为 `[len&0xFF][0x80|(len>>8)]`（标志字节靠头侧） | 按低位在前解码 + 地址按 2 字节宽度回退（`_parse_record_compact`） |
| A3 | myscan 大表导出 MemoryError（1M 行内存拼接） | P1 | "\n".join 全量行 | 流式逐行写（`cli/handlers.py cmd_myscan`） |
| A4 | mybinlog 412MB binlog 解析 MemoryError | P1 | 150 万 row image 全量驻留 `out_lines` | OUT= 流式写盘（`cmd_mybinlog`） |
| B1 | PG 字典模式全表 0 列（pgrecover dict、pgtables） | P0 | 以固定 drop 字节判删除列；在 PG14.12 磁盘布局（byval@92/align@93…）该字节是 align 字符非 0，**每列都被判 dropped** | 按 PG11+ 规范：dropped = attnum<0（负号行直接跳过）（`pgrec/catalog.py`） |
| B2 | pgcarve 首页即 ValueError 崩溃 | P1 | `"<I I H H H H H H I"` 解出 9 值按 8 变量接 | 补齐第 9 个绑定（pd_prune_xid） |
| B3 | pgcarve 页面合理性校验方向写反 → 正常页全被拒 | P1 | 用 `upper<=lower` 且 `lower-upper>=8`（真实不变量为 `lower<=upper<=special`） | 按真实 PG 页头不变量重写 |

> 全部修复带有字节级证据（`pgattr*.py` 手解 PG14.12 pg_attribute 元组、t3/t4 行记录 hexdump）与回归验证；构建脚本 `build_offline.sh` 三轮重构建 + `redeploy2.py` 重部署闭环，源备份落 `bakblk/.innodb_patch_*`、`*.bak_*`。

### 未修完/遗留（记录为路标）
| 项 | 现象 | 建议 |
| --- | --- | --- |
| R1 | `mysql-recover unload` big2: 391 行（0.026%）死元组误报为 live | 复核 delete-mark 判定与 page 讲解的一致性 |
| R2 | myscan big2 丢 392 行（0.013%），怀疑与页内半占满/回滚未显式化相关 | 增加行级 CR 校验 + 差异定位报告 |
| R3 | 多变长列块内的**列顺序**（首变长列在头侧 or 尾侧）未做双列实证 | 造 (v1,v2) 双变长表验证，防 SSOL 相邻列漂移 |
| R4 | DROP 列后物理偏移的老表（ dropped in middle）恢复按正列顺序解 | 字典含 dropped 列占位符支持 |
| R5 | mycarve 大文件 1000s 超时（审计已知） | 分段/增量扫描与断点续扫 |
| R6 | Oracle 在线闪回窗口在 DDL 后小于 DDL 跳隔时 ORA-01466 | 窗口梯子加入 SCN 型快照（as-of SCN）规避 |
| R7 | binlog_row_metadata=MINIMAL 时需手工 COLS= | 文档 + Web 表单向导 |

---

## 7. 对标 sql110py（取长补短）

sql110py 与 AIDBM **共用同一 oracle_block_fix 引擎**，差异在产品面向：

| 能力 | sql110py | AIDBM 现状 | 建议 |
| --- | --- | --- | --- |
| 扫描索引缓存（sqlite3 六表、二次秒开） | ✅ 独有优势 | _（每次现扫） | **移植**：integrity scan 缓存 + 进度/取消 |
| Schema→表浏览器/预览分页/行数估算 | ✅ | CLI 化（unload table） | **移植为 Web 页**（扫描结果挂树） |
| undel / untrunc（按 OBJD）CSV | ✅ | ✅（unload DELETED=1 / segment/extent） | 等价，Web 化包装即可 |
| 一键诊断（四类结论 + redo/archive/control/auto） | ✅ 独有 | dbv（数据文件）+ dumpsys（ctl） | **移植**：diagnose TYPE= 统一入口 |
| exp/expdp 只读浏览 | ✅（expdp 仅头） | CLI dumpexp/dumppump | Web 版预览化 |
| LOB 回读（索引块→rdba 聚合） | ✅ 独有 | 部分（unload） | **移植**（CLOB/BLOB 预览） |
| NLS 字符集映射 | ✅ | 引擎内置 db 头字符集 | 对齐 nls.py 抽象 |
| 控制文件结构化解析（ctlparse，11.2 保障） | ✅ 独有 | dumpsys 生成 SQL | **移植**读取 datafile 清单 |
| ASM 只读浏览胶水 | ✅ | asm 命令（read-only helpers） | 对齐 |
| 多引擎覆盖 | ❌（仅 Oracle） | ✅ MySQL/PG/DM/KingBase/FS/合作恢复 | AIDBM 优势保持 |
| 授权/许可体系 · Web 多租户 · 审计 | ❌ | ✅ v2.1.0 | AIDBM 优势保持 |

一句话：**sql110py 的"浏览器级体验 + 缓存 + 四类诊断 + LOB/NLS/CTL"是 AIDBM 的取材清单；AIDBM 的多引擎与航天级授权/审计是要守住的主阵地。**

---

## 8. 性能/大容量实测数据一览
| 项 | 数据 | 耗时 | 备注 |
| --- | --- | --- | --- |
| myflash 412MB binlog | 1,006,000 insert + 500,000 delete | 34.7s | undo 287MB |
| myflash 回放（重建后回放） | 287MB SQL | 5m32s | SUM 一致 |
| myscan big1 723MB | 1M 行 / 39702 页 / CSV 306MB | **114s** | 修复后 |
| myscan big2 273MB | 3M 行 ALL=1 | 81s | 99.99% |
| mysql-recover unload 273MB | 1.5M live | 54s | 105MB 产物 |
| mypitr 扫 412MB | 定位 3 个 DDL | 29.6s | |
| pgcarve/pgrecover | 2–4 页级 | <10s | |
| DELETE 1.5M（MySQL 9.3） | 事实产生 | 61s | |

---

## 9. 标准化交付路径
1. 133:`/opt/ORE-master/oracle_block_fix/**`（源码，7 处修复已落）+ `dist/aidbm` 单文件 + `vendor/` 签发链。
2. 部署脚本：`/opt/aidbm_qa/deploy2.py`（装配）、`redeploy2.py`（热更新三台）、`pull.py`（任一机器文件回收）。
3. 用户面：`aidbm` CLI（help 已含快速上手示例全组）+ `aidbm web`（:8080）。
4. 运维口径：MYSQL 采集必备 `binlog_rowsڬ...`（binlog_format=ROW + **binlog_row_metadata=FULL** + file-per-table），PG 侧保证 `CHECKPOINT` 后离线抢救，Oracle 事故前镜像 + checkpoint/flush 后快照。

— 报告完 —（本报告产物证据均留存于各测试主机制定路径，可随时复核）
