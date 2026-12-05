# dm.scan 参数与输出参考

## 能力说明

MAIN.DBF 页扫描（页大小自适应、行区双序 walk）；SYSTEM.DBF 离线字典表目录用 dmtables 浏览

| 属性 | 值 |
|------|----|
| 引擎 | dm |
| 离线可用 | 是 |
| 需要日志 | 否 |

## 命令

```bash
aidbm dmscan <MAIN.DBF> | aidbm dmtables <SYSTEM.DBF>
```

## 参数全表

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `file` | string | 是 | 目标文件 / 数据目录 / 连接串（取证副本优先） |
| `args` | object | 否 | 未固化参数以 KEY=VALUE 放入（键名不区分大小写） |

## 输出

```
rows/live/deleted 统计；字典表名/列名/置信度清单
```

## 入口对照

| 入口 | 位置 |
|------|------|
| CLI | `aidbm dmscan` |
| Web | `POST /api/dm/scan` |
| MCP | `aidbm_dm_scan` |
| 双入口 ID | `dm.dmscan` |
| 写类 | 否 |

## 自检

```bash
aidbm mcp --list-tools | grep aidbm_dm_scan
aidbm admin parity
```
