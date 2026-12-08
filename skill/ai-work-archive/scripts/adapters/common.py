"""适配器公共契约：三端产出同构单元（键集合一致），下游只认这一种形状。

单元分两类字段：
- 可落盘的元数据：source/ref/session_key/role/ts/ts_ms/precision/tool_count/tool_facts/session/title/…
- 仅内存、采集落盘时必须剔除：text（原文）、下划线开头键（真实目录等敏感定位，只进 locators.db）。
"""

from __future__ import annotations

import hashlib
import re
from datetime import datetime
from pathlib import Path

TEXT_CAP = 2000
TOOL_CAP = 10
TITLE_CAP = 120


def iso(ms: int) -> str:
    """毫秒时间戳 → 本地时区 ISO（归档日界按本地时区）。"""
    return datetime.fromtimestamp(ms / 1000).astimezone().isoformat(timespec="seconds")


def utc_ms(value: str) -> int | None:
    """UTC 的 ISO（尾缀 Z）→ 毫秒时间戳；无法解析返回 None。"""
    if not isinstance(value, str) or not value:
        return None
    try:
        return int(datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp() * 1000)
    except ValueError:
        return None


def sha(text: str, n: int = 16) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:n]


def short(value, cap: int = 40) -> str | None:
    """枚举/标识类短字符串；超长或为空一律截断为 None，绝不放行自由文本。"""
    if not isinstance(value, str) or not value:
        return None
    return value[:cap]


_ABS_PATH = re.compile(r"(?<![\w~])/(?:home|Users|root)/[^\s'\"`，。；）)]+")


def title_of(value) -> str | None:
    """会话标题：是自由文本——先洗掉真实路径，再压平空白、限长；非字符串视为无。"""
    if not isinstance(value, str):
        return None
    text = " ".join(_ABS_PATH.sub("<路径>", value).split())[:TITLE_CAP]
    return text or None


def dir_info(path) -> dict:
    """目录 → 哈希 + 名称提示（§8.5：待确认项目的建议名取目录名）；真实路径不在此出现。"""
    p = str(path or "")
    return {"dir_hash": sha(p, 12), "dir_name": Path(p).name if p else None}


def make_unit(*, source, ref, session_key, role, ts_ms, precision, text, tool_count,
              tool_facts, session, title, content_hash, sub_agent=False,
              is_tool_result=False, is_meta=False, real_dir=None, session_ref=None) -> dict:
    return {
        "source": source,
        "ref": ref,
        "session_key": session_key,
        "role": role,
        "ts": iso(ts_ms),
        "ts_ms": ts_ms,
        "precision": precision,
        "text": text[:TEXT_CAP],
        "tool_count": tool_count,
        "tool_facts": tool_facts[:TOOL_CAP],
        "session": session,
        "title": title,
        "content_hash": content_hash,
        "sub_agent": sub_agent,
        "is_tool_result": is_tool_result,
        "is_meta": is_meta,
        "_real_dir": real_dir,
        "_session_ref": session_ref,
    }
