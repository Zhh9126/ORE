# pg.pgrecover 参数与输出参考

## 能力说明

数据文件离线恢复（页头毁自动页雕刻兜底，删除行/死元组保留）；裸盘/无 catalog/无 COLS 时 pgcarve 省略 --cols 输出原始元组取证（_hex/_text，不推断类型）

| 属性 | 值 |
|------|----|
| 引擎 | pg |
| 离线可用 | 是 |
| 需要日志 | 否 |

## 命令

```bash
aidbm pgrecover <base/oid/rel> --cols 'id:int4,...' [--pgdata D] | aidbm pgcarve <dev/img> [--cols ...]
```

## 参数全表

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `file` | string | 是 | 目标文件 / 数据目录 / 连接串（取证副本优先） |
| `pgdata` | string | 否 | 数据目录（用于目录自举） |
| `db` | string | 否 | 库名或 OID |
| `table` | string | 否 | schema.table（目录模式取列定义） |
| `cols` | string | 否 | 手写列定义 |
| `out` | string | 否 | 输出文件/目录 |
| `format` | string | 否 | 输出格式 |
| `deleted` | boolean | 否 | 包含已删除行（默认包含） |
| `stream` | string | 否 | 流式输出文件（多 GB 表） |
| `args` | object | 否 | 未固化参数以 KEY=VALUE 放入（键名不区分大小写） |

## 输出

```
CSV: id,cols...,_page,_state(live/deleted/carved)（raw: _page,_page_offset,_offset,_state,_natts,_length,_text,_hex）
```

## 入口对照

| 入口 | 位置 |
|------|------|
| CLI | `aidbm pgrecover` |
| Web | `POST /api/pg/recover` |
| MCP | `aidbm_pg_recover` |
| 双入口 ID | `pg.pgrecover` |
| 写类 | 否 |

## 自检

```bash
aidbm mcp --list-tools | grep aidbm_pg_recover
aidbm admin parity
```
