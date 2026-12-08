# data-contract — 数据契约

机器可读副本对应 `scripts/awa_core/schema.py`；两者不一致以代码为准并算 lint 失败。

## 关键约定

- `contract_version` 存于台账 `meta` 表；代码与库不一致时拒绝执行（exit 7 语义，M1 起用）。
- 枚举（event.kind/status/actor、sensitivity、availability、evidence.status、claim.review_state、rule.status、run.status）见 detailed-design §5.2，新增必须升版本。
- ID 规则见详细设计 §5.4：M1 按稳定来源身份查找事件，标题、类型、日期和分类不能改变已登记 ID。
- 状态机：事件 planned→in_progress→done/blocked/cancelled；证据 model_claim→located→verified→confirmed，模型永远只能写前两级。
- 游标只随事实和必要的可重放待核对记录同事务推进；`upper_bound` 批次创建时固定。
- `event_identity`（契约 v3）是事件身份的唯一来源：`(来源, 定位, 锚点, 事实槽)` → 事件 ID；元数据模式下锚点为 `session:<会话键>`、事实槽为 `base`。
- M2 的分类目录版本独立于 `contract_version`（详细设计 §14.1）；日常类目增删不改表结构。分类目录当前未实现。

## 当前实现状态

- 已接入：三端采集、元数据入库、元数据日报。未接入：语义提炼（候选文件校验）、分类目录。
