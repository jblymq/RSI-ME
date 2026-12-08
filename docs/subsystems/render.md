# render — 视图渲染

## 边界

- 渲染器是纯模板 + SQL：不调用模型、不读原始来源、不产生新事实。
- 只写生成区（daily/projects/index/profile 的 md）；`notes.md`、`workstyle/` 生效规则、`reviews/` 核准件永不触碰。
- 空日与失败是两种结果：完整扫描无活动才允许「空日报」；失败必须标缺口。
- Obsidian 兼容：文件名=ID、双链与 frontmatter 由渲染器生成；`lint --links` 保证 0 死链。

## 不变量

1. 同一事实快照、分类版本、归类流水上界、可见范围和模板版本 → 渲染输出一致（显式运行时间除外）。先过滤权限再统计和生成双链；未分类事实仍进日报，分类候选不进生效索引。
2. 删除全部生成视图后 `render --all` 可从台账完整复原。
3. 每页 frontmatter 含 `type/date|period/project/ids`。

## 守卫测试位置

- `tests/test_render.py`（M3 起，黄金文件对比）；通用断言复用 `awa_core/invariants.py`。
