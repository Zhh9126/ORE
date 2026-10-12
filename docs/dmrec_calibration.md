# dmrec 真实 DM8 校准笔记（192.168.220.137 实测样本）

样本：`/tmp/dm_p87_89.bin`（本机）/ 137:`/tmp/MAIN_t.dbf`（DM8 PROD，32K 页）。
真值：`obf_test` 无关；测试表 `SYSDBA.T_RECOV`（5 行，删 2 行）。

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


## 金仓 V9 (BMJ 安全版) 页头逆向笔记（137 实测，未完成）

样本：/tmp/kesdata_copy/global/1262 (sys_database)、base/12898/12160。
- pd_lsn 在标准位置 0-8（真值 ✓）
- +30 偏移处发现自洽字段：+42=lower(84/144)、+44=upper(6640/448)、
  +46=special(8192)、+48=version(0x2005，KES 页版本 5)
- 已实现：Page 自适应（version 5 + 30B 偏移），items 数量正确（sys_database 7 项 ✓）
- 未解：itemid 编码非标准 4B LP 格式（54..84 字节不符合 lp_off/flags/len 位域），
  需"单行逐条插入 + 页 diff"方法定位 itemid 真实布局
- 工具侧就绪：kbdiagnose/kbtables/kbrecover/kbwal 页面与 API 已上线，
  页格式一旦破解即全链路可用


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
