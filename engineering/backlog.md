# Backlog（工程改进清单）

> 条目是数据：状态只能取 `proposed / approved / in_progress / done / blocked / rejected`。
> 领活只领 `approved` 且无阻塞的条目；完成即改状态并在提交正文写验收命令。
> 状态变更由人批准（含用户一句话放行）；定时任务无权修改本文件。

## approved

- [ ] ENG-002 M2 提炼：批次输入契约 + 候选校验入库（无模型也能跑元数据模式）。验收：`pytest tests/test_pipeline.py`。（进度：元数据模式入库、稳定身份、游标推进已实现；模型提炼待模型端点）
- [ ] ENG-003 M3 视图：日报九节模板渲染 + 项目页 + `lint --links` 双链检查。验收：黄金文件对比绿。（进度：元数据日报、项目页、索引、AGENT_INDEX 与双链检查已实现；黄金文件、分类页未做）

## proposed

- [ ] ENG-010 Claude/Cursor 适配器（依赖 ENG-001 的批次结构）。
- [ ] ENG-011 规则七域迁移脚本（旧 SKILL.md → legacy_candidate，dry-run 报告先行）。
- [ ] ENG-012 本地 FTS5 检索视图（可重建索引）。
- [ ] ENG-013 变更审批包（规则/主版本/举证的差异包，批准后应用）。
- [ ] ENG-015 模型模式：`prepare-batch` 脱敏输入 + cart-vllm 提炼 + 候选文件校验，补齐日报第 3–6 节。前置：模型端点与凭据注入方式。
- [ ] ENG-014 可演进分类（详细设计 §14.1）：依赖 ENG-001 稳定身份与 ENG-002 入库；版本化目录、候选聚合、人工发布及历史补标。验收：§15.2 的分类演进、审批和隐私用例。

## blocked

（无）

## done

- [x] ENG-001 M1 采集：三端适配器（zcode/claude/cursor）+ `collect` + 稳定事件身份（契约 v3）+ 逐日回放审计。验收：`make check`；`replay.py --source all --from 2026-08-27 --to 2026-12-08 --commit`（312 个日×源 0 问题）。
- [x] ENG-100 M0 骨架：AGENTS/工程文档/awa CLI（probe/status/lint/render）/锁/回执/不变量/合成样本测试。验收：`make check`。
