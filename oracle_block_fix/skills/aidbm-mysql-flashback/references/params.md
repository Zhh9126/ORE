# mysql.flashback 参数与输出参考

## 能力说明

binlog 闪回（误删/误改行级回滚）

| 属性 | 值 |
|------|----|
| 引擎 | mysql |
| 离线可用 | 否 |
| 需要日志 | 是 |

## 命令

```bash
aidbm myflash --binlog <binlog> --table t
```

## 参数全表

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `file` | string | 是 | 目标文件 / 数据目录 / 连接串（取证副本优先） |
| `table` | string | 否 | 目标表名 |
| `schema` | string | 否 | 库名 |
| `cols` | string | 否 | 手写列定义 |
| `out` | string | 否 | undo SQL 输出文件 |
| `pos` | integer | 否 | 起始 binlog 位点 |
| `end` | integer | 否 | 结束位点 |
| `mode` | string | 否 | 闪回模式 |
| `charset` | string | 否 | 字符集覆盖 |
| `args` | object | 否 | 未固化参数以 KEY=VALUE 放入（键名不区分大小写） |

## 输出

```
undo SQL
```

## 入口对照

| 入口 | 位置 |
|------|------|
| CLI | `aidbm myflash` |
| Web | `POST /api/mysql/flash` |
| MCP | `aidbm_mysql_flash` |
| 双入口 ID | `mysql.myflash` |
| 写类 | 否 |

## 自检

```bash
aidbm mcp --list-tools | grep aidbm_mysql_flash
aidbm admin parity
```
