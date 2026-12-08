# Backlog（工程改进清单）

> 条目是数据：状态只能取 `proposed / approved / in_progress / done / blocked / rejected`。
> 领活只领 `approved` 且无阻塞的条目；完成即改状态并在提交正文写验收命令。
> 状态变更由人批准（含用户一句话放行）；定时任务无权修改本文件。

## approved

- [ ] ENG-001 M1 采集：ZCode 适配器（只读快照 + 游标 + 批次），合成库通过后真实库只读预演。验收：`pytest tests/test_zcode_adapter.py` + 真实预演回执。
- [ ] ENG-002 M2 提炼：批次输入契约 + 候选校验入库（无模型也能跑元数据模式）。验收：`pytest tests/test_pipeline.py`。
- [ ] ENG-003 M3 视图：日报九节模板渲染 + 项目页 + `lint --links` 双链检查。验收：黄金文件对比绿。

## proposed

- [ ] ENG-010 Claude/Cursor 适配器（依赖 ENG-001 的批次结构）。
- [ ] ENG-011 规则七域迁移脚本（旧 SKILL.md → legacy_candidate，dry-run 报告先行）。
- [ ] ENG-012 本地 FTS5 检索视图（可重建索引）。
- [ ] ENG-013 变更审批包（规则/主版本/举证的差异包，批准后应用）。

## blocked

（无）

## done

- [x] ENG-100 M0 骨架：AGENTS/工程文档/awa CLI（probe/status/lint/render）/锁/回执/不变量/合成样本测试。验收：`make check`。
