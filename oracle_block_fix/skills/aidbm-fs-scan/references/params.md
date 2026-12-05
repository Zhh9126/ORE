# fs.scan 参数与输出参考

## 能力说明

ext4 + XFS 自动路由（XFS：live 字节精确、freed inode 如实报告）

| 属性 | 值 |
|------|----|
| 引擎 | fs |
| 离线可用 | 是 |
| 需要日志 | 否 |

## 命令

```bash
aidbm linux-recover scan <img> OUT=<dir>
```

## 参数全表

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `file` | string | 是 | 目标文件 / 数据目录 / 连接串（取证副本优先） |
| `out` | string | 否 | 输出目录或文件 |
| `format` | string | 否 | 输出格式 |
| `args` | object | 否 | 未固化参数以 KEY=VALUE 放入（键名不区分大小写） |

## 输出

```
恢复文件 + 报告表
```

## 入口对照

| 入口 | 位置 |
|------|------|
| CLI | `aidbm linux-recover scan` |
| Web | `POST /api/linux/scan` |
| MCP | `aidbm_fs_scan` |
| 双入口 ID | `fs.scan` |
| 写类 | 否 |

## 自检

```bash
aidbm mcp --list-tools | grep aidbm_fs_scan
aidbm admin parity
```
