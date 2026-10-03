"""Tool client protocol used by the orchestrator, plus a bounded-retry wrapper."""
from __future__ import annotations

import time
from typing import Callable, Protocol

from ..contracts.errors import RETRYABLE_CODES, ToolError
from .context import ServiceContext
from .server import ToolServer


class ToolClient(Protocol):
    def call(self, ctx: ServiceContext, caller: str, tool: str, args: dict) -> dict: ...


class InProcessClient:
    """Calls the ToolServer directly. The same enforcement code backs the MCP stdio wrapper."""

    def __init__(self, server: ToolServer) -> None:
        self.server = server

    def call(self, ctx: ServiceContext, caller: str, tool: str, args: dict) -> dict:
        return self.server.call(ctx, caller, tool, args)


class RetryingClient:
    """Retries only timeout/unavailable/rate_limited with capped exponential backoff."""

    def __init__(
        self, inner: ToolClient, max_retries: int = 2, base_delay: float = 0.05, max_delay: float = 0.5,
        sleep: Callable[[float], None] = time.sleep, on_attempt: Callable[[dict], None] | None = None,
    ) -> None:
        self.inner = inner
        self.max_retries = max_retries
        self.base_delay = base_delay
        self.max_delay = max_delay
        self.sleep = sleep
        self.on_attempt = on_attempt

    def call(self, ctx: ServiceContext, caller: str, tool: str, args: dict) -> dict:
        attempt = 0
        while True:
            started = time.perf_counter()
            try:
                out = self.inner.call(ctx, caller, tool, args)
                self._note(tool, attempt, started, None, out.get("receipt_id"))
                return out
            except ToolError as e:
                self._note(tool, attempt, started, e.code, None)
                if e.code not in RETRYABLE_CODES or attempt >= self.max_retries:
                    raise
                self.sleep(min(self.base_delay * (2 ** attempt), self.max_delay))
                attempt += 1

    def _note(self, tool: str, attempt: int, started: float, error: str | None, receipt: str | None) -> None:
        if self.on_attempt:
            self.on_attempt({"tool": tool, "attempt": attempt, "error": error, "receipt_id": receipt,
                             "duration_ms": round((time.perf_counter() - started) * 1000, 2)})
