"""采集编排（M1）：定位来源 → 单元 → 批次目录 + raw_ref；游标不推进（推进属 M2 入库）。

三端统一走 adapters.get(source)；批次只落元数据（无原文、无真实路径），
敏感定位（真实目录）单独写 locators.db，默认不参与任何导出。
"""

from __future__ import annotations

import hashlib
import json
import secrets
import shutil
import sqlite3
import time
from datetime import datetime
from pathlib import Path

from adapters import UnknownSource, get as get_adapter, zcode
from . import invariants, receipt
from .config import Config, load, resolve_archive_root
from .db import connect, connect_locators, ensure_schema
from .lock import Lock, LockBusy

DEFAULT_ZCODE_DB = zcode.DEFAULT_LOC      # 兼容旧调用方
_SRC_PREFIX = {"zcode": "zc", "claude": "cl", "cursor": "cu"}


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _iso_ms(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000).astimezone().isoformat(timespec="seconds")


def day_window(date_str: str) -> tuple[int, int]:
    """本地时区整日 [00:00, 次日 00:00)，返回毫秒。"""
    d = datetime.strptime(date_str, "%Y-%m-%d").astimezone()
    start = int(d.timestamp() * 1000)
    return start, start + 24 * 3600 * 1000


def default_loc(source: str) -> Path:
    return get_adapter(source).DEFAULT_LOC


def _is_human_message(u: dict) -> bool:
    return u["role"] == "user" and not u["is_tool_result"] and not u["is_meta"]


def run(source: str, loc: Path, since: int, until: int,
        cfg: Config | None = None, snapshot_path: Path | None = None) -> dict:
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
    created_dir = None
    try:
        adp = get_adapter(source)               # 未知来源 → failed 回执，不猜
        conn = connect(root / "meta" / "archive.db")
        ensure_schema(conn)
        loc = Path(loc).expanduser()
        src_id = f"{_SRC_PREFIX[source]}_" + hashlib.sha256(
            str(loc.resolve()).encode()).hexdigest()[:8]
        conn.execute(
            "INSERT OR IGNORE INTO source_instance VALUES (?,?,?,?,?,?)",
            (src_id, source, f"{source} 本地来源", adp.ADAPTER_VERSION, 1, _now()))

        pre = adp.probe(loc)
        if not pre.get("ok"):
            raise RuntimeError(f"source_unavailable:{pre.get('reason')}")

        if source == zcode.SOURCE and snapshot_path is None:
            # 在线库先取一致快照，落在运行区临时位，提取后即删（原文不长期双份留存）
            tmpdir = root / "meta" / "runtime" / "snapshots"
            tmpdir.mkdir(parents=True, exist_ok=True)
            snap = tmpdir / f"zc_{secrets.token_hex(4)}.sqlite"
            try:
                zcode.snapshot(loc, snap)
                units = list(adp.iter_units(snap, since, until))
            finally:
                snap.unlink(missing_ok=True)
        else:
            # 调用方提供快照（逐日回放共用一份，避免每天全库 backup，归调用方管理）；
            # 文件型来源（claude/cursor）只读直读，无需快照
            read_from = Path(snapshot_path) if snapshot_path is not None else loc
            units = list(adp.iter_units(read_from, since, until))

        window_start, window_end, upper = _iso_ms(since), _iso_ms(until), str(until)
        # 同窗口只允许一个批次（UNIQUE）：版本相同 → 复用；版本不同 → 原地取代并留档
        existing = conn.execute(
            "SELECT id, adapter_version, stats, finished_at FROM batch "
            "WHERE source_instance_id=? AND window_start=? AND window_end=? AND upper_bound=?",
            (src_id, window_start, window_end, upper)).fetchone()
        stats = {
            "units": len(units),
            "sessions": len({u["session_key"] for u in units}),
            "tools": sum(u["tool_count"] for u in units),
            "human_messages": sum(1 for u in units if _is_human_message(u)),
            "precision": adp.PRECISION,
        }
        reused = superseded = False
        new_refs = 0
        if existing and existing[1] == adp.ADAPTER_VERSION:
            batch_id, reused = existing[0], True
        else:
            superseded = existing is not None
            batch_id = existing[0] if existing else \
                f"bat_{time.strftime('%Y%m%dT%H%M%S')}_{secrets.token_hex(2)}"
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
                                       ensure_ascii=True) + "\n")
            with open(bdir / "units.jsonl", "w", encoding="utf-8") as f:
                for u in units:
                    # 只落元数据：原文与下划线开头的敏感定位都不复制（§1.3）；
                    # 脱敏后的模型输入由 M2 prepare-batch 生成
                    meta = {k: v for k, v in u.items() if k != "text" and not k.startswith("_")}
                    meta["text_chars"] = len(u["text"])
                    # 标题是自由文本：已洗路径；再命中凭据模式则整条置空（不部分脱敏，避免残留）
                    t = meta.get("title")
                    if isinstance(t, str) and any(pat.search(t) for _, pat in invariants._SECRET_PATTERNS):
                        meta["title"] = None
                    # JSONL 一行一记录：ASCII 转义保证 U+2028 等行分隔符不会截断记录
                    f.write(json.dumps(meta, ensure_ascii=True) + "\n")
            if superseded:
                conn.execute(
                    "UPDATE batch SET status='collected', adapter_version=?, stats=?, "
                    "started_at=?, finished_at=? WHERE id=?",
                    (adp.ADAPTER_VERSION, json.dumps(stats, ensure_ascii=True),
                     _now(), _now(), batch_id))
            else:
                conn.execute(
                    "INSERT INTO batch VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (batch_id, src_id, window_start, window_end, upper, "collected",
                     adp.ADAPTER_VERSION, json.dumps(stats, ensure_ascii=True), _now(), _now()))
            for u in units:
                # 身份取定位键而非内容：同内容不同锚点是两条事实，不能被主键吞掉
                raw_id = "raw_" + hashlib.sha256(
                    f"{src_id}|{adp.LOCATOR}|{u['ref']}|1".encode()).hexdigest()[:16]
                cur = conn.execute(
                    "INSERT OR IGNORE INTO raw_ref VALUES (?,?,?,?,?,?,?)",
                    (raw_id, src_id, adp.LOCATOR, u["ref"], "1", _now(), u["content_hash"]))
                new_refs += max(cur.rowcount, 0)
        conn.commit()
        _record_locators(root, src_id, loc, units)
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


def _record_locators(root: Path, src_id: str, loc: Path, units: list[dict]) -> None:
    """真实目录与来源路径只进 locators.db（private）；主台账与批次只留哈希。"""
    lconn = connect_locators(root / "meta" / "locators.db")
    try:
        lconn.execute("INSERT OR REPLACE INTO locator_map VALUES (?,?,?,?)",
                      (f"src:{src_id}", str(loc), None, "private"))
        seen: set[str] = set()
        for u in units:
            h = u["session"].get("dir_hash")
            if h in seen:
                continue
            seen.add(h)
            lconn.execute("INSERT OR REPLACE INTO locator_map VALUES (?,?,?,?)",
                          (f"dir:{h}", u.get("_real_dir"), u.get("_session_ref"), "private"))
        lconn.commit()
    finally:
        lconn.close()
