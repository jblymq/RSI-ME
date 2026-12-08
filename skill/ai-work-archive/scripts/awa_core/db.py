"""台账连接与 schema 应用（幂等）。"""

from __future__ import annotations

import sqlite3
from pathlib import Path

from .schema import CONTRACT_VERSION, EXPECTED_TABLES, LEDGER_DDL, LOCATORS_DDL


def connect(db_path: Path) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def connect_locators(db_path: Path) -> sqlite3.Connection:
    """独立定位库（真实路径/会话 ID）；默认不参与任何导出。"""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(LOCATORS_DDL)
    conn.commit()
    return conn


def ensure_schema(conn: sqlite3.Connection) -> int:
    """幂等应用 DDL；返回 contract_version。重复执行无副作用。"""
    conn.executescript(LEDGER_DDL)
    row = conn.execute("SELECT value FROM meta WHERE key='contract_version'").fetchone()
    if row is None:
        conn.execute(
            "INSERT INTO meta(key, value) VALUES('contract_version', ?)",
            (str(CONTRACT_VERSION),),
        )
        version = CONTRACT_VERSION
    else:
        version = int(row[0])
        if version != CONTRACT_VERSION:
            raise RuntimeError(
                f"contract_version 不匹配：库={version} 代码={CONTRACT_VERSION}（升级需走迁移流程）"
            )
    conn.commit()
    _verify(conn)
    return version


def _verify(conn: sqlite3.Connection) -> None:
    names = {r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
    )}
    missing = EXPECTED_TABLES - names
    if missing:
        raise RuntimeError(f"schema 缺少表: {sorted(missing)}")
    fk = conn.execute("PRAGMA foreign_key_check").fetchall()
    if fk:
        raise RuntimeError(f"foreign_key_check 异常: {fk[:3]}")


def open_existing(db_path: Path) -> sqlite3.Connection | None:
    """只读命令用：库不存在返回 None，不创建。"""
    if not db_path.is_file():
        return None
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def record_receipt(conn: sqlite3.Connection, r: dict) -> None:
    conn.execute(
        """INSERT OR REPLACE INTO run_receipt
           (id, entry, mode, version, contract_version, config_hash, workspace_id,
            started_at, finished_at, status, coverage, outputs, error_class)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (
            r["id"], r["entry"], r["mode"], r["version"], r["contract_version"],
            r["config_hash"], r["workspace_id"], r["started_at"], r.get("finished_at"),
            r["status"], r.get("coverage_json", "{}"), r.get("outputs_json", "[]"),
            r.get("error_class"),
        ),
    )
    conn.commit()
