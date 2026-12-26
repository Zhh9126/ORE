# DESIGN.md — ORACLE BLOCK FIX 控制台设计系统

> 风格基底：**Warp-inspired**（暖暗色 × off-white × 终端磷光）。
> 本文档是 `oracle_block_fix/web/static_index.py` 内嵌单页 UI 的设计依据，供 AI 编程工具读取。
> AGENTS.md 说"项目怎么搭"，本 DESIGN.md 说"项目应该长啥样"。

一句话定调：**一个事故响应控制台——暖暗色画布上的 off-white 文本与 CRT 磷光辉，Inter 讲叙事、DM Mono 讲技术，紧圆角、发丝线分层、无重投影。炫酷来自终端气质，而非色相堆叠。**

---

## 1. 视觉氛围

本工具是数据库文件级灾难恢复控制台（块解析 / 修复 / 误删抢救 / 磁盘雕刻）。界面气质对标 Warp 终端产品：

- **单一暖暗色画布**贯穿全页（`#2b2622`），比纯黑更暖、带一点棕褐温度——暖度即品牌身份。
- **off-white（`#f7f5f0`）是唯一主色**：既是默认文本色，又是主按钮填充，兼作 CRT 磷光辉色。**不引入色相品牌强调色。**
- **Inter** 承载所有叙事；**DM Mono** 承载一切技术层（命令、路径、hex、stat 数字、表头、标签）。两者严格分工。
- **装饰克制**：背景一层极淡点阵网格 + 顶部辉光晕；头部下方一道 off-white 渐变发丝线。
- **"炫酷"不靠彩色渐变**，而靠终端专属语汇：CRT 扫描线、闪烁磷光光标、脉冲录制红点、磷光数字与进度条辉光、聚焦输入框磷光环。这些效果全部落在 off-white-on-warm-dark 调色板内。

关键特征：
- 暖暗画布 + off-white 主色（无色相强调色）。
- 极紧圆角：按钮 3px、卡片 4px。
- Inter + DM Mono 配对；权重上限 600，hero/标题用 500。
- 发丝线（1px `#3f3a36`）+ 表面对比承担分层；不用单一重投影。

---

## 2. 色板

### 品牌与主色

| Token | Hex | 用途 |
|---|---|---|
| `ink` / `primary` | `#f7f5f0` | off-white。默认文本色、主按钮填充、wordmark、CRT 磷光辉色。无色相强调色，off-white 即品牌辨识。 |
| `on-primary` | `#2b2622` | 主按钮（off-white 填充）上的文本/图标色。 |

### 表面色

| Token | Hex | 用途 |
|---|---|---|
| `canvas` | `#2b2622` | 页面背景（暖暗）。 |
| `canvas-soft` | `#383330` | 卡片填充、输入框/按钮默认底、toast 底。 |
| `canvas-soft2` | `#423b36` | hover 态、终端 mockup 标题栏、下拉浮层。 |
| `term-bg` | `#211d19` | 终端 mockup 主体（比 canvas 更深，强化"屏幕"感）。 |
| `hairline` | `#3f3a36` | 所有 1px 分割线/边框。 |

### 文本色

| Token | Hex | 用途 |
|---|---|---|
| `ink` | `#f7f5f0` | 默认文本/标题。 |
| `body-strong` | `#dad2c1` | 中等强调文本（卡片正文、kv 值、`<pre>` 正文）。 |
| `body` | `#c9c0ad` | 次要文本（`.sub`、`nav a` 默认、toast 文案）。 |
| `mute` | `#aea69c` | 最低优先级（`nav .grp` 分组标题、表头 `th`、`.hint`、`.f label`）。 |

### 语义色（产品内状态，非品牌色相）

Warp 营销页不暴露语义色；本控制台是 in-product 终端应用，需 ok/warn/err。取偏暖、去饱和以贴合暖暗调：

| Token | Hex | 用途 |
|---|---|---|
| `ok` | `#8fbf8f` | 成功/健康（OK 标记、健康 stat、恢复完成 `✓`）。 |
| `warn` | `#d9a441` | 警告/待处理。 |
| `err` | `#d7634a` | 错误/危险操作/坏块（ERR 标记、错误 stat、`danger` 按钮边框、录制红点）。 |

### 终端窗控点（mockup 专用）

经典 macOS 终端窗控，不作为品牌色，仅限终端 mockup 内：

| Token | Hex | 用途 |
|---|---|---|
| `dot.r` | `#b8584a` | 关闭（红）。 |
| `dot.y` | `#c89a3c` | 最小化（黄）。 |
| `dot.g` | `#6f9a52` | 最大化（绿）。 |

### 浅色主题

`html[data-theme="light"]` 极性翻转：`canvas #f7f5f0` / `canvas-soft #ffffff` / `canvas-soft2 #f1ece3` / `hairline #e2dcd0` / `ink #2b2622` / `on-primary #f7f5f0`。语义色不变。

---

## 3. 字体规则

### 字体族

无 CDN（气隔事故主机可用），用系统 fallback 兼容度量：

1. **Inter**（叙事）— fallback：`-apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, system-ui, sans-serif`。工作权重 400/500/600，**不出现 700+**。
2. **DM Mono**（技术层：命令/路径/hex/stat/表头/标签/终端 mockup）— fallback：`ui-monospace, SFMono-Regular, Menlo, Consolas, "Courier New", monospace`。仅 400。

### 字号层级

| 角色 | 字体 | size | weight | line-height | letter-spacing | 用途 |
|---|---|---|---|---|---|---|
| `h2` 页标题 | Inter | 24px | 500 | 1.6 | -0.02em | 每个面板顶部标题 |
| `card h3` | DM Mono | 14px | 500 | — | 0.02em | 卡片小标题（前缀 6px off-white 磷光圆点） |
| `sub` 副标题 | DM Mono | 13px | 400 | — | — | 面板副标题/说明 |
| `stat b` | DM Mono | 22px | 500 | 1 | -0.02em | 统计数字（带 off-white text-shadow 磷光） |
| `body` | Inter | 14px | 400 | 1.6 | 0 | 默认正文 |
| `button` | Inter | 13px | 500 | — | — | 按钮标签 |
| `badge` / `hint` | DM Mono | 11–12px | 400 | — | 0.02em | 标签/细则 |
| `th` | DM Mono | 11px | 600 | — | 0.06em (uppercase) | 表头 |
| `pre` | DM Mono | 12px | 400 | 1.55 | — | hex/输出（带磷光 text-shadow） |
| `term-body` | DM Mono | 13px | 400 | 1.6 | — | 终端 mockup 主体 |
| `kv` | DM Mono | 13px | 400 | — | — | 键值对 |

### 原则

- **负字距是语气**：标题与 stat 数字用 `-0.02em` 左右。
- **Mono 仅用于技术层**：正文段落绝不设为 mono。
- **权重 600 是上限**，hero/标题用 500（平静而非张扬）。

---

## 4. 组件样式

### 按钮

| 组件 | background | text | radius | padding | 备注 |
|---|---|---|---|---|---|
| `button`（默认/次级） | `#383330` | `#f7f5f0` | 3px | 8px 16px | 边框 `1px #3f3a36`；hover 描边转 `ink`、底转 `#423b36` |
| `button.primary` | `#f7f5f0` | `#2b2622` | 3px | 8px 16px | off-white CTA；hover 转 `#dad2c1` 并加 off-white 磷光外环 `0 0 18px -2px rgba(247,245,240,.45)` |
| `button.danger` | transparent | `#d7634a` | 3px | 8px 16px | 边框 `#d7634a`；hover 反白填充 + err 磷光 |

### 卡片与容器

| 组件 | background | radius | padding | 边框 | 备注 |
|---|---|---|---|---|---|
| `.card` | `#383330` | 4px | 24px | `1px #3f3a36` | 通用内容卡 |
| `.stat` | `#2b2622` | 4px | 14px | `1px #3f3a36` | 统计格；`b` 带 off-white 磷光 text-shadow |
| `.term-card` | — | 4px | 0 | — | 包裹终端 mockup，去内边距 |
| `.term` | `#211d19` | 4px | 0 | `1px #3f3a36` | 终端 mockup 外壳，`overflow:hidden` |
| `.modal` | `#383330` | 4px | 20px | `1px #3f3a36` | 弹窗，叠 off-white 发丝线 + 重投影 |
| `.toast` | `#2b2622` | 4px | 10px 14px | `1px #3f3a36`，左侧 3px 色条 | 左条色：默认 `ink`，ok 用 `ok`，err 用 `err` |

### 终端 mockup（签名组件）

- `.term-bar`：`#423b36` 底 + 底部 hairline；左三个窗控圆点（r/y/g），右 `term-t` 标题（DM Mono 12px，`mute` 色）。
- `.term-body`（`<pre>`）：`#211d19` + **CRT 扫描线**（`repeating-linear-gradient(0deg, rgba(0,0,0,.10) 0 1px, transparent 1px 3px)`），DM Mono 13px，`body-strong` 色，off-white text-shadow 磷光，`min-height:158px`。
- `.caret`：`▋` 块字符，`ink` 色 + off-white 磷光，`blink 1.05s steps(1)` 闪烁。
- 终端内 `<span class="ok">` 命令成功输出用 `ok` 色。

### 表单

- `input/select/textarea`：`#383330` 底，`1px #3f3a36` 边，3px 圆角，8/10 内边距，**DM Mono 13px**（路径/数值用等宽更专业）；focus 描边转 `ink` + off-white 磷光环 `0 0 14px -4px rgba(247,245,240,.4)`。
- `.filebar input`：透明无框，融入 filebar 卡。

### 导航

- `header`：sticky，`canvas` 底，底部 hairline + **off-white 渐变发丝线** `linear-gradient(90deg,transparent,rgba(247,245,240,.45),transparent)`；`backdrop-filter:blur(8px)`。
- `.logo`：`❯ oracleblock_fix_`——前缀 `❯`（`body` 色），`block_fix` 用 `ink`，末尾 `_` 光标 `blink` 闪烁。
- `.rec`：录制红点（`err` 色，`pulse 1.4s` 辉光脉冲）+ `incident · live` 文案（DM Mono 12px uppercase）。
- `nav a`：默认 `body` 色、左侧 2px 透明条；active 转 `ink`、左条变 `ink`、内嵌 off-white 辉光 `inset 0 0 22px -12px rgba(247,245,240,.6)`。
- `nav .grp`：DM Mono 11px uppercase，`mute` 色，0.12em 字距。

### 数据展示

- `pre`（hex/输出）：`#2b2622` 底 + hairline + DM Mono 12px + off-white text-shadow 磷光。
- `table`：`th` DM Mono 11px uppercase `mute`；`tr:hover` 行底转 `canvas`。
- `.kv`：两列网格，奇列（键）`mute`，偶列（值）`body-strong`。
- `.bar`（进度）：5px 高，`ink` 填充 + off-white 辉光；indet 态 35% 宽 `slide` 滑动动画。

---

## 5. 布局原则

- **整体**：sticky header（≈49px）+ 左侧栏 224px + 主区。
- **主区**：`padding:22px 26px`，顶部 `.filebar`（全局目标文件栏）+ `#view` 面板区。
- **网格**：`.g2`（minmax 320px）/ `.g3`（minmax 220px），auto-fit 自适应。
- **容器节奏**：大间隙分隔面板，卡片内标题/正文紧凑堆叠；"大外距 + 紧内距"，不反过来。
- **面板即数据**：每个能力面板由 `PANELS` 配置驱动渲染（加能力是数据变更，不是 markup 变更）。

---

## 6. 阴影与分层

**发丝线 + 表面对比 + off-white 磷光**承担分层，不用单一重投影：

| 等级 | 处理 | 用途 |
|---|---|---|
| L0 平面 | 无边无影 | 画布背景 |
| L1 发丝线 | `1px #3f3a36` on `#383330` | 默认卡片 chrome |
| L2 表面对比 | `#383330` 卡 on `#2b2622` 画布 + 发丝线 | 卡片/输入 |
| L3 磷光 | off-white 低 alpha `box-shadow` | primary 按钮 hover、active nav、进度条、stat 数字（text-shadow） |
| L4 弹窗 | 发丝线 + `0 20px 50px -12px rgba(0,0,0,.6)` | modal/toast |

---

## 7. 圆角

| Token | 值 | 用途 |
|---|---|---|
| `sm` | 3px | 按钮、输入框、nav 项 |
| `md` | 4px | 卡片、stat、modal、toast、终端 mockup |
| `lg` | 6px | （预留，较大卡片） |
| `pill` | 9999px | 窗控点、stat 磷光圆点、录制红点、pill 标签、进度条 |

---

## 8. 间距

基础单位 4px：

| Token | 值 |
|---|---|
| xs | 4px |
| sm | 8px |
| md | 10–12px |
| lg | 16px |
| xl | 24px |
| 2xl | 32px |

- 卡片内边距 `xl`（24px）；stat/输入 `sm`–`md`；header `10px 24px`；主区 `22px 26px`。
- 按钮行/表单网格 gap `sm`–`lg`。

---

## 9. Do's and Don'ts

### ✅ Do

1. **把 off-white（`#f7f5f0`）留给主 CTA、默认文本、磷光辉**——没有色相强调色。
2. **按钮用 3px、卡片用 4px 紧圆角**——绝不用大圆角药丸做 CTA。
3. **Inter 讲叙事，DM Mono 讲技术**——路径/数值/hex/表头一律 mono。
4. **用发丝线 + 表面对比分层**，磷光（off-white 低 alpha）只用于"活"的状态（active/hover/focus/进度/光标）。
5. **炫酷走终端语汇**：扫描线、闪烁光标、脉冲红点、磷光数字——全部落在 off-white-on-warm-dark 内。
6. **保持暖暗画布**——纯黑会破坏品牌暖度。
7. **正文段落不设 mono**；mono 只用于命令/路径/数据/标签。

### ❌ Don't

1. **不要引入第六个色相**（蓝/紫/绿渐变 CTA）——off-white 即强调。
2. **不要给卡片加重投影**——分层靠发丝线 + 表面对比。
3. **不要用大圆角药丸做按钮**——3–4px 是品牌语。
4. **不要把正文设为 mono**——可读性与品牌语都会崩。
5. **不要把权重提到 700+**——显示上限 600，hero 用 500。
6. **不要用彩色渐变背景**——氛围靠点阵网格 + 顶部辉光晕，不靠渐变。
7. **不要让扫描线覆盖可读区域**——扫描线只活在 `.term-body` 终端屏内，不全局铺。

---

## 10. 响应式行为

| 断点 | 宽度 | 变化 |
|---|---|---|
| 桌面 | ≥821px | 侧栏 224px + 主区；网格 auto-fit |
| 移动 | <820px | 侧栏隐藏，`.wrap` 改纵向堆叠 |

- 触摸目标：按钮 ≈36px 高（8px 上下 + 行高），移动端可加 padding 满足 44×44。
- 终端 mockup 与卡片保持 4px 圆角在所有宽度。
- filebar 永远折行，保证全局文件输入可达。

---

## 11. 给 AI 的提示词指南

当你为本项目生成前端页面/组件时：

- **先读这份 DESIGN.md 再写代码**；色值、字体、圆角、间距直接取本文档 token，不要自创。
- **默认暗色**：`background:#2b2622; color:#f7f5f0`；主 CTA 用 off-white 填充 + `#2b2622` 文本。
- **技术内容一律 DM Mono**：文件路径、块号、hex、stat 数字、表头、命令、终端输出。
- **要"炫酷"时走终端磷光**：`box-shadow:0 0 18px -2px rgba(247,245,240,.45)`、`text-shadow:0 0 16px rgba(247,245,240,.32)`、`repeating-linear-gradient` 扫描线、`steps(1)` 闪烁光标——**全部用 off-white 作光色**，不要换成蓝/紫。
- **状态色仅用** `#8fbf8f`(ok) / `#d9a441`(warn) / `#d7634a`(err)，且只用于状态标记，不作品牌色。
- **分层用 `1px solid #3f3a36` 发丝线**，不要堆投影。
- **新增能力面板**：往 `static_index.py` 的 `PANELS` 数组加一项配置（id/grp/name/kind/ep 或 task/fields/hint），不要手写 markup——渲染由配置驱动。
- 参考实现：`oracle_block_fix/web/static_index.py`（内嵌单页 HTML+CSS+JS）。
