# Release 记录

> 每次发布：版本、日期、包含提交范围、门禁结果（实际命令输出摘要）、批准人。
> 定时入口只运行本文件最新记录的版本。

## v0.1.1-M0 — 2026-12-08（契约 v2，审计修正）

- 范围：审计发现项全量修复——§5.2 枚举落为 CHECK 约束（12 条）、连接启用 WAL、`locators.db` 独立库、锁心跳 + 持有者校验、`AWA_ROOT`/家目录配置回退链、probe 退出码对齐 §13.1（0/3）、status 锁改读档案根、未实现命令显式 stub（退出 2）、`lint --strict`、设计文档 §4/§5/§12 同步、新增 references/ops.md 与 fixtures/golden 说明。
- 升级说明：契约 v1→v2（v1 库无枚举约束，会被版本检查拒绝；无存量数据，直接重建）。
- 门禁（实际输出，2026-12-08）：
  - `make check`：`36 passed in 0.15s` + `lint: ok`
  - 重建 `.archive-test`（v2）后 `render` ok；`status` 锁状态读档案根；`probe` 退出 0（status ok）；`daily` → 「未实现」退出 2
  - 实测：`journal_mode=wal`、`contract_version=2`、12 条 CHECK、`meta/locators.db` 存在
- 批准：jblymq（本会话指令「全部修改并测试」）。

## v0.1.0-M0 — 2026-12-08

- 范围：工程骨架 + awa CLI（probe/status/lint/render）+ 台账 schema + 锁/回执 + 不变量检查 + 合成样本测试。
- 门禁（实际输出，2026-12-08）：
  - `make check`：`25 passed in 0.11s` + `lint: ok`（links/abs_paths/secrets/skill_name/schema 全 ok）
  - `make probe`：`status=needs_review`（config absent 属预期），`out_writable=ok`，回执落 `.awa-probe/receipts/`
- 边界：未接任何真实数据源；`archive_root` 需显式配置；Skill references 中标注「未实现」的流程不可用。
- 批准：jblymq（本会话指令「开始实现」）。
