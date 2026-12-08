"""台账 schema：幂等、约束、外键。"""

import sqlite3

from awa_core import db as dbm
from awa_core.schema import CONTRACT_VERSION, EXPECTED_TABLES, LEDGER_DDL


def test_schema_idempotent_and_complete(tmp_path):
    conn = dbm.connect(tmp_path / "a.db")
    v1 = dbm.ensure_schema(conn)
    v2 = dbm.ensure_schema(conn)
    assert v1 == v2 == CONTRACT_VERSION
    names = {r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}
    assert EXPECTED_TABLES <= names
    assert conn.execute("PRAGMA foreign_key_check").fetchall() == []


def _seed(conn):
    conn.execute("INSERT INTO project VALUES ('p','demo','active','t','t','internal')")
    conn.executemany("INSERT INTO artifact VALUES (?,?,?,?,'t')",
                     [("a1", "p", "报告", "pdf"), ("a2", "p", "演示", "html")])
    conn.execute("INSERT INTO artifact_version(id,artifact_id,locator,locator_kind,captured_at,"
                 "availability) VALUES ('v1','a1','x','path','t','available')")
    conn.commit()


def test_preferred_must_belong_to_same_artifact(tmp_path):
    conn = dbm.connect(tmp_path / "a.db")
    dbm.ensure_schema(conn)
    _seed(conn)
    conn.execute("INSERT INTO artifact_preferred VALUES ('a1','v1','verified','t')")
    try:
        conn.execute("INSERT INTO artifact_preferred VALUES ('a2','v1','cross','t')")
    except sqlite3.IntegrityError:
        pass
    else:
        raise AssertionError("跨产物主版本应被拒绝")


def test_stored_requires_snapshot_fields(tmp_path):
    conn = dbm.connect(tmp_path / "a.db")
    dbm.ensure_schema(conn)
    _seed(conn)
    base = ("INSERT INTO artifact_version(id,artifact_id,locator,locator_kind,captured_at,"
            "availability,archive_state,snapshot_ref,archive_hash,archive_verified_at) VALUES")
    conn.execute(base + " ('v3','a1','x','path','t','missing','stored','files/a1/v3/x','h','t')")
    try:
        conn.execute(base + " ('v4','a1','x','path','t','missing','stored',NULL,NULL,NULL)")
    except sqlite3.IntegrityError:
        pass
    else:
        raise AssertionError("stored 缺快照字段应被拒绝")
    conn.commit()
    assert conn.execute("PRAGMA foreign_key_check").fetchall() == []


def test_version_conflict_rejected(tmp_path):
    from awa_core.schema import LEDGER_DDL
    conn = dbm.connect(tmp_path / "a.db")
    conn.executescript(LEDGER_DDL)
    conn.execute("INSERT INTO meta VALUES ('contract_version','999')")
    conn.commit()
    try:
        dbm.ensure_schema(conn)
    except RuntimeError as e:
        assert "contract_version" in str(e)
    else:
        raise AssertionError("版本不匹配应拒绝执行")


def test_wal_enabled(tmp_path):
    conn = dbm.connect(tmp_path / "a.db")
    assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"


def _seed_batch(conn):
    conn.execute("INSERT INTO source_instance VALUES ('s','zcode','l','v',1,'t')")
    conn.execute("INSERT INTO batch VALUES ('b','s','a','z','u','open','v','{}','t',NULL)")


def test_enum_constraints_enforced(tmp_path):
    conn = dbm.connect(tmp_path / "a.db")
    dbm.ensure_schema(conn)
    _seed_batch(conn)
    try:
        conn.execute("INSERT INTO project VALUES ('p','x','NOT_A_STATUS','t','t','internal')")
    except sqlite3.IntegrityError:
        pass
    else:
        raise AssertionError("非法项目状态应被拒绝")
    conn.execute("INSERT INTO project VALUES ('p','x','active','t','t','internal')")
    try:
        conn.execute("INSERT INTO event(id,occurred_at,observed_at,tz,kind,status,actor,title,"
                     "confidence,batch_id,created_at) VALUES "
                     "('e','t','t','tz','NOT_KIND','done','user','x','high','b','t')")
    except sqlite3.IntegrityError:
        pass
    else:
        raise AssertionError("非法事件类型应被拒绝")
    try:
        conn.execute("INSERT INTO run_receipt(id,entry,mode,version,contract_version,config_hash,"
                     "workspace_id,started_at,status) VALUES "
                     "('r','probe','preview','v',1,'h','w','t','running')")
    except sqlite3.IntegrityError:
        pass
    else:
        raise AssertionError("运行中状态不应入台账（枚举只有完结态）")


def test_locators_db_separate(tmp_path):
    conn = dbm.connect_locators(tmp_path / "meta" / "locators.db")
    conn.execute("INSERT INTO locator_map VALUES ('l1','p','s','private')")
    conn.commit()
    names = {r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}
    assert names == {"locator_map"}


def _seed_identity_chain(conn):
    conn.execute("INSERT INTO source_instance VALUES ('s','zcode','l','v',1,'t')")
    conn.execute("INSERT INTO batch VALUES ('b','s','a','z','u','committed','v','{}','t','t')")
    conn.execute("INSERT INTO project VALUES ('p','x','active','t','t','internal')")


def _event(conn, eid, title):
    conn.execute("INSERT INTO event(id,occurred_at,observed_at,tz,kind,status,actor,title,"
                 "project_id,confidence,batch_id,created_at) VALUES "
                 "(?,?,?,?,?,?,?,?,?,?,?,?)",
                 (eid, 't', 't', 'Asia/Shanghai', 'task', 'in_progress', 'user', title,
                  'p', 'low', 'b', 't'))


def test_event_identity_unique_per_anchor_and_slot(tmp_path):
    """§5.4.1：身份 = (来源, 定位, 锚点, 事实槽)；同键只有一条，一个事件只对应一个身份。"""
    conn = dbm.connect(tmp_path / "a.db")
    dbm.ensure_schema(conn)
    _seed_identity_chain(conn)
    _event(conn, 'e1', '甲')
    _event(conn, 'e2', '乙')
    conn.execute("INSERT INTO event_identity VALUES ('s','loc','a1','base','e1')")
    conn.execute("INSERT INTO event_identity VALUES ('s','loc','a1','fact-2','e2')")   # 同锚点不同槽
    conn.commit()
    for row in (('s', 'loc', 'a1', 'base', 'e1'),      # 同键重复
                ('s', 'loc', 'a9', 'base', 'e1')):     # 一个事件两个身份
        try:
            conn.execute("INSERT INTO event_identity VALUES (?,?,?,?,?)", row)
        except sqlite3.IntegrityError:
            continue
        raise AssertionError(f"应被拒绝: {row}")
    assert conn.execute("PRAGMA foreign_key_check").fetchall() == []


def test_event_identity_is_in_contract():
    assert "event_identity" in EXPECTED_TABLES
    assert "CREATE TABLE IF NOT EXISTS event_identity" in LEDGER_DDL
