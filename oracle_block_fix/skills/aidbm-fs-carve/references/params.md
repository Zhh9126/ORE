# fs.carve 参数与输出参考

## 能力说明

内容雕刻（30 种签名，FS 无关）

| 属性 | 值 |
|------|----|
| 引擎 | fs |
| 离线可用 | 是 |
| 需要日志 | 否 |

## 命令

```bash
aidbm linux-recover carve <img> OUT=<dir>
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
carve_*.ext 文件
```

## 入口对照

| 入口 | 位置 |
|------|------|
| CLI | `aidbm linux-recover carve` |
| Web | `POST /api/linux/carve` |
| MCP | `aidbm_fs_carve` |
| 双入口 ID | `fs.carve` |
| 写类 | 否 |

## 自检

```bash
aidbm mcp --list-tools | grep aidbm_fs_carve
aidbm admin parity
```
