# dmrec 真实 DM8 校准笔记（192.168.220.137 实测样本）

样本：`/tmp/dm_p87_89.bin`（本机）/ 137:`/tmp/MAIN_t.dbf`（DM8 PROD，32K 页）。
真值：`obf_test` 无关；测试表 `SYSDBA.T_RECOV`（5 行，删 2 行）。

## 任务1 标定结论：DM 行物理布局（已钉死，代码 `dmrec/layout.py`，复验 `tests/test_dm_layout.py`）

行骨架（相对行首偏移）：

```
+0            [长度字]     2 字节，BIG-ENDIAN u16
+2            [元数据位图] ceil(ncols/4) 字节，每列 2 bit
+2+位图       [定长区]     定宽列，机器字节序 LE；char = 声明长度补齐
(定长区尾)    [变长区]     前缀长度串接的变长列
(行尾-19)     [事务尾]     定长 19 字节
```

1. **长度字**：bit15 = 删除标志；bits14:0 = 行总长（**含长度字自身**），
   行从 `s` 起占 `[s, s+length)`，下一行始于 `s+length`（行区平铺）。
   真机证据：alice `00 25`=37（35B 体+2B 字）、张三 `80 24`=bit15 置位+36。
   部分页改写后字节序颠倒（`25 00`），判别用"长度不得越过所在缓冲区"
   交叉校验（`parse_length_word`，big 优先）。
2. **元数据位图**：列 i 占字节 `i//4` 的 bit `2*(i%4)..+1`（**LSB 优先**）；
   00 内联 / 01 LOB / 10 不支持 / 11 NULL（该列**不占任何字节**）。
3. **定长-变长区**：定宽列在前（每组内按声明序，LE），变长列随后；
   变长值前缀：`0x80`=空串（非 NULL）、`0x81..0xFE`=短长度、
   `<0x80`=2 字节 BIG-ENDIAN 长度的首字节。
4. **事务尾（19 字节定长）**：

   | 偏移 | 长度 | 字段 | 说明 |
   |---|---|---|---|
   | 0 | 6 | clu_rowid | u48 LE 聚簇 rowid |
   | 6 | 1 | roll_file | 回滚段文件号 |
   | 7 | 4 | roll_page | u32 LE 回滚页号 |
   | 11 | 2 | roll_off | u16 LE 回滚偏移 |
   | 13 | 6 | trx_id | u48 LE 事务号 |

   个别版本出现 18 字节尾（见下方"尾长可变"注记）——标定值为 19，
   偏差由 `calibrate_row` 以 `tail.size_deviation` 如实上报而非默认吞掉。

以上四项均由 `tests/test_dm_layout.py` 16 个用例逐字段钉死
（含真机 `00 25`=37 alice 行复现、LSB 位序、NULL 不占字节、
19B 尾字段偏移、字节序颠倒判别）。

## 任务2 标定结论：DM 在线 redo（rfil）头部与包结构 + 尾部修复（已钉死，代码 `dmrec/rlog.py`，CLI `dmfixredo`，复验 `tests/test_dm_rlog.py`）

来源：2026-10-25 PROD（137, 5236）真实故障——实例崩溃后无法启动，
`redo pwr log collect failed, code=-723`（0 条有效 / 35 条无效 PWR 记录）。

### rfil 文件结构（实测钉死，与 dmmdf 输出逐字段核对）

```
4096 字节头部页 + 4096 字节等距对齐的日志包槽位

头部字段（LE，字节偏移）:
  +0   10  sig+ver        "DMRLOG" + "7007"
  +10  4   chksum          u32，闭源算法（只能经 dmmdf 重算）
  +14  2   sta             +18 4 n_magic    +22 4 db_magic
  +26  8   clsn            +34 4 clsn_fil   +36 4 clsn_off
  +44  8   len             +52 8 free（写入终点）
  +103 8   next_seq        +111 8 g_next_seq（EP 孪生）
  +149 8   apply_info_lsn
  +619 8   c_seqno (EP0)   +627 8 c_lsn (EP0)
  +635 8   c_seqno (EP1)   +643 8 c_lsn (EP1)

日志包（每槽 4096B）:
  +0 4 len(=4096)   +8 4 magic=0x13579BDF   +12 4 db_magic
  +22 8 本包 next_seq   +96 8 本包 seqno
  +104 8 首 LSN        +46 8 末 LSN
  +128.. redo 记录流，零填充到槽尾
```

### 故障机理（PROD 实测）

崩溃发生在"头部已推进、日志包未落盘"的窗口：头部声称
`next_seq=34197 / c_seqno=34196 / c_lsn=574732 / free=193290240`，
物理只有到 seqno=34193 / LSN=574712（末尾 2 槽全零，缺口 3 个 seqno
——1 个包可能已写入 redo02 或彻底丢失）。PWR 收集按头部推进的终点
回扫，遇到零槽/序号断裂 → -723 → 实例退出（exit 45）。

### 修复流程（`dmfixredo`，已实战验证）

1. `analyze`：从 clsn_off 逐槽步进校验（len/魔数/db_magic/seqno 连续性），
   找到物理终点，对照头部五字段给出诊断与修复值（尾部包无效时
   拒绝自动修复并如实报告）。
2. 补丁：free→物理终点、next_seq/g_next_seq→末包 seq+1、
   c_seqno→末包 seqno、c_lsn→末包末 LSN（原始 dd 补丁）。
3. chksum：算法闭源，经 pty 驱动 dmmdf 重算——**关键交互发现**：
   dmmdf 修改字段后直接进入 "quit and save (y/n)"，输入序列必须是
   `字段号\n值\ny\n`（此前把 `q` 当成 y/n 的回答导致永不落盘）；
   dmmdf 只重写被改字段+chksum，其余字节原样保留（字节级 diff 验证）。
   直接补丁后再触发 dmmdf 对字段 15 原值改写即可获得合法 chksum。
4. 跳过 chksum 补丁会得到 `rfil grp init log file error, code=-717`
   （启动时强校验头部 chksum，实测确认）。

### 结果

- PROD 实例原地修复启动成功：crash recovery 完成（1 个已提交事务
  重放 + purge），`SYSTEM IS READY`，5236 监听。
- 数据逐行验收：MIGDM.T_TYPES=5、T_TYPES_PG=5、U1=3、
  S4SYNC.ORA_EMP=9（含 10-18 压测 CDC 行 777-782，时间线吻合）、
  ORA_USER=2；干净停止/启动循环后行数不变；DmServicePROD systemd
  自启（enabled）恢复。
- 物理代价（如实报告）：崩溃瞬间未落盘的 3 个包（≤20 LSN、
  对应未 checkpoint 的事务尾部）不可恢复——日志尾撕裂的物理边界。
- 证据样本：`dm_forensic/h1-h4.bin`（四实例头部 4KB 快照）、
  `dm_forensic/redo01_active.bin`（clsn_off→free 活动区间）。
- 备份：137:/root/recov_bak_20261025/（dm.ctl、dm.ini、
  redo01.log.bak_1048）；137:/dm/redo_bak_20261023/（原始 redo 对）。

## 已破解的行结构（页 88，行区偏移实测）

```
[flags+len]  byte0 bit7 = 删除标志（0x80=已删），低 7 位 + byte1 = 行长（LE u16）
             alice `00 25`=37 活 / 张三 `80 24`=36 删 / bob `00 23`=35 活
[id]         int32 LE：01 00 00 00 = id 1
[varchar]    单字节前缀 = 0x80 | 字节数（'85'=5 字节 'alice'，'84'=4 字节 GBK 张三）
[numeric]    已破解：[0x80|len 前缀][首字节 = 0xC0 + 数字对指数 n]
             [后续每字节 = 两位十进制数字对 + 1]
             值 = 0.<数字对串> × 10^(2n)，实测验证：
             0.01→c0 02 / 1.00→c1 02 / 2.00→c1 03 / 10.00→c1 0b /
             123.45→c2 02 18 2e / 999999.99→c3 64 64 64 64 全部吻合
             负数（首字节 <0x80，补码系）暂 hex 兜底；零值全零字节
[尾部]       疑似 trx/rowid 尾（`f4 01 00 00` 等模式反复出现）
```

## 字符集

DM 实例默认 **GBK**（张三 = `d5 c5 c8 fd`）——解码需按实例字符集，
不能再按 UTF-8 硬解。

## 现引擎与实机的差异（待改）

1. `dmrec/rows.py` 的 dmdul 蒸馏模型（2-bit 元数据态 + 19B trx 尾 + 定长/变长分区）
   与实机行布局不匹配——实机是"长度前缀串接"式行布局
2. `dmscan` 对真实文件可用（32K 页识别、行统计 635/169），说明页头/slot 定位近似正确；
   `dmrecover` 输出 13 行乱码 = 行解码错位
3. 【已完成】`decode_row_real` 已实现：GBK 解码、0x80 长度前缀、删除标志、
   DECIMAL 精确解码（负数暂 hex 兜底）；真机验证 5/5 行 + 受控 8 样本全对

## 复验路径

137 上：disql 造数（已知真值）→ cp MAIN.DBF → dmrecover → 与真值比对。


## 金仓 V9 (V009R003C011) 页格式逆向（137 实测，已完成）

样本：/tmp/kesdata_copy/global/1262 (sys_database)、base/12898/12160、
2026-10-25 实测 test 库 kb_num/kb_del（relfilenode 90209/90217）。
- pd_lsn 在标准位置 0-8（真值 ✓）
- +30 偏移处发现自洽字段：+42=lower(84/144)、+44=upper(6640/448)、
  +46=special(8192)、+48=version(0x2005，KES 页版本 5)
- 【已破解】**itemid 编码**（V009R003C011 实测钉死）：
  行指针数组 MAXALIGN 对齐在 +56（30B KES 块 + 2B 对齐），每项 u32：
  - 低 16 位 = lp_off | 0x8000（bit15 = 槽位使用中）
  - 高 16 位 = (lp_len << 1) | flag(1 bit)
  - flag 位不携带 PG 的 LP_DEAD 语义（已删行仍为 0），删除状态读 t_xmax
  - 槽位分配为 LIFO（item0 指向最后一个元组槽）
  - 实测 5 行：off 7992/8032/8072/8112/8152、len 34-37 全部自洽
- 【已修复】`pgrec/pages.py` KES itemid 解码落地：kb_del 页面路径
  live=3/deleted=2 与真值逐行一致（lisi/zhaoliu 精确标记 deleted），
  kb_num numeric 全部精确（100.50/400.00/0.01/999999.99/12345.67），
  从"carved 兜底"升级为精确 line-pointer 解析
- 【已修复】`pgrec/wal.py` FPI 洞长计算：按 PG RestoreBlockImage 语义
  `hole_length = BLCKSZ - 存储长度`（旧代码用 `BLCKSZ - hole_off`，
  只对页尾洞成立，页中洞的 FPI 恢复会被静默打错位）
- 【待攻坚】V009R003C011 的 **WAL 记录构造已变化**：记录链在跨页续接
  区域失步（rem_len=52 却找不到对应跨页记录、prev 字段链在页 44 全程
  自洽却与续接矛盾——疑似 KES 改了续接/记录边界机制），用户表 INSERT
  大量落在失步区被丢弃；目录表记录可正常解析。需"单行逐条插入 + 页
  diff"方法论专场逆向（同 itemid 破解流程）
- 工具侧就绪：kbdiagnose/kbtables/kbrecover/kbwal 页面与 API 已上线
- 回归：`tests/test_kes_pages.py`（KES 页构造 + itemid 位域 + LIFO +
  标准 PG 页不受影响），全量 391/391 通过



## PG16 heap2 multi_insert 最小样本（137/本机实测，待收尾）

单行 COPY（mi1(id int, name text) 值 (7,'mini7')）记录：
tot=68, xid=738, info=0xD0 (0x50|INIT_PAGE), rmid=9
- 块引用：id=0@24, fork_flags=0x60@25, data_len=18@26, rnode=(1663,16384,16388)@28 ✓,
  blkno=0@40 ✓, payload@44 (18B) = ff 04 0b 00 02 00 02 08 18 00 07 00 00 00 0d 6d 69 6e
  （'mini7' 元组体在 payload 内但 data_len=18 截断于元组中段——payload 真实长度与
   data_len 字段语义仍差一步：疑 data_len 不含某段或另有长度字段）
- 大记录（5 行 COPY, tot=497）同构：flags=0x10, data_len=0, bimg_len=432(hole=56,info=0x03),
  rnode@33 —— 该记录含压缩 FPI，行在镜像内
- 完整 hex：本机 /tmp/kes_mi_notes.txt（3 条 0x50/0xD0 记录）
- 提示：info=0x50 出现于无 tuple-data 的记录、0xD0(=0x50|INIT_PAGE) 出现于含元组者——
  0x50 疑为 MULTI_INSERT 但载荷结构仍与 PG13 文档模型差一个长度字段


## 金仓 V9 WAL 挖掘（已打通，137 实测）

- WAL magic = 0xD101（KES 专属，结构同 PG）→ 已双 magic 兼容
- **rmgr 重编号：heap 10→13**（实测：rmid=13 记录 = kb_del 全部插入/删除，
  载荷布局与 PG 完全相同：from-16 元组块 dlen=23/24/21/22）
- extract_rows/handler 已加 kes 参数（heap=13, heap2=14 候选未验证）
- 端到端：kb_del 场景 7/7 行提取（含被删张三/李四 + DELETE 标记 xid=925）
- **遗留缺陷**：numeric 小数丢失（100.50→100.00、400.00→0.00）——文本/整数列全对，
  疑 WAL 路径 RowDecoder 无 typmod 时 numeric 标度处理缺陷（离线路径同值解码正确），
  下轮用本地 PG16 WAL 同场景对照定位
- TRUNCATE/DROP 场景与页损坏恢复待测（依赖页头 itemid 破解或 WAL 路径扩展）
