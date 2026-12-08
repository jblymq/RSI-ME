"""不变量：链接/双链、绝对路径、凭据、frontmatter。"""

from pathlib import Path

from conftest import REPO, SKILL
from awa_core import invariants


def test_repo_links_ok():
    assert invariants.check_links(REPO) == []


def test_broken_link_detected(tmp_path):
    (tmp_path / "a.md").write_text("[缺](missing.md)", encoding="utf-8")
    assert invariants.check_links(tmp_path)


def test_wikilink_resolves_and_detects_missing(tmp_path):
    (tmp_path / "2026-12-08.md").write_text("# x", encoding="utf-8")
    (tmp_path / "b.md").write_text("见 [[2026-12-08]] 与 [[不存在]]", encoding="utf-8")
    errs = invariants.check_links(tmp_path)
    assert len(errs) == 1 and "不存在" in errs[0]


def test_code_fence_links_ignored(tmp_path):
    (tmp_path / "c.md").write_text("```\n[假](nope.md)\n```\n", encoding="utf-8")
    assert invariants.check_links(tmp_path) == []


def test_abs_path_in_skill_detected(tmp_path):
    d = tmp_path / "sub"
    d.mkdir()
    (d / "x.md").write_text("路径是 /home/someone/secret", encoding="utf-8")
    (d / "ok.md").write_text("波浪线 ~/ok 可以", encoding="utf-8")
    errs = invariants.check_abs_paths(d)
    assert len(errs) == 1 and "x.md" in errs[0]


def test_skill_package_has_no_abs_paths():
    assert invariants.check_abs_paths(SKILL) == []


def test_secret_scan(tmp_path):
    fake = "sk-" + "x" * 24  # 程序化构造：字面量不落盘，避免自触发扫描
    (tmp_path / "s.md").write_text("key: " + fake, encoding="utf-8")
    (tmp_path / "clean.md").write_text("普通内容", encoding="utf-8")
    errs = invariants.check_secrets(tmp_path)
    assert len(errs) == 1 and "openai_like" in errs[0]


def test_fixtures_are_excluded_from_secret_scan(tmp_path):
    fx = tmp_path / "tests" / "fixtures"
    fx.mkdir(parents=True)
    (fx / "fake.md").write_text("sk-" + "y" * 24, encoding="utf-8")
    assert invariants.check_secrets(tmp_path) == []


def test_skill_name_matches_dir():
    assert invariants.check_skill_name(SKILL) is None


def test_schema_selfcheck_clean():
    assert invariants.check_schema() == []


def test_repo_root_detected():
    from awa_core.cli import _find_repo_root
    assert _find_repo_root(Path(__file__).parent) == REPO
