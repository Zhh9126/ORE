# oracle.unload 参数与输出参考

## 能力说明

数据文件级表卸载（字典/OBJ 定位，含删除行跳过；SYSTEM= 分离字典源、SCN=min-max 块头区间过滤；ALL=1 无字典全块扫描并标注 _OBJD；DDL= 解析 CREATE TABLE 还原列名+类型、COLS= 手写列名、TYPES= 手写类型码、CHARSET= 强制数据库字符集、NCHARSET= 单独指定 NCHAR/NVARCHAR2 国家字符集（未指定时显式告警而非静默乱码）、BLOBMAX= 截断 BLOB、SEGMENTS=1 按 dataobj# 分段登记与样本、列数不一致告警）；workflow 的 INFER=1 在连 DDL 都没有时按原始列字节推断 NUMBER/DATE/TIMESTAMP/VARCHAR2/RAW 布局并给置信度，MATCH=1 用类型形状增强段归属建议，PREVIEW=1/FORMAT=json|txt 做纯预览与证据导出；133 真机 11g 字节校准后 DDL= 可精确解 BINARY_FLOAT/BINARY_DOUBLE/INTERVAL 与真实 in-row LOB locator（AL16UTF16 为大端），并支持 out-of-row BASICFILE CLOB/BLOB 重组（20 字节 locator + LOB 索引取长度 + 0x28 数据片交叉校验；仅限单数据文件 11.2.0.4 BASICFILE 且索引完整，SECUREFILE/跨文件/坏索引仍回退 hex）

| 属性 | 值 |
|------|----|
| 引擎 | oracle |
| 离线可用 | 是 |
| 需要日志 | 否 |

## 命令

```bash
aidbm unload table <file.dbf> [NAME=<TAB> [SYSTEM=system01.dbf] | OBJ=<id> | ALL=1] [DDL=t.sql | COLS=... | TYPES=...] [CHARSET=ZHS16GBK] [NCHARSET=AL16UTF16] [BLOBMAX=n] [SEGMENTS=1] [SCN=min-max] | aidbm workflow FILE=<file> OBJ=<id> [DDL=t.sql] [INFER=1] [PREVIEW=1] [PREVIEWLIMIT=n] [MATCH=1] [FORMAT=json|txt]
```

## 参数全表

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `file` | string | 是 | 目标文件 / 数据目录 / 连接串（取证副本优先） |
| `obj` | string | 否 | dataobj# / OBJECT_ID，按段精确定位（优先） |
| `name` | string | 否 | 表名，需配合 system 提供离线字典 |
| `system` | string | 否 | SYSTEM 表空间数据文件路径（离线字典源） |
| `all` | boolean | 否 | 无字典全块扫描，输出标注 _OBJD |
| `ddl` | string | 否 | CREATE TABLE DDL 文件路径，还原列名与类型 |
| `cols` | string | 否 | 手写列名，逗号分隔 |
| `types` | string | 否 | 手写类型码，逗号分隔 |
| `charset` | string | 否 | 强制数据库字符集，如 ZHS16GBK / AL32UTF8 |
| `ncharset` | string | 否 | NCHAR/NVARCHAR2 国家字符集，如 AL16UTF16 |
| `blobmax` | integer | 否 | BLOB 截断长度（字节） |
| `segments` | boolean | 否 | 按 dataobj# 分段登记 segments.csv/samples.csv |
| `scn` | string | 否 | 块头 SCN 区间过滤，形如 min-max |
| `deleted` | boolean | 否 | 包含已删除行（默认 true） |
| `output` | string | 否 | 输出目录或文件 |
| `format` | string | 否 | 证据导出格式 |
| `preview` | boolean | 否 | 只预览不写盘（默认最多 20 行） |
| `previewlimit` | integer | 否 | 预览行数上限 |
| `infer` | boolean | 否 | 无 DDL 时按原始列字节推断布局并给置信度 |
| `match` | boolean | 否 | 按列数/类型形状建议段归属（启发式，不证明归属） |
| `args` | object | 否 | 未固化参数以 KEY=VALUE 放入（键名不区分大小写） |

## 输出

```
CSV: ROWID,cols... [,_OBJD] + .segments.csv/.samples.csv（SEGMENTS=1）
```

## 入口对照

| 入口 | 位置 |
|------|------|
| CLI | `aidbm unload table` |
| Web | `POST /api/unload` |
| MCP | `aidbm_oracle_unload_table` |
| 双入口 ID | `oracle.unload.table` |
| 写类 | 否 |

## 自检

```bash
aidbm mcp --list-tools | grep aidbm_oracle_unload_table
aidbm admin parity
```
