"""Worker slots: one small JSON file per live run, at most five per repo.

Everything that counts and then takes a slot runs under an exclusive flock on
<dir>/.lock, so concurrent launchers can never exceed the limit.
"""
from __future__ import annotations

import fcntl
import json
import os
import time
from pathlib import Path
from typing import List, Optional

MAX_AGE_SECONDS = 3 * 3600
UNREADABLE_GRACE_SECONDS = 60


class lock:
    """Exclusive inter-process lock (flock on <dir>/.lock), used as `with lock(dir):`. Not re-entrant."""

    def __init__(self, dir: Path) -> None:
        self._dir = Path(dir)
        self._fd = -1

    def __enter__(self) -> "lock":
        self._dir.mkdir(parents=True, exist_ok=True)
        self._fd = os.open(str(self._dir / ".lock"), os.O_RDWR | os.O_CREAT, 0o600)
        try:
            fcntl.flock(self._fd, fcntl.LOCK_EX)
        except BaseException:
            os.close(self._fd)
            raise
        return self

    def __exit__(self, *exc) -> None:
        try:
            fcntl.flock(self._fd, fcntl.LOCK_UN)
        finally:
            os.close(self._fd)


def _alive(pid) -> bool:
    if not isinstance(pid, int) or pid <= 0:
        return False
    try:
        done, _status = os.waitpid(pid, os.WNOHANG)  # reaps our own finished child
        if done == pid:
            return False
    except OSError:
        pass  # not our child
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def _read(path: Path):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


def _write(path: Path, data: dict) -> None:
    tmp = path.with_name(".%s.%d.tmp" % (path.stem, os.getpid()))
    tmp.write_text(json.dumps(data), encoding="utf-8")
    os.replace(str(tmp), str(path))


def _unlink(path: Path) -> None:
    try:
        path.unlink()
    except OSError:
        pass


def _live_unlocked(dir: Path) -> List[str]:
    if not dir.is_dir():
        return []
    now = time.time()
    result = []
    for path in sorted(dir.glob("*.json")):
        data = _read(path)
        if data is None:
            try:
                young = now - path.stat().st_mtime < UNREADABLE_GRACE_SECONDS
            except OSError:
                continue  # vanished meanwhile
            if young:
                result.append(path.stem)  # maybe mid-write: keep and count it
            else:
                _unlink(path)
            continue
        try:
            fresh = now - float(data.get("started", 0)) <= MAX_AGE_SECONDS
        except (TypeError, ValueError):
            fresh = False
        if fresh and (_alive(data.get("pid")) or _alive(data.get("worker_pid"))):
            result.append(str(data.get("run_id", path.stem)))
        else:
            _unlink(path)
    return result


def live(dir: Path) -> List[str]:
    """Run ids holding a slot. A slot lives while its waiter or its worker lives;
    dead or older than 3 hours ones are removed."""
    dir = Path(dir)
    if not dir.is_dir():
        return []
    with lock(dir):
        return _live_unlocked(dir)


def acquire(dir: Path, run_id: str, pid: int, limit: int = 5, locked: bool = False) -> bool:
    """Take a slot for run_id; False when `limit` runs are already live.

    `locked=True` means the caller already holds `lock(dir)`.
    """
    dir = Path(dir)
    dir.mkdir(parents=True, exist_ok=True)

    def take() -> bool:
        if len(_live_unlocked(dir)) >= limit:
            return False
        _write(dir / ("%s.json" % run_id),
               {"run_id": run_id, "pid": pid, "worker_pid": None, "started": time.time()})
        return True

    if locked:
        return take()
    with lock(dir):
        return take()


def set_pid(dir: Path, run_id: str, pid: Optional[int] = None,
            worker_pid: Optional[int] = None) -> None:
    """Merge the waiter pid and/or the worker pid into the slot."""
    dir = Path(dir)
    path = dir / ("%s.json" % run_id)
    with lock(dir):
        data = _read(path)
        if data is None:
            return
        if pid is not None:
            data["pid"] = pid
        if worker_pid is not None:
            data["worker_pid"] = worker_pid
        _write(path, data)


def release(dir: Path, run_id: str) -> None:
    _unlink(Path(dir) / ("%s.json" % run_id))
