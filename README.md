# AIDBM 多引擎数据恢复平台

> **数据库文件级灾难恢复平台** —— 在没有备份的现场，把数据捞回来；
> 连日志和数据字典都没有时，如实降级为原始字节取证，不猜列、不猜类型。
> 不管数据库在不在线、在本地还是远程，一个入口自动选路径。
> 覆盖 Oracle / MySQL / PostgreSQL / 达梦 DM / 金仓 KingBase，以及 Linux ext4 + XFS 文件系统级恢复。
> （工程目录沿用历史名 `oracle_block_fix`，CLI 入口 `aidbm`，白皮书见 `oracle_block_fix/README.md`）

纯 Python 标准库实现，**运行时零第三方依赖**（现场无需联网/装包），CLI + Web 双模式；
源码已在 Python 3.9（Oracle Linux 8.8）、3.11（CentOS 7 便携构建）、3.14 上完成全量回归。
另可离线构建自包含单文件 `dist/aidbm`（68 MB，内置 Python 3.14.3；授权/审计/DM 核心经 Cython 编译），
scp 到内网主机即可运行，目标机无需预装 Python。

## 支持什么（能力与实测状态）

> 「实现范围」是代码声明支持的版本/格式，**不等于已实测**；「实测状态」只列真机验证过的
> 版本与数字，未验证的组合一律以 ⚠️ 或「未测」标注。逐能力矩阵与证据见
> [`docs/recovery_report.md`](docs/recovery_report.md)。

| 层 | 实现范围 / 实测版本 | 能力 | 实测状态 |
|----|------|------|----------|
| **Oracle 离线** | 9i–23ai 数据文件（4K/8K/16K/32K、大小端）；实测 11.2.0.4、19c，其余版本未验证 | 坏块修复 / SCN 修正 / 行级卸载（含已删行）/ TRUNCATE 段恢复 / DROP 回收站 / 字典重建 / 勒索头重构（ENDIAN 自动投票）/ ASM 头解析 / BBED 交互；**无 SYSTEM 字典工作流**：`ALL=1` 全块卸载标注 `_OBJD`、`DDL=` 解析 CREATE TABLE 还原列名+类型、`COLS=` 手写列名、`CHARSET=` 强制数据库字符集、`NCHARSET=` 单独指定 NCHAR/NVARCHAR2 国家字符集、`BLOBMAX=` 截断、`SEGMENTS=1` 按 dataobj# 分段登记、`info <目录>` 按文件头批量盘点、`ctl parse DIR=` 清单对照、**连 DDL 都没有时 `INFER=1` 按原始列字节推断 NUMBER/DATE/TIMESTAMP/VARCHAR2/RAW 布局并给置信度，类型形状同时增强 `MATCH=1` 段归属建议** | ✅ 11.2.0.4 与 19c 离线全场景与真值一致；133 真机 11g 校准表 4 行的 BINARY_FLOAT/BINARY_DOUBLE/INTERVAL/AL16UTF16/in-row LOB 与 SQL 真值逐列一致；19c 崩溃现场 25/25 零丢失；171 真机 19 个段 / 267 行、`OBJ=63385` 按 4 列 DDL 精确解码、真值 md5 未变；⚠️ 仅有 ASM 头解析，171 无真实 ASM 盘，完整盘恢复未实测 |
| **Oracle 在线** | 9i–23ai 活动实例；实测 19c，其余版本未验证 | `recover-any` 逻辑路径：Flashback Versions Query 精确取删除行（含 10g 前 diff 回退）+ undo SQL | ✅ 19c 端到端 4/4 删除行精确、0 误报、audit 完整 |
| **MySQL** | 5.6–8.x InnoDB `.ibd`；实测 5.7.44 / 8.0.46 / 8.4 | 表空间直读 / 误删行 / binlog 闪回 / PITR / 坏页修复 / SDI 字典（`DICT=1`）/ REDUNDANT+COMPACT+Instant DDL / 40+ 字符集 / 记录级 `DEEP` 雕刻；**无 SDI、无 `COLS` 时 `RAW=1` 原始记录取证** | ✅ 171 真机 10000 行双路径一致、`RAW=1` 10000 条、34 页 CRC32C 全通过；⚠️ **8.4 起 `.ibd` 不再内嵌 SDI**（官方 ibd2sdi 同样失败），需 `COLS=` 或 DDL |
| **PostgreSQL** | 9.5–17 数据目录 / 堆文件 / WAL；实测 15.7 / 16 / 16.9 | 死元组恢复 / TOAST 重组+pglz / 目录自举 / WAL 解析与行级回放 / 裸设备页雕刻；**无 catalog、无 `COLS` 时 `pgcarve` 原始元组取证** | ✅ PG15.7/16 真值；WAL 全链（INSERT/UPDATE/DELETE/multi_insert、FPI、numeric 逐分精确，见 `docs/pg_wal_redo_capability.md`）；171 真机 typed 与 raw 各 413 行 |
| **达梦 DM** | DM8 数据文件（4/8/16/32K 页）；实测 DM8；DM9 未验证 | 页大小自动探测 / 数据页·LOB 识别 / 行级恢复 / CSV·SQL 导出；**离线 SYSTEM.DBF 字典：`dmtables` 表目录、`DICT=+TABLE=` 联表、`AUTO=1` 按段自动归属** | ✅ 真机 DM8 逐行真值（17 live + 3 deleted）；170/171 真实 SYSTEM.DBF 32768B / 2368 页 / 30275 行含 211 删除；171 `AUTO=1` 1675 行、28 个独立分段文件；字典启发式 `SUSPECT` 如实标注 |
| **金仓 KingBase** | V9（PG 内核衍生）；实测 V9R3C011、V9R1C1B30；V6–V8 未验证 | 目录诊断与版本识别 / 复用 PG 引擎 / WAL 挖掘（FPI、安全页、rmgr 重编号）/ KES 页头 30/32 字节位移与 itemid 双编码 / **位移页 raw 取证** | ✅ V9R3C011（137/171）WAL+COPY+numeric 逐分精确；V9R1C1B30（170）FPI 8/8、离线页×WAL 交叉 5/5 含中文；171 `pgcarve` 38 页 / 851 行（修复前 0）；SM4 整库 TDE 如实拒绝 |
| **Linux ext4 + XFS** | ext4 / XFS 镜像与裸设备；实测 ext4、XFS 真实镜像 | inode 扫描 / JBD2 回放（flag 位 1/2/4/8 根修、UUID 三布局择优）/ 删除文件原名与父目录重建 / 备份超级块+GDT 回退 / XFS 日志挖矿（尽力而为）/ 30 种签名雕刻（Oracle rdba、InnoDB 页号分片重装）/ lsof / 只读镜像 | ✅ 171 ext4 真删 5/5 md5+原名（含中文）、170 ext4 3/3、170 XFS freed inode 如实 0/3 且雕刻 PNG 1/1 精确；早期 ext4 21/21、超级块/GDT 毁注入恢复 |
| **统一调度 / 平台** | 在线 DB / 离线文件 / 远程主机 | `recover-any` 自动选逻辑/物理/远程路径、`--probe-only`；`capabilities` 自检（22 个标准化能力）、Web `/api/capabilities`；**同一能力 Web + CLI 双入口**（`core.dual` 注册表 95 项 / 75 个专用 Web 端点 + 20 项通用桥，`aidbm dual` 与 `POST /api/dual` 共用执行器，`aidbm admin` 镜像 Web 管理、`aidbm admin web` 反向驱动 Web 端点）；**恢复结果详细台账**：每次成功恢复自动写 `manifest.json` / `manifest.txt` / `ledger.jsonl`，`aidbm recoveries` 与 Web「恢复记录」面板可查源文件、输出文件 md5、行数与参数 | ✅ 19c 在线+离线双路径；171 三轮 **121 次执行 / 110 个独立能力 / 94 次 rc=0**；全量回归 **626/626（skipped=14）** |
| **内网离线投送** | 自包含单文件 / 源码包 | `build_offline.sh` 离线构建 `dist/aidbm`（68 MB，内置 Python 3.14.3），scp 到 170/171，零外网运行 | ✅ 171/170 部署成功；写类命令只对私有副本加 `--yes --force`，三轮 **TRUTH_UNCHANGED=True**（真值 md5 未变） |
| **联网学习** | 文件签名/规则知识库 | `kb update` 在线拉取签名包 | **未测**：170/171 均为内网、无外网，依赖外网签名包，内网环境明确不测 |

## 快速开始

```bash
cd oracle_block_fix
python oracle_block_fix.py web                    # Web UI（默认 8080）
python oracle_block_fix.py help                   # CLI 帮助（93 个命令/子命令入口）
python oracle_block_fix.py capabilities          # 22 个标准化能力自检
python oracle_block_fix.py mcp                   # MCP 服务（stdio，供 AI 客户端）
python oracle_block_fix.py mcp --list-tools      # 98 个 MCP 工具目录（JSON）
python oracle_block_fix.py recover-any <target>   # 统一恢复调度
python -m unittest discover -s tests              # 668 个测试（skipped=14，含真机 e2e）

# 内网无 Python 环境：直接用自包含单文件
./dist/aidbm --version
./dist/aidbm pgcarve /dev/sdb1 --out raw.csv      # 无 catalog / 无 COLS 的原始元组取证
./dist/aidbm dmrecover MAIN.DBF DICT=SYSTEM.DBF AUTO=1 OUTPUT=out
```

> 运行环境：运行时零第三方依赖；源码已在 Python 3.9（Oracle Linux 8.8）、
> 3.11（CentOS 7 便携构建）、3.14 完成全量回归。CentOS 7 自带 3.6 不受支持。

## 生态分发：MCP 服务 + Skills 技能（v2.3）

同一个内核，四种调用入口（CLI / Web / MCP / 技能），全部由 `core.dual` 注册表驱动，
不会各写一套：

```bash
python oracle_block_fix.py mcp                                  # stdio：桌面 MCP 客户端
python oracle_block_fix.py mcp --transport http --port 8765     # HTTP+SSE：托管连接器
python oracle_block_fix.py mcp --selftest                       # 协议自检
python tools/gen_skills.py                                      # 生成 23 个技能包
python tools/pack_assets.py                                     # 产出上架 zip + 清单
```

- **MCP**：95 个已注册能力各对应一个 `aidbm_*` 工具（另加 `aidbm_capabilities` /
  `aidbm_tool_schema` / `aidbm_parity` 三个自描述元工具），纯标准库实现 JSON-RPC 2.0，
  支持 streamable HTTP、旧版 SSE、Bearer 鉴权与 `/healthz`；写类工具需显式 `confirm="1"`。
- **Skills**：`core.capabilities` 的每个标准化能力生成一个技能包
  （`SKILL.md` + `scripts/aidbm_call.py` + `references/params.md`），
  `tools/gen_skills.py --check` 在 CI 里拦截"能力改了、技能没跟"的漂移。
- **上架**：WorkBuddy 开放平台提交材料（连接器模板、23 个技能 zip、能力↔工具对照）
  由 `tools/pack_assets.py` 一键产出，完整流程见
  [`docs/AIDBM_WorkBuddy_上架指导.md`](docs/AIDBM_WorkBuddy_上架指导.md)。

## 软件授权（v2.0 亮点）

> 📖 **授权激活操作手册**（机器码获取 / 激活 / 签发 / 续期 / 特性矩阵 / 故障排查）：见 [`docs/LICENSING_GUIDE.md`](docs/LICENSING_GUIDE.md)

机器绑定 + RSA 离线签名验证，类似 license-manager 的完整流程，但零第三方依赖：

```bash
# 1. 客户机上看机器码
python oracle_block_fix.py machineid
#    → machine code : M1-B37E-0E57-9FFD-9E72

# 2. 供应商侧签发（私钥永远不发给你客户）—— 可绑期限/特性
python oracle_block_fix.py licgen --private vendor_private.pem \
    --licensee "XX公司" --machine M1-B37E-0E57-9FFD-9E72 \
    --days 365 --features oracle,mysql,fs --out license.key

# 3. 客户机验证（纯离线：RSA 验签 → 机器绑定 → 过期检查）
python oracle_block_fix.py licverify license.key
```

- Web 模式未授权时强制进入「激活授权」页，所有业务 API 返回 403；激活后正常使用并在顶栏显示授权信息
- 防篡改：payload 任何字段改动都会导致 RSA 签名失效；防克隆：机器码绑定；防过期：到期自动回到激活页
- 密钥轮换：`lickeygen` 生成新密钥对，替换 `licensing/keys.py` 内嵌公钥即可
- 厂商私钥在 `vendor/vendor_private.pem`（**务必保密**，泄露 = 任何人可签发授权）

## 统一恢复调度（v1.9 亮点）

一个命令，自动探测目标在线/离线/远程并选最优路径：

```bash
# 在线 Oracle（逻辑路径）
python oracle_block_fix.py recover-any oracle://sys:pwd@host:1521/orcl --scenario delete

# 离线文件（自动识别 oracle/mysql/ext4，走物理路径）
python oracle_block_fix.py recover-any /evidence/users01.dbf --scenario drop --outdir /rec

# 远程（SSH 冻结 + 拉镜像 + 本地物理恢复）
python oracle_block_fix.py recover-any ssh://root@host:22:/path/file.dbf --scenario truncate

python oracle_block_fix.py recover-any <target> --probe-only   # 只看路径规划
```

## 真实验证（真值逐行比对 / 逐能力矩阵 / 只读取证复验，非自证）

- **Oracle 11.2.0.4**（真实 ORCL11G 样本）：9 类场景端到端（行卸载/误删/truncate/drop/坏块/SCN/中文/字典），del/trunc/drop/zh 与真值逐字节 diff 一致
- **Oracle 11.2.0.4 类型字节校准（133 真机）**：隔离校准表 4 行，SQL 真值 ↔ `DUMP(col,1016)` ↔ 块 132 row piece 三方逐字节一致；BINARY_FLOAT / BINARY_DOUBLE / INTERVAL / AL16UTF16 / in-row CLOB·BLOB 全部精确解码（`ORE_ORA11G_CAL_DBF` 端到端用例；取证副本 md5 全程未变，源库因实例在线后台 checkpoint 仅改写文件头 11 字节、数据块零差异）
- **Oracle 19c**（真实运行实例，RHEL 8.8）：误删 20/20、TRUNCATE 15/15、DROP 10/10、中文 AL32UTF8 全部与 sqlplus 真值 ALL_MATCH；**崩溃现场**（shutdown abort 后纯文件捞数）25/25 零丢失；**文件头被毁**后 `rebuildhdr` 重建（修复 ENDIAN 误判缺陷）再捞 25/25
- **Oracle 19c 在线**：`recover-any` Flashback Versions Query 端到端——删除行 4/4 精确、新插入行 0 误报（修复 diff 语义缺陷）；audit.jsonl 记录完整
- **MySQL**：8.0.46/5.7.44/8.4 真实实例造数验证；binlog 闪回（DELETE→INSERT 回滚 SQL）精确恢复被删行含中文；8.4 发现 SDI 缺失真实兼容性变化
- **PostgreSQL 15.7/16**：死元组恢复、TOAST+pglz 重组、中文、WAL 解析统计、`kill -9` 崩溃现场离线恢复；发现并修复 `pgrecover --db` 库名解析与跨库查找缺陷
- **Linux**：真实 ext4 镜像雕刻 21/21（修复解压炸弹 OOM、mp4/innodb 零洪泛签名）；v2.2 新增损坏注入（超级块/GDT 毁）恢复、真 rm 原文件名重建、真 MySQL .ibd 删除→雕刻重装→行级卸载==真值 的 e2e
- **Linux（v2.2g 收尾）**：JBD2 descriptor tag flag 位按内核 1/2/4/8 根修 + UUID 三种布局探测择优 + fs 几何上界过滤垃圾 inode；171 ext4 真删 5/5 md5+原名（含中文）、170 ext4 3/3、170 XFS freed inode 如实 0/3 且雕刻 PNG 1/1 精确
- **授权**：修复 `machine_code()` 非确定性缺陷（uuid.getnode 随机回退导致机器码漂移、授权失效），三机实测稳定
- **兼容性矩阵（真机）**：CentOS 7（glibc 2.17 + Python 3.11 便携构建）362/362、Oracle Linux 8.8（python39）全量绿、麒麟 V10（全量 + Web 复验）——三平台均已实测
- **内网离线逐能力矩阵（v2.2h）**：三轮 121 次执行 / 110 个独立能力 / 94 次 rc=0，覆盖五库真实文件与通用/Linux/授权/知识库能力；写类命令只作用于私有副本且真值 md5 全程未变。证据 `171:/opt/aidbm_test/out/matrix{,2,3}.json`
- **离线无字典复验（v2.2i）**：171 真机五库 —— DM `AUTO=1` 1675 行 / 28 个独立分段文件、PG raw 413 行、KES raw 851 行（修复前 0）、MySQL `RAW=1` 10000 条、Oracle `ALL=1` 267 行；五个源文件 md5 全程未变。证据 `171:/opt/aidbm_test/out/v22i_run{,2,3}.log`
- **Oracle 无字典工作流复验（v2.2j）**：171 真机 `users01.dbf` —— `info <目录>` 在 11 个混合文件中按文件头识别出 1 个业务 .dbf、`SEGMENTS=1` 登记 19 个段 / 267 行（含 78 列段）、`OBJ=63385` 用 4 列 DDL 精确解码、`CHARSET=ZHS16GBK` 强制生效、未知字符集 rc=2 拒绝、`.ctl` 含 `TRAILING NULLCOLS`、263 行列数不一致告警；源文件 md5 未变。证据 `171:/opt/aidbm_test/out/v22j_run.log`；171 无控制文件，`ctl parse DIR=` 仅合成用例覆盖
- **Web/CLI 双入口复验（v2.2k）**：171 真机投送包 `dist/aidbm`（md5 `2463f572…` 两端一致）同时从 CLI（`dual` / `workflow` / `admin` / `recover-any --probe-only`）与 Web 后端（`ApiHandler` 的 `/api/dual*`、`/api/info`、`/api/oracle/workflow`、`/api/unload`、`/api/recover-any`）跑同一份 `users01.dbf`：`OBJ=63385` + 4 列 DDL 解出 17 行真实数据、`PREVIEW=1` 不写盘、`SEGMENTS=1` 登记 19 段、`MATCH=1` 给出 UNIQUE/NO_MATCH 候选；**CLI 与 Web 产出的 JSON md5 同为 `8bb97168…`、CSV md5 同为 `8e744dfe…`**；源文件 `md5sum -c` 为 `OK`。Web 侧由 `aidbm admin web` 在同一进程内驱动 `ApiHandler`（验证 handler 语义一致，**未做浏览器登录→授权→POST 的 HTTP 会话端到端**）。证据 `171:/opt/aidbm_test/out/v22k/`
- **持续优化复验（v2.2k+）**：171 投送包 md5 `d7c7a57b…` 两端一致；修模式分发漂移后 `linux-recover types` / `admin jobs` 的 CLI 原生与通用桥输出 `diff` 一致；32 项写类能力经桥要求 `CONFIRM=1`（`PROBE_ONLY=1` 豁免）；`PREVIEWLIMIT=5` 只采样 5 行并标注截断；流式 JSON 与改造前 md5 同为 `8bb97168…`；`MATCH=1` 从 3 个误报 UNIQUE 变为 `5 AMBIGUOUS / 0 UNIQUE / 14 NO_MATCH`；JSON 形式 `ARGS` 无损处理含空格路径；`md5sum -c` 源文件 `OK`。证据 `171:/opt/aidbm_test/out/v22k_opt/`
- **无字典恢复能力复验（v2.2k++）**：171 投送包 md5 `b2826904…`；`INFER=1` 一次扫描 19 段并推准 `OBJ=63385` 的 4 列全为 VARCHAR2（置信度 0.85），无 DDL 导出与显式 DDL 导出的解码值 `diff` 为 `VALUES_SAME`；`MATCH=1 INFER=1` 给 3 个同列数段 `1.00 / 0.75 / 0.50` 的形状分，1.00 段正是真机已确认归属 `MIME_TYPES` 的 63385；标准 DDL 路径 JSON md5 与改造前相同（零回归）；`NCHARSET=` 的 CLI/Web CSV md5 同为 `8e744dfe…`；`md5sum -c` 源文件 `OK`。证据 `171:/opt/aidbm_test/out/v22k_recover/`

## 版本演进

| 版本 | 重点 |
|------|------|
| v1.5 | DSI 块结构对齐（tailchk/checksum/type-frmt 修正） |
| v1.6 | 真实块结构扫描 + Oracle 11g 深度测试 + MySQL binlog 闪回 |
| v1.7 | ibd2sql v2.x 蒸馏（REDUNDANT/Instant DDL/LOB/类型/字符集） |
| v1.8 | 真实 Oracle 11g 深度测试 + dbv 空块 rdba 修复 + GBK 字符集 |
| v1.9 | 远程/离线统一调度 + SSH 采集 + JBD2 修复 + 30 种文件签名 + 联网学习知识库 |
| v2.0 | 软件授权平台：机器码硬件绑定 + RSA-2048 离线签名验证 + 过期/特性开关 + Web 激活页与 API 网关强制 |
| v2.1 | 真机深度测试轮：Oracle 19c 在线/离线/崩溃现场、MySQL 8.4、PG 15/16、dmrec 引擎 Cython 化；修复 machine_code 非确定性、rebuildhdr 字节序、recover-any 凭据/闪回语义、linux 雕刻 OOM 等 10+ 真实缺陷 |
| v2.2 | 文件系统层+在线恢复真实性轮：ext4 备份超级块/GDT 回退（损坏注入）、journal 重建删除文件原名（extundelete 级）、InnoDB .ibd 按页号分片重装+行级卸载全链路 e2e；Oracle 在线修复（密码含 @ 解析、DSN 双斜杠、SCN 锚点/细步进闪回探测、undo 回放幂等）；MySQL binlog undo/forward 互逆闭环 e2e。412 测试全绿 |
| v2.2b | **纯块扫描深化（零挂载）**：InnoDB 校验和损坏页抢救、PG 雕刻修复（未定义变量/页号漂移）+ 字节级非对齐页扫描、scandev 捕获 kcvfh + recoverdev 重建文件自带文件头（关闭 4096 退化缺口）+ BLKSIZE=0 自动探测、分片重装整块零校验 + raw blob 部分重装保留。422 测试全绿 |
| v2.2c | **真实例在线/离线 e2e 补齐**：Oracle 离线（真 11g 热备拷 .dbf → OBJ 过滤卸载 → 真值逐行比对 + DELETED=1 死元组找回，GBK 中文验证）；PG 离线（initdb 自动起真 PG16 → decode_file 死元组恢复 + pgcarve 网格/字节级均与真值一致；顺带修字节级扫描尾部窗口 bug）；MySQL 在线（binlog 闭环）与离线（SDI 卸载/删行抢救/.ibd 雕刻全链）此前已覆盖。DM/金仓本机无实例，真机 e2e 待补（如实标注）。427 测试全绿 |
| v2.2d | **DM/KES 真机 e2e（137 实例）**：DM8 真值全链（disql 造数→停服刷盘拷 MAIN.DBF→dmrec 行恢复→17 live 逐行==真值+3 deleted 匹配；实测修复 decode 缺 trx 键整页崩溃、clu_rowid 回填破坏完好主键两个真实缺陷；被删行 id 被 undo 指针顶掉属页内物理事实，诚实标注）；KES V9 为 SM4 整库 TDE——物理恢复不可行，实现 kb_encryption() 检测 + pgrecover/kbdiagnose 明确拒绝提示（--force 可强扫）。431 测试全绿 |
| v2.2e | **金仓版本兼容（借鉴 PGDER）**：KES 专属类型表按真实例 pg_type 实测 oid 落地（V9R3C011/PG12.1：blob/clob/nclob/bpcharbyte/varcharbyte/tinyint 等），解码语义归一化；修复 catalog 门控拒绝 KES oid 导致表结构整批解析失败的缺口；kb_version 实测精确化（V9R3=PG12.1）；WAL rmid 门控修复（非 HEAP 记录不再 past-end 丢弃）；KES 真机 WAL（明文）实测可挖掘。438 测试全绿 |
| v2.2f | **170/171 双机真机轮**：金仓 WAL numeric 链闭环（PG15+/legacy 双模型 exact-fit 仲裁 + KES 安全页签名校验 30/32 自适应 + rmgr 重编号钉死 Heap2=12/Heap=13/Btree=14，170 真机 FPI 8/8、警告 24→0、离线页×WAL 交叉验证 5/5 行含中文）；MySQL 记录级雕刻 DEEP 模式（extra-byte 形状 + 链式 ≥6 自适应门限，171 真机满页前 8KB 清零 92/92 幸存行恢复、物理消失如实 0）；multi_insert 双机钉死（PG16.9 16/16、KES V9R3 8/8 numeric 精确）；远程挖掘活代表选择修复（删除重建表不再选中死代）。463 测试全绿 |
| v2.2g | **Linux 层/JBD2 根修 + 170/171 双机收尾**：纠正 JBD2 tag flag 位（内核 1/2/4/8）与 UUID 三种布局探测择优、fs 几何上界过滤垃圾 inode；171 ext4 真删 5/5 md5+原名（含中文）、170 ext4 3/3、170 XFS inode 如实 0/3 且雕刻 PNG 1/1 精确；DM8 真实 SYSTEM.DBF 页大小探测统一（32768/2368 页、30280 行含 211 删除）；133 空间治理 98%→55%。468 测试全绿 |
| v2.2h | **内网离线部署 + 全能力逐项实测**：本地重建自包含 `dist/aidbm`（v2.2.3）与源码包，scp 到 171/170（零外网）；三轮 121 次执行覆盖 110 个独立能力，五库真实文件逐项验证（MySQL 10000 行双路径一致、PG 413 行双路径一致、KES 848 行含删除、DM 30275 行/211 删除、Oracle 修复类副本全覆盖），写操作只作用于副本且真值 md5 全程未变；修 DM `dmdul` 去重崩溃与 `cvn/fno` 布局拒绝语义。468 测试全绿 |
| v2.2i | **离线「无备份/无日志/无字典」能力链补齐**：DM 离线字典接入 CLI（`dmtables` 表目录、`DICT=+TABLE=` 联表、`AUTO=1` 按段自动归属；`scan_file` 一次扫描按段套用不同列布局）；PG/KES `pgcarve` 省略 `--cols` 输出原始元组取证（`_hex`/`_text`），并适配 KES V9 安全页 30/32 字节头位移；MySQL `myscan RAW=1` 在无 SDI/无 COLS 时输出原始记录；Oracle `unload table ALL=1` 无字典全块卸载并标注 `_OBJD`。171 真机五库复验：DM AUTO 1675 行/28 个独立分段文件、PG 413 行、KES 851 行（修复前 0）、MySQL 10000 行、Oracle 267 行，真值 md5 全程未变；复验中修打包版 Cython/mmap 崩溃、`AUTO=1` 同名表输出覆盖、KES 安全页被候选过滤全部拒绝、DM 字典误归属未标注**四处**真实缺陷。481 测试全绿 |
| v2.2j | **Oracle 无 SYSTEM 字典工作流补齐**（对照 pgder 实战文章逐项对齐）：`DDL=` 解析 CREATE TABLE 还原列名与 NUMBER/DATE/TIMESTAMP/CLOB/BLOB 类型；修复 `COLS=` 此前被静默忽略；`CHARSET=ZHS16GBK/AL32UTF8` 强制字符集（未知名拒绝而非静默乱码）；`BLOBMAX=` 截断 BLOB；`SEGMENTS=1` 按 dataobj# 分段登记（段号/块数/行数/列数/样本/NO_ROWS）；`info <目录>` 按文件头批量盘点；`ctl parse DIR=` 与磁盘实存对照 MISSING/EXTRA；SQL*Loader `.ctl` 补 `TRAILING NULLCOLS`；列数与 DDL 不一致时告警。171 真机 `users01.dbf`：19 段 / 267 行、`OBJ=63385` 按 4 列 DDL 精确解码、源文件 md5 未变；另修冒烟发现的 3 处缺陷（schema 引号表名解析、`ALL=1` 提示与 DDL 冲突、缺列数告警）。496 测试全绿 |
| v2.2k | **同一能力 Web + CLI 双入口**：新增 `core.dual` 注册表（94 项能力，逐条登记 CLI 命令 / Web 端点 / 同一个 `cli.handlers` 函数）+ `invoke()` 统一执行器；CLI 增 `dual` / `admin` / `workflow` / `kbtables`·`kbrecover`·`kbwal`，Web 增 `/api/dual*`、`/api/info`、`/api/recover-any`、`/api/oracle/workflow`、`/api/dm/fixredo` 与 6 张 UI 卡片，并补齐 `ctl DIR=`、`myscan RAW=1`、`pgcarve` 无 cols raw、`dmrecover AUTO=1`、`unload table` v2.2j 全部 kwargs。对照文章剩余三项缺口落地为双入口：`FORMAT=json` / `FORMAT=txt` 证据导出、`PREVIEW=1` 纯预览不写盘、`MATCH=1` 按段列数建议表名（列数只是建议，不证明归属）。`aidbm admin web` 可反向驱动任意 Web 端点做一致性对照；`aidbm dual list` / `/api/dual/parity` 自检 `missing=[]`。522 测试全绿（skipped=10） |
| v2.2k+ | **持续优化（双入口语义与安全加固）**：修 `core.dual.invoke` 未把 `admin jobs` / `linux-recover types` 等模式分发 token 注入 Namespace，导致这些能力经通用桥静默跑成默认模式的真实缺陷（新增「CLI 原生 vs 桥」逐能力一致性测试与 argparse dest 覆盖测试防漂移）；通用桥对 **32 项写/破坏性能力**要求 `CONFIRM=1`（专用 Web 卡片的 danger 确认不再可绕过，`PROBE_ONLY=1` 只读探针豁免）；`PREVIEW=1` 默认只采样 20 行、`PREVIEWLIMIT=` 可调，避免把整表塞进 Web 响应；`FORMAT=json` 改流式写且字节兼容，去掉 `_collect_rows` 的一次全表复制；`MATCH=1` 对「同一 DDL 被多个段命中」降级为 `AMBIGUOUS` 并给 `reason`/`shared_segments`（真机 3 个 4 列段不再都误报 UNIQUE）；参数框支持 JSON 对象以无损处理含空格路径。537 测试全绿（skipped=10） |
| v2.2k++ | **无字典恢复能力补齐**：`NCHARSET=` 把 NCHAR/NVARCHAR2 的国家字符集（AL16UTF16）与 `CHARSET=` 分离，未指定时显式告警而非静默乱码；新增 `recovery/layout_infer.py`，`INFER=1` 在连 DDL 都没有时按**原始列字节**推断 NUMBER/DATE/TIMESTAMP/VARCHAR2/RAW 布局，逐列给置信度与理由并直接用于解码导出；`MATCH=1` 增加「推断类型 vs DDL 类型」吻合度 `type_agreement` 与 `preferred` 提示。Web `/api/unload`、`/api/oracle/workflow` 与 CLI 同步。171 真机 `users01.dbf`：无 DDL 推断的布局与显式 DDL 解码值逐行一致，标准 DDL 路径 JSON md5 与改造前相同（零回归），源文件 md5 未变。555 测试全绿（skipped=10） |
| v2.2k+++ | **133 真机 11g 字节校准（恢复能力纠偏）**：发现当前主机即 `192.168.220.133` / `ORCL11G` 11.2.0.4（ZHS16GBK + AL16UTF16），无需绕到 171 的 19c；在隔离表空间建 4 行校准表，用 `DUMP(col,1016)` 与真实块 132 的 row piece 对照 SQL 真值，三方逐字节一致。据此补齐 `BINARY_FLOAT`(100)/`BINARY_DOUBLE`(101)/`INTERVAL YEAR TO MONTH`(182)/`INTERVAL DAY TO SECOND`(183) 精确解码与 DDL 映射（此前映射为 0/AUTO）；修正 **`AL16UTF16` 被错映射为 UTF-16LE**（真机是大端）；修正 **TIMESTAMP 小数秒误用文件头字节序**（Linux 11g 探测为 `<`，`.123456` 曾解成 `.013261`）；解析真实 11g in-row LOB locator（36 字节头 `00 54`、offset 26 长度、offset 36 载荷，CLOB 为 AL16UTF16），此前整列回退 hex，合成 LOB 格式保持兼容。`INFER=1` 对固定 4/8/5/11 字节仍保持 RAW hex 并提示需 `DDL=`/`TYPES=`，不猜业务数据。真机 `.dbf` 端到端 4 行全列与 SQL 真值一致。571 测试全绿（skipped=10） |
| v2.2k++++ | **跨库优化启动（PG16 真机字节校准）**：确认 133 本机还跑着 PG16.2 / MySQL 8 / Redis / MongoDB，在 PG 上建 6 行校准表并从真实堆页 `base/5/49152` 取字节，对照 `psql` 真值修 **5 个真实缺陷**：`HeapTuple.null_bitmap()` 用 `hoff-nbytes` 定位（读到对齐 padding）导致任何含 NULL 的元组整行丢数据；`decode_numeric` 负 weight 未补零组使 `-0.000001` 变 `-0.010000`；`char(n)`/bpchar(1042) 回退 hex；`inet` 分支 `len==7` 且索引 `data[7]` 越界使 IPv4/IPv6 全部回退 hex；`decode_jsonb` 误判 1 字节版本头导致起点偏移、输出混入二进制的乱码。真机堆页端到端 6 行全类型与 SQL 真值一致；`INFER` 类启发式仍不猜业务数据。**同轮启动下一步**：11g 建 `ORE_CAL_LOB_TS` out-of-row LOB 校准表，取得 20 字节 locator 与 LOB 段头，尚未实现段页重组（如实回退 hex）。MySQL/DM/KES 的真机字节校准仍未完成，已在恢复报告中逐项列出。580 测试全绿（skipped=10） |
| v2.2k+++++ | **Oracle out-of-row LOB 真机重组（下一步收口）**：在 11g `ORE_CAL_LOB_TS` 校准表上读通「SQL 真值 → 20 字节 locator → LOB 段页」链条：type `0x28` 数据块（offset 30 LOB id、offset 44 块序号、offset 56 载荷，8K 页 8132 字节/片）与 type `0x06`/ktbbhtyp=2 的 LOB 索引条目（相对 4 字节 LOB id 的 `p-31` 末片字节数、`p-23` 起的 rdba 列表）交叉校验；长度取自索引而非猜末尾填充（CLOB 补 `00 20`、BLOB 补 `00`）。新增 `recovery/outrow_lob.py` 惰性解析器并接入 `Unloader` → `decode_column_value`，索引/块地址/块序号任一不一致即保持 hex。真机 4 个 LOB（CLOB 5000 `X`、BLOB 5000 `59`、CLOB 3000 `Z`、空 BLOB）与 SQL 长度及首尾内容逐项一致；`tests/test_oracle_11g_outrow_lob.py` 13 用例含 `ORE_ORA11G_OUTROW_DBF` 端到端。边界：单数据文件、11.2.0.4 BASICFILE、LOB 索引完整；SECUREFILE / 跨文件 / 损坏索引仍回退 hex。MySQL/DM/KES/Redis/Mongo 真机字节校准仍未完成。593 测试全绿（skipped=10） |
| v2.2k++++++ | **KES `int16` 真机字节校准（其他数据库继续推进）**：171 的 KingBaseES V009R003C011 可经 PG 协议登录，建 `ore_kes_cal(id int, v int16)` 6 行（0/1/-1/±2^127/30 位十进制），`pg_attribute` 确认 oid 4659 为 `typlen=16, align=d, byval=false`，CHECKPOINT 后只读复制堆页 `base/12896/122980`（md5 `de59f191bc8ff25ef1062b65b203f890`）。对照 SQL 真值确认磁盘是 **16 字节小端有符号 128 位整数**；此前 `KES_TYPE_NAMES` 只有名字、`decode_by_oid` 无分支，整列回退 hex；新增 `T_INT16`/`decode_int16` 与分派，`RowDecoder` 6 行全部精确解出。`tests/test_kes_int16_real_bytes.py` 5 用例含真机堆页端到端。MySQL/DM/Redis/Mongo 真机字节校准仍未完成。598 测试全绿（skipped=10） |
| v2.2k+++++++ | **对齐专项（实现 / 文档 / 双入口一致性）**：把「功能已做但描述或入口没跟上」的漂移逐项收口。① `core/capabilities.py`（自称 single source of truth）补齐 out-of-row BASICFILE LOB、KES `int16`(4659)、workflow 全套参数，修正 DM `--charset` 示例与默认 gbk 不符。② 新增 `core.dual.parameter_report()` 并并入 `parity_report()`：`/api/unload`、`/api/dm/recover` 的转发键常量化（补 `BLOCKS`/`SEGHD`），CLI 白名单与 Web 转发键一旦不等即产生 `parameter_drift`，原来 `ok=true` 只看两端是否存在、看不见参数丢失。③ DM 两条解码路径对齐：`LAYOUT=dmdul` 曾硬编码 utf-8 且忽略 `CHARSET=`，Web 直接扫描还用 `dmdul` 默认而 CLI 默认 `real`；现在两条布局、CLI/Web 两端共用同一 charset/layout，固定 `char(n)` 也统一返回文本。④ MySQL 字符集入口对齐：binlog 原先 7 处硬编码 utf-8，改走 `mysqlrec.decoders.decode_text`/`decode_text_strict` 的单一 codec 表，`CHARSET=` 贯通 `binlog`/`myflash`/Web。⑤ workflow CLI 帮助补齐全部 23 个 KEY、删除 `pgrec/recover.py` 中与 `att_align_pointer` 语义不一致的死 `_align_up`、历史报告加「该版本时点」限定。`tests/test_alignment.py` 14 用例把上述漂移变成可失败的回归。612 测试全绿（skipped=10） |
| v2.2k++++++++ | **恢复结果详细台账 + 页面入口收敛**：修复「平台成功恢复的数据没有详细记录」。`core/recovery_store.py` 升级为持久化台账，CLI `run()` 的 `finally`、Web `ApiHandler.handle()` 统一钩子、后台 `JobManager` 成功分支三处入口自动落账，成功响应回带 `recovery_id`；每次写 `<run_dir>/manifest.json` + 人类可读 `manifest.txt` 与全局 `ledger.jsonl`，逐笔登记源文件（path/size/mtime/head_md5）、每个输出文件（path/size/行数/全量或首 1MiB md5）、引擎/动作/入口/库表/恢复行数/脱敏参数/耗时/任务 ID。新增 `aidbm recoveries [--id ... --format json]`、`POST /api/recoveries`、Web「恢复记录」面板与工作台摘要，并登记为 `platform.recoveries` 能力同步进 `core.dual`（`/api/dual` 桥接的 `ID`/`ENGINE`/`ACTION` 过滤真实生效）。同时处理「页面上看不懂的功能项」：`双入口 · v2.2k` 分组的能力对照表 / 一致性自检 / 通用命令台从工作台导航移除，仅保留 `/api/dual*` 与 `aidbm dual|admin parity` 底层能力；业务侧的目录盘点 / 统一恢复调度 / 无字典直挖改名为「恢复调度」分组。`tests/test_recovery_ledger.py` 14 用例覆盖三条入口落账、脱敏、大文件 head-hash、manifest、CLI/Web/桥接查询、UI 与底层对齐。`aidbm recoveries --backfill` 可回溯补录台账建立前的历史运行目录（`status=legacy` / `origin=backfill`，明确标注当时未记录的源文件/参数/行数，不编造）。626 测试全绿（skipped=14） |
| v2.3 | **生态分发（MCP + Skills 上架）**：新增 `mcp/` 包，把 `core.dual` 的 95 个能力逐个映射为 MCP 工具（`aidbm_<capability>`，另加 `aidbm_capabilities` / `aidbm_tool_schema` / `aidbm_parity` 三个自描述元工具），纯标准库实现 JSON-RPC 2.0，支持 stdio / streamable HTTP / 旧版 SSE / Bearer 鉴权 / `/healthz`，写类能力保留 `confirm="1"`；`tools/gen_skills.py` 按 `core.capabilities` 生成 22 个能力技能 + 1 个路由技能（`SKILL.md` + 统一执行器 + 参数全表），`--check` 在 CI 拦截"能力改了技能没跟"的漂移；`tools/pack_assets.py` 一键产出 WorkBuddy 上架包（23 个 zip + 连接器模板 + 能力↔工具清单）。修 `core.dual.invoke` 把 `NAME=` 当协议元键丢弃的真实缺口（三端参数透传对齐）、`aidbm mcp` 子命令与 CLI/Web 双入口自检同步。**真机验证（171：Oracle 19c PDB / KES V9R3C011 / PostgreSQL 16.9 / MySQL 8.0.46 / DM8；170：Oracle 19c / KES V9R1C001B0030 / DM8 双实例 / MySQL 双实例，文件级 + MCP 端到端）**：Oracle 1200 活行+300 删除行（字典/OBJ/DDL 三路）、KES 858 活+142 删除、PG 1091 活+109 删除、MySQL SDI 3 行、DM 545 对象全部与 SQL 真值逐项一致；过程中修掉两个真实缺口——`pgrec/wal.py` 缺 PG16 页 magic 0xD118（真机段曾报 0 记录，补后单段解出 1303 插入/1200 行）、`kbdiagnose`/`pgrecover` 仅凭 initdb.conf 判定 TDE 且漏认 `sys_wal`（V9R3C011 声明 sm4 但页可解，改为页探针取证后再拒绝）。170 补充验证：Oracle 20 MB 表空间三路解出 90 活行/100 行且 OBJ 与 ALL=1 逐值一致、dbv 0 错误，KES 活跃 WAL 段 3097 条记录，DM 1,784,476 行、MySQL SDI 2 列↔恢复 6 行，MCP 在 170 上 98 工具全通。170 根分区已 100% 满（Oracle SYSDBA 连接报 OS error 28），SQL 真值对照待清理后补测。668 测试全绿（skipped=14，含 MCP 28 例 + WAL magic 3 例） |

## 文档

完整能力白皮书、命令参考、实战场景、深度测试报告见
[oracle_block_fix/README.md](oracle_block_fix/README.md)（§1–§21）。
MCP 服务与技能包的生成、打包、上架流程见
[`docs/AIDBM_WorkBuddy_上架指导.md`](docs/AIDBM_WorkBuddy_上架指导.md)。

## 仓库结构

| 路径 | 内容 |
|------|------|
| [`oracle_block_fix/`](oracle_block_fix/) | 工具源码（core / repair / recovery / mysqlrec / linux_recovery / cli / web / mcp + 完整白皮书） |
| `oracle_block_fix/mcp/` | MCP 服务端（工具目录 / JSON-RPC / stdio+HTTP 传输） |
| `oracle_block_fix/skills/` | 23 个技能包（由 `tools/gen_skills.py` 生成，勿手改） |
| `oracle_block_fix/dist/marketplace/` | 上架产物（技能 zip / 连接器模板 / 清单） |
| [`oracle_block_fix/DESIGN.md`](oracle_block_fix/DESIGN.md) | 前端设计系统（Warp-inspired，供 AI 编程工具读取） |
| `oracle_block_fix/dist/aidbm` | 离线自包含单文件投送包（68 MB，内置 Python 3.14.3），由 `build_offline.sh` 构建 |
| [`docs/recovery_report.md`](docs/recovery_report.md) | 逐能力矩阵、170/171 真机复验结果、缺陷修复记录与诚实边界 |
| `docs/` | 其余项目文档 |

## 诚实边界

- **已覆写的数据物理上不可恢复**——工具恢复的是"仍在盘上但索引/目录已断链"的数据
- 非 ext4/XFS 文件系统（Btrfs/NTFS）：carve 内容签名可用（FS 无关）
- **XFS 删除文件恢复的物理边界（真机实测结论）**：`xfs_ifree` 会清零 inode 的 extent fork，
  且 XFS 干净卸载会清空日志（不同于 ext4/JBD2）——干净卸载后的 rm 只能靠内容雕刻恢复
  （文件名与结构丢失）；**脏日志（崩溃/断电/fsfreeze 冻结）场景**下日志挖矿为尽力而为路径
  （现代内核 checkpoint 后常无删除前镜像），任何产出均经字节校验后才输出
- XFS live 文件（数据写入后、FS 损坏但 inode 完好）恢复字节精确，`linux-recover scan` 按 magic 自动路由 ext4/XFS
- 加密表空间需 keyring（提供 `is_encrypted` 检测但无 keyring 时明确报错而非虚报）
- **PostgreSQL `pgwal --cols`**：行提取/redo 回放全链可用（真实 PG15/16 WAL 验证：INSERT/UPDATE/DELETE/multi_insert、目录与 auto-catalog 模式、FPI 行恢复）；PG15+ 记录布局（FPI hole_length、bimg_info 位、跨页记录头）已按代际自适应仲裁，金仓 V9 逐记录自动择优；KES 真机复验（V9R1B30@170）：FPI 安全页恢复 8/8、rmgr 编号（Heap2=12/Heap=13/Btree=14）钉死、KES 页头 30/32 字节位移与 itemid 双编码自适应
- **达梦 DM8**：真机校准完成（麒麟实测：行区游走提取 + GBK + 删除标志 + **DECIMAL 精确解码**，活/删行与真值逐字段一致，受控 8 样本全对；负数暂 hex 兜底）
- **MySQL 8.4+ 无内嵌 SDI**（官方 ibd2sdi 同样失败）：需 `COLS=` 手工列描述或从建表 DDL 提取；两者都没有时只能用 `myscan RAW=1` 得到原始记录字节（不可直接导入）
- **金仓 KingBase**：V9R3C011 / V9R1C1B30 已真机实测（目录、WAL、离线页、位移页 raw 取证）；SM4 整库 TDE 加密实例物理恢复不可行，工具检测后明确拒绝而非产出猜测行；其它版本/构建未逐一实测
- **兼容性矩阵（实测）**：CentOS 7（362/362，Python 3.11 便携构建）、Oracle Linux 8.8（python39，全量绿）、麒麟 V10（全量 + Web 复验）——三平台均真机验证
- MySQL 未 FLUSH/checkpoint 的"脏拷贝"可能扫出 0 行（数据尚在 buffer pool）——属拷贝一致性问题，非工具缺陷
- 闪回/versions 恢复受 UNDO 保留期限制（undo 被回收后如实返回 0 行并回退物理路径）
- **无字典降级是取证，不是解码**：`pgcarve` 省略 `--cols`、`myscan RAW=1`、`unload table ALL=1`
  只输出原始字节、页/块偏移与属性数，**不推断列边界与类型**，产出不可直接导入；拿到列布局后
  须用 `--cols` / `COLS=` 重跑。MySQL 每页最后一条记录因堆链终止使用有界字节窗口并已标注
- **DM 离线字典是字节启发式重建**：相邻 cluster 链可能合并成 `SUSPECT` 布局（真机见表 `T`
  78 列且大量重名）；`AUTO=1` 跳过可疑候选、`TABLE=` 打印警告。`confidence` 只衡量行与列布局
  的拟合度，不代表表名归属正确；同一表可复用于多个段（输出已按 `seg<id>` 分文件）
- **KES 位移页**：`pgcarve` 默认 8K 网格扫描支持 30/32 字节头前缀；`--align 1` 字节级预过滤
  按标准 PG 布局版本字节定位，对位移页不保证
- **碎片重装**：PG / DM 页内无全局页号，只能偏移雕刻 + 行级 brute scan；按块内标识符重装
  仅支持 Oracle rdba 与 InnoDB `FIL_PAGE_OFFSET`
- **ASM / 联网能力**：171 无真实 ASM 盘，`asm disk/scan/extract` 对非 ASM 文件如实拒绝，
  完整 file-extent walking 仍为后续工作；`kb update` 依赖外网签名包，内网未测
- **Oracle DDL 绑定不是万能**：DDL 不是最终版时列数不匹配会告警并补空/保留长行，但工具
  **不判断哪一列对应哪一段**；须按 `dataobj#` + 主键/样本人工复核后再导入。XMLTYPE 等
  仍不支持的类型回落自动探测并逐列警告，不声称精确
- **`NCHARSET=` 不自动猜测**：NCHAR/NVARCHAR2 用独立的国家字符集（`AL16UTF16` 在 11g
  真机为 **UTF-16 大端**），与 `CHARSET=` 不同；未给 `NCHARSET=` 时保持历史行为并
  **打印警告**，不静默尝试 UTF-16。BINARY_FLOAT/BINARY_DOUBLE/INTERVAL 已按 133 真机
  11g 字节精确解码，但**需要显式 `DDL=`/`TYPES=`**：`INFER=1` 无法把固定宽度二进制与
  RAW 可靠区分，保持 hex 而不猜；NCLOB 与 CLOB 共用类型码；out-of-row LOB 仅在
  **单文件 11.2.0.4 BASICFILE 且 LOB 索引完整**时重组（见白皮书 §13.23），其余如实回退 hex
- **`INFER=1` 是字节启发式**：只区分 NUMBER/DATE/TIMESTAMP/文本/RAW 的结构特征，
  带置信度与理由；inline LOB、混合形状保留 AUTO。样本取单块行片，**链式行未重组**，
  显式 `DDL=` / `TYPES=` 永远优先。`MATCH=1` 的 `preferred` 只是「类型形状最吻合」的提示，
  段归属仍须按主键/样本复核
- **控制文件对照未真机验证**：171 无控制文件，`ctl parse DIR=` 只有合成用例；目录盘点
  `info <目录>` 已在 171 用 11 个混合文件验证（按文件头识别，不按扩展名）
- **对照文章剩余未实现**：SQL Server / openGauss 引擎、Oracle 归档日志挖掘、原生桌面 GUI
  （当前为 HTTP 单页 Web 控制台）。JSON/TXT 导出、纯预览不写盘、按「段列数 == DDL 列数」
  建议表名已在 v2.2k 补齐；列数相等只是候选建议（`UNIQUE`/`AMBIGUOUS`/`NO_MATCH` 三种状态），
  **不证明表名归属**，仍须按主键/样本复核
- **双入口边界**：94 项能力中 74 个有专用 Web 端点、20 个经 `POST /api/dual` 通用桥可达；
  `--debug` 破坏性钩子（`damage1`/`damage2`/`testmarkdel`）与 `dual` 桥自身刻意不暴露到 Web；
  `/api/session`、`/api/login`、`/api/logout`、`/api/upload` 属 HTTP 协议层能力，无 CLI 等价；
  Web 的会话/授权/上传/异步任务/实例纳管/审计由 `aidbm admin` 提供 CLI 镜像
- **桥的确认清单是人工保守维护**：32 项写/破坏性能力经通用桥需 `CONFIRM=1`；
  `dmfixredo`/`mypitr`/`myflash` 的写动作用显式 `APPLY`/执行参数开启，故不在清单内；
  `PROBE_ONLY=1` 只读探针豁免。清单不是完整安全模型，专用端点仍靠授权 + UI 确认
- **预览是采样不是全量**：`PREVIEW=1` 默认最多 20 行（`PREVIEWLIMIT=` 可调），
  `preview_truncated=true` 表示被截断；要完整数据请用导出模式
- **列数匹配仍是启发式**：同一 DDL 被多个段命中时这些段一律降级为 `AMBIGUOUS` 并给
  `reason` / `shared_segments`；`UNIQUE` 只表示「一个 DDL、只被一个段命中」，不证明归属
- **授权保护**：`licverify` 对绑定其它机器或自生成密钥如实拒绝；`cvn`/`fno` 在真实 Oracle
  布局未字节校准（仅 synthetic legacy 头可用），工具拒绝未验证写而非猜测偏移

---

*标注为「实测」的能力均配套可复现的自动化测试与故障演练；未测项已在文中明确标注。*
*恢复操作请务必先复制副本 / 冻结源介质，并在外部介质上输出结果。*
