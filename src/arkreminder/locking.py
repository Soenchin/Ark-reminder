"""跨进程 state 读写锁。"""

from __future__ import annotations

from contextlib import contextmanager
from typing import Iterator

from filelock import FileLock, Timeout

from .paths import DATA_DIR, ensure_runtime_dirs

LOCK_PATH = DATA_DIR / "state.lock"
# 正常操作应很快；给 GUI / 计划任务一点缓冲
DEFAULT_TIMEOUT_SECONDS = 30.0


class StateLockError(RuntimeError):
    """无法在超时内获取 state 锁。"""


@contextmanager
def state_lock(timeout: float = DEFAULT_TIMEOUT_SECONDS) -> Iterator[None]:
    """跨进程锁住 data/state.json 的读-改-写临界区。"""
    ensure_runtime_dirs()
    lock = FileLock(str(LOCK_PATH))
    try:
        with lock.acquire(timeout=timeout):
            yield
    except Timeout as exc:
        raise StateLockError(
            f"无法在 {timeout:.0f}s 内获取状态锁，可能有其他 Arkreminder 进程正在写入"
        ) from exc
