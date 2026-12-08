# audit — 体检与纠错（lint 已实现，纠错 M3+）

## 已实现（v0.1.0-M0）

`awa lint` 检查：Markdown 内链与双链完整性、skill 包零家目录绝对路径、凭据扫描（fixtures 除外）、SKILL frontmatter 同名、schema 幂等自检。
lint 与 pytest 共用 `awa_core/invariants.py`（守卫单一来源）。

## 未实现

纠错/撤回流程：变更审批包（差异包 → 人批准 → 应用/回滚）。批准前不动正式记录；误存敏感数据的清理走受限流程，不以「追加日志」为由保留。
