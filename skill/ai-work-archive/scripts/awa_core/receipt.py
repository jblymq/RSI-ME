"""运行回执：构造、落盘（JSON + 台账）。无回执视为未运行。"""

from __future__ import annotations

import json
import secrets
import time
from pathlib import Path

from . import db as dbm
from .schema import CONTRACT_VERSION

VERSION = "0.2.0"


def new(entry: str, mode: str, config_hash: str, workspace_id: str) -> dict:
    return {
        "id": f"run_{time.strftime('%Y%m%dT%H%M%S')}_{secrets.token_hex(2)}",
        "entry": entry,
        "mode": mode,
        "version": VERSION,
        "contract_version": CONTRACT_VERSION,
        "config_hash": config_hash,
        "workspace_id": workspace_id,
        "started_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "finished_at": None,
        "status": "running",
        "coverage": {},
        "outputs": [],
        "error_class": None,
    }


def finish(r: dict, status: str, coverage: dict | None = None,
           outputs: list[str] | None = None, error_class: str | None = None) -> dict:
    r["finished_at"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    r["status"] = status
    r["coverage"] = coverage or {}
    r["outputs"] = outputs or []
    r["error_class"] = error_class
    return r


def write(r: dict, runtime_dir: Path, conn=None) -> Path:
    """写 JSON 回执；提供 conn 时同步入库（调用方保证在锁内）。"""
    out = Path(runtime_dir) / "receipts" / f"{r['id']}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    payload = dict(r)
    payload["coverage_json"] = json.dumps(r["coverage"], ensure_ascii=False, sort_keys=True)
    payload["outputs_json"] = json.dumps(r["outputs"], ensure_ascii=False)
    out.write_text(json.dumps(r, ensure_ascii=False, indent=2), encoding="utf-8")
    if conn is not None:
        dbm.record_receipt(conn, payload)
    return out
