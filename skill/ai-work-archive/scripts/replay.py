"""逐日回放与审计（M1）：一份快照跑一段日期，每天采集两次（验幂等）并独立对账。

只输出聚合数字（日期、条数、耗时、问题），不打印任何会话内容。
用法：python3 replay.py --from 2026-08-27 --to 2026-08-31 [--source zcode]
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from adapters import zcode  # noqa: E402
from awa_core import collect, invariants  # noqa: E402
from awa_core.config import load, resolve_archive_root  # noqa: E402


def _expected_messages(snap: Path, since: int, until: int) -> int:
    """独立对账口径：窗口内消息数，剔除已删除会话（与适配器同规则，但走另一条查询）。"""
    conn = sqlite3.connect(f"file:{snap}?mode=ro", uri=True)
    try:
        return conn.execute(
            "SELECT COUNT(*) FROM message m JOIN session s ON s.id = m.session_id "
            "WHERE m.time_created >= ? AND m.time_created < ? AND s.time_deleted IS NULL",
            (since, until)).fetchone()[0]
    finally:
        conn.close()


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
        if "text" in rec:
            issues.append(f"第 {i} 行含消息原文（违反 §1.3 不复制正文）")
            break
    for name, pat in invariants._SECRET_PATTERNS:
        if pat.search(raw):
            issues.append(f"批次文件凭据扫描命中: {name}")
    if invariants._ABS.search(raw):
        issues.append("批次文件含家目录真实路径（应只留哈希/不透明定位）")
    return issues


def replay(source: str, db: Path, date_from: str, date_to: str, cfg=None) -> dict:
    cfg = cfg or load(Path.cwd())
    root = resolve_archive_root(cfg)
    snap = root / "meta" / "runtime" / "snapshots" / "replay-shared.sqlite"
    t0 = time.time()
    zcode.snapshot(Path(db).expanduser(), snap)
    snap_secs = time.time() - t0
    rows, issues = [], []
    d = datetime.strptime(date_from, "%Y-%m-%d")
    end = datetime.strptime(date_to, "%Y-%m-%d")
    while d <= end:
        day = d.strftime("%Y-%m-%d")
        since, until = collect.day_window(day)
        t1 = time.time()
        r1 = collect.run(source, db, since, until, cfg, snapshot_path=snap)
        r2 = collect.run(source, db, since, until, cfg, snapshot_path=snap)
        secs = time.time() - t1
        day_issues = []
        cov = r1.get("coverage", {})
        if r1["status"] != "ok":
            day_issues.append(f"首次采集 status={r1['status']} err={r1.get('error_class')}")
        # 重跑必须复用同一批次且不再新增事实（幂等）
        if r2["status"] != "ok" or r2["coverage"].get("reused") is not True \
                or r2["coverage"].get("new_refs", 0) != 0:
            day_issues.append(
                f"重跑未幂等: status={r2['status']} reused={r2['coverage'].get('reused')} "
                f"new_refs={r2['coverage'].get('new_refs')}")
        if r1["status"] == "ok":
            expected = _expected_messages(snap, since, until)
            if expected != cov.get("units"):
                day_issues.append(f"对账不符: 采集 {cov.get('units')} vs 独立查询 {expected}")
            batch_file = root / "meta" / "batches" / cov["batch"] / "units.jsonl"
            day_issues += _audit_batch(batch_file, cov["units"])
        rows.append({"date": day, "units": cov.get("units"), "sessions": cov.get("sessions"),
                     "tools": cov.get("tools"), "secs": round(secs, 2),
                     "issues": len(day_issues)})
        issues += [f"{day}: {x}" for x in day_issues]
        d += timedelta(days=1)
    snap.unlink(missing_ok=True)
    report = {"source": source, "from": date_from, "to": date_to, "snapshot_secs": round(snap_secs, 1),
              "days": rows, "issues": issues}
    out = root / "meta" / "runtime" / "replay" / f"replay_{time.strftime('%Y%m%dT%H%M%S')}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    report["_report"] = str(out)
    return report


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="逐日回放与审计（只输出聚合数字）")
    ap.add_argument("--source", default="zcode")
    ap.add_argument("--from", dest="date_from", required=True, help="YYYY-MM-DD")
    ap.add_argument("--to", dest="date_to", required=True, help="YYYY-MM-DD")
    ap.add_argument("--db", help="来源库路径（默认 zcode 本地库）")
    args = ap.parse_args(argv)
    db = Path(args.db).expanduser() if args.db else collect.DEFAULT_ZCODE_DB
    rep = replay(args.source, db, args.date_from, args.date_to)
    print(f"{'日期':<12}{'单元':>6}{'会话':>6}{'工具':>6}{'秒':>7}  问题")
    for r in rep["days"]:
        cells = [r["date"]] + ["-" if r[k] is None else str(r[k])
                               for k in ("units", "sessions", "tools", "secs")]
        print(f"{cells[0]:<12}{cells[1]:>6}{cells[2]:>6}{cells[3]:>6}{cells[4]:>7}  {r['issues']}")
    print(f"快照 {rep['snapshot_secs']}s · 报告 {rep['_report']}")
    for i in rep["issues"]:
        print("问题:", i)
    return 0 if not rep["issues"] else 3


if __name__ == "__main__":
    sys.exit(main())
