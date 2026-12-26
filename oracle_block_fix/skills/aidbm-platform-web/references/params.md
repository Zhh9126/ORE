# platform.web 参数与输出参考

## 能力说明

Web 界面（同一内核，激活/能力矩阵/各引擎页面）

| 属性 | 值 |
|------|----|
| 引擎 | platform |
| 离线可用 | 否 |
| 需要日志 | 否 |

## 命令

```bash
aidbm web  (0.0.0.0:8080)
```

## 参数全表

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `args` | object | 否 | 未固化参数以 KEY=VALUE 放入（键名不区分大小写） |

## 输出

```
HTTP
```

## 自检

```bash
aidbm mcp --list-tools | grep platform.web
aidbm admin parity
```
