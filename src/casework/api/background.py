"""Background execution of graph runs with a per-run lock (one driver per run at a time)."""
from __future__ import annotations

import threading
from collections import defaultdict
from concurrent.futures import Future, ThreadPoolExecutor
from typing import Callable


class Background:
    def __init__(self, workers: int = 4) -> None:
        self.pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="casework-run")
        self._locks: dict[str, threading.Lock] = defaultdict(threading.Lock)
        self._futures: list[Future] = []
        self._guard = threading.Lock()

    def submit(self, run_id: str, fn: Callable[[], None]) -> Future:
        def job() -> None:
            with self._locks[run_id]:
                fn()

        fut = self.pool.submit(job)
        with self._guard:
            self._futures = [f for f in self._futures if not f.done()] + [fut]
        return fut

    def wait_idle(self, timeout: float = 60.0) -> None:
        """Test helper: block until every submitted job finished."""
        with self._guard:
            pending = list(self._futures)
        for f in pending:
            f.result(timeout=timeout)

    def shutdown(self) -> None:
        self.pool.shutdown(wait=False, cancel_futures=True)
