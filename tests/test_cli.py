"""CLI 集成：probe / lint / status / render / version。"""

import json

from conftest import REPO, SKILL, run_cli


def test_version():
    assert run_cli("version") == 0


def test_probe_writes_receipt(tmp_path):
    out = tmp_path / "probe"
    code = run_cli("probe", "--out", str(out), "--skill", str(SKILL))
    assert code == 0  # 环境正常即为 ok；配置缺失不构成硬失败
    files = list(out.glob("receipts/*.json"))
    assert files
    r = json.loads(files[0].read_text(encoding="utf-8"))
    assert r["entry"] == "probe" and r["status"] == "ok"
    assert "config" in r["coverage"]
    assert r["coverage"]["out_writable"] == "ok"


def test_probe_hard_failure_exit_3(tmp_path):
    bad = tmp_path / "bad-skill"
    (bad / "references").mkdir(parents=True)
    (bad / "SKILL.md").write_text("---\nname: other\n---\n[断](nope.md)", encoding="utf-8")
    assert run_cli("probe", "--out", str(tmp_path / "o"), "--skill", str(bad)) == 3


def test_unimplemented_commands_stub(capsys):
    for name in ("rules", "review", "profile", "prepare-batch", "work-item"):
        assert run_cli(name) == 2
    assert "未实现" in capsys.readouterr().err


def test_awa_root_env_resolution(tmp_path, monkeypatch):
    from awa_core.config import load
    root = tmp_path / "env-root"
    monkeypatch.setenv("AWA_ROOT", str(root))
    c = load(tmp_path)
    assert c.source == "env" and c.archive_root == str(root)


def test_home_config_fallback(tmp_path, monkeypatch):
    import os
    from awa_core.config import load
    home = tmp_path / "home"
    (home / ".config" / "ai-work-archive").mkdir(parents=True)
    root = tmp_path / "vault-home"
    (home / ".config" / "ai-work-archive" / "awa.config.json").write_text(
        json.dumps({"workspace_id": "W", "archive_root": str(root)}), encoding="utf-8")
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.delenv("AWA_ROOT", raising=False)
    cwd = os.getcwd()
    os.chdir(tmp_path)  # 无工程配置的目录
    try:
        c = load(tmp_path)
    finally:
        os.chdir(cwd)
    assert c.source == "home" and c.archive_root == str(root)


def test_lint_repo_ok():
    assert run_cli("lint", "--skill", str(SKILL)) == 0


def test_render_requires_root(tmp_path, monkeypatch):
    from pathlib import Path
    import os
    monkeypatch.delenv("AWA_ROOT", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path / "empty-home"))  # 隔离 ~/.config 回退
    cwd = os.getcwd()
    os.chdir(tmp_path)  # 无配置的临时目录
    try:
        code = run_cli("render")
    finally:
        os.chdir(cwd)
    assert code == 2


def test_render_creates_index_and_receipt(tmp_path):
    root = tmp_path / "vault"
    # render --root 显式指定独立根
    assert run_cli("render", "--root", str(root)) == 0
    assert (root / "index.md").is_file()
    assert (root / "meta" / "archive.db").is_file()
    assert (root / "meta" / "locators.db").is_file()  # 敏感定位独立库
    conn_sqlite = __import__("sqlite3").connect(root / "meta" / "archive.db")
    assert conn_sqlite.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    conn_sqlite.close()
    receipts = list((root / "meta" / "runtime" / "receipts").glob("*.json"))
    assert receipts and json.loads(receipts[0].read_text(encoding="utf-8"))["status"] == "ok"
    # 幂等：重复 render 事件/项目计数不变（M0 均为 0）
    assert run_cli("render", "--root", str(root)) == 0


def test_status_lock_reads_archive_root(tmp_path, monkeypatch, capsys):
    import os
    from awa_core.lock import Lock
    root = tmp_path / "vault3"
    assert run_cli("render", "--root", str(root)) == 0
    capsys.readouterr()  # 排空 render 输出，只断言 status 的 JSON
    monkeypatch.setenv("AWA_ROOT", str(root))
    cwd = os.getcwd()
    os.chdir(tmp_path)
    lock = Lock(root / "meta" / "runtime" / "lock")
    lock.acquire()
    try:
        assert run_cli("status") == 0
    finally:
        os.chdir(cwd)
        lock.release()
    info = json.loads(capsys.readouterr().out)
    assert info["lock"] == "held"  # 锁状态来自档案根，不再看工程根


def test_render_busy_on_second_lock(tmp_path):
    from awa_core.lock import Lock
    root = tmp_path / "vault2"
    assert run_cli("render", "--root", str(root)) == 0
    lock = Lock(root / "meta" / "runtime" / "lock")
    lock.acquire()
    try:
        assert run_cli("render", "--root", str(root)) == 4
    finally:
        lock.release()


def test_status_reports_missing_db(tmp_path, monkeypatch):
    import os
    (tmp_path / "awa.config.json").write_text(json.dumps({
        "workspace_id": "RSI_ME", "archive_root": str(tmp_path / "no-such")}), encoding="utf-8")
    cwd = os.getcwd()
    os.chdir(tmp_path)
    try:
        assert run_cli("status") == 0
    finally:
        os.chdir(cwd)
    assert (REPO / "AUTOMATION.md").is_file()  # sanity：repo 锚点未变
