"""Claude Code 采集适配器（M1）：~/.claude/projects/<工程>/<会话>.jsonl，只读。

实测结构（2026-12-08）：每行一个 JSON，共 19 种 type；对话行是 user / assistant，
带 timestamp（UTC，尾缀 Z）、cwd、sessionId、isSidechain、message{role,content}。
- message.content 为字符串或部件列表：text / thinking / tool_use / tool_result / mcp_tool_*。
- 会话标题在独立的 custom-title 行；子代理会话标 isSidechain。
- 其余辅助行（api-request*、attachment、system、cost-state 等）一律不解析：
  其中 api-request-route 带 credential 键，tool_result 是工具输出——都不得外带。
"""

from __future__ import annotations

import json
from pathlib import Path

from . import common

SOURCE = "claude"
ADAPTER_VERSION = "0.1.1"
PRECISION = "message"
LOCATOR = "claude-jsonl"
DEFAULT_LOC = Path("~/.claude/projects")

_TOOL_PARTS = ("tool_use", "mcp_tool_use")
_RESULT_PARTS = ("tool_result", "mcp_tool_result")


def probe(root: Path) -> dict:
    p = Path(root).expanduser()
    files = list(p.rglob("*.jsonl")) if p.is_dir() else []
    return {"ok": bool(files), "files": len(files)}


def iter_units(root: Path, since_ms: int, until_ms: int):
    for f in sorted(Path(root).expanduser().rglob("*.jsonl")):
        conv: list[tuple[int, int, str, dict]] = []
        titles: dict[str, str] = {}
        try:
            fh = open(f, encoding="utf-8", errors="ignore")
        except OSError:
            continue
        with fh:
            for lineno, line in enumerate(fh, 1):
                try:
                    o = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(o, dict):
                    continue
                kind = o.get("type")
                if kind == "custom-title" and isinstance(o.get("customTitle"), str):
                    titles.setdefault(str(o.get("sessionId")), o["customTitle"])
                    continue
                if kind not in ("user", "assistant"):
                    continue
                ms = common.utc_ms(o.get("timestamp"))
                if ms is None or not (since_ms <= ms < until_ms):
                    continue
                conv.append((lineno, ms, line, o))
        for lineno, ms, line, o in conv:
            msg = o.get("message") if isinstance(o.get("message"), dict) else {}
            content = msg.get("content")
            texts: list[str] = []
            tools: list[dict] = []
            tool_count = 0
            is_tool_result = False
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
                    elif ptype in _TOOL_PARTS:
                        tool_count += 1
                        fact = {"tool": common.short(part.get("name")), "state": None}
                        if fact not in tools:
                            tools.append(fact)
                    elif ptype in _RESULT_PARTS:
                        is_tool_result = True
            sid = str(o.get("sessionId") or f.stem)
            sidechain = bool(o.get("isSidechain"))
            yield common.make_unit(
                source=SOURCE, ref=str(o.get("uuid") or f"{f.stem}:{lineno}"), session_key=sid,
                role=str(msg.get("role") or kind), ts_ms=ms, precision=PRECISION,
                text="\n".join(texts), tool_count=tool_count, tool_facts=tools,
                session={"parent": None, **common.dir_info(o.get("cwd")), "started": None,
                         "sub_agent": sidechain},
                title=common.title_of(titles.get(sid)), content_hash=common.sha(line, 64),
                sub_agent=sidechain, is_tool_result=is_tool_result, is_meta=bool(o.get("isMeta")),
                real_dir=o.get("cwd"))


def expected_count(root: Path, since_ms: int, until_ms: int) -> int:
    n = 0
    for f in Path(root).expanduser().rglob("*.jsonl"):
        with open(f, encoding="utf-8", errors="ignore") as fh:
            for line in fh:
                try:
                    o = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(o, dict) or o.get("type") not in ("user", "assistant"):
                    continue
                ms = common.utc_ms(o.get("timestamp"))
                if ms is not None and since_ms <= ms < until_ms:
                    n += 1
    return n
