# oracle.online 参数与输出参考

## 能力说明

在线闪回（Flashback Versions Query，误删行找回 + undo SQL）

| 属性 | 值 |
|------|----|
| 引擎 | oracle |
| 离线可用 | 否 |
| 需要日志 | 否 |

## 命令

```bash
aidbm recover-any oracle://user:pwd@host:1521/svc --scenario delete --table t
```

## 参数全表

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `file` | string | 是 | 目标文件 / 数据目录 / 连接串（取证副本优先） |
| `scenario` | string | 否 | 故障场景 |
| `outdir` | string | 否 | 输出目录（默认 recovered） |
| `probe_only` | boolean | 否 | 只探测路径规划，不执行恢复 |
| `args` | object | 否 | 未固化参数以 KEY=VALUE 放入（键名不区分大小写） |
| `confirm` | string | 是 | 写类能力必须显式传 "1"，表示已知会改盘 |

## 输出

```
CSV + undo SQL
```

## 入口对照

| 入口 | 位置 |
|------|------|
| CLI | `aidbm recover-any` |
| Web | `POST /api/recover-any` |
| MCP | `aidbm_recovery_any` |
| 双入口 ID | `recovery.any` |
| 写类 | 是（需 confirm） |

## 自检

```bash
aidbm mcp --list-tools | grep aidbm_recovery_any
aidbm admin parity
```
