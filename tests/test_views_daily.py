"""视图与编排（M1/M3 元数据模式）：九节日报、项目页、索引、AGENT_INDEX、daily、query、project。"""

import json
import re
import sqlite3
from datetime import datetime
from pathlib import Path

import pytest

from conftest import REPO  # noqa: E402
from fixtures_file_sources import UTC_DAY1, build_claude  # noqa: E402
from fixtures_zcode import build  # noqa: E402

from awa_core import collect, daily, ingest, invariants, projects, query, views  # noqa: E402
from awa_core.config import Config  # noqa: E402

ZDAY = str(datetime.fromtimestamp(1787888400).date())
CDAY = str(datetime.fromisoformat(UTC_DAY1.replace("Z", "+00:00")).astimezone().date())
NINE = [f"## {i}. " for i in range(1, 10)]


def _cfg(root: Path, mini: Path, claude: Path, llm=False) -> Config:
    return Config(archive_root=str(root), llm_enabled=llm, sources={
        "zcode": {"enabled": True, "path": str(mini)},
        "claude": {"enabled": True, "path": str(claude)},
        "cursor": {"enabled": False}})


@pytest.fixture()
def pipeline(tmp_path):
    """两来源跑完 daily：采集 → 入库 → 日报，并渲染全量视图。"""
    root = tmp_path / "vault"
    mini = tmp_path / "mini.sqlite"
    build(mini)
    claude = build_claude(tmp_path / "claude")
    cfg = _cfg(root, mini, claude)
    r = daily.run(ZDAY, cfg)
    rc = daily.run(CDAY, cfg)
    assert r["status"] == "ok" and rc["status"] == "ok", (r, rc)
    views.render_all(root, cfg)
    return root, cfg


def _db(root):
    return sqlite3.connect(root / "meta" / "archive.db")


def _page(root, day):
    y, m, d = day.split("-")
    return root / "daily" / y / m / f"{day}.md"


# ---------------------------------------------------------------- daily 编排

def test_daily_pipeline_end_to_end(pipeline):
    root, cfg = pipeline
    page = _page(root, ZDAY).read_text(encoding="utf-8")
    for h in NINE:
        assert h in page, h                                   # 九节齐全
    assert "会话A" in page                                    # 会话标题可见
    assert "接口超时" not in page and "连接池耗尽" not in page  # 消息原文不进日报
    assert "未经语义提炼" in page or "未启用语义提炼" in page     # 如实标注模式
    db = _db(root)
    assert db.execute("SELECT COUNT(*) FROM event").fetchone()[0] == 4
    assert db.execute("SELECT COUNT(*) FROM project").fetchone()[0] == 2


def test_daily_is_idempotent(pipeline):
    root, cfg = pipeline
    before = sorted(r[0] for r in _db(root).execute("SELECT id FROM event"))
    r = daily.run(ZDAY, cfg)
    assert r["status"] == "ok" and r["coverage"]["zcode"]["events_new"] == 0
    assert sorted(x[0] for x in _db(root).execute("SELECT id FROM event")) == before


def test_daily_skips_disabled_sources(tmp_path):
    root = tmp_path / "v"
    mini = tmp_path / "mini.sqlite"
    build(mini)
    cfg = _cfg(root, mini, tmp_path / "nope")
    cfg.sources["claude"]["enabled"] = False
    r = daily.run(ZDAY, cfg)
    assert r["status"] == "ok" and set(r["coverage"]) == {"zcode"}


def test_daily_llm_mode_is_explicitly_unimplemented(tmp_path):
    root = tmp_path / "v"
    mini = tmp_path / "mini.sqlite"
    build(mini)
    r = daily.run(ZDAY, _cfg(root, mini, tmp_path / "nope", llm=True))
    assert r["status"] == "failed" and r["error_class"] == "LlmModeNotImplemented"


def test_daily_without_sources_fails(tmp_path):
    r = daily.run(ZDAY, Config(archive_root=str(tmp_path / "v")))
    assert r["status"] == "failed" and r["error_class"] == "NoSourceEnabled"


# ---------------------------------------------------------------- 全量视图

def test_render_all_pages_and_links(pipeline):
    root, _ = pipeline
    assert (root / "index.md").is_file() and (root / "AGENT_INDEX.md").is_file()
    pages = list((root / "projects").glob("*/*.md"))
    assert len(pages) == 2 and all(p.parent.name == p.stem for p in pages)   # 文件名 = 项目 ID
    assert invariants.check_links(root) == []                                 # 双链 0 死链


def test_agent_index_is_bounded_and_honest(pipeline):
    root, _ = pipeline
    idx = (root / "AGENT_INDEX.md").read_text(encoding="utf-8")
    assert len(idx) <= 2200                                   # 约 2,000 字内
    assert "proj-alpha" in idx and "待确认" in idx             # pending 项目如实标注
    assert "file_mtime" in idx or "未采集" in idx              # 来源精度/缺口可见
    assert "无记录" in idx                                     # 说明「没有记录」的表示
    assert "接口超时" not in idx


def test_render_is_deterministic_except_timestamp(pipeline):
    root, cfg = pipeline
    def snapshot():
        return {str(p.relative_to(root)): p.read_text(encoding="utf-8")
                for p in root.rglob("*.md") if "meta" not in p.parts}
    a = snapshot()
    views.render_all(root, cfg)
    b = snapshot()
    strip = lambda s: "\n".join(x for x in s.split("\n") if not x.startswith("generated:"))
    assert {k: strip(v) for k, v in a.items()} == {k: strip(v) for k, v in b.items()}


def test_project_page_lists_sessions_and_days(pipeline):
    root, _ = pipeline
    db = _db(root)
    name, pid = db.execute("SELECT display_name, id FROM project WHERE display_name='proj-alpha'").fetchone()
    page = (root / "projects" / pid / f"{pid}.md").read_text(encoding="utf-8")
    assert name in page and "[[2026-" in page                  # 回链到日报
    assert "重构登录模块" in page                              # claude 会话标题
    assert "pending" in page


def test_views_rebuild_from_ledger_after_delete(pipeline):
    root, cfg = pipeline
    for p in list(root.rglob("*.md")):
        if "meta" not in p.parts:
            p.unlink()
    views.render_all(root, cfg)
    assert _page(root, ZDAY).is_file() and _page(root, CDAY).is_file()
    assert invariants.check_links(root) == []


# ---------------------------------------------------------------- 查询与项目维护

def test_query_by_day_and_project(pipeline):
    root, _ = pipeline
    day = query.run(root, day=ZDAY)
    assert {s["source"] for s in day["sessions"]} == {"zcode"}
    assert all(s["project"] for s in day["sessions"]) and day["truncated"] is False
    proj = query.run(root, project="proj-alpha")
    assert proj["project"]["status"] == "pending" and len(proj["events"]) == 2
    assert query.run(root, day="1999-01-01")["sessions"] == []


def test_project_confirm_and_rename(pipeline):
    root, cfg = pipeline
    db = _db(root)
    pid = db.execute("SELECT id FROM project WHERE display_name='a'").fetchone()[0]
    assert projects.confirm(pid, cfg)["status"] == "ok"
    assert projects.rename(pid, "接口回归", cfg)["status"] == "ok"
    assert db.execute("SELECT display_name, status FROM project WHERE id=?", (pid,)).fetchone() \
        == ("接口回归", "active")
    views.render_all(root, cfg)
    assert "接口回归" in (root / "index.md").read_text(encoding="utf-8")
    assert invariants.check_links(root) == []
    r = projects.confirm("prj_nope", cfg)
    assert r["status"] == "failed" and r["error_class"] == "ProjectNotFound"


def test_empty_day_page_distinguishes_no_records(tmp_path):
    """完整扫描但来源无记录：正常产出，且写明「来源无记录」而非「没工作」。"""
    root = tmp_path / "v"
    mini = tmp_path / "mini.sqlite"
    build(mini)
    day = "2030-01-01"
    cfg = _cfg(root, mini, tmp_path / "nope")
    cfg.sources["claude"]["enabled"] = False
    r = daily.run(day, cfg)
    assert r["status"] == "ok" and r["coverage"]["zcode"]["units"] == 0
    page = _page(root, day).read_text(encoding="utf-8")
    assert "来源无记录" in page and "没工作" not in page.replace("不等于没工作", "")


def test_daily_degrades_to_partial_when_one_source_unavailable(tmp_path):
    """已启用的某来源不可读：其余照常入库，整体如实降为 partial，不伪装成 ok。"""
    root = tmp_path / "v"
    mini = tmp_path / "mini.sqlite"
    build(mini)
    r = daily.run(ZDAY, _cfg(root, mini, tmp_path / "does-not-exist"))
    assert r["status"] == "partial"
    assert r["coverage"]["zcode"]["ingest"] == "ok"
    assert r["coverage"]["claude"]["collect"] == "failed"


def test_agent_index_stays_bounded_with_many_projects():
    """111+ 个项目时仍守住约 2,000 字：按会话数排序截断，其余指向完整清单（有界索引）。"""
    projects = [(f"prj_pending_{i:06x}", f"项目{i:03d}", "pending") for i in range(300)]
    by_project = {p: [{}] * (300 - i) for i, (p, _, _) in enumerate(projects)}
    idx = views._agent_index(["2026-12-07", "2026-12-08"], projects, by_project, "2026-12-08T00:00:00+08:00")
    assert len(idx) <= 2200, len(idx)
    assert "共 300 个项目" in idx and "其余" in idx and "index.md" in idx
    assert "项目000" in idx and "项目299" not in idx        # 会话最多的在前
