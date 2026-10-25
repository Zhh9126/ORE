# PG WAL 能力对标 pg_walex（2026-10-25 实测沉淀）

对标对象：pg_walex 1.0.0（gitee developerhonor/pg_walex，13.7K 行纯 C，
PG 11-18 离线 WAL → SQL）。本地对照环境：PG 16.2（/data/postgresql）。

## 对标结论：缺口已吸收

| 能力 | pg_walex | 本系统（改造前） | 本系统（改造后） |
|---|---|---|---|
| WAL 段统计（rmgr/操作计数） | ✅ | ✅ | ✅ |
| 行提取（COLS 手工描述） | ✅ | ✅ | ✅ |
| 目录自动解析（relfilenode→表+列） | ✅ --db-oid/--table | ❌ 需手工 COLS | ✅ `--pgdata --db [--table]` |
| 事务级 redo SQL（BEGIN/COMMIT/xid 分组） | ✅ | ❌ 只有行 | ✅ `--format sql` |
| UPDATE 新元组重建（前缀/后缀压缩） | ✅ | ❌ | ✅ 槽位跟踪 + delta 合并 |
| DELETE WHERE 旧值还原 | ✅ 槽位跟踪 | ❌ values=None | ✅ 槽位跟踪 |
| LSN 范围 / xid 过滤 | ✅ -s/-e/--xid | ❌ | ✅ `--start-lsn/--end-lsn/--xid` |
| COPY 批量装载（manifest+meta+data） | ✅ --tocopy | ❌ | ✅ `--format copy` |
| multi-VALUES 批量 INSERT | ✅ --batch-inserts | ❌ | （SQL 已可用；后续可加） |
| 记录级 JSON 转储 | ✅ -F json | ❌ | ✅ `--format json` |
| KES V9 兼容（rmid 重编号+magic） | ❌ | ✅ | ✅ |

## 核心格式修复（本轮最重要的引擎级发现）

PG14+ 记录采用**两遍打包布局**（对齐 pg_walex 实现）：

```
[hdr 24B][段头区: 块引用头(id,flags,dlen,[FPI],rnode,blkno) + DATA_SHORT/LONG
          + ORIGIN(4B) + TOPXID(252, PG16, 4B)]
[打包尾: FPI 镜像(按 id 序) → 块数据(按 id 序) → main data]
```

旧读器假设"数据内联在引用头后"——单块 INSERT 靠对齐运气碰对，多块记录与
前缀压缩 UPDATE 全部静默错位。重写后（`pgrec/wal.py::_finish_record`）：

- PG16 段 warnings 504 → 175，且 update 计数/解码正确；
- **KES 段 warnings 534 → 5**（跨页续接级联失步基本消除）；
- 多块记录（btree 双块等）不再错位。

### PG16 关键操作布局（实测钉死）

- **HOT_UPDATE = 0x40**（旧引擎只认 0x30 —— pg_waldump 确认 0x40）；
- main（无 DATA_SHORT 标记时为尾段）：14/16B
  `xl_heap_(hot_)update {old_xmax u32, old_offnum u16@4(16B 时 @6),
  old_infobits, old_flags, [pad], new_offnum u16@12(16B 时 @14)}`；
- DELETE main 8B：`{old_xmax u32, offnum u16@4, infobits, flags}`；
- UPDATE 块数据 = `[prefix_len u16 (flags 0x20)][infomask2][infomask][hoff]
  [t_bits][middle][suffix_len u16 (flags 0x40)]`，新元组体 =
  旧体[:prefix] + middle + 旧体[-suffix:]（槽位跟踪提供旧体）；
- `_rebuild_tuple` leading：heap INSERT/UPDATE 16 → **18**（块数据从
  t_infomask2 开始），multi_insert 12 不变；
- 块引用 dlen 恒存在（bare ref 亦然）；ORIGIN/TOPXID 段长 4B（旧码 9B 误读）。

## 端到端验收（本地 PG16.2，真值逐行比对）

建表 t_acc(id PK, name, score numeric) → 5 INSERT + UPDATE(score 88→91.10)
+ DELETE(id=4) → 捕获 WAL 段 → `pgwal --pgdata --db --format sql` 生成 redo →
回放全新库 → **终态与源库逐行 ALL_MATCH**（4 行，含 UPDATE 91.10 与
DELETE zhao）。COPY bundle（manifest/meta/data/dml.tail）与 JSON 同验通过。

## 使用

```bash
aidbm pgwal <段文件|目录> --pgdata <data目录> --db <库名> [--table t] \
    [--xid N] [--start-lsn 0/X] [--end-lsn 0/Y] \
    --format sql|copy|json --out <输出>
```

## 遗留（如实）

- KES V009R003C011 的跨页续接机制仍有 5 处失步（较 534 大幅收敛），
  少量用户表 DML（kb_num/kb_del 的 INSERT）落在失步区；目录登记
  （63 rels / 358 attrs）与 kb_t1(60 行)/s5_emp(12 行+UPDATE/DELETE)
  的 DML 挖掘已打通；
- multi-VALUES 批量 INSERT、--batch-inserts 未实现（redo SQL 已可用）；
- UPDATE 前缀压缩重建依赖槽位跟踪窗口：若 INSERT 早于 WAL 窗口起点，
  UPDATE 如实输出注释跳过（不编造）。

## 第二轮修复（2026-10-25 深度实测，PG16 + KES V009R003C011）

1. **multi_insert 精确布局**（pg_walex process_multi_insert 对照）：
   main = flags u8 + pad u8 + ntuples u16@2 + offsets[]@4；块数据 = 每元组
   2 字节对齐的 [datalen u16][im2 u16][infm u16][hoff u8][body]；
   3×124=372 与实测块长精确吻合。此前"len 前缀+tup[18:]"模型错位。
2. **UPDATE prefix+suffix 双压缩重建**（flags 0x60）：按 pg_walex
   pwe_reconstruct_update 算法——槽位改存 payload18（tuple[18:]），
   new_payload = 头(5B) + t_bits + 旧体[:prefix] + middle + 旧体[-suffix:]。
3. **Column 参数序 bug**：`Column(name, typid, typlen, attnum, typmod,
   align, dropped)`——walcat 曾把 align 传进 typmod 位导致全部 WAL 挖掘
   列不对齐（date '2024-01-15'→'8153-12-09'）。修复后 date/numeric 全对。
4. **KES 目录登记打通**：63 rels / 358 attrs / 336 types 自动收割，
   kb_num(id int4, amount numeric, note text) 等 13+ 张表全列注册；
   KES pg_attribute 元组体存在 2 字节 KES 安全版偏移——body 起点扫描
   （0..8 字节窗口）+ attalign 由 typlen 推导（列位跨版本漂移免疫）。
5. **attalign 推导规则**：PG 对齐规则由 typlen 完全决定
   {1:'c',2:'s',4:'i',8:'d',varlena:'i'}——列位漂移免疫的推导取代读取。

### 端到端验收（第二轮）

- PG16 零配置挖掘（仅给 WAL 段文件，无任何字典）：emp 表 4 列全挖出
  （numeric 7000.50/8200.00 精确、date 2024-01-15 正确、HOT UPDATE
  双压缩重建 salary 8200.00→7500.10、DELETE 带旧值 WHERE）→ 回放
  全新库 → **终态与源库逐行 ALL_MATCH**。
- PG 离线页面路径：t_acc 页恢复 6 live + 2 deleted——含更新前旧版本
  （li 88.00 deleted）与现值（li 91.10 live）的完整历史链。
- KES 在线 WAL：auto-catalog 登记 + kb_t1 60 行 / s5_emp 12 行 +
  UPDATE/DELETE redo 挖出；KES 离线页面：kb_del live=3/deleted=2、
  numeric 逐分精确（前轮已验）。
