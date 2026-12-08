"""项目维护（人工入口）：列出、确认归属、改名。定时任务与普通 Agent 不得调用。"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from . import receipt
from .config import Config, load, resolve_archive_root
from .db import connect, ensure_schema, open_existing
from .lock import Lock, LockBusy


class ProjectNotFound(LookupError):
    pass


def list_projects(root: Path) -> list[dict]:
    conn = open_existing(Path(root) / "meta" / "archive.db")
    if conn is None:
        return []
    try:
        return [{"id": i, "name": n, "status": s} for i, n, s in conn.execute(
            "SELECT id, display_name, status FROM project ORDER BY status DESC, display_name")]
    finally:
        conn.close()


def _apply(cfg: Config, action: str, fn) -> dict:
    cfg = cfg or load(Path.cwd())
    root = resolve_archive_root(cfg)
    lock = Lock(root / "meta" / "runtime" / "lock", cfg.lock_stale_minutes)
    r = receipt.new("project", "manual", cfg.config_hash, cfg.workspace_id)
    try:
        lock.acquire()
    except LockBusy as e:
        receipt.finish(r, "busy", error_class=str(e))
        r["_receipt"] = str(receipt.write(r, root / "meta" / "runtime"))
        return r
    conn = None
    try:
        conn = connect(root / "meta" / "archive.db")
        ensure_schema(conn)
        detail = fn(conn)
        conn.commit()
        receipt.finish(r, "ok", coverage={"action": action, **detail}, outputs=[])
        r["_receipt"] = str(receipt.write(r, root / "meta" / "runtime", conn))
        return r
    except Exception as e:  # noqa: BLE001 — CLI 层把异常转为回执
        receipt.finish(r, "failed", error_class=type(e).__name__)
        r["_receipt"] = str(receipt.write(r, root / "meta" / "runtime", conn))
        return r
    finally:
        if conn is not None:
            conn.close()
        lock.release()


def confirm(project_id: str, cfg: Config | None = None) -> dict:
    """待确认 → 已确认（active）。归属由人确认，自动任务无权调用。"""
    def fn(conn):
        cur = conn.execute("UPDATE project SET status='active', updated_at=? WHERE id=? AND status='pending'",
                           (datetime.now().astimezone().isoformat(timespec="seconds"), project_id))
        if cur.rowcount == 0:
            raise ProjectNotFound(project_id)
        return {"project": project_id, "status": "active"}
    return _apply(cfg, "confirm", fn)


def rename(project_id: str, name: str, cfg: Config | None = None) -> dict:
    """改显示名；项目 ID 不变（双链与证据引用不受影响）。"""
    clean = " ".join(str(name).split())[:80]
    if not clean:
        raise ValueError("项目名不能为空")

    def fn(conn):
        cur = conn.execute("UPDATE project SET display_name=?, updated_at=? WHERE id=?",
                           (clean, datetime.now().astimezone().isoformat(timespec="seconds"), project_id))
        if cur.rowcount == 0:
            raise ProjectNotFound(project_id)
        return {"project": project_id, "name": clean}
    return _apply(cfg, "rename", fn)
