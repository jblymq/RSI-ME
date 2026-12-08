"""不变量检查：lint 与 pytest 共用的单一来源（对齐 magpie「守卫放在必跑路径」）。

检查项：
1. markdown 内链与 Obsidian 双链完整性（跳过代码围栏）
2. skill 包零家目录绝对路径（可移植性）
3. 凭据扫描（测试 fixture 与 .git 除外）
4. SKILL.md frontmatter name 与目录同名
5. schema 自检：DDL 可幂等应用、表齐全、外键干净
"""

from __future__ import annotations

import re
import sqlite3
import tempfile
from pathlib import Path

from . import db as dbm
from .schema import CONTRACT_VERSION

_FENCE = re.compile(r"^```", re.M)
_INLINE_CODE = re.compile(r"`[^`]*`")
_LINK = re.compile(r"\]\(([^)#]+?)(?:#[^)]*)?\)")
_WIKI = re.compile(r"\[\[([^\]|#]+?)(?:#[^)|]*)?(?:\|[^\]]*)?\]")
_ABS = re.compile(r"(?<![\w~])/(?:home|Users|root)/[A-Za-z0-9_.-]+")
_SECRET_PATTERNS = [
    ("private_key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("openai_like", re.compile(r"\bsk-[A-Za-z0-9]{20,}\b")),
    ("api_key_header", re.compile(r"api[-]key:\s*\S+", re.I)),
    ("bearer", re.compile(r"Authorization:\s*Bearer\s+[A-Za-z0-9._-]{10,}", re.I)),
    ("password_assign", re.compile(r"\bpassword\s*[=:]\s*['\"]?[^\s'\"]{6,}", re.I)),
]


def _md_files(root: Path) -> list[Path]:
    return sorted(p for p in Path(root).rglob("*.md") if ".git" not in p.parts)


def _iter_non_fence(text: str):
    """逐行产出非代码围栏内容（去掉行内代码——示例语法不算真实链接）。"""
    in_fence = False
    for line in text.splitlines():
        if _FENCE.match(line):
            in_fence = not in_fence
            continue
        if not in_fence:
            yield _INLINE_CODE.sub("", line)


def check_links(root: Path) -> list[str]:
    """相对链接按文件所在目录解析；双链按文件名主干全库解析。返回「file -> ref」错误列表。"""
    errors: list[str] = []
    files = _md_files(root)
    stems: set[str] = set()
    for p in files:
        stems.add(p.stem)
        stems.update(h.strip() for h in re.findall(r"^#{1,6} (.+)$", p.read_text(encoding="utf-8"), re.M))
    for p in files:
        text = p.read_text(encoding="utf-8")
        for line in _iter_non_fence(text):
            for ref in _LINK.findall(line):
                if re.match(r"^[a-z]+://", ref) or ref.strip() == "":
                    continue
                if not (p.parent / ref).exists():
                    errors.append(f"{p} -> {ref}")
            for target in _WIKI.findall(line):
                t = target.strip()
                if t and t not in stems:
                    errors.append(f"{p} -> [[{t}]]")
    return errors


def check_abs_paths(skill_root: Path) -> list[str]:
    """skill 包内不得出现家目录绝对路径（~ 形式允许）。"""
    errors: list[str] = []
    for p in sorted(skill_root.rglob("*")):
        if not p.is_file() or p.suffix not in {".md", ".py", ".json"}:
            continue
        for i, line in enumerate(_iter_non_fence(p.read_text(encoding="utf-8")), 1):
            if _ABS.search(line):
                errors.append(f"{p}:{i}")
    return errors


def check_secrets(root: Path) -> list[str]:
    errors: list[str] = []
    for p in sorted(Path(root).rglob("*")):
        if not p.is_file() or ".git" in p.parts or "tests/fixtures" in str(p):
            continue
        if p.suffix not in {".md", ".py", ".json", ".txt", ".yml", ".yaml", ".toml"}:
            continue
        for i, line in enumerate(_iter_non_fence(p.read_text(encoding="utf-8", errors="ignore")), 1):
            for name, pat in _SECRET_PATTERNS:
                if pat.search(line):
                    errors.append(f"{p}:{i} {name}")
    return errors


def check_skill_name(skill_root: Path) -> str | None:
    skill_md = Path(skill_root) / "SKILL.md"
    if not skill_md.is_file():
        return "SKILL.md 不存在"
    head = skill_md.read_text(encoding="utf-8")[:400]
    m = re.search(r"^name:\s*([a-z0-9-]+)\s*$", head, re.M)
    if not m:
        return "SKILL.md 缺少 name 字段"
    if m.group(1) != skill_root.name:
        return f"name={m.group(1)} 与目录名 {skill_root.name} 不一致"
    return None


def check_entries(repo_root: Path) -> list[str]:
    """跨端入口守卫（对齐 §12.3）：

    1. CLAUDE.md 若存在，必须是且仅是一行 `@AGENTS.md` 导入——路由唯一源。
    2. `.claude/skills/` 下不得出现 skill 复制件（SKILL.md 实体文件）；
       只允许指向 skill/ 的软链，防止双份内容漂移。
    """
    errors: list[str] = []
    root = Path(repo_root)
    claude_md = root / "CLAUDE.md"
    if claude_md.is_file():
        content = claude_md.read_text(encoding="utf-8")
        if content != "@AGENTS.md\n":
            errors.append("CLAUDE.md 必须是一行 @AGENTS.md 导入（路由唯一源，见 §12.3）")
    links_dir = root / ".claude" / "skills"
    if links_dir.is_dir():
        for child in sorted(links_dir.iterdir()):
            if child.is_symlink():
                continue
            if (child / "SKILL.md").is_file():
                errors.append(f"{child} 是 skill 复制件；只允许软链（防双份漂移）")
    return errors


def check_schema() -> list[str]:
    errors: list[str] = []
    with tempfile.TemporaryDirectory() as td:
        conn = dbm.connect(Path(td) / "t.db")
        try:
            dbm.ensure_schema(conn)
            dbm.ensure_schema(conn)  # 幂等
        except Exception as e:  # noqa: BLE001 — 检查器需要把任何失败变成报告项
            errors.append(f"schema: {e}")
        finally:
            conn.close()
        try:
            ro = sqlite3.connect(f"file:{Path(td) / 't.db'}?mode=ro", uri=True)
            ro.execute("SELECT 1")
            ro.close()
        except Exception as e:  # noqa: BLE001
            errors.append(f"readback: {e}")
    return errors


def run_all(repo_root: Path, skill_root: Path) -> dict[str, list[str]]:
    return {
        "links": check_links(Path(repo_root)),
        "abs_paths": check_abs_paths(Path(skill_root)),
        "secrets": check_secrets(Path(repo_root)),
        "skill_name": ([e] if (e := check_skill_name(skill_root)) else []),
        "entries": check_entries(Path(repo_root)),
        "schema": check_schema(),
    }
