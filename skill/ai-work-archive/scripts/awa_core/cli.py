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
from . import daily as dailym
from . import invariants, receipt
from . import ingest, projects, query, views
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


# 依赖语义提炼/证据链的能力：显式告知未实现，绝不编造输出
_NOT_IMPLEMENTED = ("prepare-batch", "rules", "review", "profile", "work-item")


def cmd_collect(args) -> int:
    """只读采集到批次（M1：zcode / claude / cursor）。窗口必须显式给出，不默认扫历史。"""
    try:
        default_loc = collectm.default_loc(args.source)
    except collectm.UnknownSource:
        print(f"collect: 未知来源 {args.source}", file=sys.stderr)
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
    db = Path(args.db).expanduser() if args.db else default_loc
    snap = Path(args.snapshot).expanduser() if args.snapshot else None
    r = collectm.run(args.source, db, since, until, snapshot_path=snap)
    print(json.dumps({"status": r["status"], "coverage": r.get("coverage", {}),
                      "error_class": r.get("error_class"), "receipt": r.get("_receipt")},
                     ensure_ascii=False, indent=2))
    return {"ok": 0, "busy": 4}.get(r["status"], 3)


def cmd_not_implemented(args) -> int:
    """明确告知未实现，绝不编造输出（对齐 SKILL.md）。"""
    print(f"{args.cmd}: 未实现（依赖语义提炼/证据链；已实现命令见 --help）", file=sys.stderr)
    return 2


def _emit(r: dict) -> int:
    print(json.dumps({"status": r["status"], "coverage": r.get("coverage", {}),
                      "error_class": r.get("error_class"), "outputs": r.get("outputs", [])},
                     ensure_ascii=False, indent=2))
    return {"ok": 0, "busy": 4, "partial": 5}.get(r["status"], 3)


def cmd_daily(args) -> int:
    try:
        r = dailym.run(args.date, no_llm=args.no_llm)
    except ConfigError as e:
        print(f"daily: {e}", file=sys.stderr)
        return 2
    return _emit(r)


def cmd_ingest(args) -> int:
    try:
        r = ingest.run(args.batch)
    except ConfigError as e:
        print(f"ingest-candidates: {e}", file=sys.stderr)
        return 2
    return _emit(r)


def cmd_query(args) -> int:
    if not args.day and not args.project:
        print("query: 需要 --day 或 --project", file=sys.stderr)
        return 2
    try:
        root = resolve_archive_root(load(Path.cwd()))
    except ConfigError as e:
        print(f"query: {e}", file=sys.stderr)
        return 2
    print(json.dumps(query.run(root, day=args.day, project=args.project, limit=args.limit),
                     ensure_ascii=False, indent=2))
    return 0


def cmd_project(args) -> int:
    if args.action == "list":
        try:
            root = resolve_archive_root(load(Path.cwd()))
        except ConfigError as e:
            print(f"project: {e}", file=sys.stderr)
            return 2
        print(json.dumps(projects.list_projects(root), ensure_ascii=False, indent=2))
        return 0
    try:
        r = (projects.confirm(args.id) if args.action == "confirm"
             else projects.rename(args.id, args.name))
    except (ConfigError, ValueError) as e:
        print(f"project: {e}", file=sys.stderr)
        return 2
    return _emit(r)


def cmd_render(args) -> int:
    """按台账与批次重建视图：--day 渲染某日日报；否则全量（日报/项目页/索引/AGENT_INDEX）。"""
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
    conn = connect(root / "meta" / "archive.db")
    try:
        ensure_schema(conn)
        connect_locators(root / "meta" / "locators.db").close()  # 敏感定位独立库（§5.3）
        if args.day:
            page = views.render_day(root, args.day, cfg)
            coverage, outputs = {"day": args.day}, [str(page.relative_to(root))]
        else:
            coverage = views.render_all(root, cfg)
            outputs = ["index.md", "AGENT_INDEX.md"]
        lock.touch()  # 心跳：证明持有者存活路径可用
        receipt.finish(r, "ok", coverage=coverage, outputs=outputs)
        receipt.write(r, root / "meta" / "runtime", conn)
        print(json.dumps({"status": "ok", "root": str(root), **coverage}, ensure_ascii=False))
        return 0
    except Exception as e:  # noqa: BLE001 — CLI 层把异常转为回执
        receipt.finish(r, "failed", error_class=type(e).__name__)
        print(f"render: failed: {type(e).__name__}: {e}", file=sys.stderr)
        return 3
    finally:
        conn.close()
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

    p = sub.add_parser("render", help="重建视图：--day 某日日报；默认全量")
    p.add_argument("--root", help="显式指定档案根（优先于配置）")
    p.add_argument("--day", help="只渲染该日日报 YYYY-MM-DD")
    p.add_argument("--all", action="store_true", help="全量重建（默认行为，保留以便脚本兼容）")
    p.set_defaults(func=cmd_render)

    for name in _NOT_IMPLEMENTED:
        sub.add_parser(name, help="未实现，调用返回退出码 2").set_defaults(func=cmd_not_implemented)

    p = sub.add_parser("daily", help="编排：采集 → 入库 → 日报（元数据模式）")
    p.add_argument("--date", default=time.strftime("%Y-%m-%d"), help="统计日（默认今天）")
    p.add_argument("--no-llm", action="store_true", help="强制元数据模式（模型模式未接入）")
    p.set_defaults(func=cmd_daily)

    p = sub.add_parser("ingest-candidates", help="把已采集批次入库并推进游标（元数据模式）")
    p.add_argument("batch", help="批次 ID")
    p.set_defaults(func=cmd_ingest)

    p = sub.add_parser("query", help="只读查询：--day 看会话 / --project 看事件")
    p.add_argument("--day", help="YYYY-MM-DD")
    p.add_argument("--project", help="项目 ID 或显示名")
    p.add_argument("--limit", type=int, default=50, help="返回条数上限（默认 50）")
    p.set_defaults(func=cmd_query)

    p = sub.add_parser("project", help="项目维护（人工入口）：list / confirm / rename")
    sp = p.add_subparsers(dest="action", required=True)
    sp.add_parser("list", help="列出项目").set_defaults(func=cmd_project)
    c = sp.add_parser("confirm", help="待确认 → 已确认")
    c.add_argument("id")
    c.set_defaults(func=cmd_project)
    n = sp.add_parser("rename", help="改显示名（项目 ID 不变）")
    n.add_argument("id")
    n.add_argument("name")
    n.set_defaults(func=cmd_project)

    p = sub.add_parser("collect", help="只读采集到批次（M1：zcode/claude/cursor；游标不推进）")
    p.add_argument("--source", default="zcode", help="来源：zcode | claude | cursor")
    p.add_argument("--date", help="本地时区整日 YYYY-MM-DD")
    p.add_argument("--since", help="起始日 YYYY-MM-DD（含）")
    p.add_argument("--until", help="结束日 YYYY-MM-DD（不含）")
    p.add_argument("--db", help="来源库/目录路径（默认按来源解析本机位置）")
    p.add_argument("--snapshot", help="复用已有快照（仅 zcode；逐日回放共用，不删除）")
    p.set_defaults(func=cmd_collect)

    sub.add_parser("version", help="打印版本与契约版本").set_defaults(
        func=lambda a: (print(f"awa {receipt.VERSION} (contract v{CONTRACT_VERSION})"), 0)[1]
    )

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
