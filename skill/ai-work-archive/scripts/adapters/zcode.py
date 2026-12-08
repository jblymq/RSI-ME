"""ZCode 采集适配器（M1）：只读快照 + 消息单元 + 工具事实。

红线：来源库只读；真实路径不进单元（只留目录哈希与目录名），原文只在内存里走。
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from . import common

SOURCE = "zcode"
ADAPTER_VERSION = "0.2.1"     # 单元口径变更须升版本：旧批次不再被复用
PRECISION = "message"         # 每条消息有自己的时间戳
LOCATOR = "zcode-cli-db"      # 不透明定位；真实路径只进 locators.db
DEFAULT_LOC = Path("~/.zcode/cli/db/db.sqlite")


def snapshot(src: Path, dst: Path) -> None:
    """在线库用 backup() 取一致快照（WAL 下直接读曾报 malformed，见 §6.2）。"""
    dst.parent.mkdir(parents=True, exist_ok=True)
    s = sqlite3.connect(f"file:{Path(src)}?mode=ro", uri=True)
    try:
        d = sqlite3.connect(dst)
        try:
            s.backup(d)
        finally:
            d.close()
    finally:
        s.close()


def probe(db_path: Path) -> dict:
    p = Path(db_path)
    if not p.is_file():
        return {"ok": False, "reason": "db_missing"}
    try:
        conn = sqlite3.connect(f"file:{p}?mode=ro", uri=True)
        try:
            msgs = conn.execute("SELECT COUNT(*) FROM message").fetchone()[0]
            sess = conn.execute("SELECT COUNT(*) FROM session").fetchone()[0]
        finally:
            conn.close()
    except sqlite3.Error as e:
        return {"ok": False, "reason": f"sqlite_error:{type(e).__name__}"}
    return {"ok": True, "messages": msgs, "sessions": sess}


def iter_units(db_path: Path, since_ms: int, until_ms: int):
    """产出窗口 [since_ms, until_ms) 内的消息单元；已删除会话与无会话消息跳过。"""
    conn = sqlite3.connect(f"file:{Path(db_path)}?mode=ro", uri=True)
    try:
        sessions = {}
        for sid, parent, directory, created, deleted, title in conn.execute(
                "SELECT id, parent_id, directory, time_created, time_deleted, title FROM session"):
            sessions[sid] = (parent, directory or "", created, deleted, title)

        rows = conn.execute(
            "SELECT id, session_id, time_created, data FROM message "
            "WHERE time_created >= ? AND time_created < ? ORDER BY time_created, sequence",
            (since_ms, until_ms)).fetchall()

        for mid, sid, ts, data in rows:
            s = sessions.get(sid)
            if s is None or s[3]:
                continue
            texts: list[str] = []
            seen: set[str] = set()
            tools: list[dict] = []
            tool_count = 0
            for (pd,) in conn.execute(
                    "SELECT data FROM part WHERE message_id=? ORDER BY sequence, time_created",
                    (mid,)):
                try:
                    part = json.loads(pd)
                except ValueError:
                    continue
                ptype = part.get("type")
                if ptype == "text":
                    text = (part.get("text") or "").strip()
                    if text and text not in seen:
                        seen.add(text)
                        texts.append(text)
                elif ptype == "tool":
                    # 工具事实按消息自己的 part 归属：全历史完整，且不跨时间窗口泄漏。
                    # state 是嵌套对象（status/input/output）：只取 status 这一短枚举，
                    # 命令、输出、路径一律不外带。tool_usage（2026-10-19 起）留待 M2 按 callID 补指标。
                    tool_count += 1
                    state = part.get("state")
                    status = state.get("status") if isinstance(state, dict) else state
                    fact = {"tool": common.short(part.get("tool")), "state": common.short(status)}
                    if fact not in tools:
                        tools.append(fact)
            try:
                role = json.loads(data).get("role", "unknown")
            except ValueError:
                role = "unknown"
            yield common.make_unit(
                source=SOURCE, ref=f"{sid}/{mid}", session_key=sid, role=role, ts_ms=ts,
                precision=PRECISION, text="\n".join(texts), tool_count=tool_count,
                tool_facts=tools,
                session={"parent": s[0], **common.dir_info(s[1]),
                         "started": common.iso(s[2]) if s[2] else None, "sub_agent": s[0] is not None},
                title=common.title_of(s[4]), content_hash=common.sha(data, 64),
                sub_agent=s[0] is not None, real_dir=s[1])
    finally:
        conn.close()


def expected_count(db_path: Path, since_ms: int, until_ms: int) -> int:
    """独立对账口径：窗口内消息数，剔除已删除会话（与 iter_units 同规则，但走另一条查询）。"""
    conn = sqlite3.connect(f"file:{Path(db_path)}?mode=ro", uri=True)
    try:
        return conn.execute(
            "SELECT COUNT(*) FROM message m JOIN session s ON s.id = m.session_id "
            "WHERE m.time_created >= ? AND m.time_created < ? AND s.time_deleted IS NULL",
            (since_ms, until_ms)).fetchone()[0]
    finally:
        conn.close()
