"""Cursor 采集适配器（M1）：~/.cursor/projects/<工程>/agent-transcripts/<会话>.jsonl，只读。

实测结构（2026-12-08）：每行一个 JSON，无任何时间戳。
- 消息行：{"role","message":{"content":[text | tool_use 部件]}}；tool_use 键为 input/name/type。
- 状态行：{"status","type"} / {"error","status","type"}，无角色，跳过。
- 同目录的 .md（INDEX.md / segment_*.md）是同一会话的导出件，与 .jsonl 重复，不采。
- 日归属只能取文件修改时间（precision=file_mtime）：整个文件的消息同属 mtime 所在日，
  跨天长会话会被整体归到最后写入日——这是来源限制，回执与日报必须如实标注。
- 工程目录名是被改写过的形式（如 home-u-Downloads-Widget-Core），只能作待确认项目的名称提示。
- 禁区：state.vscdb（含 secret| 键）不读。
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from . import common

SOURCE = "cursor"
ADAPTER_VERSION = "0.1.1"
PRECISION = "file_mtime"
LOCATOR = "cursor-transcripts"
DEFAULT_LOC = Path("~/.cursor/projects")


def _transcripts(root: Path):
    """真实布局：<projects>/<工程>/agent-transcripts/<会话ID>/<文件>.jsonl（会话目录是独立一层）。"""
    base = Path(root).expanduser()
    if not base.is_dir():
        return
    for dp, _, _ in os.walk(base):
        if Path(dp).name == "agent-transcripts":
            for f in sorted(Path(dp).rglob("*.jsonl")):
                yield f


def _project_hint(munged: str) -> str:
    """home-<用户>-<其余> → <其余>；拿不到真实路径，只作待确认项目的名称提示。"""
    parts = munged.split("-", 2)
    return parts[2] if len(parts) == 3 and parts[0] == "home" else munged


def probe(root: Path) -> dict:
    files = list(_transcripts(root))
    return {"ok": bool(files), "files": len(files)}


def iter_units(root: Path, since_ms: int, until_ms: int):
    for f in _transcripts(root):
        try:
            mtime_ms = int(os.path.getmtime(f) * 1000)
        except OSError:
            continue
        if not (since_ms <= mtime_ms < until_ms):
            continue
        at = next(p for p in f.parents if p.name == "agent-transcripts")
        munged = at.parent.name                      # 工程目录（改写名）
        session_id = f.parent.name                   # 会话目录名 = 会话键
        session = {"parent": None, "dir_hash": common.sha(munged, 12),
                   "dir_name": _project_hint(munged), "started": None, "sub_agent": False}
        with open(f, encoding="utf-8", errors="ignore") as fh:
            for lineno, line in enumerate(fh, 1):
                try:
                    o = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(o, dict) or "role" not in o or not isinstance(o.get("message"), dict):
                    continue
                texts: list[str] = []
                tools: list[dict] = []
                tool_count = 0
                content = o["message"].get("content")
                if isinstance(content, str):
                    texts.append(content.strip())
                elif isinstance(content, list):
                    for part in content:
                        if not isinstance(part, dict):
                            continue
                        ptype = part.get("type")
                        if ptype == "text":
                            text = (part.get("text") or "").strip()
                            if text:
                                texts.append(text)
                        elif ptype == "tool_use":
                            tool_count += 1
                            fact = {"tool": common.short(part.get("name")), "state": None}
                            if fact not in tools:
                                tools.append(fact)
                yield common.make_unit(
                    source=SOURCE, ref=f"{session_id}/{f.stem}:{lineno}", session_key=session_id,
                    role=str(o.get("role")), ts_ms=mtime_ms, precision=PRECISION,
                    text="\n".join(texts), tool_count=tool_count, tool_facts=tools,
                    session=session, title=None, content_hash=common.sha(line, 64),
                    session_ref=munged)


def expected_count(root: Path, since_ms: int, until_ms: int) -> int:
    n = 0
    for f in _transcripts(root):
        try:
            mtime_ms = int(os.path.getmtime(f) * 1000)
        except OSError:
            continue
        if not (since_ms <= mtime_ms < until_ms):
            continue
        with open(f, encoding="utf-8", errors="ignore") as fh:
            for line in fh:
                try:
                    o = json.loads(line)
                except ValueError:
                    continue
                if isinstance(o, dict) and "role" in o and isinstance(o.get("message"), dict):
                    n += 1
    return n
