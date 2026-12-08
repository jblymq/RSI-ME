"""Claude / Cursor 适配器与多源采集（M1，先红后绿；样本照真实键结构造）。"""

import json
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

FAKE_ROOT = "/home/u"   # 样本里的虚构家目录前缀：断言它不外带

from conftest import SCRIPTS  # noqa: E402
from fixtures_file_sources import SECRET, UTC_DAY1, UTC_DAY1_LATE, build_claude, build_cursor  # noqa: E402

from adapters import claude, cursor, zcode  # noqa: E402
from awa_core import collect  # noqa: E402


def _local_date(iso_utc: str):
    return datetime.fromisoformat(iso_utc.replace("Z", "+00:00")).astimezone().date()


def _win(date_str):
    return collect.day_window(date_str)


@pytest.fixture()
def claude_root(tmp_path):
    return build_claude(tmp_path / "claude-projects")


@pytest.fixture()
def cursor_root(tmp_path):
    # 文件修改时间 = 本地 2026-10-15 正午
    since, _ = _win("2026-10-15")
    return build_cursor(tmp_path / "cursor-projects", since + 12 * 3600 * 1000)


def _units(adp, loc, day):
    since, until = _win(day)
    return list(adp.iter_units(loc, since, until))


# ---------------------------------------------------------------- Claude

def test_claude_units_by_local_day_and_sidechain(claude_root):
    d1 = str(_local_date(UTC_DAY1))
    d2 = str(_local_date(UTC_DAY1_LATE))
    units = _units(claude, claude_root, d1)
    by_ref = {u["ref"]: u for u in units}
    assert set(by_ref) == {"u1", "a2"}                     # a1/u2 落在本地次日
    u1, a2 = by_ref["u1"], by_ref["a2"]
    assert u1["source"] == "claude" and u1["role"] == "user" and u1["precision"] == "message"
    assert u1["text"] == "帮我重构登录模块" and u1["tool_count"] == 0
    assert u1["title"] == "重构登录模块" and u1["sub_agent"] is False
    assert u1["session"]["dir_name"] == "proj-alpha" and u1["session"]["dir_hash"]
    assert a2["sub_agent"] is True and a2["session_key"] == "s2"
    assert isinstance(u1["ts_ms"], int) and u1["ts"].endswith("+08:00")


def test_claude_tool_facts_and_no_leak(claude_root):
    d2 = str(_local_date(UTC_DAY1_LATE))
    by_ref = {u["ref"]: u for u in _units(claude, claude_root, d2)}
    a1 = by_ref["a1"]
    assert a1["tool_count"] == 2
    assert a1["tool_facts"] == [{"tool": "Read", "state": None}, {"tool": "Edit", "state": None}]
    # tool_result 是工具输出载体：标记出来，不计文本、不带内容
    u2 = by_ref["u2"]
    assert u2["is_tool_result"] is True and u2["text"] == ""
    for u in by_ref.values():
        # 契约：下划线开头的敏感定位只存在于内存单元（供 locators.db），不属可落盘元数据
        public = {k: v for k, v in u.items() if not k.startswith("_")}
        blob = json.dumps(public, ensure_ascii=False)
        assert SECRET not in blob and "SECRET_MARKER" not in blob
        assert FAKE_ROOT not in blob                 # 真实路径不外带，只留哈希与目录名


def test_claude_expected_count(claude_root):
    since, until = _win(str(_local_date(UTC_DAY1)))
    assert claude.expected_count(claude_root, since, until) == 2


# ---------------------------------------------------------------- Cursor

def test_cursor_units_by_file_mtime(cursor_root):
    units = _units(cursor, cursor_root, "2026-10-15")
    assert [u["role"] for u in units] == ["user", "assistant", "assistant"]   # 状态/错误行与 .md 不计
    assert all(u["precision"] == "file_mtime" and u["source"] == "cursor" for u in units)
    assert len({u["ts_ms"] for u in units}) == 1            # 整个文件同一时间
    first_asst = units[1]
    assert first_asst["tool_count"] == 1
    assert first_asst["tool_facts"] == [{"tool": "Bash", "state": None}]
    assert first_asst["session"]["dir_name"] == "Downloads-Widget-Core"      # 去掉 home-<user>- 前缀的提示名
    assert first_asst["title"] is None
    for u in units:
        blob = json.dumps(u, ensure_ascii=False)
        assert "SECRET_MARKER" not in blob                  # 工具输入与 .md 导出件都不外带


def test_cursor_out_of_window(cursor_root):
    assert _units(cursor, cursor_root, "2026-10-20") == []
    since, until = _win("2026-10-20")
    assert cursor.expected_count(cursor_root, since, until) == 0


# ---------------------------------------------------------------- 统一契约

def test_zcode_units_carry_unified_fields(tmp_path):
    from fixtures_zcode import build
    db = tmp_path / "mini.sqlite"
    build(db)
    since, until = _win(str(datetime.fromtimestamp(1787888400).date()))
    units = {u["ref"]: u for u in zcode.iter_units(db, since, until)}
    u = units["s1/m1"]
    assert u["source"] == "zcode" and isinstance(u["ts_ms"], int)
    assert u["session"]["dir_name"] == "a" and u["title"] == "会话A"


# ---------------------------------------------------------------- 多源采集

def test_collect_dispatches_all_sources(claude_root, cursor_root, tmp_path, monkeypatch):
    monkeypatch.setenv("AWA_ROOT", str(tmp_path / "vault"))
    d1 = str(_local_date(UTC_DAY1))
    since, until = _win(d1)
    rc = collect.run("claude", claude_root, since, until)
    ru = collect.run("cursor", cursor_root, since, until)
    assert rc["status"] == "ok" and rc["coverage"]["units"] == 2
    assert rc["coverage"]["precision"] == "message"
    assert ru["status"] == "ok" and ru["coverage"]["units"] == 3
    assert ru["coverage"]["precision"] == "file_mtime"
    db = sqlite3.connect(tmp_path / "vault" / "meta" / "archive.db")
    assert db.execute("SELECT COUNT(*) FROM batch").fetchone()[0] == 2
    assert db.execute("SELECT COUNT(*) FROM raw_ref").fetchone()[0] == 5
    # 敏感定位单独落 locators.db：真实目录只在这里出现
    loc = sqlite3.connect(tmp_path / "vault" / "meta" / "locators.db")
    paths = [r[0] for r in loc.execute("SELECT real_path FROM locator_map WHERE real_path IS NOT NULL")]
    assert any(p.endswith("/proj-alpha") for p in paths)
    assert all(r[0] == "private" for r in loc.execute("SELECT sensitivity FROM locator_map"))
    # 批次文件：无原文、无凭据、无真实路径、无 _real_dir
    for f in (tmp_path / "vault" / "meta" / "batches").glob("*/units.jsonl"):
        raw = f.read_text(encoding="utf-8")
        assert SECRET not in raw and "SECRET_MARKER" not in raw and FAKE_ROOT not in raw
        assert "_real_dir" not in raw and '"text"' not in raw


def test_collect_unknown_source_rejected(tmp_path, monkeypatch):
    monkeypatch.setenv("AWA_ROOT", str(tmp_path / "vault"))
    since, until = _win("2026-10-15")
    r = collect.run("windsurf", tmp_path, since, until)
    assert r["status"] == "failed" and r["error_class"] == "UnknownSource"


def test_title_paths_sanitized_and_secret_titles_dropped(tmp_path, monkeypatch):
    """会话标题是自由文本：真实路径替换为 <路径>；命中凭据模式的标题落盘时置空。"""
    from adapters import common
    assert common.title_of("分析 /home/u/x/y 的超时") == "分析 <路径> 的超时"
    root = build_claude(tmp_path / "claude-projects", title="调试 " + SECRET + " 完成")
    monkeypatch.setenv("AWA_ROOT", str(tmp_path / "vault"))
    d1 = str(_local_date(UTC_DAY1))
    since, until = _win(d1)
    r = collect.run("claude", root, since, until)
    assert r["status"] == "ok"
    batch_file = tmp_path / "vault" / "meta" / "batches" / r["coverage"]["batch"] / "units.jsonl"
    raw = batch_file.read_text(encoding="utf-8")
    assert SECRET not in raw
    titles = {json.loads(x)["title"] for x in raw.split("\n") if x.strip()}
    assert titles == {None}
