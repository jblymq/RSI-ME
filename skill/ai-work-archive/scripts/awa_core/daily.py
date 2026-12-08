"""daily 编排（元数据模式）：采集 → 入库 → 渲染日报，产出一份带逐源覆盖的回执。

模型模式（语义提炼）尚未接入：llm.enabled 且未加 --no-llm 时明确失败，不编造。
"""

from __future__ import annotations

from pathlib import Path

from . import collect, ingest, receipt, views
from .config import Config, load, resolve_archive_root
from .db import connect
from .lock import Lock, LockBusy


def _save(root: Path, r: dict, with_db: bool) -> dict:
    conn = None
    if with_db:
        conn = connect(root / "meta" / "archive.db")
    try:
        r["_receipt"] = str(receipt.write(r, root / "meta" / "runtime", conn))
    finally:
        if conn is not None:
            conn.close()
    return r


def run(day: str, cfg: Config | None = None, no_llm: bool = False) -> dict:
    cfg = cfg or load(Path.cwd())
    root = resolve_archive_root(cfg)
    r = receipt.new("daily", "daily", cfg.config_hash, cfg.workspace_id)
    if cfg.llm_enabled and not no_llm:
        receipt.finish(r, "failed", error_class="LlmModeNotImplemented")
        return _save(root, r, with_db=False)
    enabled = [s for s, opts in cfg.sources.items() if (opts or {}).get("enabled")]
    if not enabled:
        receipt.finish(r, "failed", error_class="NoSourceEnabled")
        return _save(root, r, with_db=False)

    since, until = collect.day_window(day)
    coverage: dict[str, dict] = {}
    ingested = 0
    for source in enabled:
        try:
            loc = Path(cfg.sources[source].get("path") or collect.default_loc(source))
            rc = collect.run(source, loc, since, until, cfg)
        except Exception as e:  # noqa: BLE001 — 单来源异常降级为该源失败，其余照常
            coverage[source] = {"collect": "failed", "error": type(e).__name__}
            continue
        entry = {"collect": rc["status"], "units": rc["coverage"].get("units"),
                 "precision": rc["coverage"].get("precision"), "empty": rc["coverage"].get("empty")}
        if rc["status"] == "ok":
            ri = ingest.run(rc["coverage"]["batch"], cfg)
            entry.update({"ingest": ri["status"], "batch": rc["coverage"]["batch"],
                          "events_new": ri["coverage"].get("events_new"),
                          "sessions": ri["coverage"].get("sessions")})
            ingested += ri["status"] == "ok"
        coverage[source] = entry

    status = "ok" if ingested == len(enabled) and enabled else ("partial" if ingested else "failed")
    error_class = None if status == "ok" else ("SourcesUnavailable" if not ingested else None)
    # 渲染：单独取锁；拿不到锁时事实已提交，标 partial 并保留旧视图
    lock = Lock(root / "meta" / "runtime" / "lock", cfg.lock_stale_minutes)
    outputs: list[str] = []
    try:
        lock.acquire()
    except LockBusy as e:
        status, error_class = "partial", f"render_busy:{e}"
    else:
        try:
            page = views.render_day(root, day, cfg)
            outputs = [str(page.relative_to(root))]
        except Exception as e:  # noqa: BLE001 — 渲染失败不回滚事实
            status, error_class = "partial", f"render_failed:{type(e).__name__}"
        finally:
            lock.release()
    receipt.finish(r, status, coverage=coverage, outputs=outputs, error_class=error_class)
    return _save(root, r, with_db=True)
