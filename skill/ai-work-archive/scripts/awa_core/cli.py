"""awa CLI：probe / status / lint / render / version。

写权限边界（M0）：
- probe/lint/status/version 只读或只写显式 --out 目录；
- render 需要配置 archive_root（独立私有根），并持有单写锁，生成 index.md + 回执。
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

from . import collect as collectm
from . import invariants, receipt
from .config import Config, ConfigError, find_config, load, resolve_archive_root
from .db import connect, connect_locators, ensure_schema, open_existing
from .lock import Lock, LockBusy
from .schema import CONTRACT_VERSION


def _find_repo_root(start: Path) -> Path:
    """向上找 AGENTS.md 定位工程根。"""
    for p in [start.resolve(), *start.resolve().parents]:
        if (p / "AGENTS.md").is_file():
            return p
    return start.resolve()


def _default_skill_root(repo: Path) -> Path:
    return repo / "skill" / "ai-work-archive"


def cmd_probe(args) -> int:
    """环境自检：硬失败（python/frontmatter/链接/写权限）退出 3；否则 0（§13.1）。

    配置缺失不算失败（probe 是 preview 模式，正式任务建起来之前本就没有配置）。
    """
    out = Path(args.out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    repo = _find_repo_root(Path.cwd())
    skill = Path(args.skill).resolve() if args.skill else _default_skill_root(repo)
    cfg = load(Path.cwd())
    checks: dict[str, str] = {}

    checks["python"] = "ok" if sys.version_info >= (3, 10) else f"too_old_{sys.version_info}"
    checks["skill_frontmatter"] = invariants.check_skill_name(skill) or "ok"
    skill_links = invariants.check_links(skill)
    checks["skill_links"] = "ok" if not skill_links else f"broken_{len(skill_links)}"
    checks["config"] = ("absent" if cfg.source == ""
                        else f"loaded:{cfg.path.name}" if cfg.path else "env:AWA_ROOT")
    checks["archive_root"] = "unset" if not cfg.archive_root else (
        "placeholder" if "<" in str(cfg.archive_root) else str(Path(str(cfg.archive_root)).expanduser())
    )
    checks["sources"] = "skipped" if not args.sources else "not_implemented_m0"
    try:
        (out / ".probe-write-test").write_text("x")
        (out / ".probe-write-test").unlink(missing_ok=True)
        checks["out_writable"] = "ok"
    except OSError as e:
        checks["out_writable"] = f"fail:{e.errno}"

    hard = {k for k in ("python", "skill_frontmatter", "skill_links", "out_writable")}
    failed = [k for k in hard if checks[k] != "ok"]
    r = receipt.new("probe", "preview", cfg.config_hash, cfg.workspace_id)
    receipt.finish(r, "failed" if failed else "ok", coverage=checks, outputs=[],
                   error_class="probe_hard_fail" if failed else None)
    path = receipt.write(r, out)
    print(json.dumps({"receipt": str(path), "status": r["status"], "checks": checks,
                      "hard_failures": failed},
                     ensure_ascii=False, indent=2))
    return 3 if failed else 0


def cmd_status(args) -> int:
    cfg = load(Path.cwd())
    db_path = None
    if cfg.archive_root and "<" not in str(cfg.archive_root):
        db_path = Path(str(cfg.archive_root)).expanduser() / "meta" / "archive.db"
    info: dict = {"workspace_id": cfg.workspace_id, "contract_version": CONTRACT_VERSION,
                  "db": "unset"}
    if db_path and db_path.is_file():
        conn = open_existing(db_path)
        counts = {
            t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
            for t in ("event", "project", "artifact", "claim", "run_receipt")
        }
        last = conn.execute(
            "SELECT id, status, finished_at FROM run_receipt ORDER BY started_at DESC LIMIT 1"
        ).fetchone()
        info.update({"db": str(db_path), "counts": counts,
                     "last_receipt": list(last) if last else None})
        conn.close()
    elif db_path:
        info["db"] = "missing"
    # 锁状态来自档案根（与 render 同一路径），不是工程根
    try:
        root = resolve_archive_root(cfg)
        held = Lock(root / "meta" / "runtime" / "lock").read()
        if held:
            stale = (time.time() - Lock._active_ts(held)) > cfg.lock_stale_minutes * 60
            info["lock"] = "stale" if stale else "held"
        else:
            info["lock"] = "free"
    except ConfigError:
        info["lock"] = "unset"
    print(json.dumps(info, ensure_ascii=False, indent=2))
    return 0


def cmd_lint(args) -> int:
    repo = _find_repo_root(Path.cwd())
    skill = Path(args.skill).resolve() if args.skill else _default_skill_root(repo)
    results = invariants.run_all(repo, skill)
    failed = {k: v for k, v in results.items() if v}
    for name, items in results.items():
        print(f"{name}: {'ok' if not items else f'{len(items)} finding(s)'}")
        for it in items[:10]:
            print(f"  - {it}")
    if failed:
        print(f"lint: FAIL ({sum(len(v) for v in failed.values())} findings)")
        return 3
    print("lint: ok")
    return 0


_NOT_IMPLEMENTED = (
    "prepare-batch", "ingest-candidates", "daily", "rules",
    "review", "profile", "query", "project", "work-item",
)


def cmd_collect(args) -> int:
    """只读采集到批次（M1：仅 zcode）。窗口必须显式给出，不默认扫历史。"""
    if args.source != "zcode":
        print(f"collect: 来源 {args.source} 未实现（M1 仅 zcode）", file=sys.stderr)
        return 2
    try:
        if args.date:
            since, until = collectm.day_window(args.date)
        elif args.since:
            since, _ = collectm.day_window(args.since)
            until = collectm.day_window(args.until)[0] if args.until else since + 24 * 3600 * 1000
        else:
            print("collect: 需要 --date 或 --since/--until", file=sys.stderr)
            return 2
    except ValueError:
        print("collect: 日期格式应为 YYYY-MM-DD", file=sys.stderr)
        return 2
    db = Path(args.db).expanduser() if args.db else collectm.DEFAULT_ZCODE_DB
    snap = Path(args.snapshot).expanduser() if args.snapshot else None
    r = collectm.run(args.source, db, since, until, snapshot_path=snap)
    print(json.dumps({"status": r["status"], "coverage": r.get("coverage", {}),
                      "error_class": r.get("error_class"), "receipt": r.get("_receipt")},
                     ensure_ascii=False, indent=2))
    return {"ok": 0, "busy": 4}.get(r["status"], 3)


def cmd_not_implemented(args) -> int:
    """M0 明确告知未实现，绝不编造输出（对齐 SKILL.md）。"""
    print(f"{args.cmd}: 未实现（当前 M0；已实现命令见 --help 与 SKILL.md）", file=sys.stderr)
    return 2


def cmd_render(args) -> int:
    repo = _find_repo_root(Path.cwd())
    cfg = load(Path.cwd())
    if args.root:
        cfg.archive_root = str(Path(args.root).resolve())
    try:
        root = resolve_archive_root(cfg)
    except ConfigError as e:
        print(f"render: {e}", file=sys.stderr)
        return 2
    lock = Lock(root / "meta" / "runtime" / "lock", cfg.lock_stale_minutes)
    r = receipt.new("render", "manual", cfg.config_hash, cfg.workspace_id)
    try:
        lock.acquire()
    except LockBusy as e:
        receipt.finish(r, "busy", error_class=str(e))
        print(f"render: busy ({e})", file=sys.stderr)
        return 4
    try:
        conn = connect(root / "meta" / "archive.db")
        version = ensure_schema(conn)
        connect_locators(root / "meta" / "locators.db").close()  # 敏感定位独立库（§5.3）
        counts = {t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
                  for t in ("event", "project")}
        (root / "index.md").write_text(
            "# 个人 AI 工作档案\n\n"
            f"- contract_version: {version}\n"
            f"- workspace: {cfg.workspace_id}\n"
            f"- 事件: {counts['event']} · 项目: {counts['project']}\n"
            f"- 生成时间: {time.strftime('%Y-%m-%dT%H:%M:%S%z')}（运行信息，不属于事实）\n"
            "- 视图由台账重建：详细流程见 skill/ai-work-archive/references/daily.md（M1+）。\n",
            encoding="utf-8",
        )
        lock.touch()  # 心跳：证明持有者存活路径可用
        receipt.finish(r, "ok", coverage=counts, outputs=["index.md"])
        receipt.write(r, root / "meta" / "runtime", conn)
        print(json.dumps({"status": "ok", "root": str(root), **counts}, ensure_ascii=False))
        return 0
    except Exception as e:  # noqa: BLE001 — CLI 层把异常转为回执
        receipt.finish(r, "failed", error_class=type(e).__name__)
        print(f"render: failed: {e}", file=sys.stderr)
        return 3
    finally:
        lock.release()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="awa", description="个人 AI 工作档案 CLI")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("probe", help="环境/绑定/权限自检，只写 --out 目录")
    p.add_argument("--out", default=".awa-probe")
    p.add_argument("--skill", help="skill 包路径（默认自动定位）")
    p.add_argument("--sources", action="store_true", help="探测数据源（M0 未实现，返回 not_implemented）")
    p.set_defaults(func=cmd_probe)

    sub.add_parser("status", help="游标/回执/锁状态（只读）").set_defaults(func=cmd_status)

    p = sub.add_parser("lint", help="不变量检查：内链/双链、绝对路径、凭据、frontmatter、schema")
    p.add_argument("--skill", help="skill 包路径（默认自动定位）")
    p.add_argument("--strict", action="store_true",
                   help="预留：M0 所有发现即为失败，此开关暂无额外效果")
    p.set_defaults(func=cmd_lint)

    p = sub.add_parser("render", help="按台账重建视图（需配置 archive_root）")
    p.add_argument("--root", help="显式指定档案根（优先于配置）")
    p.add_argument("--all", action="store_true", help="全量重建（M0 仅 index）")
    p.set_defaults(func=cmd_render)

    for name in _NOT_IMPLEMENTED:
        sub.add_parser(name, help="未实现（M0），调用返回退出码 2").set_defaults(
            func=cmd_not_implemented)

    p = sub.add_parser("collect", help="只读采集到批次（M1：仅 zcode；游标不推进）")
    p.add_argument("--source", default="zcode", help="来源（M1 仅 zcode）")
    p.add_argument("--date", help="本地时区整日 YYYY-MM-DD")
    p.add_argument("--since", help="起始日 YYYY-MM-DD（含）")
    p.add_argument("--until", help="结束日 YYYY-MM-DD（不含）")
    p.add_argument("--db", help="覆盖来源库路径（默认 zcode 本地库）")
    p.add_argument("--snapshot", help="复用已有快照（逐日回放共用，不删除）")
    p.set_defaults(func=cmd_collect)

    sub.add_parser("version", help="打印版本与契约版本").set_defaults(
        func=lambda a: (print(f"awa {receipt.VERSION} (contract v{CONTRACT_VERSION})"), 0)[1]
    )

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
