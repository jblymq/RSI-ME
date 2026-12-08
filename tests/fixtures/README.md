# fixtures（合成样本，禁止真实数据）

M1 起按 `docs/detailed-design.md` §15.1 落地：

- `zcode_mini.sqlite` — 正常会话、子会话、跨日、删除标记、重复 part
- `claude_midnight.jsonl` — 跨夜、截断行、注入标签、sidechain
- `cursor_no_ts.jsonl` — 无消息时间、父子目录、缺项目映射
- `secrets.jsonl` — 12 类假凭据（扫描器须全链路 0 命中）
- `same_task_two_sources/` — 同任务跨端不重复计数
- `artifact_overwrite/` — 产物覆盖后旧证据标 stale

M0 的测试全部在 `tmp_path` 内即时构造，无需本目录文件。
