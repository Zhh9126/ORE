# ORE Git 分支治理规范

## 1. 唯一研发基线

- 所有 ORE 新研发均以 `master` 最新 HEAD 为唯一基线。
- 功能分支必须从创建时读取到的 `master` SHA 创建；不得从 `main`、旧功能分支或其他仓库分叉。
- PR 的目标分支必须是 `master`。
- `main` 当前不是研发基线。不得将 `main` 合并进 `master`，也不得把新功能提交到 `main`。
- 当前仓库 GitHub 默认分支仍显示为 `main`。需要仓库管理员在 GitHub Settings → Branches 将默认分支切换为 `master`，并在确认部署/发布引用后再归档或同步 `main`。自动化连接当前未提供仓库设置写接口，本次不冒险修改默认分支。

## 2. 分支命名

- 新功能：`feat/<area>-<short-description>-<base-sha7>`
- 缺陷修复：`fix/<area>-<short-description>-<base-sha7>`
- 测试：`test/<area>-<short-description>-<base-sha7>`
- 文档/治理：`docs/<area>-<short-description>-<base-sha7>`

每个分支聚焦一个可独立审查的模块。不得把 AIDBM、AIAUTOOPS 的代码或任务混入 ORE。

## 3. 开工前检查

1. 读取 `master` 最新 HEAD。
2. 检查 ORE 开放 PR、最近合并提交和相同模块的进行中分支。
3. 检查目标源码、调用入口和测试。
4. 如同一模块已有开放 PR，优先评审/补测该 PR；不得复制开发。
5. 若开发期间 `master` 前进，创建 PR 前重新 compare；只在无冲突且可安全快进时更新分支。

## 4. PR 与合并

- PR 必须以 `master` 为 base，并注明基于的 master SHA、功能范围、测试命令和未验证边界。
- 每个行为变更至少包含针对性回归测试；解析器必须覆盖损坏输入、截断、越界和歧义输入。
- 不以 CI 绿色替代真实数据库验收，也不因 CI 尚未完成而隐藏测试状态。
- 只有在无冲突、没有已知恢复正确性缺陷、变更可审查且测试结果透明时才合并。
- 未执行的测试写明“未执行”；合成测试不得标记为真实数据库验证。
- 禁止 force-push 覆盖他人提交；禁止直接向 `master` 写入未审查功能代码。

## 5. 分支保护建议

仓库管理员将默认分支设为 `master` 后，建议对 `master` 启用：
- 禁止 force push 和删除分支；
- PR 合并前要求至少一次审查（可由仓库所有者按实际团队规模调整）；
- 要求分支与最新 `master` 同步；
- CI 作为质量信号；真实数据库验收另行记录，不把合成 CI 误认为生产认证。

## 6. 本次执行记录

- 基线：`47de252c9b8fdd422e0ca20ca147355f3a875026`
- 功能分支：`feat/recovery-scenario-planner-master-47de252`
- PR base：`master`
- 本分支只新增恢复场景规划模块、单元测试及治理文档；不修改源数据库、不执行恢复操作。
