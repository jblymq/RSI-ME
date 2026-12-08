"""ZCode 采集适配器（M1）：只读快照 + 消息单元 + 工具事实。

红线：来源库只读；真实路径不进单元（只留目录哈希），原文只落私有根的批次目录。
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from datetime import datetime
from pathlib import Path

SOURCE = "zcode"
ADAPTER_VERSION = "0.1.1"     # 单元口径变更须升版本：旧批次不再被复用
LOCATOR = "zcode-cli-db"       # 不透明定位；真实路径只进 locators.db
TEXT_CAP = 2000
TOOL_CAP = 10


def _iso(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000).astimezone().isoformat(timespec="seconds")


def _sha(text: str, n: int = 16) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:n]


def _short(value, cap: int = 40) -> str | None:
    """枚举/标识类短字符串；超长或为空一律截断为 None，绝不放行自由文本。"""
    if not isinstance(value, str) or not value:
        return None
    return value[:cap]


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
        for sid, parent, directory, created, deleted in conn.execute(
                "SELECT id, parent_id, directory, time_created, time_deleted FROM session"):
            sessions[sid] = (parent, directory or "", created, deleted)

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
                    fact = {"tool": _short(part.get("tool")), "state": _short(status)}
                    if fact not in tools:
                        tools.append(fact)
            try:
                role = json.loads(data).get("role", "unknown")
            except ValueError:
                role = "unknown"
            yield {
                "ref": f"{sid}/{mid}",
                "session_key": sid,
                "role": role,
                "ts": _iso(ts),
                "precision": "message",
                "text": "\n".join(texts)[:TEXT_CAP],
                "tool_count": tool_count,
                "tool_facts": tools[:TOOL_CAP],
                "session": {"parent": s[0], "dir_hash": _sha(s[1], 12),
                            "started": _iso(s[2]) if s[2] else None},
                "content_hash": _sha(data, 64),
            }
    finally:
        conn.close()
