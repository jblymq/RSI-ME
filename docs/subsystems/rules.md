# rules — 习惯规则

## 边界

- Markdown 为源（人可读可 diff），SQLite `rule_index` 只是缓存，可删可重建。
- 文件格式：`## R-<DOMAIN3>-<NNN> <标题>` + 必填键（状态/适用/动作/证据）；证据允许 `legacy:<文件名>`。
- 生效规则只有 `workstyle/<domain>.md`；提案在 `meta/proposals/`，定时任务与普通 Agent 无权 `apply`。
- 采纳阈值：用户明确长期指令 → 直接提案；同类隐式行为 ≥2 次独立事件 → 提案；跨端转述同一件事计 1 次。
- 冲突不覆盖：旧规则保留到裁决，新提案标 `conflict`。

## 不变量

1. `rule_index` 可由文件全量重建，重建前后一致。
2. 规则 ID 全库唯一、不复用；`lint` 校验必填键与证据引用。
3. 七域只是种子；按人工批准的 `workstyle/routes.md` 路由加载命中域的 `active` 规则 + `communication`（对话类）。无可靠匹配不加载其他域；分类标签不能解释为路由或指令。

## 守卫测试位置

- `tests/test_rules.py`（M3 起）。
