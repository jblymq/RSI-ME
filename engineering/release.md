# Release 记录

> 每次发布：版本、日期、包含提交范围、门禁结果（实际命令输出摘要）、批准人。
> 定时入口只运行本文件最新记录的版本。

## v0.2.0 — 2026-12-08（契约 v3：三端采集 → 元数据入库 → 元数据日报）

- 范围：Claude / Cursor 适配器与三端统一单元契约；多源 `collect`（敏感定位进 `locators.db`）；`event_identity` 稳定事件身份；`ingest-candidates` 元数据模式入库并同事务推进游标；`daily` 编排；`render` 全量视图（九节日报、项目页、索引、有界 `AGENT_INDEX`）；`query`、`project list/confirm/rename`；`replay.py --commit` 回填与对账。
- 未实现（如实）：语义提炼与 `prepare-batch`、`rules`、`review`、`profile`、`work-item`、分类目录、正式定时任务。
- 门禁（实际输出，2026-12-08）：
  - `make check`：`81 passed` + `lint: ok`
  - 真实库全量回放：`replay.py --source all --from 2026-08-27 --to 2026-12-08 --commit`，耗时 3m11s，312 个日×源全部 0 问题；台账 884 事件 = 三端会话总数（zcode 717 / cursor 148 / claude 19），111 个项目（全部待确认），3 条游标推进至 12-08
  - 产物体检：217 个页面，104 份日报九节齐全；凭据命中 0、家目录真实路径命中 0；AGENT_INDEX 1,872 字符
  - 稳态入口：`awa daily --date 2026-12-08` 退出 0，三端 ok，新增事件 0（幂等）
- 升级说明：契约 v2→v3（新增 `event_identity`），低版本库会被版本检查拒绝，需重建（无迁移脚本）。
- 已知限制：Cursor 无消息时间，整文件按修改时间归日；日报第 3–6 节为「未启用语义提炼」。
- 批准：jblymq（本会话指令「实现没有实现的，然后完整再测试」）。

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
