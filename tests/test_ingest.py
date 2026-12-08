"""入库（M2 元数据模式）：确定性事实入台账 + 同事务推进游标 + 幂等（先红后绿）。"""

import json
import re
import sqlite3
from datetime import datetime
from pathlib import Path

import pytest

from conftest import SCRIPTS  # noqa: E402
from fixtures_file_sources import UTC_DAY1, build_claude  # noqa: E402
from fixtures_zcode import build  # noqa: E402

from awa_core import collect, ingest  # noqa: E402

ZDAY = str(datetime.fromtimestamp(1787888400).date())          # zcode 样本消息所在本地日
CDAY = str(datetime.fromisoformat(UTC_DAY1.replace("Z", "+00:00")).astimezone().date())


def _db(vault):
    return sqlite3.connect(vault / "meta" / "archive.db")


@pytest.fixture()
def collected(tmp_path, monkeypatch):
    """两来源各采一个批次：zcode（会话 s1、s2，目录 /w/a）与 claude（s1、s2 同一 cwd）。"""
    monkeypatch.setenv("AWA_ROOT", str(tmp_path / "vault"))
    mini = tmp_path / "mini.sqlite"
    build(mini)
    z_since, z_until = collect.day_window(ZDAY)
    c_since, c_until = collect.day_window(CDAY)
    rz = collect.run("zcode", mini, z_since, z_until)
    rc = collect.run("claude", build_claude(tmp_path / "claude"), c_since, c_until)
    assert rz["status"] == "ok" and rc["status"] == "ok", (rz, rc)
    return tmp_path / "vault", rz["coverage"]["batch"], rc["coverage"]["batch"]


def test_ingest_commits_facts_and_cursor(collected):
    vault, zb, cb = collected
    r1 = ingest.run(zb)
    r2 = ingest.run(cb)
    assert r1["status"] == "ok" and r2["status"] == "ok", (r1.get("error_class"), r2.get("error_class"))
    assert r1["coverage"]["events_new"] == 2 and r2["coverage"]["events_new"] == 2
    assert r1["coverage"]["cursor"] == "advanced"
    db = _db(vault)
    assert [r[0] for r in db.execute("SELECT status FROM batch")] == ["committed", "committed"]
    # 项目按目录哈希登记为 pending，等待人工确认（D6）；claude 两个会话同一 cwd → 同一项目
    assert db.execute("SELECT display_name, status FROM project ORDER BY display_name").fetchall() \
        == [("a", "pending"), ("proj-alpha", "pending")]
    assert db.execute("SELECT COUNT(*) FROM project_alias WHERE alias_type='path_hash'").fetchone()[0] == 2
    assert db.execute("SELECT COUNT(*) FROM work_item").fetchone()[0] == 4
    assert db.execute("SELECT COUNT(*) FROM event").fetchone()[0] == 4
    assert db.execute("SELECT COUNT(*) FROM event_identity").fetchone()[0] == 4
    ids = [r[0] for r in db.execute("SELECT id FROM event")]
    assert all(re.fullmatch(r"evt_\d{8}_[0-9a-f]{10}", i) for i in ids)
    # 证据等级如实：元数据模式未经语义核验
    assert {r[0] for r in db.execute("SELECT confidence FROM event")} == {"low"}
    # 游标每来源一条，推进到批次上界
    cur = {r[0]: json.loads(r[1])["upper_bound"] for r in db.execute(
        "SELECT source_instance_id, position FROM cursor")}
    assert len(cur) == 2 and all(str(v).isdigit() for v in cur.values())


def test_ingest_is_idempotent_and_keeps_event_ids(collected):
    vault, zb, _ = collected
    first = ingest.run(zb)
    db = _db(vault)
    ids_before = sorted(r[0] for r in db.execute("SELECT id FROM event"))
    again = ingest.run(zb)
    assert again["status"] == "ok"
    assert again["coverage"]["events_new"] == 0 and again["coverage"]["cursor"] == "held"
    assert sorted(r[0] for r in db.execute("SELECT id FROM event")) == ids_before
    assert db.execute("SELECT COUNT(*) FROM event_identity").fetchone()[0] == 2
    assert db.execute("SELECT COUNT(*) FROM project").fetchone()[0] == 1    # 只入库了 zcode 批次
    assert first["coverage"]["events_new"] == 2


def test_ingest_unknown_batch_fails(collected):
    vault, _, _ = collected
    r = ingest.run("bat_nope")
    assert r["status"] == "failed" and r["error_class"] == "BatchNotFound"


def test_ingest_rejects_uncommitted_write_outside_lock(collected, tmp_path, monkeypatch):
    """拿不到单写锁时不得入库（退出语义 busy），也不能留下半截事务。"""
    from awa_core.lock import Lock
    vault, zb, _ = collected
    lock = Lock(vault / "meta" / "runtime" / "lock")
    lock.acquire()
    try:
        r = ingest.run(zb)
    finally:
        lock.release()
    assert r["status"] == "busy"
    db = _db(vault)
    assert db.execute("SELECT COUNT(*) FROM event").fetchone()[0] == 0
