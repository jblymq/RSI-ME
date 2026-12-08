"""合成 Claude Code / Cursor 样本（照 2026-12-08 实测的真实键结构造，全部虚构内容）。"""

import json
import os
from pathlib import Path

UTC_DAY1 = "2026-10-15T03:43:44.000Z"            # UTC
UTC_DAY1_LATE = "2026-10-15T18:30:00.000Z"       # = 本地 10-16 02:30（跨日界用例）
SECRET = "sk-" + "z" * 24


def _text(t):
    return {"type": "text", "text": t}


def _tool(name, **kw):
    return {"type": "tool_use", "name": name, "input": kw}


def build_claude(root: Path, title: str = "重构登录模块") -> Path:
    """~/.claude/projects/<munged>/<session>.jsonl：对话行 + 辅助行 + 带凭据的行。"""
    proj = root / "-home-u-proj-alpha"
    proj.mkdir(parents=True)
    common = {"cwd": "/home/u/proj-alpha", "version": "1"}
    lines = [
        {"type": "api-request-route", "sessionId": "s1", "provider": "x", "credential": SECRET},
        {"type": "custom-title", "sessionId": "s1", "customTitle": title},
        {"type": "user", "uuid": "u1", "sessionId": "s1", "timestamp": UTC_DAY1,
         "isSidechain": False, **common,
         "message": {"role": "user", "content": [_text("帮我重构登录模块")]}},
        {"type": "assistant", "uuid": "a1", "sessionId": "s1", "timestamp": UTC_DAY1_LATE,
         "isSidechain": False, **common,
         "message": {"role": "assistant", "content": [
             {"type": "thinking", "thinking": "...", "signature": "sig"},
             _text("先读现有实现"),
             {"type": "tool_use", "id": "t1", "name": "Read", "input": {"file_path": "SECRET_MARKER"}},
             {"type": "tool_use", "id": "t2", "name": "Edit", "input": {}},
         ]}},
        {"type": "user", "uuid": "u2", "sessionId": "s1", "timestamp": UTC_DAY1_LATE,
         "isSidechain": False, **common,
         "message": {"role": "user", "content": [
             {"type": "tool_result", "tool_use_id": "t1", "content": "body SECRET_MARKER " + SECRET},
         ]}},
        {"type": "assistant", "uuid": "a2", "sessionId": "s2", "timestamp": UTC_DAY1,
         "isSidechain": True, **common,
         "message": {"role": "assistant", "content": [_text("子代理在排查")]}},
        {"type": "cost-state", "sessionId": "s1", "totalCostUSD": 0.1},
    ]
    f = proj / "s1.jsonl"
    f.write_text("\n".join(json.dumps(x, ensure_ascii=False) for x in lines) + "\n", encoding="utf-8")
    return root


def build_cursor(root: Path, mtime_ms: int) -> Path:
    """~/.cursor/projects/<munged>/agent-transcripts/<id>.jsonl：无时间戳，另有 .md 导出件。"""
    # 真实布局：agent-transcripts/<会话ID目录>/<文件>.jsonl
    d = root / "home-u-Downloads-Widget-Core" / "agent-transcripts" / "sess-0001"
    d.mkdir(parents=True)
    lines = [
        {"role": "user", "message": {"content": [_text("给核心库补单元测试")]}},
        {"status": "ok", "type": "status"},
        {"role": "assistant", "message": {"content": [
            _text("先看现有用例"),
            _tool("Bash", command="pytest -q SECRET_MARKER"),
        ]}},
        {"error": "x", "status": "error", "type": "error"},
        {"role": "assistant", "message": {"content": [_text("12 passed")]}},
    ]
    f = d / "c1.jsonl"
    f.write_text("\n".join(json.dumps(x, ensure_ascii=False) for x in lines) + "\n", encoding="utf-8")
    (d / "segment_000.md").write_text("# 导出件 SECRET_MARKER\n不应被采集\n", encoding="utf-8")
    os.utime(f, (mtime_ms / 1000, mtime_ms / 1000))
    return root
