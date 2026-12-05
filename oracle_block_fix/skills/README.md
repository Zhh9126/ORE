# AIDBM Skills（自动生成）

> 由 `tools/gen_skills.py` 按 `core.capabilities.CAPABILITIES` 生成，共 22 个能力技能。**请勿手工编辑**，改文案请改生成器。

每个技能 = `SKILL.md`（触发词/流程/参数/输出契约/诚实边界）+ `scripts/aidbm_call.py`（统一执行器）+ `references/params.md`（参数全表）。

## 技能清单

| 技能 | 能力 ID | 引擎 | MCP 工具 | CLI |
|------|---------|------|----------|-----|
| `aidbm-oracle-unload` | `oracle.unload` | Oracle | `aidbm_oracle_unload_table` | `unload table` |
| `aidbm-oracle-dicttables` | `oracle.dicttables` | Oracle | `aidbm_oracle_dict_tables` | `dict tables` |
| `aidbm-oracle-ctlparse` | `oracle.ctlparse` | Oracle | `aidbm_oracle_ctl_parse` | `ctl parse` |
| `aidbm-oracle-scantab` | `oracle.scantab` | Oracle | `aidbm_oracle_scantab` | `scantab` |
| `aidbm-oracle-online` | `oracle.online` | Oracle | `aidbm_recovery_any` | `recover-any` |
| `aidbm-mysql-myscan` | `mysql.myscan` | MySQL/InnoDB | `aidbm_mysql_scan` | `myscan` |
| `aidbm-mysql-flashback` | `mysql.flashback` | MySQL/InnoDB | `aidbm_mysql_flash` | `myflash` |
| `aidbm-pg-pgtables` | `pg.pgtables` | PostgreSQL | `aidbm_pg_tables` | `pgtables` |
| `aidbm-pg-pgrecover` | `pg.pgrecover` | PostgreSQL | `aidbm_pg_recover` | `pgrecover` |
| `aidbm-pg-pgwal` | `pg.pgwal` | PostgreSQL | `aidbm_pg_wal` | `pgwal` |
| `aidbm-kingbase-auto` | `kingbase.auto` | 金仓 KingBase | `aidbm_kb_recover` | `kbrecover` |
| `aidbm-dm-scan` | `dm.scan` | 达梦 DM | `aidbm_dm_scan` | `dmscan` |
| `aidbm-dm-recover` | `dm.recover` | 达梦 DM | `aidbm_dm_recover` | `dmrecover` |
| `aidbm-fs-scan` | `fs.scan` | Linux 文件系统 | `aidbm_fs_scan` | `linux-recover scan` |
| `aidbm-fs-carve` | `fs.carve` | Linux 文件系统 | `aidbm_fs_carve` | `linux-recover carve` |
| `aidbm-fs-lsof` | `fs.lsof` | Linux 文件系统 | `aidbm_fs_lsof` | `linux-recover lsof` |
| `aidbm-fs-image` | `fs.image` | Linux 文件系统 | `aidbm_fs_image` | `linux-recover image` |
| `aidbm-platform-web` | `platform.web` | 平台 | `—` | `web  (0.0.0.0:8080)` |
| `aidbm-platform-dual` | `platform.dual` | 平台 | `—` | `dual list |  dual` |
| `aidbm-platform-recoveries` | `platform.recoveries` | 平台 | `aidbm_platform_recoveries` | `recoveries` |
| `aidbm-platform-mcp` | `platform.mcp` | 平台 | `—` | `mcp` |
| `aidbm-platform-skills` | `platform.skills` | 平台 | `—` | `python tools/gen_skills.py` |

## 安装到本地技能目录

```bash
# 用户级（所有工作区可见）
cp -r skills/aidbm-* ~/.codebuddy/skills/
# 或 WorkBuddy
cp -r skills/aidbm-* ~/.workbuddy/skills/
```

## 打包上架

```bash
cd skills && zip -r ../dist/skills/aidbm-oracle-unload.zip aidbm-oracle-unload
```

批量打包见 `docs/AIDBM_WorkBuddy_上架指导.md`。
