# 个人 AI 工作档案：开源与规范调研

- 日期：2026-12-08（所有信源均为当日访问，另有标注除外）
- 调研问题：
  - Q1 `nashsu/llm_wiki` 的信息结构、更新流程、增量与溯源、共享状态、许可，哪些可复用？
  - Q2 `anthropics/claude-quickstarts/managed-agents/knowledge-wiki` 的架构、写入并发、冲突处理、溯源、限制，哪些可复用？
  - Q3 Agent Skills 规范与各客户端对技能目录、渐进披露、脚本执行的约定是什么？

## TL;DR

- **llm_wiki**：三层（不可变原文 / LLM 维护页面 / schema）+ `purpose.md`、`schema.md`、`index.md`、`log.md`；SHA-256 判未变即跳过；每页 `sources: []` 回指原文；删源级联清理；串行队列与 review 队列。GPL-3.0，代码不宜并入闭源产品，**结构与机制可借鉴、不复制代码**。
- **knowledge-wiki**：Managed Agents 上的教学 notebook；extractor → resolver → analyzer → organizer 流水线（部分页面有并发写入）；`_schema.md`、`_index.md`、`escalations.md`；事实带 `[source | as-of]`、`valid_from/valid_to`、冲突与 superseded 标记；查询为只读 session 并逐条引用。**README 自认最忙实体页约 5% 行会被覆盖**，高可信场景不可直接照搬；依赖 beta 平台与保留期限制。
- **Agent Skills 规范**：`name` 必须与目录同名（小写/数字/连字符，≤64）；`description` ≤1024；正文建议 <500 行，资源按需加载，引用保持一层深。Claude Code 文档确认 `~/.claude/skills/` 与 `.claude/skills/`、`${CLAUDE_SKILL_DIR}`、脚本"执行而非加载"。
- **对本设计的三条硬结论**：① 原始层与生成层必须分离，溯源是硬约束；② 写入必须单写者 + 事务 + 冲突显式，不能让多个模型并发改同一页面；③ 技能包只装操作手册/脚本/模板，个人数据与规则另存，避免 GPL/隐私/体积问题。

## 详细结论

### Q1: nashsu/llm_wiki（v0.6.13，最新提交 e08cfce，2026-10-21）

- **结论**：适合作为"本地、多格式、单人长期维护"的结构范本；不适合直接复用其代码。
- **证据**：

| 结论要点 | 来源 | 类型 |
|---|---|---|
| 三层结构：`raw/sources/` 不可变、`wiki/` 由 LLM 维护、`purpose.md` + `schema.md` 定目标与规则 | [README 项目结构](https://github.com/nashsu/llm_wiki#project-structure) | 一手 |
| `wiki/` 含 `index.md`、`log.md`、`overview.md` 与 entities/concepts/sources/queries/synthesis/comparisons | 同上 | 一手 |
| YAML frontmatter + `[[wikilink]]`，可直接作 Obsidian vault | 同上 | 一手 |
| 摄入为两段 LLM 调用（分析 → 生成页面/索引/日志）；持久化串行队列、崩溃恢复、重试 3 次 | [README](https://github.com/nashsu/llm_wiki) | 一手 |
| SHA-256 判未变即跳过；每页 `sources: []` 回指原文；删源级联清理共享页与死链 | 同上 | 一手 |
| 本地 API `127.0.0.1:19828` + 内置 MCP；外部 skill 默认只读；串行 ingest 避免并发写 | [README API/MCP](https://github.com/nashsu/llm_wiki#local-http-api--mcp-server--ai-agent-skill) | 一手 |
| LICENSE 为 GPL-3.0；GitHub API 因文件头版权行标为 NOASSERTION，以 LICENSE 正文为准 | [LICENSE](https://github.com/nashsu/llm_wiki/blob/main/LICENSE) | 一手 |
| star 22,152（仅作背景，不作质量依据） | GitHub 页面 | 二手 |

- **与其他信源的矛盾与取舍**：独立 skill 仓库（`llm_wiki_skill`）称"v1 无写接口"，而主 README 已有 PATCH review/chat，存在版本漂移；**以主仓 README 为准，并把"外部写入默认关闭"作为本设计的默认**。
- **可复用**：三层分离、purpose/schema、哈希增量、sources 溯源、级联删除、串行写入、review 队列。
- **不照搬**：GPL-3.0 代码；桌面全家桶与图聚类算法；本机免 token 的开放模式。

### Q2: anthropics/claude-quickstarts/managed-agents/knowledge-wiki（目录最近提交 4a4224b，2026-11-06）

- **结论**：适合借鉴"先提取、再合并、最后整理"的流水线与冲突保留；不适合作为高可信个人档案的直接实现。
- **证据**：

| 结论要点 | 来源 | 类型 |
|---|---|---|
| 运行在 Claude Managed Agents（beta）的 memory store；一个 session 执行一条消息定义的 dynamic workflow | [README](https://github.com/anthropics/claude-quickstarts/tree/main/managed-agents/knowledge-wiki) | 一手 |
| 每批 extractor → 1 个 resolver 补最高优先缺口 → 每批 analyzer 核对 → 1 个 organizer 合并去重、补索引 | 同上 | 一手 |
| 知识格式为 Markdown + YAML + `[[wikilinks]]`；根 `_index.md`、`escalations.md`、`SKILL.md`、`_schema.md`；entities/relations/metrics/open_questions 分目录 | 同上 | 一手 |
| 事实尾带 `[source \| as-of]`；`valid_from/valid_to`、`CONFLICT`、superseded 保留旧值；memory 版本可回滚 30 天 | [notebook](https://github.com/anthropics/claude-quickstarts/blob/main/managed-agents/knowledge-wiki/distill_documents_into_knowledge_wiki.ipynb) | 一手 |
| 查询为全新只读 session，逐条引用；可与"直接搜原文"基线对比质量与成本 | README | 一手 |
| **最忙实体页约 5% 行会被覆盖**（多写者 read-then-merge 的已知代价） | [README L92-L93](https://github.com/anthropics/claude-quickstarts/blob/main/managed-agents/knowledge-wiki/README.md#L92-L93) | 一手 |
| 教学样例区分可信控制与不可信输入；网页检索有独立开关，不能把样例视作本地运行或数据不出站的证明 | [README](https://github.com/anthropics/claude-quickstarts/tree/main/managed-agents/knowledge-wiki)、[notebook](https://github.com/anthropics/claude-quickstarts/blob/main/managed-agents/knowledge-wiki/distill_documents_into_knowledge_wiki.ipynb) | 一手 |
| 仓库 MIT（2023 Anthropic），该目录无独立 LICENSE | 仓库 LICENSE | 一手 |

- **可复用**：`_schema.md` 只种一次、单写者、冲突/失效标记、先查后建、check-what-ran、只读查询、预算闸门。
- **不照搬**：5% 覆盖风险；100KB 单文件；beta 平台锁定与保留限制；"not in the wiki" 当作否定结论。

### Q3: Agent Skills 规范与客户端约定

- **结论**：技能包形态已有稳定规范可依；但"跨 agent 可用"必须按客户端分别验证执行能力，不能只看目录兼容。
- **证据**：

| 结论要点 | 来源 | 类型 |
|---|---|---|
| `SKILL.md` 必填 `name`（≤64，小写/数字/连字符，与父目录同名）与 `description`（≤1024，写清做什么与何时用）；可选 `license`、`compatibility`、`metadata`、`allowed-tools`（实验） | [Agent Skills Specification](https://agentskills.io/specification) | 一手 |
| 渐进披露：元数据约 100 tokens；正文建议 <5000 tokens、<500 行；`references/`、`scripts/`、`assets/` 按需加载 | 同上 | 一手 |
| 引用使用相对路径，保持一层深，避免深层引用链 | 同上 | 一手 |
| Claude Code：用户级 `~/.claude/skills/`、项目级 `.claude/skills/`，逐级向上发现；同名优先级 enterprise > personal > project，技能优先于同名命令 | [Claude Code Skills 文档](https://code.claude.com/docs/en/skills) | 一手 |
| Claude Code：`scripts/` 是"执行，不加载"；`${CLAUDE_SKILL_DIR}` 可在正文与 Bash 规则中展开，便于预批准脚本 | 同上 | 一手 |
| ZCode：用户级 `~/.zcode/skills/`、`~/.agents/skills/`，项目级同理；同名先加载者生效 | 本机 `zcode-configuration-guide` 技能 | 一手（本机文档） |
| Cursor 支持 Agent Skills（编辑器与 CLI） | [Cursor 2.4 更新日志](https://cursor.com/changelog/2-4) | 一手（未在本机实测） |

- **未知项**：Cursor 的具体发现目录与同名覆盖规则，本轮未从 Cursor 官方文档直接确认（抓取时跳转到其他产品文档），**列为待实测**；不同客户端对 `allowed-tools` 的支持不一致，本设计不依赖它。

## 2026-12-08 补充对照：多 Agent 使用与长期记忆

以下只采用当日成功读取的仓库页面或 README。GitHub API 返回 403，MARM 页面超时，r0b0tlab README 返回 404，均不作为依据。

| 来源 | 已核实机制 | 当前设计处理 |
|---|---|---|
| [SwarmVault README](https://github.com/swarmclawai/swarmvault) | 本地 Markdown + 图；检索结果可形成带引用、有大小限制的 context pack；写入可进入 approval bundle；关系区分 extracted、inferred、ambiguous | 采纳有界上下文包、变更审批和关系分级。不引入其多格式全家桶、图数据库或默认云端语义处理 |
| [Nocturne README](https://github.com/Dataojitori/nocturne_memory) | 版本化记忆、人工可回滚、关键词而非向量检索、多 Agent 命名空间、远程访问需 token | 采纳版本回滚、关键词优先和 Agent 隔离。不把记忆写入权直接交给普通 Agent，也不默认开远程服务 |
| [coding-agent-memory 页面](https://github.com/miniLV/coding-agent-memory) | `.vault-meta/` 可重建，wiki 为策展页；loader 按需读取并在无匹配时返回 `NO_MATCH`；候选页需审核才变长期概念 | 采纳可重建索引、策展页与无匹配协议。其自动化写入依赖特定调度器，不照搬 |
| [Mnemon 页面](https://github.com/mnemon-dev/mnemon) | 多运行时共享记忆，但项目/命名存储可隔离；记忆操作与更高权限的行为准入分开 | 采纳共享读取、隔离写入和权限分层。不采用自动遗忘、向量召回或共享二进制数据库 |

这些来源暴露的主要缺口是：其他 Agent 缺少稳定、有界的读取入口；变更没有统一审批包；本地全文检索可重建但尚未定义；远程或 MCP 访问没有独立的只读边界。对应补充见详细设计 §12.5 和 §14。

## 对本设计的落点

| 调研结论 | 设计动作 |
|---|---|
| 来源、生成视图与规则分离 | 原始会话留在各客户端，不复制到档案；本地 SQLite 台账保存获准的结构化事实与 `SourceRef`；`daily/` 和 `projects/<project-id>/overview.md` 为可重建视图；`workstyle/` 为已确认规则 |
| 哈希跳过未变来源 | 采集器对文件/会话片段记指纹，未变不重复抽取；产物版本记指纹可发现覆盖 |
| `sources: []` 回指原文 | 每个 `Event` 必带 `SourceRef`；每个 `Claim` 必带事件与产物版本引用 |
| 单写者 + 队列 | 档案写锁 + 事务提交 + 每源游标只在提交后推进；禁止多 agent 并发写同一视图 |
| 冲突显式 | `CONFLICT`/`superseded` 思路落为：更正事件 + 视图标"需复核"，不静默覆盖 |
| README 自认 5% 覆盖 | 本设计不采用多写者 read-then-merge 更新同一页面；生成区由脚本重写，人工区独立 |
| GPL 与隐私 | 只借鉴结构与机制，不复制代码；个人档案不进技能包、默认不推远端 |

## 本机来源适配：元数据实查（2026-12-08）

核查仅使用目录/文件元数据、SQLite 表与字段、JSONL 键名和结构枚举。下表不含消息、会话标题、实际项目路径或会话 ID；不代表已跑通内容采集。盘点时用 `immutable=1` 避免修改源，**它不是活动数据库的生产采集方式**。

| 来源 | 已验证的结构 | 建议的增量方式与限制 |
|---|---|---|
| ZCode | `~/.zcode/cli/db/db.sqlite` 存在 `session`、`message`、`part`；前者有 `time_updated`、`parent_id`、工作目录相关字段，后两者按会话有 `sequence`。任务索引不是主库，匹配不全。 | 主库先找更新会话，再按消息/片段定位和重叠补扫。两库仍活跃写入；`immutable=1` 对 `part` 聚合曾返回 `database disk image is malformed (11)`，不能作为损坏诊断或完整历史依据。正式接入要验证 WAL 感知的只读方案或一致性快照；普通复制 DB/WAL 两个文件不等于快照。禁止 checkpoint。若客户端只读方案不能保证一致或会写伴随文件且无相关许可，则标该轮不可用。 |
| Claude Code | `~/.claude/projects/<编码路径>/*.jsonl` 采样到 `sessionId`、`uuid`、`parentUuid`、`timestamp`、`cwd`；本机项目索引覆盖有限。 | 可从完整行做偏移续读，配合文件身份、长度/指纹和重扫处理截断/换档；未验证严格只追加及子代理实际存放，不靠目录名定项目。活动注册表及来源未确认的其他 transcript 不纳入默认扫描。 |
| Cursor | `~/.cursor/projects/<hash>/agent-transcripts/...` 的 JSONL 采样中没有消息时间/父节点，父子可参考目录层级；桌面 `~/.config/Cursor/User/globalStorage/state.vscdb` 同时有 `composerHeaders`/`cursorDiskKV` 等，会话与消息时间单位不完全相同，源中还存在凭据键空间。 | 建议先用明确授权的 transcript，缺时间只标会话级或未知；桌面采用定向、受限白名单选择且验证 WAL 一致性，不全库复制或扫描。日志路径/工作区映射不完整，角色枚举未验证，不直接当日报事实。默认排除云缓存与远程记录。 |

## 未知项

- 三端读取结果与实际客户端界面能否逐条对账、跨日时间如何补齐、各版本 JSONL 和 SQLite 兼容、旧日报的安全可回灌范围：均未做内容级或跨版本端到端测试。
- 旧定时任务的实际频率与当前执行提示词：工作区内 `CronList`/`OffPeakList` 为空，未能证实其运行态。
- Cursor 官方技能发现路径：未取得一手文档，需实测。

## 复验命令

```bash
# 1. 许可与结构（只读）
curl -fsSL https://raw.githubusercontent.com/nashsu/llm_wiki/main/LICENSE | head -5
curl -fsSL https://raw.githubusercontent.com/anthropics/claude-quickstarts/main/LICENSE | head -5

# 2. 关键限制原文
curl -fsSL https://raw.githubusercontent.com/anthropics/claude-quickstarts/main/managed-agents/knowledge-wiki/README.md | grep -n -i 'overwrit\|5%\|ZDR\|HIPAA'

# 3. 技能规范
curl -fsSL https://agentskills.io/specification | grep -n 'name\|description\|500'
```

本机复核结果：两份许可证标题分别为 `GNU GENERAL PUBLIC LICENSE` 与 `MIT License`；知识库 README 第 93 行给出约 5% 的覆盖风险，本次 README 检索未命中 ZDR/HIPAA，不以 README 为依据主张该条限制；技能规范可定位到 `name`、`description` 与 `500 lines`。
