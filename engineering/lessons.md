# Lessons（工程教训）

> 格式：规则 → 原因 → 证据 → `Seen N×`（独立天数）。同类 seen≥3 由 `awa lint` 提示升级为规范/守卫测试；是否升级由人决定。

## 活跃教训

- 规则：调用标准库前先确认返回值，别按「应该返回什么」写判断。
- 原因：`Path.write_text()` 返回写入字符数而非 `None`，`write_text(x) is None` 恒假，导致 probe 的 `out_writable` 检查在可写时也报 fail。
- 证据：2026-12-08，`awa_core/cli.py:52`（已修为 try/except）；先有失败测试 `test_probe_writes_receipt` 后修复。
- Seen 1×

## 升级区（进 docs/subsystems 或 tests 守卫）

（暂无）
