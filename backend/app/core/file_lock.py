"""Cross-platform, cross-process advisory file lock (Windows msvcrt / POSIX fcntl).

Pairs a per-path in-process threading.Lock with an OS-level advisory lock so
concurrent threads and independent worker processes serialize safely. The OS
kernel automatically releases the lock if a process crashes.
"""

from __future__ import annotations

from contextlib import contextmanager
import os
from pathlib import Path
import sys
import threading
import time
from typing import Iterator

if sys.platform == "win32":
    import msvcrt
else:
    import fcntl

_registry_guard = threading.Lock()
_thread_locks: dict[str, threading.Lock] = {}


def _get_thread_lock(path: Path) -> threading.Lock:
    key = os.path.normcase(str(path.resolve()))
    with _registry_guard:
        lock = _thread_locks.get(key)
        if lock is None:
            lock = threading.Lock()
            _thread_locks[key] = lock
        return lock


@contextmanager
def process_file_lock(
    lock_path: Path,
    *,
    timeout_sec: float | None = None,
    poll_interval_sec: float = 0.15,
) -> Iterator[None]:
    """Acquire an exclusive lock across threads and OS processes on ``lock_path``."""
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    thread_lock = _get_thread_lock(lock_path)
    deadline = (
        time.monotonic() + float(timeout_sec)
        if timeout_sec is not None and timeout_sec > 0
        else None
    )

    if deadline is not None:
        remaining = max(0.0, deadline - time.monotonic())
        if not thread_lock.acquire(timeout=remaining):
            raise TimeoutError(f"Timed out waiting for thread lock: {lock_path}")
    else:
        thread_lock.acquire()

    fd: int | None = None
    locked = False
    try:
        fd = os.open(str(lock_path), os.O_CREAT | os.O_RDWR)
        if sys.platform == "win32":
            # Ensure at least 1 byte exists for msvcrt byte-range locking
            if os.fstat(fd).st_size == 0:
                os.write(fd, b"0")
            while True:
                try:
                    os.lseek(fd, 0, os.SEEK_SET)
                    msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                    locked = True
                    break
                except OSError:
                    if deadline is not None and time.monotonic() >= deadline:
                        raise TimeoutError(
                            f"Timed out waiting for process file lock: {lock_path}"
                        )
                    time.sleep(poll_interval_sec)
        else:
            while True:
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    locked = True
                    break
                except BlockingIOError:
                    if deadline is not None and time.monotonic() >= deadline:
                        raise TimeoutError(
                            f"Timed out waiting for process file lock: {lock_path}"
                        )
                    time.sleep(poll_interval_sec)
        yield
    finally:
        if fd is not None:
            try:
                if locked:
                    if sys.platform == "win32":
                        os.lseek(fd, 0, os.SEEK_SET)
                        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
                    else:
                        fcntl.flock(fd, fcntl.LOCK_UN)
            except OSError:
                pass
            try:
                os.close(fd)
            except OSError:
                pass
        thread_lock.release()
