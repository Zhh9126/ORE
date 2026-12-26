# pg.pgtables 参数与输出参考

## 能力说明

离线目录自举（借鉴 pgder）：库列表+OID → 表列表+OID/filenode → 列名/类型/NOT NULL，免手写 COLS

| 属性 | 值 |
|------|----|
| 引擎 | pg |
| 离线可用 | 是 |
| 需要日志 | 否 |

## 命令

```bash
aidbm pgtables --pgdata <数据目录> [--db 库名|oid]
```

## 参数全表

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `file` | string | 是 | 目标文件 / 数据目录 / 连接串（取证副本优先） |
| `pgdata` | string | 否 | PostgreSQL/金仓 数据目录 |
| `db` | string | 否 | 库名或 OID |
| `args` | object | 否 | 未固化参数以 KEY=VALUE 放入（键名不区分大小写） |

## 输出

```
databases(oid,name) + tables(oid,schema.name,filenode,kind,cols) + 每列 sql_type
```

## 入口对照

| 入口 | 位置 |
|------|------|
| CLI | `aidbm pgtables` |
| Web | `POST /api/pg/tables` |
| MCP | `aidbm_pg_tables` |
| 双入口 ID | `pg.pgtables` |
| 写类 | 否 |

## 自检

```bash
aidbm mcp --list-tools | grep aidbm_pg_tables
aidbm admin parity
```
