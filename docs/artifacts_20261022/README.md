# 2026-10-22 验证产物

| 文件 | 来源 | 说明 |
|---|---|---|
| oracle_online_undo_insert.sql | 133 `/tmp/ora_cli10/undo_insert.sql` | 在线闪回 undo（AIDBM_T2，3 行） |
| oracle_offline_block_rows.csv | 133 `/tmp/table_130_rows.csv` | 离线块恢复（块 130-145，207 行含删除行） |

其余产物保留在测试机：
- MySQL: 139 `/tmp/rany_out/undo.sql`（14 条 INSERT）
- 达梦: 137 `/tmp/z2.sql`、`/tmp/z2.csv`（198 行 / 17 删）
