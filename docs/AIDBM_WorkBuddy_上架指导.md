# AIDBM 上架 WorkBuddy 开放平台 · 完整指导

> 适用版本：**AIDBM v2.3.0**（工程目录 `oracle_block_fix`，CLI 入口 `aidbm`）
> 上架形态：**MCP 连接器（Connector）+ 23 个技能（Skill）**
> 文档定位：从"已有能力"到"通过审核"的可执行手册。所有命令均可在本仓库直接运行。
> 平台侧字段与计费规则会迭代，**凡标注「以平台表单为准」的条目，提交前请在开放平台
> 后台逐项核对**，不要以本文档代替后台校验。

---

## 0. 一句话结论

AIDBM 的每一个能力都已经同时具备三条调用路径，且由同一份注册表驱动：

```
core.capabilities.CAPABILITIES   20+2 个标准化能力（CLI 自检 / Web 矩阵 / 回归守卫）
        │
        ├── core.dual.DUAL       95 个能力 × (CLI 命令 + Web 端点 + handler)
        │        │
        │        └── mcp.spec    98 个 MCP 工具（95 能力 + 3 元工具）
        │
        └── tools/gen_skills.py  23 个技能包（22 能力技能 + 1 路由技能）
```

因此"能力更新 → 技能/MCP 自动同步"由生成器保证，不靠人工维护多份清单；
上架前只需跑三条自检（见 §8）。

---

## 1. 交付物全景

| 资产 | 路径 | 说明 |
|------|------|------|
| MCP 服务端 | `oracle_block_fix/mcp/` | 纯标准库实现，stdio + streamable HTTP + 旧版 SSE |
| MCP 工具目录 | `aidbm mcp --list-tools` | 98 个工具的 JSON Schema（提交材料直接用） |
| 连接器配置模板 | `oracle_block_fix/dist/marketplace/mcp.json` | 客户端 `mcpServers` 片段（stdio / http 两版） |
| 连接器上架模板 | `oracle_block_fix/dist/marketplace/connector-meta.json` | 字段模板，**以平台表单为准** |
| 技能包（23） | `oracle_block_fix/skills/` | 每个目录 = 一个可独立提交的技能 |
| 技能打包产物 | `oracle_block_fix/dist/marketplace/skills/*.zip` | 直接上传的 zip |
| 资产清单 | `oracle_block_fix/dist/marketplace/INDEX.md` / `manifest.json` | 能力 ↔ 技能 ↔ MCP 工具对照 |
| 生成器 | `tools/gen_skills.py` | 技能由能力注册表生成，`--check` 用于 CI 防漂移 |
| 打包器 | `tools/pack_assets.py` | 一键产出全部 zip + 模板 + 清单 |

生成与打包：

```bash
cd oracle_block_fix
python tools/gen_skills.py          # 重新生成技能树
python tools/gen_skills.py --check  # 只校验（CI/上架前）
python tools/pack_assets.py         # 产出 dist/marketplace/
```

---

## 2. 先选对上架形态（90% 的返工发生在这里）

| 形态 | 必须文件 | 本质 | 适合什么 | AIDBM 是否需要 |
|------|----------|------|----------|----------------|
| **技能 Skill** | `<name>/SKILL.md` | 教 AI 一套方法（流程 + 脚本 + 参考资料） | 有固定流程、靠模型编排的活 | ✅ 23 个 |
| **连接器 Connector** | `connector-meta.json` + MCP 服务 | 把外部系统/工具接进 Agent | 有服务端、有 API/引擎 | ✅ 1 个（覆盖 98 工具） |
| 专家 Expert | `.codebuddy-plugin/plugin.json` + agents + avatars | 一个有头像有性格的数字员工 | 卖"人的判断力" | ⬜ 后续可选 |
| 专家团 Team | 专家包 + `settings.json` + members | 一支协作团队 | 多角色流水线 | ⬜ 暂不需要 |

**AIDBM 的建议组合**：先提 **连接器**（拿到线上 HTTPS 地址与鉴权），再提 **技能**。
技能正文里的 MCP 调用示例指向连接器的正式地址，审核时"资产之间能互相印证"更容易过。

---

## 3. 上架前置准备

### 3.1 账号与资质

1. 注册并入驻 WorkBuddy 开放平台，完成开发者/企业资质认证。
2. 完善**开发者主页**（发布前必填）：头像、昵称（全平台唯一）、简介、联系方式。
   - 头像：JPG/PNG，体积控制在 100 KB 以内（具体上限以平台表单为准）。
3. 创建业务类型：`连接器` × 1、`技能` × 23。

### 3.2 连接器侧物料

| 物料 | 要求 | AIDBM 对应 |
|------|------|------------|
| 正式域名 | **必须 HTTPS**，证书链完整 | `https://<your-domain>/mcp` |
| 传输协议 | 支持 **SSE 或 streamableHttp**（二选一即可） | 两者都实现 |
| 工具响应 | 单次调用 **30 秒内**返回 | 见 §6.5 超时策略 |
| 服务粒度 | **一个连接器 = 一个 MCP Server** | 一个 `aidbm mcp` 实例 |
| 图标 | 64×64 SVG | `assets/aidbm.svg`（随包提供，需按平台规格导出） |
| 鉴权 | Bearer / 平台 OAuth（按表单勾选） | `--token` Bearer |

> 连接器不能"一个连接器挂多个 MCP Server"，也不能把 CLI 与 MCP 混在同一个连接器里
> （CLI 方案是另一个上架通道，AIDBM 选 MCP 通道）。

### 3.3 网络与部署（参考）

```bash
# 1) 服务端（内网可只监听回环，由 nginx 终止 TLS）
aidbm mcp --transport http --host 127.0.0.1 --port 8765 \
          --path /mcp --token "$AIDBM_MCP_TOKEN"

# 2) systemd 单元（示例）
cat >/etc/systemd/system/aidbm-mcp.service <<'EOF'
[Unit]
Description=AIDBM MCP server
After=network.target
[Service]
Environment=AIDBM_MCP_TOKEN=change-me
ExecStart=/opt/aidbm/dist/aidbm mcp --transport http --port 8765 --path /mcp --token ${AIDBM_MCP_TOKEN}
Restart=always
User=aidbm
[Install]
WantedBy=multi-user.target
EOF
systemctl enable --now aidbm-mcp
```

```nginx
# 3) nginx 终止 TLS + 透传鉴权
location /mcp {
    proxy_pass http://127.0.0.1:8765/mcp;
    proxy_http_version 1.1;
    proxy_set_header Authorization $http_authorization;
    proxy_read_timeout 120s;   # 服务端 30s 工具预算之上留余量
}
location /sse     { proxy_pass http://127.0.0.1:8765/sse; proxy_buffering off; proxy_read_timeout 3600s; }
location /healthz { proxy_pass http://127.0.0.1:8765/healthz; }
```

> 正式提审前必须做一次**外部可达性验证**：从公网访问 `https://<domain>/healthz`
> 应返回 `{"ok":true,...}`，`initialize` 能拿到 `serverInfo.name = "aidbm"`。

---

## 4. 技能包规范（决定能否一次过审）

### 4.1 目录结构

```
aidbm-oracle-unload/
├── SKILL.md                  # 必需：YAML frontmatter + 正文指令
├── scripts/aidbm_call.py     # 可选：统一执行器（AIDBM 每个技能都带）
└── references/params.md      # 可选：参数全表、输出契约、入口对照
```

技能目录名必须与 frontmatter 的 `name` **完全一致**（回归测试已守护这一条）。

### 4.2 frontmatter 字段表（本仓库实际取值）

| 字段 | 必填 | 说明 | AIDBM 取值 |
|------|------|------|-----------|
| `name` | ✅ | 小写+连字符，与目录同名 | `aidbm-oracle-unload` |
| `description` | ✅ | **决定何时触发**，把用户原话/场景写进去 | 中文，含 2 条典型场景 |
| `description_zh` | 建议 | 中文简介（市场展示） | 同 `description` |
| `description_en` | 建议 | 英文简介（海外展示） | 英文一句话 + 引擎名 |
| `version` | ✅ | 语义化版本，**漏填会被直接拒绝** | `2.3.0` |
| `author` | 建议 | 展示用 | `AIDBM` |
| `license` | 建议 | 许可 | `Proprietary` |
| `platforms` | 建议 | 支持平台 | `[linux, macos]` |
| `metadata.hermes.tags` | 建议 | 检索标签 | 引擎 + 场景词 |
| `metadata.hermes.category` | 建议 | 分类 | `database-recovery` |
| `display_name` / `display_name_en` | 建议 | 市场标题 | `AIDBM Oracle 数据文件级表卸载` |
| `visibility` | 建议 | 可见性 | `"public"` |

字段名与必填项以**平台后台校验器**为准；本表与仓库内 23 个真实技能一致，可直接对照。

### 4.3 描述写作规范（最容易被驳回的点）

- **用户视角**：写"用户会怎么说"，不要写内部实现。✅"MySQL 表被 drop，只剩 .ibd 文件"；
  ❌"调用 myscan 模块的 innodb 解析器"。
- **前 60 字放最关键的触发词**（市场列表会截断）。
- **一条技能只解决一件事**：AIDBM 按能力拆分，不做"万能助手"。
- 中英双语对齐：`description` 与 `description_en` 语义一致，不要一边写功能一边写公司介绍。
- 避免出现未验证的承诺（如"100% 恢复""支持所有数据库版本"）——审核会核，且违反 §11 的诚实边界。

### 4.4 YAML 避坑清单（真实高频失败）

| 坑 | 现象 | 正确写法 |
|----|------|----------|
| 冒号后没空格 | 解析失败 | `description: "文本：含冒号"`（整串加引号） |
| 值里有 `:` / `#` 未加引号 | 被截断或注释 | 一律用双引号包裹 |
| `version` 缺失 | 直接拒审 | `version: 2.3.0` |
| 缩进用 Tab | 解析失败 | 只用空格，2 空格缩进 |
| `tags` 写了中文未加引号 | 可解析但展示异常 | 方括号内直接写，必要时整体加引号 |
| `name` 与目录不一致 | 校验不过 | 生成器保证一致 |

### 4.5 正文必须回答的 5 个问题

本仓库 `SKILL.md` 已固化以下结构，提交前逐项核对：

1. **何时使用**：触发场景 + 关键词（中英）。
2. **前置条件**：取证副本、Python 版本、是否需要日志/实例。
3. **怎么调用**：MCP 工具名 + 参数 JSON 示例 + CLI 等价命令 + 内置脚本。
4. **输出契约**：CSV 表头、`_page`/`_state` 取证列、退出码含义。
5. **失败与降级语义 + 安全边界**：捞不到时如实报告，写类必须确认。

### 4.6 技能与 MCP 的关系（提交时的话术）

> 每个技能都对应一个同名 MCP 工具（`skill: aidbm-mysql-myscan` ↔
> `tool: aidbm_mysql_scan`）。技能负责"教怎么做"，连接器负责"真正执行"。
> 用户只装技能也能用：技能内置 `scripts/aidbm_call.py` 会走本地 CLI。

对照表在 `dist/marketplace/manifest.json`，可直接贴进提审备注。

---

## 5. 连接器（MCP）实现说明

### 5.1 协议实现

| 项 | 实现 |
|----|------|
| 传输 | `POST /mcp`（streamable HTTP，`application/json` 单请求单响应）<br>`GET /sse` + `POST /messages?sessionId=` （旧版 HTTP+SSE） |
| 协议版本 | `2025-06-18`（兼容 `2025-03-26` / `2024-11-05`，按客户端请求回显） |
| 方法 | `initialize` / `ping` / `tools/list` / `tools/call`；`resources.list`、`prompts.list`、`logging.setLevel` 返回空结果以免客户端探测报错 |
| 鉴权 | `Authorization: Bearer <token>`（`--token` / `AIDBM_MCP_TOKEN`） |
| 健康检查 | `GET /healthz` → `{ok, version, protocol, tools}` |
| 错误语义 | JSON-RPC 标准码：`-32700` 解析、`-32600` 非法请求、`-32601` 未知方法、`-32602` 参数/工具不存在 |

### 5.2 工具契约

每个工具输入信封固定为：

```json
{
  "file": "目标文件/目录/连接串（取证副本优先）",
  "args": { "任意未固化 KEY": "VALUE" },
  "confirm": "写类能力必须传 \"1\""
}
```

- 已固化参数（如 `obj` / `ddl` / `charset` / `preview`）出现在 `inputSchema.properties`；
- 未固化参数一律放进 `args`，键名不区分大小写，最终转换成 CLI 的 `KEY=VALUE`；
- `annotations.readOnlyHint / destructiveHint` 与 `core.dual._WRITE_CAPABILITIES` 一致，
  客户端可据此做二次确认；
- 返回：`content[].text`（人读）+ `structuredContent{capability, code, output, cli, web}`
  （机读，`code` 为 CLI 退出码，非 0 时 `isError: true`）。

### 5.3 三个元工具（自描述，审核演示很好用）

| 工具 | 作用 |
|------|------|
| `aidbm_capabilities` | 能力矩阵、引擎覆盖、双入口统计 |
| `aidbm_tool_schema` | 取单个能力的完整参数契约 |
| `aidbm_parity` | CLI / Web / MCP 三端一致性自检（`missing=[]` 即未漂移） |

### 5.4 客户端接入配置

```json
{
  "mcpServers": {
    "aidbm": {
      "command": "/opt/aidbm/dist/aidbm",
      "args": ["mcp"],
      "env": { "AIDBM_HOME": "/opt/aidbm" }
    }
  }
}
```

```json
{
  "mcpServers": {
    "aidbm": {
      "type": "streamableHttp",
      "url": "https://<your-domain>/mcp",
      "headers": { "Authorization": "Bearer <token>" }
    }
  }
}
```

### 5.5 30 秒响应预算（硬要求）

| 场景 | 策略 |
|------|------|
| 小文件诊断（`info` / `dmscan` / `pg.tables`） | 直接同步返回（秒级） |
| 大表卸载 / 全盘雕刻 | 先用 `preview=true` 或 `all` 抽样确认，再分批（`scn=` / `limit`）执行 |
| 长任务 | 走 `aidbm web` 的后台任务（`platform.jobs` 查询进度），MCP 侧只查结果 |
| 连接器侧 | nginx `proxy_read_timeout ≥ 120s`，但**平台只等 30s**，超时任务必须改为异步 |

> 结论：把"启动长任务 + 查台账"作为 MCP 的推荐模式，而不是让单次 `tools/call` 跑满盘。

---

## 6. 提交前自检（必须全绿）

```bash
cd oracle_block_fix

# 1) 技能与能力注册表是否同步（生成器防漂移）
python tools/gen_skills.py --check          # 期望：skills up to date (22 capabilities)

# 2) MCP 协议与工具目录
aidbm mcp --selftest                        # 期望：{"tools":98,...}
aidbm mcp --list-tools | head -20           # 工具目录 JSON

# 3) 三端一致性（CLI / Web / MCP）
aidbm admin parity                          # 期望：ok=true，missing=[]
aidbm capabilities | tail -20               # 能力矩阵含 platform.mcp / platform.skills

# 4) 回归测试（含 MCP 25 例）
python -m unittest tests.test_mcp_server tests.test_capabilities tests.test_dual_entry

# 5) 全量回归（发布前）
python -m unittest discover -s tests
```

| 检查项 | 通过标准 |
|--------|----------|
| 技能 frontmatter | `name` == 目录名；`version` 为 `x.y.z`；`description` 非空 |
| 技能正文 MCP 引用 | 文中出现的 `aidbm_*` 均为真实工具名（回归测试守护） |
| 工具数量 | `tools/list` = 98（95 能力 + 3 元工具） |
| 写类工具 | `destructiveHint=true` 且未传 `confirm="1"` 时返回 `isError` |
| HTTP | `/healthz` 200；无 token 访问 `/mcp` 返回 401；`/mcp` 的 GET 返回 405 |
| 外部可达 | 公网 HTTPS 域名可完成 `initialize` + `tools/list` + 一次只读 `tools/call` |

---

## 7. 审核清单（逐项打勾后再点提交）

**技能（×23）**

- [ ] 目录名 = `name`，全部小写连字符
- [ ] `version` 已填（本轮统一 `2.3.0`）
- [ ] `description` 前 60 字含触发场景，中英双语语义一致
- [ ] 正文含「何时使用 / 前置 / 调用 / 输出契约 / 降级与安全」五段
- [ ] MCP 工具名与连接器 `tools/list` 一致
- [ ] 未承诺未验证能力（见 §11）
- [ ] 图标、截图（如有）符合规格，无第三方水印
- [ ] 无客户真实数据、无内网 IP/账号口令

**连接器（×1）**

- [ ] 正式 HTTPS 域名 + 有效证书
- [ ] 传输协议与鉴权方式已在表单勾选并被实测
- [ ] `tools/list` 全部工具 30s 内可响应（抽样 10 个最大风险工具实测）
- [ ] 一个连接器只挂一个 MCP Server
- [ ] 提供 `healthz` 与错误码说明
- [ ] 危险工具默认需要确认（`confirm="1"`），演示视频/截图体现
- [ ] 隐私政策与数据处理说明可访问
- [ ] 支持联系方式可用（审核会联系）

**计费（以平台表单为准）**

- [ ] 首个资产按"免费"发布（平台通常要求首个技能免费，过审后才开放付费权限）
- [ ] 计费模式一经审核通过通常**不可由免费转付费**，首次提交前定好
- [ ] 若付费能力未开放（灰度），按免费提交，后续再申请

---

## 8. 常见驳回原因与修复

| 驳回 | 根因 | 修复 |
|------|------|------|
| 缺少 Skill 版本号 | `version` 未填 | 重新生成技能（`tools/gen_skills.py`） |
| YAML 解析失败 | 冒号后缺空格 / 冒号未加引号 | 全文双引号包裹描述类字段 |
| 描述与功能不符 | 描述写了没做的能力 | 以 `core.capabilities` 为准改写，禁止夸大 |
| 工具调用超时 | 单次 call 跑了全盘恢复 | 改为 `preview`/分批/异步任务 + 台账查询 |
| 连接器不可达 | 内网地址 / 自签证书 | 公网 HTTPS + 完整证书链 |
| 一个连接器多个服务 | 把 CLI 与 MCP 混在一起 | 拆开：连接器只暴露一个 MCP Server |
| 图标不合规 | 尺寸/格式/水印 | 64×64 SVG，去水印，纯色底 |
| 未体现安全边界 | 危险操作无确认 | 补 `confirm` 说明与截图 |
| 名称不一致 | 目录名 ≠ `name` | 由生成器统一产出，勿手改目录 |

---

## 9. 版本升级与运营

### 9.1 发版流程（能力有更新时）

```bash
# 1) 改能力注册表 / 实现（core/capabilities.py、cli/handlers.py ...）
# 2) 提升版本号（core/constants.py 的 VERSION）
# 3) 重新生成与打包
python tools/gen_skills.py
python tools/gen_skills.py --check
python tools/pack_assets.py
# 4) 全量回归
python -m unittest discover -s tests
# 5) 在开放平台逐个资产提交新版本（技能 23 个 + 连接器 1 个）
```

> 技能 `version` 自动跟随 `core/constants.VERSION`，不会出现"技能版本落后于引擎"。

### 9.2 运营建议

- **看板指标**：调用量、成功率、平均耗时、被中止（用户拒绝 confirm）比例。
- **成功率归因**：失败集中在"无 file 参数""目标不存在""写类未确认"三类，
  可通过优化 `description` 与示例降低（示例已在每个 `SKILL.md` 的「调用方式」中）。
- **台账联动**：每次成功恢复写 `manifest.json` / `ledger.jsonl`，
  可作为"真实用过"的证据，也是企业客户审计入口。
- **反馈闭环**：把用户报错原文回灌到 `tools/gen_skills.py` 的 `EXTRA`（触发词与边界），
  重新生成即完成全部技能的话术升级。

---

## 10. 能力 ↔ 工具 ↔ 技能对照（节选）

完整 95 项见 `dist/marketplace/manifest.json`。

| 能力 ID | MCP 工具 | 技能包 | 写类 |
|---------|----------|--------|------|
| `oracle.unload` | `aidbm_oracle_unload_table` | `aidbm-oracle-unload` | 否 |
| `oracle.dicttables` | `aidbm_oracle_dict_tables` | `aidbm-oracle-dicttables` | 否 |
| `oracle.ctlparse` | `aidbm_oracle_ctl_parse` | `aidbm-oracle-ctlparse` | 否 |
| `oracle.online` | `aidbm_recovery_any` | `aidbm-oracle-online` | 是（需 confirm） |
| `mysql.myscan` | `aidbm_mysql_scan` | `aidbm-mysql-myscan` | 否 |
| `mysql.flashback` | `aidbm_mysql_flash` | `aidbm-mysql-flashback` | 否 |
| `pg.pgtables` | `aidbm_pg_tables` | `aidbm-pg-pgtables` | 否 |
| `pg.pgrecover` | `aidbm_pg_recover` | `aidbm-pg-pgrecover` | 否 |
| `pg.pgwal` | `aidbm_pg_wal` | `aidbm-pg-pgwal` | 否 |
| `kingbase.auto` | `aidbm_kb_recover` | `aidbm-kingbase-auto` | 否 |
| `dm.scan` | `aidbm_dm_scan` | `aidbm-dm-scan` | 否 |
| `dm.recover` | `aidbm_dm_recover` | `aidbm-dm-recover` | 否 |
| `fs.scan` / `fs.carve` / `fs.lsof` / `fs.image` | `aidbm_fs_*` | `aidbm-fs-*` | `image`/`lsof` 写类 |
| `platform.recoveries` | `aidbm_platform_recoveries` | `aidbm-platform-recoveries` | 否 |
| `platform.mcp` | —（传输层自身） | `aidbm-platform-mcp` | — |

---

## 11. 诚实边界（审核与对客承诺的红线）

上架材料里**不要**出现以下承诺，工具本身也如实拒绝而不是猜：

- 已覆写的数据物理上不可恢复；工具捞的是"仍在盘上但索引/目录已断链"的数据。
- 无字典 / 无日志 / 无 catalog 时，输出是**原始字节取证**（`_OBJD` / `_state=carved` / RAW），
  不可直接导入，拿到列布局需重跑。
- MySQL 8.4+ 的 `.ibd` 不再内嵌 SDI（官方 `ibd2sdi` 同样失败），必须给 `COLS=` 或 DDL。
- 金仓 SM4 整库 TDE、加密表空间无 keyring：明确拒绝，不产出猜测行。
  **注意**：`initdb.conf` 里出现 `--encrypt-algorithm=sm4` 不等于页面真被加密
  （V9R3C011@171 实测声明 sm4 而页可解），所以工具改成"页探针取证后再拒绝"，
  对客话术也要跟着改：说"能解就解、解不动就拒绝"，不要说"看到 sm4 就不行"。
- 金仓 V6–V8、DM9、Oracle 9i/10g/12c 等非实测版本：只声明"实现范围"，不声明"已验证"。
- `INFER` / `MATCH` / DM `AUTO=1` 都是**启发式**，给置信度，不证明表名归属。
- 授权保护：`licverify` 对绑定其它机器或自生成密钥如实拒绝。

> 这一节同时也是产品的卖点：**敢写边界的能力，才敢接企业场景**。

---

## 12. 真机验证记录（v2.3.0 上架前）

环境：`192.168.220.171`（Oracle Linux，Python 3.7.9 / 引擎与源码同机）与
`192.168.220.170`（同版本，根分区 100% 满，见 §12.4）；两台均可用 root 口令登录
（本机 OpenSSH 7.4 需用 pty 驱动应答口令，`sshpass`/`paramiko` 均未安装）。

### 12.1 恢复结果与 SQL 真值逐项对照

| 引擎（版本） | 造数（SQL 真值） | AIDBM 输出 | 结论 |
|--------------|------------------|------------|------|
| Oracle 19c（PDB `orclpdb`，表 `AIDBM_T.T_REAL`，专用表空间 `aidbm_t1.dbf` 64 MB） | 插入 1500 行（中文/`NUMBER(10,2)`/`DATE`），删除 300 行 → 活行 1200、`sum(id)=900000` | 字典路径 / `OBJ=`+`DDL=` 两路均 **1200 行、`sum(id)=900000`**；`DELETED=1` → **1500 行、`sum(id)=1125750`**（300 删除行完整）；`dbv` 0 错误 | ✅ 一致 |
| 金仓 V9R3C011（库 `test`，表 `public.t_kbreal`） | 1000 行，删除 142 → 活行 858、`sum(id)=429429` | `kbrecover` 目录模式与手写 `--cols` 均 **live=858 / deleted=142**，`sum(id)=500500`（含删除行） | ✅ 一致 |
| PostgreSQL 16.9（库 `aidbm_real`，表 `t_pgreal`） | 1200 行，删除 109 → 活行 1091、`sum(id)=654655` | `pgrecover` **live=1091 / deleted=109**，目录模式与 `--cols` 一致；`pgwal` 从真实 WAL 段解出 **1200 条 `pg-*` 插入**（id/name/amt/date 全对） | ✅ 一致 |
| MySQL 8.0.46（`aidbm_uat_src.t_order`，无 SQL 凭据） | 以 `ibd2sdi` 为基线：`id int / name varchar(50) / amt decimal(10,2)` | `myscan DICT=1` **3 列 3 行**（`订单-甲/111.5`、`订单-乙/222`），列名/类型与 SDI 完全一致 | ✅ 一致 |
| 达梦 DM8（`/data/aidbm_dm8/DAMENG`，实例未启动） | 无在线真值 | `dmtables` 从真实 `SYSTEM.DBF` 列出 **545 对象 / 303 表**（含列名与置信度）；`dmscan` 识别 **32768 B 页 / 4096 页 / data 14 页 / 53 行** | ✅ 结构自洽 |

### 12.2 MCP 层端到端（不是本地函数调用）

在 171 上以 `aidbm mcp --transport http --port 8800 --token realtest` 起服务，
本地通过 JSON-RPC 远程调用：

- `initialize` → `serverInfo.name=aidbm, version=2.3.0`；`tools/list` → **98** 个工具
- `aidbm_kb_diagnose`（`file` 直接传数据目录）→ 识别 KingBase、`sys_wal: OK`、页探针 plaintext
- `aidbm_oracle_unload_table` → 1200 行 / `sum(id)=900000`；`deleted:true` → 1500 行
- `aidbm_pg_recover`（`pgdata`+`table`）→ live=1091 / deleted=109
- `aidbm_mysql_scan`（`dict:true, all:true`）→ 3 行
- `aidbm_dm_tables` / `aidbm_dm_scan` → 545 对象 / 32768 B 页
- `aidbm_parity` → `OK`，95 能力（专用 Web 75 / 通用桥 20 / 写类 32）
- `aidbm_oracle_repair` 不传 `confirm` → **`isError=true`，未执行**（写类闸门有效）

### 12.3 真机测试中发现并修复的问题

| 问题 | 现象 | 修复 |
|------|------|------|
| PG 16 页 magic 未收录 | 真实 16.9 段 `pgwal` 报 `records: 0`（该段实含 1303 插入） | `pgrec/wal.py` 收录 `0xD118`；实测 rmgr 编号未变（HEAP2=9/HEAP=10，8/9 映射得 0 行），只补 magic |
| KES 目录诊断漏认 `sys_wal` | `kbdiagnose` 打印 `pg_wal: MISSING` | 识别 `sys_wal` 并回显 `wal_dir` |
| KES TDE 误判 | `initdb.conf` 声明 sm4 就判定"页是密文、不可恢复"，但该实例页可解 | 新增 `kb_page_probe()` 页探针；探针为 plaintext 时继续恢复，为 ciphertext/unknown 时才拒绝（保留 `--force`） |
| MCP 参数与 handler dest 不一致 | `pgrecover/kbwal/dmrecover` 的 `output` 等属性被 argparse 忽略 | 契约改为真实 dest（`out`/`pgdata`/`dict_file`…），并加回归测试：只有 `file` 时不得出现 `unknown option`/`arguments are required` |
| 数据目录类工具的 `file` 语义 | `kb.diagnose`/`pgtables` 的 `file` 到不了 `--pgdata` | `mcp.spec.FILE_ALIAS` 把 `file` 同时映射为 `pgdata` |

> 复现命令见各节；本轮全部产物留在 171 的 `/opt/aidbm_real/`（副本、真值、CSV）与
> `/opt/aidbm_src/`（源码同步目录），可随时复核。

### 12.4 170 复测（补充，以文件级为主）

170 可达（root 口令登录），但**根分区已 100% 满（56G 用满，仅剩 16K）**，这直接决定了
能测什么：

| 引擎（170） | 实测 | 结果 |
|-------------|------|------|
| Oracle 19c（`orcl`，20 MB 表空间 `aidbm_ext01.dbf`，ts# AIDBM_EXT_TS） | `info` 头解析（dbname/dbid/ts/fno=14）、`dbv` **0 错误**、`unload ALL=1` / `OBJ=76086` / `DELETED=0|1` 三路 | 90 活行 / 100 行（含 10 删除行），`OBJ` 与 `ALL=1` 路径**逐值相同** |
| 金仓 V9R1C001B0030（`/data/kingbase`） | `kbdiagnose`、`kbwal` 活跃段 `…017` | `sys_wal: OK`、TDE 声明 sm4 但页探针 plaintext；WAL **3097 条记录**（ins 238/del 215/upd 49/hot 296） |
| 达梦 DM8（`/data/dm` 5236、`/data/dm2` 5237 双实例） | `dmtables`（SYSTEM.DBF）、`dmscan`（MAIN.DBF 384 MB） | 373 对象/21 表；12288 页、data 8389 页、**1,784,476 行**（deleted 51） |
| MySQL 8（3306/3316 双实例） | `ibd2sdi` 基线 + `myscan DICT=1` | SDI 2 列（id int / name varchar(50)）↔ 恢复 6 行（`订单-甲/乙/丙…`） |
| MCP（170:8800） | 98 工具，远程 JSON-RPC 调用上述能力 | 全部 `code=0`；`parity=OK`；写类未确认被拒 |

**170 的阻塞项（本轮未完成，需授权或凭据）**

1. **Oracle SQL 真值取不到**：根分区满导致 SYSDBA 连接即失败
   （`Linux-x86_64 Error: 28: No space left on device` / `ORA-01075`），无法建
   临时表空间做"插入 1500、删 300"的 SQL 真值对照。当前 Oracle 结论仅为**文件级
   自洽**（三路一致、dbv 干净），不等于有 SQL 真值。
   可用清理项见 `/root/aidbm_cleanup_20261110.txt`（安装介质 ISO / install.bin 约 5.7 GB，
   属可再获取的介质，非数据库数据）；**删除需机主授权**。
2. **DM 字典解析置信度低**：`dmtables` 在 170 的 `SYSTEM.DBF` 上出现 `cols=1` 与
   同 id（250）重复表、以及 78 列的 `SUSPECT=too-many-columns`；因 `SYSDBA/SYSDBA`
   口令不可用、无法用 SQL 校验，本轮**不下结论**，按工具既有语义标注为启发式待复核。
3. **KES/DM SQL 口令不可用**：170 的 KES ksql 口令与 DM SYSDBA 口令均已轮换，
   全程走文件级路径（与线上"只剩数据文件"的抢救场景一致）。

---

## 13. 附录：本仓库新增/变更文件（v2.3.0）

| 文件 | 作用 |
|------|------|
| `oracle_block_fix/mcp/spec.py` | MCP 工具目录、参数契约、工具名规范化 |
| `oracle_block_fix/mcp/server.py` | JSON-RPC 2.0 处理、`tools/call` → `core.dual.invoke` |
| `oracle_block_fix/mcp/transports.py` | stdio、streamable HTTP、旧版 SSE、healthz、Bearer |
| `oracle_block_fix/mcp/cli.py` | `aidbm mcp` 参数与自检（`--list-tools` / `--selftest`） |
| `oracle_block_fix/cli/commands.py` / `handlers.py` | 新增 `mcp` 子命令 |
| `oracle_block_fix/core/capabilities.py` | 新增 `platform.mcp`、`platform.skills` 能力项 |
| `oracle_block_fix/core/dual.py` | meta 参数透传修正（`NAME=` 不再被桥丢弃）、MCP 启动器默认值 |
| `oracle_block_fix/tools/gen_skills.py` | 技能生成器（`--check` 防漂移） |
| `oracle_block_fix/tools/pack_assets.py` | 上架包打包器 |
| `oracle_block_fix/skills/` | 22 个能力技能 + 1 个路由技能 |
| `oracle_block_fix/tests/test_mcp_server.py` | 28 例：工具目录、协议、HTTP、参数落点、技能一致性 |
| `oracle_block_fix/pgrec/wal.py` | 收录 PG16 页 magic `0xD118`（真机段由 0 记录恢复为 1303 插入） |
| `oracle_block_fix/pgrec/kingbase.py` | `kb_page_probe()` 页探针 + `wal_dir`（`sys_wal`）识别 |
| `oracle_block_fix/cli/handlers.py` | KES TDE 判定改为"页探针取证"、诊断回显 `sys_wal` |
| `oracle_block_fix/tests/test_wal_magic.py` | 3 例守护 WAL magic 接受列表（防再次静默丢段） |

---

*本文档随 `tools/gen_skills.py` 与 `mcp.spec` 同步演进；平台字段变更时，先改模板与技能生成器，
再重跑 §6 自检，最后提交。*
