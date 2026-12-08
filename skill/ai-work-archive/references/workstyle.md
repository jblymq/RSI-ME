# workstyle — 习惯规则

## 文件格式（Markdown 为源）

```markdown
---
domain: debugging
schema: 1
updated: 2026-12-08
---

## R-DBG-003 先建红色反馈回路
- 状态: active
- 置信度: high
- 适用: 出现报错、性能退化、间歇故障
- 动作: 先用一条命令稳定复现，再定位根因
- 例外: 一眼可见的小错直接修
- 证据: evt_20261026_1a2b（或 legacy:旧文件名）
- 最近确认: 2026-12-07
- 标签: reproduce, cause-first
```

## 域（7 个）与加载

communication / planning / debugging / verification / delivery / collaboration / engineering。
按任务域 + communication 加载 `active` 规则；**禁止默认全量加载**。

## 采纳与变更

- 阈值：明确长期指令 → 直接提案；≥2 次独立事件 → 提案；跨端转述计 1 次。
- 提案落 `meta/proposals/`；`apply` 需人批准，定时任务无权执行。
- 冲突：旧规则保留，提案标 `conflict`。
