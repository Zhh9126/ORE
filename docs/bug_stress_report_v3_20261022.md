# AIDBM 第三轮端到端测试报告（2026-10-22）

> 承接 `bug_stress_report_v2_20261021.md`。本轮目标：把"部署到机器 → 一条命令 → 数据出来，全程零额外操作"在 **Oracle 11g / MySQL 8 / 达梦 8 / 金仓 V9** 四个引擎上做完整闭环，并修掉测试中暴露的全部阻塞级缺陷。

---

## 1. 测试环境

| 主机 | 角色 | 组件 | 说明 |
|---|---|---|---|
| 192.168.220.133 | 产品总部：源码 / 构建 / 部署 / Oracle 测试 | Oracle 11.2.0.4 (`ORCL11G`) | 1521 在听；`AIDBM_TBS` 表空间 + `AIDBM_ORA` 用户；系统 python3.6，构建用 3.14.3 |
| 192.168.220.137 | 达梦 / 金仓测试 | DM8 (`DMTEST`, 5237)、KES V9 (54321) | `/dm/data/DMTEST/MAIN.DBF` |
| 192.168.220.139 | MySQL 测试 | MySQL 8（socket `/tmp/mysql.sock`，recover-any URL 端口 33060） | `aidbm_flash` 库 |
| 192.168.220.129 | Oracle 物理恢复（本轮失联） | Oracle 19c | ICMP 可达但 22 端口超时，物理路径补测顺延 |

统一约束：源码改动只在 133；137/139 仅部署 + 测试；本地 `E:\数据库恢复工具`（sql110py）只读对标。

---

## 2. 本轮修复清单（全部已进 bundle）

| 编号 | 文件 | 问题 | 修复 |
|---|---|---|---|
| fixdm1 | `dmrec/pages.py` `dmrec/rows.py` `dmrec/carve.py` | DM 半页误判、乱码行、超宽行无标记 | 半页护栏（`length <= len(pg)//2`）、garble 守卫（脏列 > 1/3 拒收）、oversize 标志与告警 |
| fixdm3 | `dmrec/pages.py` `dmrec/rows.py` | 全 NULL / 空串行让 walk 链断；元数据位图位序不明；≥128 字节变长值截断 | `_slot_rows()` 槽目录回退；元数据位图 LSB-first + MSB 回退；2 字节 BIG-ENDIAN 长度前缀 |
| fixdm4 | `dmrec/rows.py` | 位序二选一易误判 | 候选位序 LSB 优先 + `_value_quality` 质量裁判 |
| fixdm5 | `cli/handlers.py` | `--out /tmp/x.sql` 被写成 `/tmp/x.sql.sql`（pgrecover / dmrecover 两处） | 直接使用用户给出的路径 |
| fixora1 | `recovery/ora_online.py` | **Oracle 11g 不支持 `SET MARKUP CSV ON`（12.2+）**，脚本首条即 SP2 报错 → 全部窗口跳过 → `columns.csv` 不存在 → `FileNotFoundError` | 列元数据独立用 `COLSEP` 取；行查询按版本探测，11g 走 `NVL(TO_CHAR(col),'~N~')` 显式拼接；短行补齐 |
| fixora2 | `recovery/ora_online.py` | 通过 `/etc/oratab` 发现的 sqlplus 未注入 `ORACLE_HOME` → `SP2-0667 / Error 6 initializing SQL*Plus` | `_sqlplus_env()` 统一注入 `ORACLE_HOME` 与 `LD_LIBRARY_PATH` |
| fixora3 | `recovery/ora_online.py` | **ORA-01466**：闪回窗口起点早于建表时间（新建表/重建表必现） | 查 `all_objects.created` 把窗口起点钳到建表时间；`SYSTIMESTAMP` → `LOCALTIMESTAMP` 统一类型 |
| fixora4 | `recovery/ora_online.py` | `created` 是 DATE（整秒），比真实建表 SCN 早不到 1 秒仍触发 ORA-01466；全部失败时报错误导 | 钳位 `created + 1s`；补 30/10/5/2/1 秒级窗口；全失败时明确提示"表在窗口内被重建" |
| fixrow1 | `core/rowdata.py` | **密集块整块被拒**：8K 块 210 槽/190 活行 + 15 个已释放槽（目录项被 free-slot 链复用），严格校验一票否决 → 整块 0 行 | 坏槽记 `None` 跳过，其余行照常解析；相邻行边界取最近有效槽 |

> 部署产物：`dist/aidbm`，70,174,448 字节，md5 `143813ade5ce9c3b715cb907d46662cd`（2026-10-22 12:14），已部署 133 / 137 / 139 的 `/usr/local/bin/aidbm`（133 旧版备份为 `aidbm.bak_20261022`）。

---

## 3. Oracle 11g 端到端（133，本轮新增）

### 3.1 在线闪回（一条命令）

```bash
aidbm recover-any 'oracle://AIDBM_ORA:Aidbm#2026@127.0.0.1:1521/orcl11g' \
  --scenario delete --table AIDBM_ORA.AIDBM_T2 --minutes 5 --outdir /tmp/ora_cli10
```

实测输出：

```
reachable   : True
db_online   : True  (oracle Oracle Database 11g Enterprise Edition Release 11.2.0.4.0 - )
plan        : strategy=logical  (logminer / flashback query)
execute     : True
  type: oracle-flashback-query
  rows: 3
  columns: ['id', 'name', 'amt', 'note']
  as_of: GREATEST(LOCALTIMESTAMP - INTERVAL '5' SECOND, TIMESTAMP '...' + INTERVAL '1' SECOND)
```

产物 `undo_insert.sql`（可直接回放）：

```sql
INSERT INTO "AIDBM_ORA"."AIDBM_T2" ("ID","NAME","AMT","NOTE") VALUES (11,'tag_11',27.5,'memo_11');
INSERT INTO "AIDBM_ORA"."AIDBM_T2" ("ID","NAME","AMT","NOTE") VALUES (7,'tag_7',17.5,'memo_7');
INSERT INTO "AIDBM_ORA"."AIDBM_T2" ("ID","NAME","AMT","NOTE") VALUES (2,'tag_2',5,'memo_2');
```

- 3/3 行，值与删除前一致；总耗时 ~6.0 s（含 sqlplus ×4）。
- 另一批（T1，201/203/205/207/209）同样 5/5 命中，数值 301.5 / 304.5 / 307.5 / 310.5 / 313.5。
- **踩坑记录**：同一批测试表是"建表 5 秒内就删"，早期实现从最老窗口（120 分钟）开始探测，必然 ORA-01466；修复后按建表时间钳位 + 秒级窗口，任何"建表即删"的压力场景都能命中。

### 3.2 离线物理（数据文件快照）

```bash
aidbm unload block /root/orcl133_phys2.dbf 130 145 DELETED=1
```

```
unloaded 207 row(s) from 2/2 table block(s) (deleted skipped: 0)
output: table_130_rows.csv          # 208 行 = 表头 + 207
```

- 块 140（AIDBM_T2）：12/12，含 3 条已删行（id 2/7/11）——**物理层删除行恢复成功**。
- 块 132（AIDBM_T1，密集块）：修复前 **0 行（整块被拒）**，修复后 **195 行**（190 活 + 5 条已删且槽位仍有效）。另外 15 条更早已删的行，槽位已被后续 INSERT 复用，属于"空间已覆写"，物理上不可恢复（预期行为）。
- `aidbm dbv` 对该快照：tailchk / checksum / rdba / soft corrupt 全 0。

### 3.3 Oracle 路径结论

| 场景 | 命令 | 结果 |
|---|---|---|
| 在线误删（UNDO 未过期） | `recover-any oracle://...` | ✅ 3/3、5/5，产出 undo SQL |
| 在线误删（表新建/重建） | 同上 | ✅ 钳位后正常工作，不再 ORA-01466 崩溃 |
| 离线物理（数据文件） | `unload block ... DELETED=1` | ✅ 207 行，含删除行 |
| 无 sqlplus 环境 | 同上 | ✅ 自动回落物理路径，报错信息明确（fixora1 附带修正） |

---

## 4. MySQL 8 端到端（139，回归）

```bash
aidbm recover-any 'mysql://root:123123@127.0.0.1:33060/aidbm_flash' \
  --scenario delete --minutes 1 --table t_undo --outdir /tmp/rany_out
```

```
path: /tmp/rany_out/undo.sql
rows: 14   binlog: mysql-bin.000027   events: 14
```

- `undo.sql`：INSERT 14 条，DELETE 0 条；id 列表 `26 39 52 65 78 91 104 117 130 143 156 169 182 195`，与 DELETE 完全一致。
- 副本回放 `t_rec`：200 行，14 条删除行全部回来，dup=0；线上真实表保持 186 行未被改动。
- 结论：delete-only 语义稳定（不再出现早期"501 条误删活数据"的回归）。

## 5. 达梦 8 端到端（137，回归）

```bash
aidbm dmscan /root/dm_t1_final.dbf
aidbm dmrecover /root/dm_t1_final.dbf --cols "id:int4,name:varchar(50),amt:dec(10,2),note:varchar(200)" \
  --table aidbm_t1 --format sql --out /tmp/z2.sql
```

- dmscan：`page size 8192 (16384 pages)`，混合快照 511 行 / 15 删。
- dmrecover：`rows=198 deleted=17 bad=0`，输出 `/tmp/z2.sql`、`/tmp/z2.csv`（`--out` 不再重复后缀）。
- 干净态门禁（前序）：t1 200 行 / 14 删、NULL 10/10、宽行 2 字节前缀解码正确、`dmscan` 2.7 s、`dmrecover` 2.2 s。
- 已知小瑕疵：`39.00` 输出为 `39`（数值语义无损，格式待 polish）。

## 6. 金仓 V9（137，结论固化）

`initdb.conf` 带 `--encrypt-algorithm=sm4 --dbmode=mysql --block-size=8` → 整库 SM4 TDE，页内容为密文。物理层恢复不可行（R-NEW2/R-NEW3），建议 `pgrec` 增加 KES 加密检测并在入口直接提示。

---

## 7. 缺陷台账（本轮）

| # | 严重度 | 引擎 | 现象 | 状态 |
|---|---|---|---|---|
| 1 | 阻塞 | Oracle | 11g `SET MARKUP CSV` 不支持 → 闪回全路径不可用 | ✅ fixora1 |
| 2 | 阻塞 | Oracle | oratab 发现 sqlplus 但缺 ORACLE_HOME → SP2-0667 | ✅ fixora2 |
| 3 | 高 | Oracle | ORA-01466 让新建表闪回全灭 | ✅ fixora3/4 |
| 4 | 阻塞 | Oracle | 密集块一票否决 → 190 活行全丢 | ✅ fixrow1 |
| 5 | 中 | 全引擎 | `--out` 重复后缀 | ✅ fixdm5 |
| 6 | 中 | DM | 全 NULL 行链断 | ✅ fixdm3 |
| 7 | 中 | DM | ≥128B 变长值截断 | ✅ fixdm3 |
| 8 | 低 | Oracle | 物理兜底报错写成 "db offline"，误导 | ✅ fixora1（消息修正） |
| 9 | 低 | DM | 数值格式化 39.00 → 39 | 待 polish |

## 8. 产物与复现

| 产物 | 路径（133） | 说明 |
|---|---|---|
| 单文件程序 | `/opt/ORE-master/oracle_block_fix/dist/aidbm` | md5 `143813ad…`，已部署 133/137/139 |
| Oracle 在线 undo | `/tmp/ora_cli10/undo_insert.sql`、`undo_rows.csv` | 3 条 INSERT |
| Oracle 离线 CSV | `/tmp/table_130_rows.csv` | 207 行（含删除行） |
| MySQL undo | 139 `/tmp/rany_out/undo.sql` | 14 条 INSERT |
| DM undo | 137 `/tmp/z2.sql`、`/tmp/z2.csv` | 198 行 / 17 删 |

复现要点：
1. Oracle 侧需 `sqlplus` 可用（源码或 `ORACLE_HOME`，工具会从 `/etc/oratab` 自动发现）；
2. 闪回窗口受 `undo_retention` 约束，表在窗口内被重建时会按建表时间钳位；
3. 物理块恢复的已删行能否取回，取决于槽位是否已被后续写入复用。

## 9. 未闭环 / 下一版

1. **129 Oracle 19c 主机失联**：物理 bracket（`scantab` 自动列变、block1 清零 dbv 告警）待主机恢复后补测。
2. 金仓路线图：R2 catalog 解析 + R3 SM4-TDE 识别提示。
3. MongoDB 通道（133 `/opt/mongodb`）产品化。
4. DM 数值格式化 polish；DM 大表（宽行/大量删除）压测续项。
5. 在线 Oracle 目前依赖本机 sqlplus；下一版可评估 python-oracledb 直连（去掉外部依赖）。
