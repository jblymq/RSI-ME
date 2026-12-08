"""逐日回放与审计（M1）：多来源 × 日期区间，每天每源采集两次（验幂等）并独立对账。

只输出聚合数字（日期、来源、条数、耗时、问题），不打印任何会话内容。
用法：python3 replay.py --source all --from 2026-08-27 --to 2026-12-08
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from adapters import ADAPTERS, get as get_adapter, zcode  # noqa: E402
from awa_core import collect, ingest, invariants, views  # noqa: E402
from awa_core.config import load, resolve_archive_root  # noqa: E402


def _audit_batch(batch_file: Path, units: int) -> list[str]:
    issues = []
    if not batch_file.is_file():
        return [f"批次文件缺失: {batch_file.name}"]
    raw = batch_file.read_text(encoding="utf-8")
    lines = [x for x in raw.split("\n") if x.strip()]
    if len(lines) != units:
        issues.append(f"批次记录数 {len(lines)} != 单元数 {units}")
    for i, line in enumerate(lines, 1):
        try:
            rec = json.loads(line)
        except ValueError:
            issues.append(f"第 {i} 行不是合法 JSON（记录被截断）")
            break
        if "text" in rec or any(k.startswith("_") for k in rec):
            issues.append(f"第 {i} 行含原文或敏感定位键（违反 §1.3）")
            break
    for name, pat in invariants._SECRET_PATTERNS:
        if pat.search(raw):
            issues.append(f"批次文件凭据扫描命中: {name}")
    if invariants._ABS.search(raw):
        issues.append("批次文件含家目录真实路径（应只留哈希/不透明定位）")
    return issues


def _audit_ledger(root: Path, cfg) -> list[str]:
    """入库后的独立对账：事件数 = 各批次去重后的会话数；身份表与事件一一对应；视图双链 0 死链。"""
    import sqlite3
    issues = []
    conn = sqlite3.connect(f"file:{root / 'meta' / 'archive.db'}?mode=ro", uri=True)
    try:
        sessions = set()
        for (bid, src_id) in conn.execute("SELECT id, source_instance_id FROM batch WHERE status='committed'"):
            f = root / "meta" / "batches" / bid / "units.jsonl"
            for line in f.read_text(encoding="utf-8").split("\n"):
                if line.strip():
                    sessions.add((src_id, json.loads(line)["session_key"]))
        n_events = conn.execute("SELECT COUNT(*) FROM event").fetchone()[0]
        n_ident = conn.execute("SELECT COUNT(*) FROM event_identity").fetchone()[0]
        if n_events != len(sessions):
            issues.append(f"事件数 {n_events} != 去重会话数 {len(sessions)}")
        if n_ident != n_events:
            issues.append(f"身份映射 {n_ident} 条与事件 {n_events} 条不一一对应")
        orphans = conn.execute(
            "SELECT COUNT(*) FROM batch WHERE status='collected'").fetchone()[0]
        if orphans:
            issues.append(f"{orphans} 个批次已采集未入库")
    finally:
        conn.close()
    stats = views.render_all(root, cfg)
    dead = invariants.check_links(root)
    if dead:
        issues.append(f"视图死链 {len(dead)} 处，例如 {dead[0].split(' -> ')[-1]}")
    idx = (root / "AGENT_INDEX.md").read_text(encoding="utf-8")
    if len(idx) > 2600:
        issues.append(f"AGENT_INDEX 超长：{len(idx)} 字符")
    print(f"全量视图：{stats['days']} 天日报 · {stats['projects']} 个项目页 · AGENT_INDEX {len(idx)} 字符")
    return issues


def replay(sources: list[str], locs: dict, date_from: str, date_to: str, cfg=None,
           commit: bool = False) -> dict:
    cfg = cfg or load(Path.cwd())
    root = resolve_archive_root(cfg)
    sources = list(ADAPTERS) if sources == ["all"] else sources
    for s in sources:
        get_adapter(s)                          # 未知来源直接抛 UnknownSource
    snap, snap_secs = None, 0.0
    if "zcode" in sources:
        # 整轮回放共用一份快照：真实库约 0.9GB，逐日 backup 既慢又无谓写盘
        snap = root / "meta" / "runtime" / "snapshots" / "replay-shared.sqlite"
        t0 = time.time()
        zcode.snapshot(Path(locs.get("zcode", collect.default_loc("zcode"))).expanduser(), snap)
        snap_secs = time.time() - t0
    rows, issues = [], []
    d = datetime.strptime(date_from, "%Y-%m-%d")
    end = datetime.strptime(date_to, "%Y-%m-%d")
    try:
        while d <= end:
            day = d.strftime("%Y-%m-%d")
            for s in sources:
                adp = get_adapter(s)
                loc = Path(locs.get(s, collect.default_loc(s))).expanduser()
                since, until = collect.day_window(day)
                kw = {"snapshot_path": snap} if s == zcode.SOURCE else {}
                t1 = time.time()
                r1 = collect.run(s, loc, since, until, cfg, **kw)
                ri = ingest.run(r1["coverage"]["batch"], cfg) if (commit and r1["status"] == "ok") else None
                r2 = collect.run(s, loc, since, until, cfg, **kw)
                secs = time.time() - t1
                cov = r1.get("coverage", {})
                day_issues = []
                if r1["status"] != "ok":
                    day_issues.append(f"首次采集 status={r1['status']} err={r1.get('error_class')}")
                # 重跑必须复用同一批次且不再新增事实（幂等）
                if r2["status"] != "ok" or r2["coverage"].get("reused") is not True \
                        or r2["coverage"].get("new_refs", 0) != 0:
                    day_issues.append(
                        f"重跑未幂等: status={r2['status']} reused={r2['coverage'].get('reused')} "
                        f"new_refs={r2['coverage'].get('new_refs')}")
                if ri is not None and ri["status"] != "ok":
                    day_issues.append(f"入库 status={ri['status']} err={ri.get('error_class')}")
                if r1["status"] == "ok":
                    read_from = snap if s == zcode.SOURCE else loc
                    expected = adp.expected_count(read_from, since, until)
                    if expected != cov.get("units"):
                        day_issues.append(f"对账不符: 采集 {cov.get('units')} vs 独立查询 {expected}")
                    batch_file = root / "meta" / "batches" / cov["batch"] / "units.jsonl"
                    day_issues += _audit_batch(batch_file, cov["units"])
                if ri is not None and ri["status"] == "ok" and ri["coverage"].get("events_new", 0) != 0 \
                        and cov.get("reused") is True:
                    day_issues.append("复用旧批次却新增了事件（入库不幂等）")
                rows.append({"date": day, "source": s, "units": cov.get("units"),
                             "sessions": cov.get("sessions"), "tools": cov.get("tools"),
                             "precision": cov.get("precision"), "secs": round(secs, 2),
                             "issues": len(day_issues)})
                issues += [f"{day} {s}: {x}" for x in day_issues]
            d += timedelta(days=1)
    finally:
        if snap is not None:
            snap.unlink(missing_ok=True)
    if commit:
        issues += _audit_ledger(root, cfg)
    report = {"sources": sources, "from": date_from, "to": date_to, "commit": commit,
              "snapshot_secs": round(snap_secs, 1), "days": rows, "issues": issues}
    out = root / "meta" / "runtime" / "replay" / f"replay_{time.strftime('%Y%m%dT%H%M%S')}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    report["_report"] = str(out)
    return report


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="逐日回放与审计（只输出聚合数字）")
    ap.add_argument("--source", default="zcode", help="zcode | claude | cursor | all")
    ap.add_argument("--from", dest="date_from", required=True, help="YYYY-MM-DD")
    ap.add_argument("--to", dest="date_to", required=True, help="YYYY-MM-DD")
    ap.add_argument("--db", help="来源库/目录路径（单来源时覆盖默认位置）")
    ap.add_argument("--commit", action="store_true",
                    help="逐日采集后入库（推进游标），结束后全量渲染并对账")
    args = ap.parse_args(argv)
    sources = ["all"] if args.source == "all" else [args.source]
    locs = {args.source: args.db} if args.db and args.source != "all" else {}
    try:
        rep = replay(sources, locs, args.date_from, args.date_to, commit=args.commit)
    except Exception as e:  # noqa: BLE001 — 配置/来源错误直接报给调用者
        print(f"replay: {type(e).__name__}: {e}", file=sys.stderr)
        return 2
    print(f"{'日期':<12}{'来源':<8}{'单元':>6}{'会话':>6}{'工具':>6}{'秒':>7}  问题")
    for r in rep["days"]:
        cells = [r["date"], r["source"]] + ["-" if r[k] is None else str(r[k])
                                            for k in ("units", "sessions", "tools", "secs")]
        print(f"{cells[0]:<12}{cells[1]:<8}{cells[2]:>6}{cells[3]:>6}{cells[4]:>6}{cells[5]:>7}"
              f"  {r['issues']}")
    print(f"快照 {rep['snapshot_secs']}s · 报告 {rep['_report']}")
    for i in rep["issues"]:
        print("问题:", i)
    return 0 if not rep["issues"] else 3


if __name__ == "__main__":
    sys.exit(main())
