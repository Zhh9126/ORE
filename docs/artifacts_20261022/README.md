# 2026-10-22 离线验证产物包

本目录是"一条命令 → 恢复数据"在四个引擎上的实际输出，可直接在其它环境回放验证。

| 文件 | 来源 | 内容 |
|---|---|---|
| oracle_online_undo_insert.sql | 133 Oracle 11g 在线闪回 | AIDBM_T2 的 3 条被删行（id 11/7/2），标准 INSERT，可回放 |
| oracle_offline_block_rows.csv | 133 Oracle 离线块恢复 | 数据文件块 130-145，207 行（190 活 + 5 删 + 12 含 3 删） |
| mysql_undo.sql | 139 MySQL 8 recover-any | t_undo 的 14 条 DELETE 反做 INSERT（id 26..195） |
| dm_undo.sql | 137 达梦 8 dmrecover | 快照 198 行 / 17 删的 SQL 回放脚本 |
| kes_tde_note.md | 137 金仓 V9 | 为什么物理不可读（SM4 TDE） |

回放方式：
- Oracle：`sqlplus user/pwd@//host:1521/sid @oracle_online_undo_insert.sql`
- MySQL：`mysql -h host -P port -u user -p db < mysql_undo.sql`（删表名按需替换）
- 达梦：`disql /nolog` 后 `conn ...` + `start dm_undo.sql`（或管道喂入）

注意：这些是"恢复到副本表"的模板，先 `create table xxx like ...` 再改表名，避免污染线上表。
