"""入库（M2 元数据模式）：把已采集批次里的确定性事实提交进台账，并在同一事务推进游标。

元数据模式（未启用模型）只登记可确定性推导的事实：每个会话一条 task 事件，
confidence=low（未经语义核验）。事件身份走 event_identity（§5.4.1）：
键 = (来源, 定位, 锚点, 事实槽)，重跑按身份查找，不新增行、不改已登记的事件 ID。
语义提炼（决策/问题/产物等）与候选文件校验属模型模式，未实现。
"""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import time
from datetime import datetime
from pathlib import Path

from adapters import get as get_adapter
from . import receipt
from .config import Config, load, resolve_archive_root
from .db import connect, ensure_schema
from .lock import Lock, LockBusy

TITLE_CAP = 60
SUMMARY_CAP = 300


class BatchNotFound(LookupError):
    pass


class EventIdCollision(RuntimeError):
    """短哈希碰撞：拒绝把两个不同身份合并成一个事件，交人工处理。"""


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _iso(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000).astimezone().isoformat(timespec="seconds")


def _clip(text: str, cap: int) -> str:
    return text if len(text) <= cap else text[:cap - 1] + "…"


def _ensure_project(conn, dir_hash: str, dir_name) -> str:
    """目录哈希 → 项目；首次见到登记为 pending（D6：自动建待确认，由人确认生效）。"""
    row = conn.execute(
        "SELECT project_id FROM project_alias WHERE alias=? AND alias_type='path_hash'",
        (dir_hash,)).fetchone()
    if row:
        return row[0]
    pid = f"prj_pending_{dir_hash[:6]}"
    if not conn.execute("SELECT 1 FROM project WHERE id=?", (pid,)).fetchone():
        name = _clip(str(dir_name or f"未命名项目-{dir_hash[:6]}"), 80)
        conn.execute("INSERT INTO project VALUES (?,?,?,?,?,?)",
                     (pid, name, "pending", _now(), _now(), "internal"))
    conn.execute("INSERT INTO project_alias VALUES (?,?,?,?)",
                 (dir_hash, "path_hash", pid, "high"))
    return pid


def _ensure_work_item(conn, project_id: str, source: str, session_key: str, title: str,
                      opened_ms: int) -> str:
    key = f"{source}-{re.sub(r'[^A-Za-z0-9_.-]', '_', session_key)[:64]}"
    wid = "wi_" + hashlib.sha256(f"{project_id}|{key}".encode()).hexdigest()[:10]
    if not conn.execute("SELECT 1 FROM work_item WHERE id=?", (wid,)).fetchone():
        conn.execute("INSERT INTO work_item VALUES (?,?,?,?,?,?,?,?)",
                     (wid, project_id, key, title, "", "in_progress", _iso(opened_ms), None))
    return wid


def _load_units(root: Path, batch_id: str) -> list[dict]:
    f = root / "meta" / "batches" / batch_id / "units.jsonl"
    if not f.is_file():
        raise BatchNotFound(f"units_missing:{batch_id}")
    return [json.loads(x) for x in f.read_text(encoding="utf-8").split("\n") if x.strip()]


def run(batch_id: str, cfg: Config | None = None) -> dict:
    cfg = cfg or load(Path.cwd())
    root = resolve_archive_root(cfg)
    lock = Lock(root / "meta" / "runtime" / "lock", cfg.lock_stale_minutes)
    r = receipt.new("ingest-candidates", "daily", cfg.config_hash, cfg.workspace_id)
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
        b = conn.execute(
            "SELECT id, source_instance_id, window_end, upper_bound FROM batch WHERE id=?",
            (batch_id,)).fetchone()
        if not b:
            raise BatchNotFound(batch_id)
        src_id, upper = b[1], b[3]
        source = conn.execute("SELECT source FROM source_instance WHERE id=?",
                              (src_id,)).fetchone()[0]
        locator = get_adapter(source).LOCATOR
        units = _load_units(root, batch_id)

        sessions: dict[str, list[dict]] = {}
        for u in units:
            sessions.setdefault(u["session_key"], []).append(u)

        events_new = events_updated = 0
        projects: set[str] = set()
        for skey, us in sessions.items():
            first_ms = min(u["ts_ms"] for u in us)
            last_ms = max(u["ts_ms"] for u in us)
            human = sum(1 for u in us if u["role"] == "user"
                        and not u.get("is_tool_result") and not u.get("is_meta"))
            tools = sum(u.get("tool_count", 0) for u in us)
            title = next((u["title"] for u in us if u.get("title")), None) \
                or f"会话 {datetime.fromtimestamp(first_ms / 1000):%Y-%m-%d} {skey[-6:]}"
            pid = _ensure_project(conn, us[0]["session"]["dir_hash"],
                                  us[0]["session"].get("dir_name"))
            projects.add(pid)
            wid = _ensure_work_item(conn, pid, source, skey, _clip(title, TITLE_CAP), first_ms)
            anchor = f"session:{skey}"
            summary = _clip(
                f"元数据模式：用户消息 {human} 条、工具调用 {tools} 次、"
                f"{datetime.fromtimestamp(first_ms / 1000):%H:%M}–{datetime.fromtimestamp(last_ms / 1000):%H:%M}；"
                f"未经语义提炼", SUMMARY_CAP)
            ident = conn.execute(
                "SELECT event_id FROM event_identity WHERE source_instance_id=? AND locator=? "
                "AND anchor=? AND fact_slot='base'", (src_id, locator, anchor)).fetchone()
            if ident:
                eid = ident[0]
                conn.execute(
                    "UPDATE event SET observed_at=?, summary=?, project_id=?, work_item_id=?, "
                    "title=CASE WHEN title LIKE '会话 %' THEN ? ELSE title END WHERE id=?",
                    (_iso(last_ms), summary, pid, wid, _clip(title, TITLE_CAP), eid))
                events_updated += 1
            else:
                digest = hashlib.sha256(
                    f"{src_id}|{locator}|{anchor}|base".encode()).hexdigest()
                eid = f"evt_{datetime.fromtimestamp(first_ms / 1000):%Y%m%d}_{digest[:10]}"
                try:
                    conn.execute(
                        "INSERT INTO event(id, occurred_at, observed_at, tz, kind, status, actor, "
                        "title, summary, project_id, work_item_id, confidence, sensitivity, "
                        "batch_id, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (eid, _iso(first_ms), _iso(last_ms), cfg.timezone, "task", "in_progress",
                         "user", _clip(title, TITLE_CAP), summary, pid, wid, "low", "internal",
                         batch_id, _now()))
                except sqlite3.IntegrityError:
                    # 同日同短哈希已存在但身份不同：不是同一事件，拒绝合并
                    raise EventIdCollision(eid) from None
                conn.execute("INSERT INTO event_identity VALUES (?,?,?,?,?)",
                             (src_id, locator, anchor, "base", eid))
                events_new += 1

        # 游标只前进：与事实同一事务提交（§8.1）
        prev = conn.execute(
            "SELECT position FROM cursor WHERE source_instance_id=? AND stream='messages'",
            (src_id,)).fetchone()
        prev_bound = int(json.loads(prev[0]).get("upper_bound", 0)) if prev else 0
        cursor_state = "held"
        if int(upper) > prev_bound:
            precision = json.loads(conn.execute("SELECT stats FROM batch WHERE id=?",
                                                 (batch_id,)).fetchone()[0]).get("precision")
            conn.execute(
                "INSERT INTO cursor VALUES (?,?,?,?) ON CONFLICT(source_instance_id, stream) "
                "DO UPDATE SET position=excluded.position, updated_at=excluded.updated_at",
                (src_id, "messages",
                 json.dumps({"upper_bound": upper, "batch": batch_id, "precision": precision}),
                 _now()))
            cursor_state = "advanced"
        conn.execute("UPDATE batch SET status='committed', finished_at=? WHERE id=?",
                     (_now(), batch_id))
        conn.commit()
        receipt.finish(r, "ok", coverage={
            "batch": batch_id, "source": source, "sessions": len(sessions),
            "events_new": events_new, "events_updated": events_updated,
            "projects": len(projects), "cursor": cursor_state, "mode": "metadata"},
            outputs=[])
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
