# adapters — 来源适配器

## 边界

- 只读：任何适配器不得写、checkpoint、迁移客户端数据库或文件。
- 数据库源必须先做一致性快照（`Connection.backup()` 到临时目录，`mode=ro` 打开）；拿不到快照就返回 `needs_snapshot`，不读主库。
- 不支持的格式/版本返回 `unsupported`，不猜。
- 键前缀白名单（Cursor `secret|` 等凭据空间永久排除）；禁止 `SELECT *`。
- 输出 `Unit`：`source/session_ref/unit_ref/revision/ts/ts_precision/role/text/tool_facts/cwd_hint/parent_ref/raw_locator`；缺时间标 `file_mtime/unknown`，不伪造。

## 不变量（对应 tests/test_invariants.py 或适配器测试）

1. 适配器模块与测试文件中不得出现真实家目录绝对路径（用 `~` 或 fixture 参数）。
2. `iter_units` 产出的 `unit_ref` 在同会话内唯一且稳定（重读不漂移）。
3. 快照失败必须抛 `SnapshotUnavailable`，由调用方转 `partial` 状态，绝不退化为直接读主库。

## 守卫测试位置

- `tests/test_adapters.py`（M1 起）；通用断言复用 `awa_core/invariants.py`。
