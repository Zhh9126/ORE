# 六类数据库误删除恢复场景矩阵

## 范围与状态定义

本矩阵是 ORE 研发规划与恢复路由契约，不是“所有场景均已实现”的声明。

- **implemented**：仓库已有对应代码入口；仍需按精确数据库版本、数据格式和事故类型验收。
- **partial**：存在部分组件或相邻能力，但端到端闭环/版本覆盖/对象完整性尚未完成。
- **planned**：明确的研发缺口，不得自动执行或显示为已支持。
- **evidence required**：恢复规划前必须探测的真实证据，例如日志连续性、备份链、数据文件、数据字典、Undo 保留窗口和加密密钥。

## 数据库范围

| 引擎 | 统一 ID | 已有恢复底座 | 主要限制 |
| --- | --- | --- | --- |
| Oracle | oracle | Flashback、DBF/堆页、字典、BASICFILE LOB | SecureFile、完整 REDO/PITR、ASM、多版本实测 |
| MySQL | mysql | Binlog 闪回、InnoDB IBD、SDI、Page-Zip/LOB | Binlog 完整性、Undo、复杂 ZLOB、整表端到端 |
| PostgreSQL | postgresql | Heap、WAL、FPI、Timeline/PITR 组件 | 版本资源管理器、TOAST、日志连续性和完整 E2E |
| 达梦 | dameng | MAIN.DBF、SYSTEM.DBF、行解码 | REDO/UNDO、复杂 LOB、DROP/TRUNCATE E2E |
| 金仓 | kingbase | KES heap、WAL、类型/页格式适配 | 跨版本、完整对象恢复、PITR E2E |
| openGauss | opengauss | Astore 部分解析及数组类型 | Ustore/Undo、版本 WAL、完整误删闭环 |

## 事故场景与恢复策略

| 场景 | Oracle | MySQL | PostgreSQL | 达梦 | 金仓 | openGauss |
| --- | --- | --- | --- | --- | --- | --- |
| DELETE | Flashback/Undo；DBF 挖掘 | Binlog 前镜像；IBD 挖掘 | WAL/Heap 死元组 | DBF 删除行；REDO/UNDO 待补 | WAL/Heap | Astore 部分；WAL 待补 |
| UPDATE | Flashback Versions；REDO | Binlog before image；PITR | WAL/PITR；历史 tuple | REDO/UNDO 待补 | WAL 历史镜像待补 | Ustore Undo 待补 |
| DROP TABLE | Recycle Bin；PITR；段挖掘 | 备份+Binlog PITR；孤立 IBD | 备份+WAL PITR；旧 relation | 备份/REDO；DBF 挖掘 | 备份/WAL；旧 relation | 备份/WAL；Astore 部分 |
| TRUNCATE | Flashback Table/Undo 或 PITR | 备份+Binlog PITR | 备份+WAL；旧 relfilenode | 备份/REDO；DBF 残留 | WAL 旧 relfilenode | 备份/WAL |
| DROP DATABASE | 备份+归档 REDO | 备份+Binlog | Base backup+WAL | 备份恢复 | 备份+WAL | 备份+WAL |
| 数据块损坏 | RMAN/镜像/DBF 挖掘 | InnoDB 页修复/备份 | WAL FPI/Heap 页/备份 | DBF 页/备份 | WAL FPI/Heap 页 | WAL/ Astore 页 |
| 数据文件丢失 | 备份/存储快照 | 备份/存储快照 | Base backup/WAL/快照 | 备份/快照 | 备份/WAL/快照 | 备份/WAL/快照 |

## 自动规划的安全规则

1. 不允许仅凭用户选择的事故类型直接执行恢复。
2. 只有显式探测到所需证据，候选路径才标记为 eligible。
3. 只有 readiness=implemented 的候选才允许成为自动建议；partial/planned 只展示缺口和限制。
4. “日志文件存在”不等于日志连续；后续需增加 LSN/SCN/GTID/Timeline 连续性与事务提交状态验证。
5. 物理挖掘结果必须保留页号、偏移、源摘要、对象归属、置信度和校验状态。
6. 任何恢复均先在只读源副本或隔离恢复实例执行；禁止覆盖生产源。
7. DROP、TRUNCATE、DELETE、UPDATE 必须分别建模，不能共用一个“误删”动作。
8. 没有历史备份、日志、Undo、快照或未覆盖的物理残留时，系统必须说明不可恢复边界，不得伪造历史数据。

## 本轮实现范围

`recovery.scenario_planner.plan_recovery()` 提供六类数据库、七类事故的标准化别名、证据校验、候选路径、成熟度分级和安全提示。它只生成计划，不执行 SQL、日志回放、文件写入或生产恢复。
