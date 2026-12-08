"""采集编排（M1）：快照 → 单元 → 批次目录 + raw_ref；游标不推进（推进属 M2 入库）。"""

from __future__ import annotations

import hashlib
import json
import secrets
import shutil
import sqlite3
import time
from datetime import datetime
from pathlib import Path

from . import receipt
from .config import Config, load, resolve_archive_root
from .db import connect, ensure_schema
from .lock import Lock, LockBusy

DEFAULT_ZCODE_DB = Path("~/.zcode/cli/db/db.sqlite")


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _iso_ms(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000).astimezone().isoformat(timespec="seconds")


def day_window(date_str: str) -> tuple[int, int]:
    """本地时区整日 [00:00, 次日 00:00)，返回毫秒。"""
    d = datetime.strptime(date_str, "%Y-%m-%d").astimezone()
    start = int(d.timestamp() * 1000)
    return start, start + 24 * 3600 * 1000


def run(source: str, db: Path, since: int, until: int,
        cfg: Config | None = None, snapshot_path: Path | None = None) -> dict:
    from adapters import zcode

    cfg = cfg or load(Path.cwd())
    root = resolve_archive_root(cfg)
    lock = Lock(root / "meta" / "runtime" / "lock", cfg.lock_stale_minutes)
    r = receipt.new("collect", "daily", cfg.config_hash, cfg.workspace_id)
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
        db = Path(db).expanduser()
        src_id = "zc_" + hashlib.sha256(str(db.resolve()).encode()).hexdigest()[:8]
        conn.execute(
            "INSERT OR IGNORE INTO source_instance VALUES (?,?,?,?,?,?)",
            (src_id, source, "zcode 本地库", zcode.ADAPTER_VERSION, 1, _now()))

        pre = zcode.probe(db)
        if not pre.get("ok"):
            raise RuntimeError(f"source_unavailable:{pre.get('reason')}")

        if snapshot_path is not None:
            # 调用方提供快照（逐日回放共用一份，避免每天全库 backup）；归调用方管理
            units = list(zcode.iter_units(Path(snapshot_path), since, until))
        else:
            # 快照落在运行区临时位，提取后即删（原文不长期双份留存）
            tmpdir = root / "meta" / "runtime" / "snapshots"
            tmpdir.mkdir(parents=True, exist_ok=True)
            snap = tmpdir / f"zc_{secrets.token_hex(4)}.sqlite"
            try:
                zcode.snapshot(db, snap)
                units = list(zcode.iter_units(snap, since, until))
            finally:
                snap.unlink(missing_ok=True)

        window_start, window_end, upper = _iso_ms(since), _iso_ms(until), str(until)
        # 同窗口只允许一个批次（UNIQUE）：版本相同 → 复用；版本不同 → 原地取代并留档
        existing = conn.execute(
            "SELECT id, adapter_version, stats, finished_at FROM batch "
            "WHERE source_instance_id=? AND window_start=? AND window_end=? AND upper_bound=?",
            (src_id, window_start, window_end, upper)).fetchone()
        sessions = len({u["session_key"] for u in units})
        stats = {"units": len(units), "sessions": sessions,
                 "tools": sum(u["tool_count"] for u in units)}
        reused = superseded = False
        new_refs = 0
        created_dir = None
        if existing and existing[1] == zcode.ADAPTER_VERSION:
            batch_id, reused = existing[0], True
        else:
            superseded = existing is not None
            if existing:
                batch_id = existing[0]
            else:
                batch_id = f"bat_{time.strftime('%Y%m%dT%H%M%S')}_{secrets.token_hex(2)}"
            bdir = root / "meta" / "batches" / batch_id
            if not bdir.exists():
                bdir.mkdir(parents=True)
                created_dir = bdir     # 失败时清理孤儿目录，不留无台账记录的批次
            if superseded:
                old_ver = existing[1]
                units_file = bdir / "units.jsonl"
                if units_file.is_file():
                    units_file.replace(
                        bdir / f"units.superseded-{old_ver}-{time.strftime('%Y%m%dT%H%M%S')}.jsonl")
                with open(bdir / "history.jsonl", "a", encoding="utf-8") as h:
                    h.write(json.dumps({"adapter_version": old_ver,
                                        "stats": json.loads(existing[2] or "{}"),
                                        "finished_at": existing[3],
                                        "superseded_at": _now()},
                                       ensure_ascii=False) + "\n")
            with open(bdir / "units.jsonl", "w", encoding="utf-8") as f:
                for u in units:
                    # 只落元数据：原文不复制（§1.3），脱敏后的输入由 M2 prepare-batch 生成
                    meta = {k: v for k, v in u.items() if k != "text"}
                    meta["text_chars"] = len(u["text"])
                    # JSONL 一行一记录：ASCII 转义保证 U+2028 等行分隔符不会截断记录
                    f.write(json.dumps(meta, ensure_ascii=True) + "\n")
            if superseded:
                conn.execute(
                    "UPDATE batch SET status='collected', adapter_version=?, stats=?, "
                    "started_at=?, finished_at=? WHERE id=?",
                    (zcode.ADAPTER_VERSION, json.dumps(stats, ensure_ascii=False),
                     _now(), _now(), batch_id))
            else:
                conn.execute(
                    "INSERT INTO batch VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (batch_id, src_id, window_start, window_end, upper, "collected",
                     zcode.ADAPTER_VERSION, json.dumps(stats, ensure_ascii=False), _now(), _now()))
            for u in units:
                # 身份取定位键而非内容：同内容不同锚点是两条事实，不能被主键吞掉
                raw_id = "raw_" + hashlib.sha256(
                    f"{src_id}|{zcode.LOCATOR}|{u['ref']}|1".encode()).hexdigest()[:16]
                cur = conn.execute(
                    "INSERT OR IGNORE INTO raw_ref VALUES (?,?,?,?,?,?,?)",
                    (raw_id, src_id, zcode.LOCATOR, u["ref"], "1", _now(), u["content_hash"]))
                new_refs += max(cur.rowcount, 0)
        conn.commit()
        receipt.finish(r, "ok", coverage={**stats, "batch": batch_id, "reused": reused,
                                          "superseded": superseded, "new_refs": new_refs,
                                          # 零单元 = 来源在该窗口无记录；不等于「没工作」，更不等于失败
                                          "empty": len(units) == 0,
                                          "cursor": "held_until_ingest"},
                       outputs=[f"meta/batches/{batch_id}/units.jsonl"])
        r["_receipt"] = str(receipt.write(r, root / "meta" / "runtime", conn))
        return r
    except Exception as e:  # noqa: BLE001 — CLI 层把异常转为回执
        if created_dir is not None:
            shutil.rmtree(created_dir, ignore_errors=True)
        receipt.finish(r, "failed", error_class=type(e).__name__)
        r["_receipt"] = str(receipt.write(r, root / "meta" / "runtime", conn))
        return r
    finally:
        if conn is not None:
            conn.close()
        lock.release()
