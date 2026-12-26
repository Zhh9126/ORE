# oracle.scantab 参数与输出参考

## 能力说明

全文件表扫描（字典损坏时按内容找块）

| 属性 | 值 |
|------|----|
| 引擎 | oracle |
| 离线可用 | 是 |
| 需要日志 | 否 |

## 命令

```bash
aidbm scantab <file.dbf>
```

## 参数全表

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `file` | string | 是 | 目标文件 / 数据目录 / 连接串（取证副本优先） |
| `output` | string | 否 | 输出文件 |
| `args` | object | 否 | 未固化参数以 KEY=VALUE 放入（键名不区分大小写） |

## 输出

```
rows found
```

## 入口对照

| 入口 | 位置 |
|------|------|
| CLI | `aidbm scantab` |
| Web | `POST /api/dual` |
| MCP | `aidbm_oracle_scantab` |
| 双入口 ID | `oracle.scantab` |
| 写类 | 否 |

## 自检

```bash
aidbm mcp --list-tools | grep aidbm_oracle_scantab
aidbm admin parity
```
