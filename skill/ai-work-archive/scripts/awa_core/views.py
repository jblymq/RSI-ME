"""视图渲染（元数据模式）：纯 SQL + 模板，不调用模型、不读原始来源、不产生新事实。

同一台账 + 同一批次 + 同一模板版本 → 输出一致（仅 generated 时间戳不同）。
删掉全部生成视图后 render_all 可由台账与批次完整复原。
"""

from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path

from . import collect
from .config import Config, load, resolve_archive_root
from .db import connect, ensure_schema, open_existing
from .schema import CONTRACT_VERSION

TEMPLATE_VERSION = "0.1.0"
MODE_NOTE = "元数据模式（未启用语义提炼）"
SOURCES = (("zcode", "message"), ("claude", "message"), ("cursor", "file_mtime"))
PRECISION_NOTE = {
    "message": "按消息时间戳归日",
    "file_mtime": "来源无消息时间，整文件归到修改日；跨天会话会整体归入最后写入日",
}
NINE = ("今日概览", "按项目", "决策与范围变化", "问题与根因", "产物与版本",
        "待办 / 阻塞 / 待核实", "来源覆盖与缺口", "事件索引（折叠）", "运行信息")
SEMANTIC_NOTE = f"{MODE_NOTE}：本节需要语义提炼，当前不推断、不编造。"


def _iso_ms(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000).astimezone().isoformat(timespec="seconds")


def _cell(value, default: str = "（无标题）") -> str:
    """表格/双链安全：去掉会破坏表格或形成意外双链的字符。"""
    text = re.sub(r"[\[\]|`]", "", str(value if value is not None else "")).strip()
    return " ".join(text.split()) or default


def _proj_link(pid: str, name: str) -> str:
    return f"[[{pid}|{_cell(name, pid)}]]"


def _open(root: Path, create: bool = False):
    root = Path(root)
    db = root / "meta" / "archive.db"
    if create:
        conn = connect(db)
        ensure_schema(conn)
        return conn
    return open_existing(db)


def _load_units(root: Path, batch_id: str) -> list[dict]:
    f = root / "meta" / "batches" / batch_id / "units.jsonl"
    if not f.is_file():
        return []
    return [json.loads(x) for x in f.read_text(encoding="utf-8").split("\n") if x.strip()]


def _project_of(conn, dir_hash: str):
    return conn.execute(
        "SELECT p.id, p.display_name, p.status FROM project_alias a "
        "JOIN project p ON p.id = a.project_id WHERE a.alias=? AND a.alias_type='path_hash'",
        (dir_hash,)).fetchone()


def _day_sessions(root: Path, conn, day: str) -> list[dict]:
    """某日的会话（按来源批次聚合），带项目归属与事件 ID；不读消息原文。"""
    since, until = collect.day_window(day)
    out: list[dict] = []
    for bid, src_id, source in conn.execute(
            "SELECT b.id, b.source_instance_id, s.source FROM batch b "
            "JOIN source_instance s ON s.id = b.source_instance_id WHERE b.window_start=? "
            "AND b.window_end=?", (_iso_ms(since), _iso_ms(until))).fetchall():
        groups: dict[str, list[dict]] = {}
        for u in _load_units(root, bid):
            groups.setdefault(u["session_key"], []).append(u)
        for skey, us in groups.items():
            proj = _project_of(conn, us[0]["session"]["dir_hash"])
            ev = conn.execute(
                "SELECT event_id FROM event_identity WHERE source_instance_id=? AND anchor=?",
                (src_id, f"session:{skey}")).fetchone()
            first = min(u["ts_ms"] for u in us)
            out.append({
                "source": source, "batch": bid, "precision": us[0]["precision"],
                "first_ms": first, "last_ms": max(u["ts_ms"] for u in us),
                "title": next((u["title"] for u in us if u.get("title")), None),
                "dir_name": us[0]["session"].get("dir_name"),
                "human": sum(1 for u in us if u["role"] == "user"
                             and not u.get("is_tool_result") and not u.get("is_meta")),
                "tools": sum(u.get("tool_count", 0) for u in us),
                "project_id": proj[0] if proj else None,
                "project": proj[1] if proj else None,
                "project_status": proj[2] if proj else None,
                "event": ev[0] if ev else None,
                "sub_agent": any(u.get("sub_agent") for u in us),
            })
    out.sort(key=lambda s: (s["first_ms"], s["source"]))
    return out


day_sessions = _day_sessions    # 供只读查询复用


def _day_batches(conn, day: str) -> dict:
    since, until = collect.day_window(day)
    rows = conn.execute(
        "SELECT s.source, b.status, b.stats FROM batch b "
        "JOIN source_instance s ON s.id = b.source_instance_id WHERE b.window_start=? "
        "AND b.window_end=?", (_iso_ms(since), _iso_ms(until))).fetchall()
    return {src: (status, json.loads(stats or "{}")) for src, status, stats in rows}


def daily_markdown(root: Path, conn, day: str, generated: str) -> str:
    sessions = _day_sessions(root, conn, day)
    batches = _day_batches(conn, day)
    human = sum(s["human"] for s in sessions)
    tools = sum(s["tools"] for s in sessions)
    by_proj: dict[str, list[dict]] = {}
    for s in sessions:
        by_proj.setdefault(s["project_id"] or f"?{s['dir_name']}", []).append(s)
    seen = [src for src, _ in SOURCES if src in batches]
    lines = [
        "---", "type: daily", f"date: {day}", f"projects: {sorted({s['project_id'] for s in sessions if s['project_id']})}",
        f"sources: {seen}", f"generated: {generated}", "---", "",
        f"# {day} 工作日报", "",
        "> 模式：" + MODE_NOTE + f" ｜ 契约 v{CONTRACT_VERSION} ｜ 模板 " + TEMPLATE_VERSION,
        "", "## 1. 今日概览",
    ]
    if not sessions:
        lines.append("- 来源无记录（不等于没工作，也不等于采集失败）；见第 7 节覆盖情况。")
    else:
        per_src = {}
        for s in sessions:
            per_src[s["source"]] = per_src.get(s["source"], 0) + 1
        dist = "、".join(f"{k} {v}" for k, v in sorted(per_src.items()))
        lines.append(f"- 会话 {len(sessions)} 个（{dist}）；用户消息 {human} 条；工具调用 {tools} 次；"
                     f"涉及项目 {len({k for k in by_proj if not k.startswith('?')})} 个")
        sub = sum(1 for s in sessions if s["sub_agent"])
        if sub:
            lines.append(f"- 其中子代理会话 {sub} 个")
        first = datetime.fromtimestamp(sessions[0]["first_ms"] / 1000)
        last = datetime.fromtimestamp(sessions[-1]["last_ms"] / 1000)
        lines.append(f"- 活跃时段 {first:%H:%M}–{last:%H:%M}")
    lines += ["", "## 2. 按项目"]
    if not sessions:
        lines.append("- 无")
    for key, group in by_proj.items():
        head = (_proj_link(key, group[0]["project"]) if not key.startswith("?")
                else f"（未入库）{_cell(group[0]['dir_name'], '未知目录')}")
        lines += [f"### {head}", "", "| 时间 | 来源 | 会话标题 | 用户消息 | 工具调用 | 事件 |",
                  "|---|---|---|---|---|---|"]
        for s in group:
            a = datetime.fromtimestamp(s["first_ms"] / 1000)
            b = datetime.fromtimestamp(s["last_ms"] / 1000)
            title = _cell(s["title"]) + ("（子代理）" if s["sub_agent"] else "")
            lines.append(f"| {a:%H:%M}–{b:%H:%M} | {s['source']} | {title} | {s['human']} | "
                         f"{s['tools']} | `{s['event'] or '未入库'}` |")
        lines.append("")
    for section in NINE[2:5]:
        lines += [f"## {NINE.index(section) + 1}. {section}", SEMANTIC_NOTE, ""]
    lines += ["## 6. 待办 / 阻塞 / 待核实"]
    pending = sorted({(s["project_id"], s["project"]) for s in sessions
                      if s["project_status"] == "pending"})
    if pending:
        lines.append("- 待确认项目（归属按目录自动登记，需人工确认后生效）：" +
                     "、".join(_proj_link(p, n) for p, n in pending))
    else:
        lines.append("- 无待确认项目")
    lines += [SEMANTIC_NOTE, "", "## 7. 来源覆盖与缺口",
              "| 来源 | 状态 | 条数 | 时间精度 | 说明 |", "|---|---|---|---|---|"]
    for src, precision in SOURCES:
        if src not in batches:
            lines.append(f"| {src} | 未采集 | - | {precision} | 本日没有该来源的批次（未启用或未运行） |")
            continue
        status, stats = batches[src]
        note = PRECISION_NOTE[precision]
        if stats.get("units", 0) == 0:
            state = "来源无记录"
        elif status == "committed":
            state = "已入库"
        else:
            state = f"已采集（{status}）"
        lines.append(f"| {src} | {state} | {stats.get('units', 0)} | {precision} | {note} |")
    lines += ["", "## 8. 事件索引（折叠）", ""]
    events = [s["event"] for s in sessions if s["event"]]
    lines.append(f"<details><summary>会话事件 {len(events)} 条（事件无独立页面，用 ID 全局检索）</summary>")
    lines += [""] + [f"- `{e}`" for e in events]
    lines += ["", "</details>", "", "## 9. 运行信息", "",
              f"- 生成时间：{generated}（运行信息，不属于事实）",
              f"- 模式：{MODE_NOTE}；契约 v{CONTRACT_VERSION}；模板 {TEMPLATE_VERSION}",
              "- 批次：" + ("、".join(f"`{s['batch']}`" for s in {x['batch']: x for x in sessions}.values())
                        or "无")]
    return "\n".join(lines) + "\n"


def render_day(root: Path, day: str, cfg: Config | None = None) -> Path:
    """渲染某日日报（不持锁；调用方负责锁与回执）。"""
    root = Path(root)
    conn = _open(root, create=True)
    try:
        generated = datetime.now().astimezone().isoformat(timespec="seconds")
        text = daily_markdown(root, conn, day, generated)
    finally:
        conn.close()
    y, m, _ = day.split("-")
    out = root / "daily" / y / m / f"{day}.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text, encoding="utf-8")
    return out


def _all_days(conn) -> list[str]:
    """已提交批次覆盖的本地日期（去重升序）。"""
    days = set()
    for (ws,) in conn.execute("SELECT window_start FROM batch WHERE status='committed'"):
        try:
            days.add(datetime.fromisoformat(ws).date().isoformat())
        except ValueError:
            continue
    return sorted(days)


def _project_page(sessions: list[dict], pid: str, name: str, status: str, generated: str) -> str:
    """sessions：该项目全部会话（调用方已按批次解析一次并缓存）。"""
    sessions = sorted(sessions, key=lambda s: s["first_ms"])
    per_src: dict[str, int] = {}
    for s in sessions:
        per_src[s["source"]] = per_src.get(s["source"], 0) + 1
    lines = [
        "---", "type: project", f"project: {pid}", f"updated: {generated}", "---", "",
        f"# {name}", "",
        "> 人工备注写在同目录 notes.md；本页由台账重建，手改会被覆盖。", "",
        "## 状态与角色",
        f"- 状态：{status}" + ("（目录自动登记，待人工确认归属）" if status == "pending" else ""),
        "- 我的角色：参与（元数据模式不推断「负责」）", "",
        "## 规模",
        ("- 会话 " + str(len(sessions)) + " 个（" + "、".join(
            f"{k} {v}" for k, v in sorted(per_src.items())) + "）") if sessions else "- 会话 0 个",
    ]
    if sessions:
        lines.append(
            f"- 活跃日期 {datetime.fromtimestamp(sessions[0]['first_ms'] / 1000):%Y-%m-%d} .. "
            f"{datetime.fromtimestamp(sessions[-1]['last_ms'] / 1000):%Y-%m-%d}")
    lines += ["", "## 会话时间线（最近 50 个）", "",
              "| 日期 | 来源 | 会话标题 | 用户消息 | 工具调用 | 事件 |", "|---|---|---|---|---|---|"]
    for s in reversed(sessions[-50:]):
        day = datetime.fromtimestamp(s["first_ms"] / 1000).date().isoformat()
        lines.append(f"| [[{day}]] | {s['source']} | {_cell(s['title'])} | {s['human']} | "
                     f"{s['tools']} | `{s['event'] or '未入库'}` |")
    lines += ["", "## 决策记录", SEMANTIC_NOTE, "", "## 产物与版本",
              SEMANTIC_NOTE + " 产物登记与主版本择优需要语义提炼与人工确认。", ""]
    return "\n".join(lines) + "\n"


AGENT_INDEX_BUDGET = 2000          # 设计 §12.5：控制在约 2,000 字内


def _agent_index(days: list[str], projects: list[tuple], by_project: dict, generated: str) -> str:
    """有界索引：项目按会话数排序，在字数预算内尽量多列，放不下的指向完整清单。"""
    first, last = (days[0], days[-1]) if days else ("-", "-")
    active_n = sum(1 for _, _, st in projects if st == "active")
    head = [
        "---", "type: agent-index", f"generated: {generated}", "---", "",
        "# AGENT_INDEX · Agent 读取入口", "",
        "## 用途",
        "个人 AI 工作档案：按天看做了什么、按项目查会话、按期间举证。当前为" + MODE_NOTE + "。",
        "## 日期覆盖", f"- {first} .. {last}（共 {len(days)} 个有记录的日）",
        "## 来源与精度",
        "- zcode、claude：按消息时间戳归日；cursor：无消息时间，按文件修改时间归日（跨天会话整体归最后写入日）。",
        "- 某来源未采集或「来源无记录」不等于当天没工作。",
        "## 项目清单（* 为待确认；括号内为会话数，按多到少）",
    ]
    tail = ["", "## 读取路由",
            "- 查某天：`daily/YYYY/MM/YYYY-MM-DD.md`；查项目：`projects/<项目ID>/<项目ID>.md`。",
            "- 详细检索用 `awa query --day/--project`；事件无独立页面，用 `evt_…` ID 全局检索。",
            "- 没有记录时明确回答「无记录」；待确认项目不要当作已确认归属。", ""]
    budget = AGENT_INDEX_BUDGET - len("\n".join(head + tail)) - 160      # 给汇总行留余量
    shown = []
    ranked = sorted(projects, key=lambda x: -len(by_project.get(x[0], [])))
    for pid, name, status in ranked:
        line = (f"- {_proj_link(pid, name)}" + ("*" if status == "pending" else "")
                + f"（{len(by_project.get(pid, []))}）")
        if budget - len(line) - 1 < 0:
            break
        shown.append(line)
        budget -= len(line) + 1
    rest = len(projects) - len(shown)
    lines = head + (shown or ["- （尚无项目）"])
    lines.append(f"- 共 {len(projects)} 个项目（已确认 {active_n}、待确认 {len(projects) - active_n}）"
                 + (f"；其余 {rest} 个见 index.md 或 `awa project list`" if rest > 0 else ""))
    lines += tail
    return "\n".join(lines)


def _index(conn, days: list[str], projects: list[tuple], day_counts: dict, generated: str) -> str:
    active = [(p, n) for p, n, st in projects if st == "active"]
    pending = [(p, n) for p, n, st in projects if st != "active"]
    lines = [
        "---", "type: index", f"generated: {generated}", f"contract_version: {CONTRACT_VERSION}", "---", "",
        "# 个人 AI 工作档案", "",
        f"- 模式：{MODE_NOTE} ｜ 契约 v{CONTRACT_VERSION} ｜ 模板 {TEMPLATE_VERSION}",
        f"- 日期覆盖：{days[0] if days else '-'} .. {days[-1] if days else '-'}（{len(days)} 天）",
        "- Agent 入口：[[AGENT_INDEX]]", "",
        "## 项目",
    ]
    for label, group in (("已确认", active), ("待确认", pending)):
        lines.append(f"### {label}（{len(group)}）")
        lines += [f"- {_proj_link(p, n)}" for p, n in group] or ["- （无）"]
        lines.append("")
    lines += ["## 最近 7 天"]
    lines += [f"- [[{d}]] — 会话 {day_counts.get(d, 0)} 个" for d in days[-7:]] or ["- （无）"]
    lines += ["", "## 来源与精度", "| 来源 | 时间精度 | 说明 |", "|---|---|---|"]
    lines += [f"| {s} | {p} | {PRECISION_NOTE[p]} |" for s, p in SOURCES]
    lines += ["", "- 视图由台账重建：`render --all` 可在删除后完整复原（生成时间除外）。", ""]
    return "\n".join(lines)


def render_all(root: Path, cfg: Config | None = None) -> dict:
    """重建全部视图：日报（所有已入库的日）、项目页、索引、AGENT_INDEX。不持锁。"""
    root = Path(root)
    conn = _open(root, create=True)
    try:
        generated = datetime.now().astimezone().isoformat(timespec="seconds")
        days = _all_days(conn)
        projects = conn.execute(
            "SELECT id, display_name, status FROM project ORDER BY status DESC, display_name").fetchall()
        # 每个批次只解析一次：日报、项目页、计数共用同一份会话缓存
        sessions_by_day = {d: _day_sessions(root, conn, d) for d in days}
        day_counts = {d: len(v) for d, v in sessions_by_day.items()}
        by_project: dict[str, list[dict]] = {}
        for sessions in sessions_by_day.values():
            for s in sessions:
                if s["project_id"]:
                    by_project.setdefault(s["project_id"], []).append(s)
        # 日报
        for day in days:
            y, m, _ = day.split("-")
            out = root / "daily" / y / m / f"{day}.md"
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(daily_markdown(root, conn, day, generated), encoding="utf-8")
        # 项目页：文件名 = 项目 ID（双链按文件名解析）
        for pid, name, status in projects:
            out = root / "projects" / pid / f"{pid}.md"
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(_project_page(by_project.get(pid, []), pid, name, status, generated),
                           encoding="utf-8")
        (root / "index.md").write_text(_index(conn, days, projects, day_counts, generated), encoding="utf-8")
        (root / "AGENT_INDEX.md").write_text(
            _agent_index(days, projects, by_project, generated), encoding="utf-8")
        return {"days": len(days), "projects": len(projects)}
    finally:
        conn.close()
