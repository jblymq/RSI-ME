# query — 查询协议（只读）

有 Skill 时：优先 `awa status` + 台账只读查询（M1+ 提供 `query` 子命令）；当前用 Markdown 视图直接回答。

无 Skill 时（任何 Agent）：

1. 读档案根 `AGENT_INDEX.md`（用途/覆盖/项目/最近 7 天/规则域/路由）。
2. 按需读 `daily/YYYY/MM/DD.md`、`projects/<id>/{overview,artifacts}.md`、`workstyle/<domain>.md`。
3. 产物文件打开 `projects/<id>/files/` 库内副本；原路径仅用于溯源。
4. 返回带日期、版本、来源的答案；**无匹配明说「无记录」**，不重扫历史、不猜。

禁止：直接读 `meta/*.db`（除 `status`/指定只读命令）、把整个档案载入上下文、读取他人任务未授权的 private 材料。
