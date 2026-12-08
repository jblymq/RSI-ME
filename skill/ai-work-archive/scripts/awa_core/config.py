"""配置加载与根目录解析：写操作必须显式根目录，禁止默认写当前目录。

解析顺序（对齐 SKILL.md「根目录解析」）：
`--root`（调用方覆盖）> `AWA_ROOT` 环境变量 > `~/.config/ai-work-archive/awa.config.json` > 工程内 `awa.config.json`（向上找）。
"""

from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass, field
from pathlib import Path

CONFIG_FILENAME = "awa.config.json"
HOME_CONFIG = Path("~/.config/ai-work-archive") / CONFIG_FILENAME


class ConfigError(RuntimeError):
    """配置缺失或含未解析占位符。"""


@dataclass
class Config:
    contract_version: int = 1
    workspace_id: str = "RSI_ME"
    timezone: str = "Asia/Shanghai"
    archive_root: str | None = None
    lock_stale_minutes: int = 30
    sources: dict = field(default_factory=lambda: {
        "zcode": {"enabled": False},
        "claude": {"enabled": False},
        "cursor": {"enabled": False},
    })
    llm_enabled: bool = False
    path: Path | None = None
    source: str = ""  # env | home | repo | ""（未配置）

    @property
    def config_hash(self) -> str:
        payload = json.dumps({
            "archive_root": self.archive_root,
            "timezone": self.timezone,
            "llm_enabled": self.llm_enabled,
            "sources": self.sources,
        }, sort_keys=True, ensure_ascii=False)
        return "sha256:" + hashlib.sha256(payload.encode()).hexdigest()[:16]


def _apply(d: dict, c: Config) -> None:
    c.contract_version = int(d.get("contract_version", c.contract_version))
    c.workspace_id = str(d.get("workspace_id", c.workspace_id))
    c.timezone = str(d.get("timezone", c.timezone))
    c.archive_root = d.get("archive_root", c.archive_root)
    c.lock_stale_minutes = int(d.get("lock", {}).get("stale_minutes", c.lock_stale_minutes))
    if "sources" in d and isinstance(d["sources"], dict):
        for name, opts in d["sources"].items():
            c.sources.setdefault(name, {}).update(opts or {})
    c.llm_enabled = bool(d.get("llm", {}).get("enabled", False))


def find_config(start: Path) -> Path | None:
    """从 start 向上找 awa.config.json（工程目录自包含）。"""
    cur = start.resolve()
    for p in [cur, *cur.parents]:
        cand = p / CONFIG_FILENAME
        if cand.is_file():
            return cand
    return None


def load(start: Path = Path.cwd()) -> Config:
    """按 AWA_ROOT → 家目录配置 → 工程内配置 的顺序解析；文件缺失返回默认值（只读命令可用）。"""
    c = Config()
    env_root = os.environ.get("AWA_ROOT", "").strip()
    if env_root:
        c.archive_root = env_root
        c.source = "env"
        return c
    home_cfg = HOME_CONFIG.expanduser()
    if home_cfg.is_file():
        c.path = home_cfg
        c.source = "home"
        _apply(json.loads(home_cfg.read_text(encoding="utf-8")), c)
        return c
    path = find_config(start)
    if path is None:
        return c
    c.path = path
    c.source = "repo"
    _apply(json.loads(path.read_text(encoding="utf-8")), c)
    return c


def resolve_archive_root(c: Config) -> Path:
    """写操作用：archive_root 必须是已配置、已解析的真实目录。"""
    if not c.archive_root:
        raise ConfigError("archive_root 未配置：写操作必须显式指定独立私有根（awa.config.json 或 --root）")
    if "<" in c.archive_root:
        raise ConfigError("archive_root 仍是占位符，请先替换为真实绝对路径")
    p = Path(c.archive_root).expanduser()
    if not p.is_absolute():
        raise ConfigError("archive_root 必须是绝对路径（独立私有根，不随工程目录删除）")
    return p
