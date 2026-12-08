"""单写锁与回执。"""

import json
import os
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
    # 进程已死：启动时间与心跳都停在 31 分钟前
    _rewrite_lock(tmp_path / "l", started_at=time.time() - 31 * 60,
                  heartbeat_at=time.time() - 31 * 60)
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


def _rewrite_lock(path, **kw):
    info = json.loads(path.read_text(encoding="utf-8"))
    info.update(kw)
    path.write_text(json.dumps(info), encoding="utf-8")


def test_lock_heartbeat_keeps_alive(tmp_path):
    lock = Lock(tmp_path / "l", stale_minutes=30)
    lock.acquire()
    # 启动时间拨回 31 分钟前，但心跳刚刷新 → 不判陈旧
    _rewrite_lock(tmp_path / "l", started_at=time.time() - 31 * 60)
    assert lock.touch() is True
    try:
        Lock(tmp_path / "l", stale_minutes=30).acquire()
        raise AssertionError("心跳新鲜不应判陈旧")
    except LockBusy as e:
        assert "busy" in str(e)
    finally:
        lock.release()


def test_lock_stale_by_heartbeat(tmp_path):
    lock = Lock(tmp_path / "l", stale_minutes=30)
    lock.acquire()
    # 进程死前最后心跳停在 31 分钟前
    _rewrite_lock(tmp_path / "l", started_at=time.time() - 31 * 60,
                  heartbeat_at=time.time() - 31 * 60)
    try:
        Lock(tmp_path / "l", stale_minutes=30).acquire()
        raise AssertionError("心跳过期应判陈旧")
    except LockBusy as e:
        assert e.__str__() == "stale_lock"
    finally:
        lock.release()


def test_lock_release_requires_owner(tmp_path):
    lock = Lock(tmp_path / "l")
    lock.acquire()
    _rewrite_lock(tmp_path / "l", pid=999999)
    try:
        lock.release()
        raise AssertionError("非持有者不得释放锁")
    except PermissionError:
        pass
    assert (tmp_path / "l").is_file()  # 锁未被误删
    _rewrite_lock(tmp_path / "l", pid=os.getpid())
    lock.release()
    assert not (tmp_path / "l").exists()
