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

from . import invariants, receipt
from .config import Config, ConfigError, find_config, load, resolve_archive_root
from .db import connect, ensure_schema, open_existing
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
    checks["config"] = "absent" if cfg.path is None else f"loaded:{cfg.path.name}"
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

    r = receipt.new("probe", "preview", cfg.config_hash, cfg.workspace_id)
    receipt.finish(r, "ok" if all(v == "ok" for v in checks.values()) else "needs_review",
                   coverage=checks, outputs=[])
    path = receipt.write(r, out)
    print(json.dumps({"receipt": str(path), "status": r["status"], "checks": checks},
                     ensure_ascii=False, indent=2))
    return 0 if r["status"] == "ok" else 6


def cmd_status(args) -> int:
    repo = _find_repo_root(Path.cwd())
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
    lock = Lock(repo / ".awa-lock")
    held = lock.read()
    if held:
        stale = (time.time() - held.get("started_at", 0)) > cfg.lock_stale_minutes * 60
        info["lock"] = "stale" if stale else "held"
    else:
        info["lock"] = "free"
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
    p.set_defaults(func=cmd_lint)

    p = sub.add_parser("render", help="按台账重建视图（需配置 archive_root）")
    p.add_argument("--root", help="显式指定档案根（优先于配置）")
    p.add_argument("--all", action="store_true", help="全量重建（M0 仅 index）")
    p.set_defaults(func=cmd_render)

    sub.add_parser("version", help="打印版本与契约版本").set_defaults(
        func=lambda a: (print(f"awa {receipt.VERSION} (contract v{CONTRACT_VERSION})"), 0)[1]
    )

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
