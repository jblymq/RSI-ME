"""台账 schema：幂等、约束、外键。"""

import sqlite3

from awa_core import db as dbm
from awa_core.schema import CONTRACT_VERSION, EXPECTED_TABLES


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
