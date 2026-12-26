# mysql.myscan 参数与输出参考

## 能力说明

.ibd 离线扫描（DICT=1 从内嵌 SDI 读列，免手写 COLS；无 SDI/无 COLS 时 RAW=1 输出原始记录字节取证，不推断类型）

| 属性 | 值 |
|------|----|
| 引擎 | mysql |
| 离线可用 | 是 |
| 需要日志 | 否 |

## 命令

```bash
aidbm myscan <t.ibd> [DICT=1 | COLS=... | RAW=1] [ALL=1]
```

## 参数全表

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `file` | string | 是 | 目标文件 / 数据目录 / 连接串（取证副本优先） |
| `dict` | boolean | 否 | 从内嵌 SDI 读列定义（免手写 cols） |
| `cols` | string | 否 | 手写列定义，如 id:int4,name:varchar |
| `raw` | boolean | 否 | 无 SDI/无 cols 时输出原始记录字节取证 |
| `all` | boolean | 否 | 扫描全部页 |
| `out` | string | 否 | 输出 CSV 路径 |
| `pk` | integer | 否 | 主键列序号（默认 1） |
| `pagesize` | integer | 否 | 页大小（0=按 SDI/默认 16384） |
| `limit` | integer | 否 | 最多输出行数 |
| `uniq` | boolean | 否 | 按主键去重 |
| `args` | object | 否 | 未固化参数以 KEY=VALUE 放入（键名不区分大小写） |

## 输出

```
CSV: id,cols...,_page,_deleted（RAW=1: _page,_origin,_heap_no,_deleted,_format,_length,_text,_hex）
```

## 入口对照

| 入口 | 位置 |
|------|------|
| CLI | `aidbm myscan` |
| Web | `POST /api/mysql/scan` |
| MCP | `aidbm_mysql_scan` |
| 双入口 ID | `mysql.myscan` |
| 写类 | 否 |

## 自检

```bash
aidbm mcp --list-tools | grep aidbm_mysql_scan
aidbm admin parity
```
