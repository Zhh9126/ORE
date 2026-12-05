# oracle.dicttables 参数与输出参考

## 能力说明

SYSTEM 字典离线自举：用户表清单（系统 Schema 过滤、BIN$ 回收站标记、tab$ 行数）+ 库字符集

| 属性 | 值 |
|------|----|
| 引擎 | oracle |
| 离线可用 | 是 |
| 需要日志 | 否 |

## 命令

```bash
aidbm dict tables <system01.dbf> [ALL=1] [RECYCLEBIN=1]
```

## 参数全表

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `file` | string | 是 | 目标文件 / 数据目录 / 连接串（取证副本优先） |
| `all` | boolean | 否 | 包含系统 Schema |
| `recyclebin` | boolean | 否 | 标记 BIN$ 回收站对象 |
| `args` | object | 否 | 未固化参数以 KEY=VALUE 放入（键名不区分大小写） |

## 输出

```
charset + owner.name obj#/dataobj#/rows/ts/file 清单
```

## 入口对照

| 入口 | 位置 |
|------|------|
| CLI | `aidbm dict tables` |
| Web | `POST /api/dict` |
| MCP | `aidbm_oracle_dict_tables` |
| 双入口 ID | `oracle.dict.tables` |
| 写类 | 否 |

## 自检

```bash
aidbm mcp --list-tools | grep aidbm_oracle_dict_tables
aidbm admin parity
```
