# ledger — 台账与游标

## 边界

- `archive/meta/archive.db` 是唯一事实源；视图（daily/projects/index）只是投影，可随时重建。
- 单写者：持有 `meta/runtime/lock` 才能写；读操作不加锁。
- 游标只随事实和必要的可重放待核对记录在同一事务推进；未持久化时该源游标不动，`collect` 不推进游标。
- schema 变更必须升 `contract_version` 并附迁移脚本（`meta/runtime/migrations/`），先备份再执行，失败可回滚。

## 不变量

1. DDL 可重复应用（幂等）；`PRAGMA foreign_key_check` 恒空。
2. `artifact_preferred.version_id` 必须属于同一 `artifact`（跨产物主版本被 CHECK 拒绝）。
3. `archive_state IN (stored, incomplete)` 时 `snapshot_ref/archive_hash/archive_verified_at` 非空；`reference_only` 不得携带库内路径。
4. M1 身份映射按 `(source_instance_id, locator, anchor, fact_slot)` 查找；标题、类型、日期、标签变化不能改 ID。同锚点多事实必须有稳定子锚点或人工分配槽，不能按候选序号分配。
5. M2 正式目录版本仅由人工入口发布；归类追加记录与事实独立，游标不等待分类审批。
6. 回执写入同一事务；无回执的运行视为未发生。

## 守卫测试位置

- `tests/test_schema.py`（幂等/约束/外键）、`tests/test_receipt.py`。
