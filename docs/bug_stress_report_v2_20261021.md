# AIDBM BUG 挖掘与压力测试报告（第二轮 · 2026-10-21）

产品：ORE-master / oracle_block_fix（AIDBM CLI + Web，v2.1.0 单文件版）
测试主机：129（Oracle 11g 19.3 内核，3.7G）/ 137（MySQL 8.0.40 + PG14，2.8G）/ 139（MySQL 9.3.0 + PG14，2G）
上一轮基线：《audit_stress_report_192.168.220.133.md》（24 缺陷）与《e2e_capability_report_2026-10-21.md》

---

## 1. 摘要

本轮以"脏输入 fuzz + 参数边界 + 并发压测 + 真实事故场景模拟"为主线，新查证 **5 个产品缺陷**，其中 **3 个已当场修复并闭环验证**（源码补丁 → build_offline.sh 重构建 → redeploy2.py 三机重部署 → 字节级复验）。最关键的是：修复后同一台 2GB 内存的 139 上，**4 并发大表扫描从"15 分钟全超时、零产物、OOM 杀进程"变为"51 秒 4 任务全部精确完成"**。

---

## 2. 本轮缺陷清单（含处置状态）

### BUG-8【P1 已修复】myflash UPDATE 撤销方向反向
- 现象：闪回文件里 UPDATE 的 undo 为 `SET(后值) WHERE(前值)`（即"重放"而非"撤销"），在生产 binlog 上回放后 sum 反常增长（999000 → 1220448）。
- 根因：`mysqlrec/flashback.py::build_update(sets=after, WHERE=before)`。
- 修复：改为 `build_update(after_img, before_img)`（SET 前值、WHERE 后值），备份 `flashback.py.bak_invupd_*`。
- 验证：139 MySQL 9.3（binlog_row_metadata=FULL）+ `TABLE=upd1 COLS=id,name,amt POS=<窗口>` 生成 undo → 回放 → **PRE cnt=2000 sum=999000 与 FINAL 完全一致（S1-POS3 PASS）**。

### BUG-9【P0级 已修复】变长列长度块"信号位防汛"缺失 → 乱码/吞行
- 现象：`COLS` 声明列宽与真实 schema 漂移（声明 varchar(300)、实际 51 字节）时，代码走两字节长度路径，把真实单字节长度 0x33 当作高字节标志，算出 ~13k 的假长度，**payload 越界吞并后续记录字节**，CSV 内嵌二进制与 `<off-page/truncated>` 占位；历史"big2 全扫 2,999,608 行"即此杂讯。
- 根因：`mysqlrec/innodb.py` 紧凑格式 varlen 解析：声明 >255 一律读两字节，未校验 flag 字节 MSB。真实两字节的 flag 恒 ≥0x80（InnoDB 规范）。
- 修复：`if flag & 0x80` 两字节；否则回退单字节（schema 漂移容错）。备份 `innodb.py.bak_varlensig_*`。
- 验证：139 big2（真实 51 字节）声明 300 复扫：**5001 行全干净（0 off-page、0 超 60 字符行），LIMIT/SUM 字节级一致**。

### BUG-12【P0级 已修复】myscan 全行驻内存 → 2GB 机 3M 行必 OOM；OUT 文件结束才落盘
- 现象：dmesg 记录 aidbm 单进程 anon-rss **1,681,320kB / 1,689,092kB** 被 OOM killer 击杀；4 并发 723MB 大表的 2GB 机上 15 分钟全超时零产物；OUT 文件在进程整个存活期**不存在**。
- 根因：handler 将 `scanner.scan()` 的整行列表一次性写盘。
- 修复：`innodb.py` 新增 `iter_rows()` 流式生成器（`scan()` 语义保留为 `list(iter_rows())`）；handler myscan 改为**先建文件写表头、逐行 socket 式写出**；新增 `UNIQ=1` 按主键去重。备份 `bak_iter2`。
- 验证：
  - 单进程 LIMIT=400000：峰值 RSS **341,664kB（约 334MB，内存压缩 ~5×）**，OUT 文件 t=20s 即存在并持续增长；
  - **4 并发压测（同一 723MB 文件、LIMIT=400000、UNIQ=1）：修复前 15 分钟全超时 0 产物并 OOM×2；修复后 51 秒 4 任务全部完成**，每任务 400,000 行、输出校验和 2,000,000,000 完全一致。

### BUG-13【P2 已定位· mitigation 落地】陈旧叶页导致 391 行主键重复（原 R2 之谜闭合）
- 定位：`index_pages()` 为全文件 FIL_PAGE_INDEX 顺序枚举（非 B-tree 根遍历），TRUNCATE/重建复用的 .ibd 中**未清零的前代页**（CRC 有效、level=0）被一并扫描；391 个重复 id 全部为相邻页对（如页 5 与页 6）的**整页同费品副本**（payload 完全一致）。
- 处置：myscan 新增 `UNIQ=1` 主键去重（首见保留），输出可定进出口唯一性；亦保持不开启 UNIQ 的"雕刻语义"。
- 后续建议：标量级 B-tree 根遍历（R 项）或对"页序号链"做 prev/next 一致性校验。

### 缺陷候选【P3 记录待改】
1. `pgrecover --table aidbm_ext.toast1`（schema 限定名）在 --pgdata 字典模式下查不到，**必须用不带 schema 的表名**（`--table toast1` 成功，live=10 精确）。建议末段匹配兜底。
2. PG TOAST 行：120,002 字符大字段主体还原正确，但行尾混入 ~18 字节 toast 指针原始二进制（`\x03…ktag…emoji` 拼接），污染 CSV。建议外部引用字段输出转义或补"从 TOAST 表重链"。
3. `dbv` 对 block0 全零文件报 0 错（block0 本来就是空块属正常）；但**"block1 数据文件头被清零"的勒索场景**本轮尚未完成检测闭环：需先复测 dbv 是否会对 block1 缺失报警（`rebuildhdr` 的写向是 block1，行为本身符合 Oracle 头机制）。
4. `rebuildhdr` 重建头的 dbname=FAKE/tsn=0 等值无法自动来自存活块的 rdba 映射：真实抢救还需要 `--force` 之后人工补齐 FNO/TSNAME/CKPSCN 参数（产品向导项）。
5. MySQL 9.3 真实事故链：**RM 掉活跃表的 .ibd → InnoDB `Cannot continue operation` → 二次启动 ABORT（tablespace ID 找不到）→ 必须 innodb_force_recovery=1 拉起删表才能恢复**（本轮现场已按此法救活 139）。产品文档应收录该"急救路径"；同时 linux-recover lsof 的"fd 仍持有"窗口在 DML 后即关闭（SELECT 快照未长时间保持），实操建议 lsof 思路配 `SELECT ... ; rm` 事务内构造。

### fuzz/边界结论（均优雅，未成缺陷）
- 空文件/截断文件/全零文件/纯随机字节/不存在路径：myscan、mycheck、mysql-recover scan/desc、dbv 均给出明确 Error 或安全跳过（仅截断文件给出 salvage 与页型清单）。
- `PAGESIZE=512/1024` 明确拒绝；`PAGES` 指向非叶页安全跳过；`LIMIT=0/PK=0（提示语义）/PK=9（ nonsense）`不致崩溃。
- 值得注意的排错教训：**COLS 的 NOT NULL `!` 必须与真实 NULL 属性一致，VARLEN 的声明长度应尽量贴近真实 schema**；二者错位都会全表错位（本报告 BUG-9 已把"声明涨价"造成的伤害修正掉）。

---

## 3. 场景模拟战果（应用场景矩阵扩展）

| 场景 | 结论 |
|---|---|
| S1 binlog 闪回（UPDATE+DELETE+INSERT 混合） | **闭环 PASS**：POS 截窗 → undo（SET 前/DELETE 换 INSERT）→ 回放 → 原状态字节级还原；**文档必须强调无 POS 会把基线行也回滚**（本报告 BUG-8 验证注脚） |
| S4 即时 DDL 删列（INSTANT DROP COLUMN） | 定案 R4→**真缺陷**：post-DDL 行按新布局解码 c 列全为空（真值 40/50 读为 ''），按旧布局读出鬼列字节；混合版本行未做 info_bits/字段数自适应。修复方向：解析 PAGE_N_HEAP 版本位 + 自动回退布局 |
| S5 emoji/中文/NULL-heavy 行 | **全部通过**（😀/🌟中文/JSON 字段 NULL 正确还原） |
| S3 多变长列顺序（R3） | **通过**：a/b 两变长列 + NULL 交错按声明顺序无损还原 |
| S 误删 .ibd → 实例不可启动（MySQL 9.3） | 真实复现+真实修复：FR=1 拉起 → drop 受损 schema → 撤 FR → 干净重启（139 已痊愈） |
| 勒索场景（Oracle 文件头破坏） | 演练完成：`rebuildhdr --force` 能重建有效头（FAKE 值 + 自动 endian 投票），备份自动落 bakblk；后续需以"真值头参数"再演练（缺陷候选 3/4） |
| PG TOAST（120KB 外部字段） | 10 行 live 精确恢复、字典模式可用（缺陷候选 1 的 schema 名问题） |
| 4 并发大表 | 修复前灾难/修复后 51 秒全过（BUG-12 案例） |
| 变长声明漂移 | 修复后全干净（BUG-9 案例） |

---

## 4. 遗留（新 R 项）
- R-NEW1：B-tree 根遍历替代全文件枚举，根治陈旧页重复（配合 UNiq）
- R-NEW2：INSTANT DDL 混合版本行解码（info_bits/INSTANT 默认列字节自适应）
- R-NEW3：TOAST 重链（chunk_id+seq 从 pg_toast 关系拼回大字段，防指针字节污染）
- R-NEW4：block1 头清零剂的 dbv 告警与 rebuildhdr 真值参数向导（Web 端）
- R-NEW5：pgrecover 支持 schema 限定名 / 输出 schema 列
- R-NEW6：linux-recover lsof 误删窗口对策文档（事务内保持 fd）
- R-NEW7：Web 控制台 myflash 向导补"POS/END 窗口"与"COLS 回填"必填提示

## 5. 证据索引
- 133：`/opt/ORE-master/docs/`（本报告）；`bakblk/`、`mysqlrec/flashback.py.bak_invupd_*`、`mysqlrec/innodb.py.bak_varlensig_*`、`*.bak_iter2`
- 139：dmesg OOM 记录（14:18/14:44/15:15 三轮）；`/tmp/undo6.sql`（PASS 撤销）、`/tmp/drift.csv`（干净漂移扫描）、`/tmp/c1..c4.csv`（4 并发分账）、`/tmp/r139*`、`/tmp/rec139.sh`（FR 急救实录）、master.err 崩溃/重启轨迹
- 129：`/tmp/or129b.sh /tmp/or129c.sh`（勒索演练）、`/tmp/bakblk/ransom_v2_blk1_*.bin`
- 137：`/root/pgrecovered.csv`（TOAST 10 行）、`/tmp/pgtoast/`
