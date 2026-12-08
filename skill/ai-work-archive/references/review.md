# review — 举证（M4+，未实现）

生成：`awa review draft --period 2026Q4` 筛选 delivery/bug/decision+done → 组装主张 → 门禁 → draft。
导出：`--approved-only` 才允许对外格式；HTML 自包含、路径哈希化、剔 private。

门禁矩阵（摘要，全文见 detailed-design §11.1）：

| 主张 | 必需证据 |
|---|---|
| 交付了 X | 库内副本重校通过或原来源可访问且版本一致 + verified |
| 修复缺陷 | bug 事件 + 工具实测通过 |
| 提升指标 | 对照基线 + 口径 + 实测数字 |
| 主导/负责 | 人工 notes 或明确指令记录（默认只能写「参与」） |
| 已上线 | 部署/发布回执 |
