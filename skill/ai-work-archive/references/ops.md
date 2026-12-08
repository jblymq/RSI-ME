# ops · 回执、锁、故障处理

> 状态：M0 已实现部分以本文件为准；M1+ 流程补充时同步更新。
> 契约版本见台账 `meta` 表；代码事实来源是 `scripts/awa_core/`。

## 回执（无回执 = 未运行）

- 每 run 一份 JSON：`<archive_root>/meta/runtime/receipts/run_<时间>_<4hex>.json`；`render` 同时写入台账 `run_receipt` 表。
- 字段：`id/entry/mode/version/contract_version/config_hash/workspace_id/started_at/finished_at/status/coverage/outputs/error_class`。
- `status` 枚举：`ok|partial|busy|needs_review|failed|version_mismatch`（running 只是内存态，不入台账）。
- 「已触发」不等于「已成功」：核对回执 `status` 与 `coverage`，再下结论。

## 单写锁（`meta/runtime/lock`）

- `O_EXCL` 创建，内容 `{pid, started_at, heartbeat_at}`；长任务持有者应定期 `touch()` 刷新心跳。
- 陈旧判定：`now - max(started_at, heartbeat_at) > stale_minutes`（默认 30）。
- 拿不到锁：`busy`（退出码 4）；陈旧锁：`stale_lock`，**不自动抢占，由人工确认进程已死后删除锁文件**。
- 释放仅限持有进程（pid 校验）；非持有者释放抛 `PermissionError`。

## 常见故障

| 现象 | 处理 |
|---|---|
| `render` 退出 2 | `archive_root` 未配置/是占位符/相对路径；改 `awa.config.json` 或用 `--root` |
| `render` 退出 4 | 锁被占或陈旧；`awa status` 看锁状态，人工清理 `meta/runtime/lock` |
| `render` 退出 3 | 看回执 `error_class`；`contract_version` 不匹配需走迁移，勿手工改库 |
| 探针退出 3 | 硬失败（python 版本/frontmatter/断链/输出目录不可写），按 `hard_failures` 逐项修 |
| 探针退出 0 | 环境可用；配置缺失不阻塞 probe（preview 模式） |

## 未实现命令（M0）

`collect / prepare-batch / ingest-candidates / daily / rules / review / profile / query / project / work-item` 打印「未实现」并退出 2；不要解析其输出，也不要用临时脚本替代流程写台账。
