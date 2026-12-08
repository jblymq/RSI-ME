# ledger — 台账与游标

## 边界

- `archive/meta/archive.db` 是唯一事实源；视图（daily/projects/index）只是投影，可随时重建。
- 单写者：持有 `meta/runtime/lock` 才能写；读操作不加锁。
- 游标只随事实在同一事务里推进；`collect` 不推进游标。
- schema 变更必须升 `contract_version` 并附迁移脚本（`meta/runtime/migrations/`），先备份再执行，失败可回滚。

## 不变量

1. DDL 可重复应用（幂等）；`PRAGMA foreign_key_check` 恒空。
2. `artifact_preferred.version_id` 必须属于同一 `artifact`（跨产物主版本被 CHECK 拒绝）。
3. `archive_state IN (stored, incomplete)` 时 `snapshot_ref/archive_hash/archive_verified_at` 非空；`reference_only` 不得携带库内路径。
4. 事件 ID 确定性生成：同 `(source_instance, locator, anchor, kind, normalized_title)` 重算一致。
5. 回执写入同一事务；无回执的运行视为未发生。

## 守卫测试位置

- `tests/test_schema.py`（幂等/约束/外键）、`tests/test_receipt.py`。
