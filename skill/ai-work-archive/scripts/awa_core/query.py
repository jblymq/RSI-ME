"""只读查询：按日看会话、按项目看事件。结果有界、带引用；无匹配明确返回空。"""

from __future__ import annotations

from pathlib import Path

from . import views
from .db import open_existing


def run(root: Path, day: str | None = None, project: str | None = None, limit: int = 50) -> dict:
    conn = open_existing(Path(root) / "meta" / "archive.db")
    try:
        if conn is None:
            return {"sessions": [], "truncated": False} if day else {"project": None, "events": []}
        if day:
            sessions = views.day_sessions(root, conn, day)
            return {"day": day, "sessions": sessions[:limit], "total": len(sessions),
                    "truncated": len(sessions) > limit}
        row = conn.execute(
            "SELECT id, display_name, status FROM project WHERE id=? OR display_name=?",
            (project, project)).fetchone()
        if not row:
            return {"project": None, "events": []}
        events = conn.execute(
            "SELECT id, occurred_at, kind, status, title, confidence FROM event "
            "WHERE project_id=? ORDER BY occurred_at", (row[0],)).fetchall()
        return {"project": {"id": row[0], "name": row[1], "status": row[2]},
                "events": [{"id": e[0], "occurred_at": e[1], "kind": e[2], "status": e[3],
                            "title": e[4], "confidence": e[5]} for e in events[:limit]],
                "total": len(events), "truncated": len(events) > limit}
    finally:
        conn.close()
