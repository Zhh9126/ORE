# fs.lsof 参数与输出参考

## 能力说明

已删但被进程持有的文件（/proc fd 恢复）

| 属性 | 值 |
|------|----|
| 引擎 | fs |
| 离线可用 | 否 |
| 需要日志 | 否 |

## 命令

```bash
aidbm linux-recover lsof
```

## 参数全表

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `file` | string | 是 | 目标文件 / 数据目录 / 连接串（取证副本优先） |
| `out` | string | 否 | 输出目录或文件 |
| `format` | string | 否 | 输出格式 |
| `args` | object | 否 | 未固化参数以 KEY=VALUE 放入（键名不区分大小写） |
| `confirm` | string | 是 | 写类能力必须显式传 "1"，表示已知会改盘 |

## 输出

```
恢复文件
```

## 入口对照

| 入口 | 位置 |
|------|------|
| CLI | `aidbm linux-recover lsof` |
| Web | `POST /api/linux/lsof` |
| MCP | `aidbm_fs_lsof` |
| 双入口 ID | `fs.lsof` |
| 写类 | 是（需 confirm） |

## 自检

```bash
aidbm mcp --list-tools | grep aidbm_fs_lsof
aidbm admin parity
```
