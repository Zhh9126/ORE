# platform.skills 参数与输出参考

## 能力说明

Skills 出口：按 core.capabilities 的标准化能力逐个生成 SKILL.md 技能包（触发词/前置条件/参数表/输出契约/降级语义/安全边界），配套 scripts/aidbm_call.py 统一执行器（优先走 MCP 工具，回退 CLI），可直接打包为 WorkBuddy 技能市场资产

| 属性 | 值 |
|------|----|
| 引擎 | platform |
| 离线可用 | 是 |
| 需要日志 | 否 |

## 命令

```bash
python tools/gen_skills.py [--check]  → skills/<aidbm-*>/SKILL.md
```

## 参数全表

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `args` | object | 否 | 未固化参数以 KEY=VALUE 放入（键名不区分大小写） |

## 输出

```
每个技能目录：SKILL.md + scripts/aidbm_call.py + references/params.md
```

## 自检

```bash
aidbm mcp --list-tools | grep platform.skills
aidbm admin parity
```
