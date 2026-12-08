"""ZCode 适配器与 collect（M1，先红后绿）。"""

import json
import sqlite3
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skill" / "ai-work-archive" / "scripts"))

from conftest import SCRIPTS  # noqa: E402
from fixtures_zcode import build  # noqa: E402

sys.path.insert(0, str(SCRIPTS))
from adapters import zcode  # noqa: E402

DAY1_MS = 1787888400_000          # T0
DAY2_MS = DAY1_MS + 24 * 3600_000  # T0+24h（窗口上界，不含）


@pytest.fixture()
def mini(tmp_path):
    db = tmp_path / "zcode_mini.sqlite"
    build(db)
    return db


def test_probe_reports_shape(mini):
    info = zcode.probe(mini)
    assert info["ok"] is True and info["messages"] == 4 and info["sessions"] == 3


def test_probe_missing_db(tmp_path):
    assert zcode.probe(tmp_path / "none.sqlite")["ok"] is False


def test_window_extracts_units_with_metadata(mini):
    units = list(zcode.iter_units(mini, DAY1_MS, DAY2_MS))
    refs = {u["ref"] for u in units}
    assert refs == {"s1/m1", "s1/m2", "s2/m4"}          # m3 落在次日窗口外；s3 已删除
    u1 = next(u for u in units if u["ref"] == "s1/m1")
    assert u1["role"] == "user" and u1["precision"] == "message"
    assert "接口超时" in u1["text"] and len(u1["text"]) <= 2000
    assert u1["tool_facts"] == [] and u1["tool_count"] == 0     # 用户消息不带工具
    u2 = next(u for u in units if u["ref"] == "s1/m2")
    # 工具事实按消息自己的 tool part 归属；会话级 tool_usage（含别的时间的 Read）不计入
    assert u2["tool_facts"] == [{"tool": "Bash", "state": "completed"}] and u2["tool_count"] == 1
    assert u1["session"]["parent"] is None and u1["session"]["dir_hash"]
    child = next(u for u in units if u["ref"] == "s2/m4")
    assert child["session"]["parent"] == "s1"


def test_duplicate_part_text_collapsed(mini):
    units = list(zcode.iter_units(mini, DAY1_MS, DAY2_MS))
    u1 = next(u for u in units if u["ref"] == "s1/m1")
    assert u1["text"].count("帮我看看接口超时") == 1


def test_tool_state_compacted_no_leak(mini):
    """工具 part 的 state 是嵌套对象：命令/输出/路径/行分隔符一律不得进入单元与批次。"""
    from awa_core import invariants
    units = list(zcode.iter_units(mini, DAY1_MS, DAY2_MS))
    u2 = next(u for u in units if u["ref"] == "s1/m2")
    assert u2["tool_facts"] == [{"tool": "Bash", "state": "completed"}]
    blob = json.dumps(u2["tool_facts"], ensure_ascii=False)
    assert "SECRET_MARKER" not in blob and "status: active" not in blob
    assert "\u2028" not in blob and not invariants._ABS.search(blob)


def test_ts_iso_has_tz(mini):
    units = list(zcode.iter_units(mini, DAY1_MS, DAY2_MS))
    assert units[0]["ts"].endswith("+08:00")


def test_snapshot_readable_and_detached(mini, tmp_path):
    snap = tmp_path / "snap.sqlite"
    zcode.snapshot(mini, snap)
    conn = sqlite3.connect(snap)
    assert conn.execute("SELECT COUNT(*) FROM message").fetchone()[0] == 4


def test_collect_idempotent_and_receipt(mini, tmp_path, monkeypatch):
    from awa_core import collect, receipt
    root = tmp_path / "vault"
    monkeypatch.setenv("AWA_ROOT", str(root))
    r1 = collect.run(source="zcode", loc=mini, since=DAY1_MS, until=DAY2_MS)
    assert r1["status"] == "ok" and r1["coverage"]["units"] == 3
    batches = list((root / "meta" / "batches").glob("*/units.jsonl"))
    assert batches and (root / "meta" / "archive.db").is_file()
    # 落盘的只有元数据：不含消息原文（§1.3 不复制原始会话正文）
    raw = batches[0].read_text(encoding="utf-8")
    lines = [json.loads(x) for x in raw.split("\n") if x.strip()]
    assert len(lines) == 3 and all("text" not in x for x in lines)
    assert all(x["text_chars"] > 0 for x in lines)
    assert "接口超时" not in raw
    # 工具输入/输出/真实路径不落盘；每条记录恰好一个物理行（行分隔符不得截断 JSONL）
    from awa_core import invariants
    assert "SECRET_MARKER" not in raw and "\u2028" not in raw
    assert not invariants._ABS.search(raw)
    n_raw = sqlite3.connect(root / "meta" / "archive.db").execute(
        "SELECT COUNT(*) FROM raw_ref").fetchone()[0]
    cur = sqlite3.connect(root / "meta" / "archive.db").execute(
        "SELECT position FROM cursor").fetchone()
    assert cur is None                                  # M1 游标不推进
    r2 = collect.run(source="zcode", loc=mini, since=DAY1_MS, until=DAY2_MS)
    assert r2["status"] == "ok" and r2["coverage"].get("reused") is True
    n_raw2 = sqlite3.connect(root / "meta" / "archive.db").execute(
        "SELECT COUNT(*) FROM raw_ref").fetchone()[0]
    assert n_raw2 == n_raw == 3
    receipts = list((root / "meta" / "runtime" / "receipts").glob("*.json"))
    assert len(receipts) == 2


def test_collect_reuses_external_snapshot(mini, tmp_path, monkeypatch):
    from awa_core import collect
    snap = tmp_path / "shared.sqlite"
    zcode.snapshot(mini, snap)
    monkeypatch.setenv("AWA_ROOT", str(tmp_path / "vault"))
    r = collect.run(source="zcode", loc=mini, since=DAY1_MS, until=DAY2_MS, snapshot_path=snap)
    assert r["status"] == "ok" and r["coverage"]["units"] == 3
    assert snap.is_file()       # 外部快照归调用方管理，不删除
    assert not list((tmp_path / "vault" / "meta" / "runtime" / "snapshots").glob("*.sqlite"))


def test_adapter_version_change_supersedes_in_place(mini, tmp_path, monkeypatch):
    """口径变更后重采：同一窗口仍只有一个批次（UNIQUE），内容被取代且旧版留档。"""
    from awa_core import collect
    monkeypatch.setenv("AWA_ROOT", str(tmp_path / "vault"))
    r1 = collect.run(source="zcode", loc=mini, since=DAY1_MS, until=DAY2_MS)
    assert r1["status"] == "ok"
    batch = r1["coverage"]["batch"]
    monkeypatch.setattr(zcode, "ADAPTER_VERSION", "0.0.1-test")
    r2 = collect.run(source="zcode", loc=mini, since=DAY1_MS, until=DAY2_MS)
    assert r2["status"] == "ok", r2.get("error_class")
    assert r2["coverage"]["reused"] is False and r2["coverage"]["superseded"] is True
    assert r2["coverage"]["batch"] == batch          # 批次 ID 稳定
    db = sqlite3.connect(tmp_path / "vault" / "meta" / "archive.db")
    assert db.execute("SELECT COUNT(*) FROM batch").fetchone()[0] == 1
    assert db.execute("SELECT adapter_version FROM batch").fetchone()[0] == "0.0.1-test"
    bdir = tmp_path / "vault" / "meta" / "batches" / batch
    assert (bdir / "history.jsonl").is_file()
    assert len(list(bdir.glob("units.superseded-*.jsonl"))) == 1   # 旧口径留档
    r3 = collect.run(source="zcode", loc=mini, since=DAY1_MS, until=DAY2_MS)
    assert r3["coverage"]["reused"] is True and r3["coverage"].get("superseded") is False


def test_collect_empty_day_is_explicit(mini, tmp_path, monkeypatch):
    """零单元日必须显式标 empty：来源无记录 ≠ 没工作，也不得与采集失败混淆。"""
    from awa_core import collect
    monkeypatch.setenv("AWA_ROOT", str(tmp_path / "vault"))
    start = DAY2_MS + 10 * 86_400_000            # 远离任何样本消息的空窗口
    r = collect.run(source="zcode", loc=mini, since=start, until=start + 86_400_000)
    assert r["status"] == "ok" and r["coverage"]["units"] == 0
    assert r["coverage"]["empty"] is True and r["coverage"]["cursor"] == "held_until_ingest"
