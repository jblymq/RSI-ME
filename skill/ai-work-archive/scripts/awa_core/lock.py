"""单写锁：O_EXCL + PID + 启动时间；超时视为陈旧，由人工清理，不自动抢占。"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path


class LockBusy(RuntimeError):
    pass


class Lock:
    def __init__(self, path: Path, stale_minutes: int = 30) -> None:
        self.path = Path(path)
        self.stale_seconds = stale_minutes * 60

    def _payload(self) -> dict:
        now = time.time()
        return {"pid": os.getpid(), "started_at": now, "heartbeat_at": now}

    @staticmethod
    def _active_ts(info: dict) -> float:
        """陈旧判定取心跳与启动时间的较新者；旧锁无心跳字段时退化为启动时间。"""
        return max(info.get("started_at", 0), info.get("heartbeat_at", 0))

    def acquire(self) -> dict:
        """成功返回锁信息；被占用抛 LockBusy。陈旧锁不自动抢占，也抛 LockBusy 并附 stale 标记。"""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        try:
            fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            info = self.read()
            stale = info is not None and (time.time() - self._active_ts(info)) > self.stale_seconds
            raise LockBusy("stale_lock" if stale else "busy") from None
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(self._payload(), f)
        return self._payload()

    def touch(self) -> bool:
        """刷新心跳。仅持有进程可操作；锁不存在或非本进程持有返回 False。"""
        info = self.read()
        if not info or info.get("pid") != os.getpid():
            return False
        info["heartbeat_at"] = time.time()
        self.path.write_text(json.dumps(info), encoding="utf-8")
        return True

    def release(self) -> None:
        """仅持有进程可释放；否则拒绝（陈旧锁由人工清理，见 SKILL 红线 6）。"""
        info = self.read()
        if info is not None and info.get("pid") != os.getpid():
            raise PermissionError("not_lock_owner：仅锁持有进程可释放")
        self.path.unlink(missing_ok=True)

    def read(self) -> dict | None:
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None

    def __enter__(self) -> "Lock":
        self.acquire()
        return self

    def __exit__(self, *exc) -> None:
        self.release()
