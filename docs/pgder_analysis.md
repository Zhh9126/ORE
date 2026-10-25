# pgder.exe 静态解码报告

样本：`192.168.220.133:/opt/数据库数据救援工具pgder.exe`（25,930,240 字节，
PE32+ x86-64 Windows GUI，静态链接 Qt，导入表被保护壳加密）。

## 结论（如实）

- 该程序是**原生 C++/Qt 应用**，不是 Python/PyInstaller 打包（无 MEI cookie、无
  python DLL、无 PYZ 归档），因此不存在"解包取 .pyc 反编译"的捷径。
- 完整源码级还原需要原生逆向（Ghidra/IDA 逐函数），本轮做的是**静态字符串/元对象
  解码**，已恢复出完整的**功能架构与引擎实现要点**（见下）。
- 应用内嵌全部 PG/金仓 WAL 挖掘的格式串与 DDL 跟踪逻辑，可直接作为我们 pgrec
  模块的设计对照。

## 应用架构（来自 Qt 元对象字符串）

- 产品名：`pgder`（开发路径 C:/Users/zhangxllz/Desktop/LinShiFile/pgder-GUI）
- 核心类：`PgLogDiagnosisCore`、`SshClient`、`SshSftpLoginCore`、`PortScanCore`、
  `TerminalEdit`、`ControllerWidget`、`CT_TabWidget`
- 信号：`analysisProgress(current,total,fileName)`、`analysisFinished(fileCount,entryCount)`、
  `errorOccurred(errorMsg)`、`shellOutput`、`sftpProgress(transferred,total,description)`
- 功能树（每库一套）：`{pg,kes,gaussdb,opengauss}-database-connection`、
  `-local-datamining`、`-remote-datamining`、`-local-walmining`、`-remote-walmining`，
  另有 `pg-log-diagnosis`、`pg-standalone-inspection`、`linux-ssh`/`linux-vnc` 终端
- 支持库：PostgreSQL / KingBase ES / Oracle / MySQL / SQLServer（连接与数据挖掘）

## WAL 挖掘参数页（与我们的 pgwal 对应）

WalDir、StartWal、StartLsn、EndLsn、TableOid、PgVersion（**PG15/PG16/PG17** 档）、
Columns、TableStruct；动作：Info / BeginMining / Export / Clear / **DecoderUpload**（远端模式）。

## WAL 解析引擎实现要点（来自格式串表，0x1673C00-0x1674600）

1. **完整 rmgr 名称表**：XLOG SMGR XACT DATABASE CLOG MULTIXACT TABLESPACE STANDBY
   RELMAP HEAP HEAP2 HASH BTREE GIST GIN SPGIST SEQ COMMIT_TS BRIN GENERIC
   REPLORIGIN LOGICALMSG
2. **DDL 自动登记**（无需外部字典！）：`[DDL] auto-register %s.%s (reloid=%u rfn=%u
   natts=%d) @ LSN %llX`、rename 跟踪 `[DDL] rename oid %u -> %s`、
   `-- LSN %X/%X SMGR_CREATE (xid=%u)`（新关系文件跟踪）、
   DDL 覆盖 CREATE/DROP TABLE/INDEX/VIEW/SEQUENCE、ALTER ADD/DROP COLUMN、CREATE/DROP TYPE
3. **TOAST 装配**：`TOAST chunk (toastrelid=%u)`、`##TOAST:chunk=(%u,%u)`、
   `##TOAST_LZ4:(%u,%u)`、`##TOAST_DECOMPRESS_FAIL:(%u,%u)`、`##TOAST_EMPTY`、
   `/* compressed */`、`/* compressed:bad_rawsize */`、`TOAST_PTR` —— 支持 pglz+LZ4，
   失败处打标记不中断
4. **值 SQL 化**：`'%04d-%02d-%02d'::date`、`::timestamptz`、`'%02d:%02d:%02d.%06ld'::time`、
   `'%d mon %d day %lld.%06ld sec'::interval`、`::uuid`、`'%s'::numeric`、`'NaN'::numeric`、
   Infinity；`\x%02X` hex 转义
5. **SQL 生成与溯源**：`INSERT INTO "%s" (...) VALUES (...)`、
   `/* LSN %llX, blk=%u off=%d */`（每行出处）、`ctid = '(%u,%d)'`、
   `UPDATE ... SET ... /* unknown new values */`、`/* no columns changed */`、
   `DELETE FROM "%u" WHERE ctid = '(%u,%d)';`、
   **未知元组兜底** `INSERT INTO "%u" VALUES (decode('...','hex'));`
6. **记录级调试行**：`LSN %X/%X: rmid=%u info=0x%02X op=0x%02X xid=%u rel=%u
   nblocks=%d blkdata=%d/%u img=%d/%u main=%u`
7. **类型系统**：内嵌 PG 全类型名表（datname/relname/attname + 全部 pg 类型）；
   金仓专属类型 `varcharbyte/bpcharbyte/nclob/clob/tinyint/single_char/blob`
8. **原生线协议**：SCRAM-SHA-256（Client Key/Server Key）、`server_version`、
   `server_encoding` —— database-connection 功能直连 PG/KES 协议

## 对我们 pgrec 的启示（待落实）

1. WAL 挖掘无需外部字典：从 WAL 内的 DDL 记录自动登记表结构（含 rename 跟踪）
2. TOAST 装配失败打标记继续，不整行放弃
3. 无法解码的元组输出 `decode('hex')` 兜底 + LSN/blk/off 溯源注释
4. ctid WHERE 生成用于精确 undo

## 未完成（如实）

- 原生函数级反编译（Ghidra/IDA）未做——需要单独的逆向会话
- 远端 /tmp 自动清理导致大文件分析需在本地进行（已在本地点完成）

## REA 深度反编译轮（2026-10-25，capstone 定向 xref）

本机即 133（样本在 /opt/）。工具链：pefile 段映射 + 定向 rip-rel
`lea/mov` 字节模式扫描（免线性反汇编失步）+ capstone 函数级反汇编
（`dm_forensic/pgder_re.py`、`pgder_xref2.py`）。

新增情报：
- `[DDL] auto-add-col rel=%u attnum=%d '%s' typid=%u len=%d align=%c`
  —— DDL 登记为**属性级**（typid/len/align 全收），佐证其机制 = 从
  WAL 内 pg_class/pg_attribute 元组（含 FPI）自动建目录，与 pg_walex
  `pwe_catalog.c` 同源；
- `onKesLocalWalBeginMining` / `onGaussLocalWalBeginMining` 等信号确认
  每库一套独立 WAL 挖掘前端；
- KES 类型名表实证：`varcharbyte`（0x141675798）等。

### 能力落地（pgrec 吸收，397→402 测试全绿）

1. **`pgrec/walcat.py`：WAL 目录自动登记**（零外部字典）——收割
   pg_class(1259)/pg_attribute(1249)/pg_type(1247) 的 HEAP 记录块数据、
   HEAP2 multi_insert 与 FPI 页像，元组 deform 支持 lead 16/18/12；
   `aidbm pgwal --format sql` 无需 --pgdata/--cols 即可零配置挖掘
   （auto-catalog 模式，CREATE TABLE 在窗口内即可注册）。
2. **布局版本门控**：pg_attribute 的 attstattarget/attcompression 列位
   跨版本漂移（PG16 实测 attlen@4/attnum@5/atttypmod@7/attalign@10/
   attisdropped@18），多布局候选 + 逐记录验证（attnum/attlen/attalign/
   attname 合法性）择优，未知版本优雅降级。
3. **对齐坐标修正**：目录元组 deform 的 att_align 必须在**元组坐标**
   （chunk 偏移 + lead）上计算——此前在 chunk 坐标上对齐导致
   relnamespace 之后全部错位。
4. **KES 类型通路**：pg_type 行同窗收割（oid@1 typname@2），KES 专属
   类型（varcharbyte/clob/tinyint 等）经 typid→typname 解析。

### 遗留（如实）

- HEAP2 multi_insert 块数据的**元组间 4 字节间隔规则未破解**
  （实测 tuple0 len=117 结束于 data[119]，下一个 len 出现在 data[123]，
  非简单 MAXALIGN）——同表多属性行只解出首个属性，其余属性待专场；
  单属性场景（含全部 DML redo）已端到端可用；
- pgder 的 TOAST 装配（LZ4 分支）与 ctid 精确 undo 未移植（已有
  decode-hex 兜底与 LSN/blk 溯源注释，见 redo 写出器）。
