# platform.recoveries 参数与输出参考

## 能力说明

恢复结果详细台账：CLI / Web / 后台任务每次成功恢复自动写 <run_dir>/manifest.json + manifest.txt 与 ledger.jsonl，逐笔登记源文件(path/size/mtime/head_md5)、每个输出文件(path/size/行数/md5)、引擎/动作/入口/库表/恢复行数/参数(敏感项打码)/耗时/任务ID/稳定记录ID；成功响应回带 recovery_id 与 manifest 路径，支持按引擎/动作/状态检索与单笔完整明细；aidbm recoveries --backfill 可把台账建立前的历史运行目录回溯补录(status=legacy / origin=backfill，只登记仍存在文件的大小/行数/md5，不编造源文件/参数/行数)

| 属性 | 值 |
|------|----|
| 引擎 | platform |
| 离线可用 | 是 |
| 需要日志 | 否 |

## 命令

```bash
aidbm recoveries [--engine oracle] [--action unload] [--status success] [--limit 100] [--format json] | aidbm recoveries --id <ID> | aidbm recoveries --backfill | POST /api/recoveries [ID= | ENGINE= | ACTION= | STATUS= | SUMMARY=1]
```

## 参数全表

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `id` | string | 否 | 单笔恢复记录的稳定 ID |
| `engine` | string | 否 | 按引擎过滤 |
| `action` | string | 否 | 按动作过滤 |
| `status` | string | 否 | 按状态过滤 |
| `limit` | integer | 否 | 返回条数上限（默认 100） |
| `format` | string | 否 | 输出格式 |
| `backfill` | boolean | 否 | 回溯补录台账建立前的历史运行目录 |
| `args` | object | 否 | 未固化参数以 KEY=VALUE 放入（键名不区分大小写） |

## 输出

```
台账表(时间/id/状态/引擎/动作/行数/输出路径) + manifest.json / manifest.txt / ledger.jsonl
```

## 入口对照

| 入口 | 位置 |
|------|------|
| CLI | `aidbm recoveries` |
| Web | `POST /api/recoveries` |
| MCP | `aidbm_platform_recoveries` |
| 双入口 ID | `platform.recoveries` |
| 写类 | 否 |

## 自检

```bash
aidbm mcp --list-tools | grep aidbm_platform_recoveries
aidbm admin parity
```
