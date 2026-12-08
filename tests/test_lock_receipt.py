"""单写锁与回执。"""

import time

from awa_core.lock import Lock, LockBusy
from awa_core import receipt


def test_lock_exclusive_and_release(tmp_path):
    lock = Lock(tmp_path / "l")
    lock.acquire()
    try:
        Lock(tmp_path / "l").acquire()
        raise AssertionError("第二个锁应被拒绝")
    except LockBusy as e:
        assert "busy" in str(e)
    lock.release()
    Lock(tmp_path / "l").acquire()  # 释放后可重入
    Lock(tmp_path / "l").release()


def test_lock_stale_detected_not_preempted(tmp_path):
    lock = Lock(tmp_path / "l", stale_minutes=30)
    lock.acquire()
    # 把 started_at 拨回 31 分钟前，模拟陈旧
    info = lock.read()
    info["started_at"] = time.time() - 31 * 60
    (tmp_path / "l").write_text(__import__("json").dumps(info))
    try:
        Lock(tmp_path / "l", stale_minutes=30).acquire()
        raise AssertionError("陈旧锁也应拒绝（人工清理），不能自动抢占")
    except LockBusy as e:
        assert e.__str__() == "stale_lock"
    finally:
        lock.release()


def test_receipt_roundtrip(tmp_path):
    r = receipt.new("probe", "preview", "sha256:x", "RSI_ME")
    receipt.finish(r, "ok", coverage={"a": 1}, outputs=["x.md"])
    out = receipt.write(r, tmp_path)
    assert out.is_file()
    assert r["id"] in out.name and r["status"] == "ok"
