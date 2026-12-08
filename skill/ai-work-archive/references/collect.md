# collect — 采集与批次（M1+，未实现）

设计要点（实现时以 detailed-design §6/§8 为准）：

1. 逐源 probe → 快照（数据库类源用 `Connection.backup()`，`mode=ro`；失败即 `needs_snapshot`）→ 增量读 Units。
2. 过滤流水线：白名单 → 排除自动化自身 → 排除注入行 → 凭据扫描裁除 → 截断 → 生成批次输入。
3. `collect` 不推进游标；批次 `upper_bound` 固定；窗口重叠默认 30 分钟靠 raw_ref 唯一约束去重。
4. 退出码：5=partial（单源失败照常出报告），6=needs_review。

当前状态：未实现。本文件存在的目的是让实现者不需要回翻设计总稿。
