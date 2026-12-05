# platform.dual 参数与输出参考

## 能力说明

同一能力 Web + CLI 双入口：core.dual 注册表登记 CLI 命令 / Web 端点 / 同一个 handlers 函数，两侧共用 invoke；Web 管理类能力由 admin 命令镜像；FORMAT=json|txt 证据导出、PREVIEW=1 不写盘、MATCH=1 按列数建议表名。能力对照表 / 一致性自检 / 通用命令台属于内部自检，仅保留 /api/dual* 与 aidbm dual|admin parity 底层入口，不在工作台导航暴露；业务侧的目录盘点 / 统一恢复调度 / 无字典直挖归入「恢复调度」分组

| 属性 | 值 |
|------|----|
| 引擎 | platform |
| 离线可用 | 是 |
| 需要日志 | 否 |

## 命令

```bash
aidbm dual list | aidbm dual <id> FILE=... KEY=VALUE | aidbm admin audit|license|instances|jobs|parity | aidbm workflow FILE=... [PREVIEW=1] [MATCH=1] [FORMAT=json]
```

## 参数全表

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `args` | object | 否 | 未固化参数以 KEY=VALUE 放入（键名不区分大小写） |

## 输出

```
CLI stdout / Web JSON 封装 (同一 handler 输出)
```

## 自检

```bash
aidbm mcp --list-tools | grep platform.dual
aidbm admin parity
```
