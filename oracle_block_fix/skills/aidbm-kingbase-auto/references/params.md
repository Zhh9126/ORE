# kingbase.auto 参数与输出参考

## 能力说明

金仓 V9 自动适配（WAL magic 0xD101 / heap rmgr 13，命令同 pg）；KES 专属类型按真机 pg_type oid 归一化，int16(4659, 16B/align d) 经 171 真机堆页校准为 16 字节小端有符号 128 位整数并精确解码，不再回退 hex

| 属性 | 值 |
|------|----|
| 引擎 | kingbase |
| 离线可用 | 是 |
| 需要日志 | 是 |

## 命令

```bash
同 pg.pgwal / pg.pgrecover（自动识别 KES）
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
同 pg
```

## 入口对照

| 入口 | 位置 |
|------|------|
| CLI | `aidbm kbrecover` |
| Web | `POST /api/kb/recover` |
| MCP | `aidbm_kb_recover` |
| 双入口 ID | `kb.recover` |
| 写类 | 否 |

## 自检

```bash
aidbm mcp --list-tools | grep aidbm_kb_recover
aidbm admin parity
```
