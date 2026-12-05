# platform.mcp 参数与输出参考

## 能力说明

MCP 服务出口：core.dual 注册的每个能力各对应一个 MCP 工具（aidbm_<id>），由同一 invoke() 执行，参数契约来自 mcp.spec（照 CLI KEY=VALUE 白名单固化，未固化参数走 args）。stdio 供桌面客户端，HTTP 供托管连接器（streamable POST + 旧版 SSE，可选 Bearer 鉴权）；另有 aidbm_capabilities / aidbm_tool_schema / aidbm_parity 三个元工具用于自描述与三端一致性自检

| 属性 | 值 |
|------|----|
| 引擎 | platform |
| 离线可用 | 是 |
| 需要日志 | 否 |

## 命令

```bash
aidbm mcp [--transport stdio|http] [--host 127.0.0.1] [--port 8765] [--path /mcp] [--token T] | aidbm mcp --list-tools | aidbm mcp --selftest
```

## 参数全表

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `args` | object | 否 | 未固化参数以 KEY=VALUE 放入（键名不区分大小写） |

## 输出

```
JSON-RPC 2.0（initialize / tools/list / tools/call）；工具结果 content[].text + structuredContent{code,output,cli,web}
```

## 自检

```bash
aidbm mcp --list-tools | grep platform.mcp
aidbm admin parity
```
