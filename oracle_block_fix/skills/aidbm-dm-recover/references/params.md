# dm.recover 参数与输出参考

## 能力说明

行级恢复（int/varchar/DEC=Oracle NUMBER，删除行 trx roll 判定，--charset 按库编码）；无手写 COLS 时用 DICT=SYSTEM.DBF+TABLE= 离线字典联表，或 AUTO=1 按段自动归属表并输出置信度

| 属性 | 值 |
|------|----|
| 引擎 | dm |
| 离线可用 | 是 |
| 需要日志 | 否 |

## 命令

```bash
aidbm dmrecover <MAIN.DBF> [COLS=... | DICT=<SYSTEM.DBF> TABLE=<TAB> | DICT=<SYSTEM.DBF> AUTO=1] [LAYOUT=real|dmdul] [CHARSET=gbk]（默认 gbk，real 与 dmdul 两条解码路径共用同一 charset）
```

## 参数全表

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `file` | string | 是 | 目标文件 / 数据目录 / 连接串（取证副本优先） |
| `cols` | string | 否 | 手写列定义 |
| `dict_file` | string | 否 | 离线 SYSTEM.DBF 字典路径 |
| `table` | string | 否 | 字典中的表名 |
| `auto` | boolean | 否 | 按段自动归属表并输出置信度 |
| `layout` | string | 否 | 解码布局 |
| `charset` | string | 否 | 库编码（默认 gbk） |
| `out` | string | 否 | 输出目录 |
| `format` | string | 否 | 输出格式 |
| `args` | object | 否 | 未固化参数以 KEY=VALUE 放入（键名不区分大小写） |

## 输出

```
CSV 按 seg 分文件（AUTO=1 按字典表名分文件 + 置信度）
```

## 入口对照

| 入口 | 位置 |
|------|------|
| CLI | `aidbm dmrecover` |
| Web | `POST /api/dm/recover` |
| MCP | `aidbm_dm_recover` |
| 双入口 ID | `dm.dmrecover` |
| 写类 | 否 |

## 自检

```bash
aidbm mcp --list-tools | grep aidbm_dm_recover
aidbm admin parity
```
