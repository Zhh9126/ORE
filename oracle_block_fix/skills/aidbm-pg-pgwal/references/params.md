# pg.pgwal 参数与输出参考

## 能力说明

WAL 行级挖掘（INSERT/DELETE 事件，TRUNCATE 按旧 relfilenode，DROP 全段扫描）

| 属性 | 值 |
|------|----|
| 引擎 | pg |
| 离线可用 | 是 |
| 需要日志 | 是 |

## 命令

```bash
aidbm pgwal <sys_wal段> --cols '...' [--rnode spc,db,rel]
```

## 参数全表

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `file` | string | 是 | 目标文件 / 数据目录 / 连接串（取证副本优先） |
| `cols` | string | 否 | 手写列定义 |
| `rnode` | string | 否 | relfilenode 三元组 spc,db,rel |
| `table` | string | 否 | 目录模式：schema.table 过滤 |
| `out` | string | 否 | 输出文件 |
| `pgdata` | string | 否 | 数据目录（目录模式） |
| `db` | string | 否 | 库名或 OID（目录模式） |
| `start_lsn` | string | 否 | 起始 LSN |
| `end_lsn` | string | 否 | 结束 LSN |
| `xid` | string | 否 | 只取指定事务 |
| `format` | string | 否 | 输出格式 |
| `args` | object | 否 | 未固化参数以 KEY=VALUE 放入（键名不区分大小写） |

## 输出

```
CSV: id,cols...,_page,_state(INSERT/DELETE/xid)
```

## 入口对照

| 入口 | 位置 |
|------|------|
| CLI | `aidbm pgwal` |
| Web | `POST /api/pg/wal` |
| MCP | `aidbm_pg_wal` |
| 双入口 ID | `pg.pgwal` |
| 写类 | 否 |

## 自检

```bash
aidbm mcp --list-tools | grep aidbm_pg_wal
aidbm admin parity
```
