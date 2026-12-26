# oracle.ctlparse 参数与输出参考

## 能力说明

控制文件离线解析：DBID/库名/数据文件/日志组/临时文件/表空间清单；DIR= 与磁盘实存文件对照出 MISSING/EXTRA；info <目录> 按文件头批量盘点业务 .dbf

| 属性 | 值 |
|------|----|
| 引擎 | oracle |
| 离线可用 | 是 |
| 需要日志 | 否 |

## 命令

```bash
aidbm ctl parse <control01.ctl> [DIR=<镜像目录>] | aidbm info <镜像目录>
```

## 参数全表

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `file` | string | 是 | 目标文件 / 数据目录 / 连接串（取证副本优先） |
| `dir` | string | 否 | 镜像目录，用于与磁盘实存文件对照 MISSING/EXTRA |
| `args` | object | 否 | 未固化参数以 KEY=VALUE 放入（键名不区分大小写） |

## 输出

```
dbid/dbname + #file 路径清单 + ts# 表空间清单 + 缺失/多余对照
```

## 入口对照

| 入口 | 位置 |
|------|------|
| CLI | `aidbm ctl parse` |
| Web | `POST /api/ctl` |
| MCP | `aidbm_oracle_ctl_parse` |
| 双入口 ID | `oracle.ctl.parse` |
| 写类 | 否 |

## 自检

```bash
aidbm mcp --list-tools | grep aidbm_oracle_ctl_parse
aidbm admin parity
```
