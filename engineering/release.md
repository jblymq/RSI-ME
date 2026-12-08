# Release 记录

> 每次发布：版本、日期、包含提交范围、门禁结果（实际命令输出摘要）、批准人。
> 定时入口只运行本文件最新记录的版本。

## v0.1.0-M0 — 2026-12-08

- 范围：工程骨架 + awa CLI（probe/status/lint/render）+ 台账 schema + 锁/回执 + 不变量检查 + 合成样本测试。
- 门禁（实际输出，2026-12-08）：
  - `make check`：`25 passed in 0.11s` + `lint: ok`（links/abs_paths/secrets/skill_name/schema 全 ok）
  - `make probe`：`status=needs_review`（config absent 属预期），`out_writable=ok`，回执落 `.awa-probe/receipts/`
- 边界：未接任何真实数据源；`archive_root` 需显式配置；Skill references 中标注「未实现」的流程不可用。
- 批准：jblymq（本会话指令「开始实现」）。
