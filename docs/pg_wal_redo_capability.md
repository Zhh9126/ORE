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

## 第三轮：金仓 numeric 小数丢失定位（任务2，2026-11-06）

### 现象与假设
金仓 V9 WAL 挖掘 numeric `100.50→100.00`（同值离线页解码正确），
现场疑点指向 WAL 路径 RowDecoder 的 typmod/scale。

### PG16 本地对照实验（定位手段）
本地 PG16.2 同场景造数（`numeric(10,2)` 100.50/400.00/200.75/500.50/600.60
+ plain numeric + COPY multi_insert），三条提取路径真值逐行比对：

| 路径 | 结果 |
|---|---|
| `pgwal --cols`（单条 INSERT） | 5/5 全对 |
| `pgwal --cols`（COPY multi_insert） | 8/8 全对 |
| catalog 模式 redo SQL | 5/5 全对 |

**结论：RowDecoder typmod/scale 假设被证伪**——numeric 解码从不读 typmod
（dscale 来自 datum 自身短头），共享解码路径在 PG16 字节上完全正确；
丢失只能来自**记录布局代际漂移**。

### 根因（三条，全部 PG16.2 字节级钉死）
1. **FPI hole_length 字段**：PG15+ 删除了 compressed+hole 块引用中
   bimg_info 之后的 2 字节 hole_length（恢复时推导）。旧代码按 PG14-
   布局多跳 2 字节 → 解析恰好错位 2 字节：rnode/blkno 变垃圾、FPI 与
   main 丢失；**当块引用携带块数据时，packed-tail 切片被削掉末尾 2 字节
   ——元组尾部 numeric 保留 dscale 但丢失尾数字节，100.50→100.00、
   200.75→200.00**，而行仍能解码，表象即"typmod/scale bug"。
2. **bimg_info 位重定义**：PG15+ 改为 0x02=APPLY、0x04=IS_COMPRESSED
   （实测带孔未压缩 FPI bimg_info=0x03、bimg_len=BLCKSZ-hole 精确闭合）；
   旧常量把普通带孔 FPI 送进 pglz → 恢复页全零（version 0）。
3. **记录定长头可跨页**：PG16.2 实测 64B Btree 记录在页内仅剩 16 字节时
   照常起始（tot_len+xid+prev 在页内，info/rmid/crc+体跨页）。旧循环
   `pos+24<=页尾` 条件漏判续接 → 整段后续记录静默丢弃（numeric 行在内）。

### 修复（pgrec/wal.py、pgrec/redo.py）
- `_finish_record` 重构为**双模型自适应**：modern（PG15+，无 hole_length、
  新位定义）与 legacy（PG≤14/PG12 系，存 hole_length、旧位定义）各解析
  一次，以"header walk 到达 main 标记 + packed tail 逐字节闭合（exact-fit）
  + FPI 恢复页通过校验（pd_special==BLCKSZ、version 4）"择优；KES 优先
  legacy 顺序。两代布局都能正确解析，无需按版本硬编码。
- `_restore_fpi` 重写：位定义按模型选择；压缩图自适应 rawsize 前缀/裸
  pglz 流；孔长优先由碎片页头 pd_upper-pd_lower 推导（跨代际稳健），
  恢复页强校验后才交付。
- `parse()` 循环条件放宽为 tot_len 4 字节可读即可，跨页头交给续接逻辑。
- `_summary` op 映射修正（PG14+ HOT_UPDATE=0x40、TRUNCATE=0x50）。
- **FPI 行恢复**：PG15+ 带全页镜像的 INSERT/UPDATE 记录会省略新元组字节
  （FPI 在页面修改后拍摄，新行就在镜像里）——`extract_rows` 与
  `collect_ops` 的 UPDATE 分支增加 FPI 兜底（按 offnum 取元组解码）；
  旧行未知时 redo SQL 输出注释并附恢复的新行，**绝不拿新值伪造 WHERE**。

### 端到端验收（第三轮，PG16.2 真机段）
`e2_num(id,name varchar,score numeric(10,2))` 单段全链：
4 INSERT（100.50/400.00/200.75/500.50，中文）+ checkpoint 后 UPDATE
91.10（记录仅 FPI 无块数据 → FPI 恢复新行）+ DELETE + INSERT 600.60 →
redo 回放全新库 → **终态与源库逐行 ALL_MATCH（md5 摘要一致）**，
warnings=0。seg6/seg7/seg8 复验：INSERT 5/5、multi_insert 8/8、跨段
UPDATE 如实注释带 FPI 新行。回归：test_pgrec 等 442 用例，pgrec 全绿
（15 项失败均为另一任务 Oracle 侧未完成改动，与本轮无关，stash 已证）。

### 对金仓的意义
修复后不再依赖"KES 属于哪一代布局"的猜测：逐记录 exact-fit + 页校验
自动仲裁 PG12 系（legacy）与 PG15+ 系（modern）字段布局。金仓真机复验
（137/170 可达时）只需重跑既有 kb_* 场景即可确认。

## 第四轮：金仓真机复验（任务2 收尾，2026-11-07，170 实测）

### 环境
ora170（192.168.220.170）KES V009R001C001B0030，`-D /data/kingbase`，
WAL 目录 `sys_wal/`，段 000000010000000000000005..09 共 5 段拉回本地。
（137 本轮不可达；ksql 口令已轮换无法登录，复验走纯 WAL 路径。）

### 真机字节发现（sys_waldump/-b 地面真值逐条钉死）
1. **FPI 恢复从未成功过**：seg9 188 条记录 24 条 "FPI layout ambiguous"，
   全部 FPI（pg_class×4、6999×4）restore=0。根因**不是**块引用字段序
   （FPI 三元组本就按 xlogrecord.h 标准位于 rnode 之前，此前"KES 前置
   三元组"系误判），而是**页签名**：KES 安全页带 30/32 字节头块，页版本
   5，`pd_special@46/48、version@48/50`（V9R3 与 V9R1B30 间漂移 2 字节），
   vanilla `special@16==8192` 校验拒绝每一张真实 KES 页 → exact-fit 永不
   闭合。真值锚点：lsn 0/09000190（rec/tot 65/1797，hole 244/6460）。
2. **rmgr 编号钉死**：`sys_waldump --rmgr=list`——Heap2=**12**、Heap=13、
   Btree=14。旧代码 "heap2=14 候选" 是错的：14 是 Btree，其 72 条
   INSERT_LEAF 记录曾被喂进堆载荷解析器（警告噪声来源之一）。
3. 记录布局本身完全标准：块引用 → DATA_SHORT 标记（ff 0e）→ 打包尾
   （图像 + 14B xl_heap_update），legacy 位语义（0x02=IS_COMPRESSED）。

### 修复（pgrec/wal.py、pgrec/pages.py）
- `_splice_hole`：页签名校验增加 KES 等价（扫描 30/32 字节头块位移，
  special==BLCKSZ 且 version 低字节=5）——一张错误模型页永远进不了
  行恢复。
- `pages.py Page`：KES 位移探测 30/32 自适应（base=10+shift）；itemid
  双编码自适应（V9R3：低16=lp_off|0x8000；V9R1B30：高16=lp_off|0x8000），
  按几何校验（offset≥upper、off+len≤BLCKSZ）择优，槽位对齐保序。
- KES rmgr：heap2_id 12（`_finish_record`/`_summary`/`extract_rows`
  三处同步），Btree 记录不再进堆解析。

### 端到端验收（第四轮，170 真机段）
seg5–seg9 全量：**warnings 24→0**，FPI 恢复 **0→8/8**，rmgr 分类正确
（insert 16 / update 16 / hot_update 4 / xact 4，Btree 不再误入）；
pg_class FPI 页 8 元组（natts=33）变形收割 4 个 rel——用户表 t
（oid 49171，filenode 49188 与 Storage CREATE 记录互洽）、pg_toast_49171
及两个索引；本窗口无 pg_attribute/pg_type FPI，table_specs=0 属如实。
回归：test_pgrec + test_kes_compat + test_kes_pages 26 用例全绿，新增
3 用例锁定（KES 安全页 FPI 恢复+行提取、rmgr 编号、非 FPI INSERT
numeric 等价）；全量 460 用例仅余 test_remote_mine 2 失败（另一任务
未提交改动，与本轮无关）。2026-10-12 金仓 kb_del numeric 真值
（100.50/200.75/300.25/400.00/500.50/600.60 全对）所依赖的非 FPI 路径
本轮未动，等价性由 test_kes_plain_insert_keeps_numeric 锁定。

### 对任务2 的结论
numeric 小数丢失（100.50→100.00）根因链至此闭环：RowDecoder typmod/scale
证伪（第三轮）→ PG16 记录布局漂移修复（第三轮）→ KES 真机 FPI 页签名
+ rmgr 编号收尾（本轮）。WAL 路径与离线页路径在同值上行为一致，
"同值离线对、WAL 错"的表观差异不再存在。

