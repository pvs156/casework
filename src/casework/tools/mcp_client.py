"""McpToolClient: a synchronous ToolClient that talks to the MCP stdio servers.

One persistent MCP session (one subprocess) per caller role, all driven from a single background asyncio loop so
the sync LangGraph nodes can call it from worker threads. Each request carries the run's service context in the
MCP request `_meta` (out of band, not a tool argument), so concurrent runs share a session safely.

Errors come back as the tool server's structured ToolError JSON and are re-raised as `ToolError`, so the same
RetryingClient policy (retry only timeout/unavailable/rate_limited) applies unchanged.
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
import threading
from contextlib import AsyncExitStack

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from ..contracts.errors import ERROR_CODES, ToolError
from .context import CALLER_TOOLS, ServiceContext
from .mcp_app import META_KEY


class McpToolClient:
    def __init__(self, database_url: str, call_timeout: float = 30.0) -> None:
        self.database_url = database_url
        self.call_timeout = call_timeout
        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=self._loop.run_forever, name="casework-mcp-loop", daemon=True)
        self._thread.start()
        self._stack = AsyncExitStack()
        self._sessions: dict[str, ClientSession] = {}
        self._lock: asyncio.Lock | None = None
        self._locks: dict[str, asyncio.Lock] = {}
        self.calls = 0

    # -------------------------------------------------------------- lifecycle
    async def _session(self, caller: str) -> ClientSession:
        if self._lock is None:
            self._lock = asyncio.Lock()
        async with self._lock_for(caller):
            if caller not in self._sessions:
                params = StdioServerParameters(
                    command=sys.executable, args=["-m", "casework.tools.mcp_app"],
                    env={**os.environ, "CASEWORK_CALLER": caller, "DATABASE_URL": self.database_url})
                read, write = await self._stack.enter_async_context(stdio_client(params))
                session = await self._stack.enter_async_context(ClientSession(read, write))
                await session.initialize()
                self._sessions[caller] = session
            return self._sessions[caller]

    def _lock_for(self, caller: str) -> asyncio.Lock:
        return self._locks.setdefault(caller, asyncio.Lock())

    def warm_up(self, callers: list[str] | None = None) -> None:
        """Start the role servers ahead of the first request (subprocess start-up is the slow part)."""
        async def _all() -> None:
            await asyncio.gather(*(self._session(c) for c in (callers or [c for c, tools in CALLER_TOOLS.items() if tools])))

        asyncio.run_coroutine_threadsafe(_all(), self._loop).result(timeout=120)

    def close(self) -> None:
        async def _close() -> None:
            await self._stack.aclose()

        try:
            asyncio.run_coroutine_threadsafe(_close(), self._loop).result(timeout=15)
        except Exception:
            pass
        self._loop.call_soon_threadsafe(self._loop.stop)

    def list_tools(self, caller: str) -> list[str]:
        async def _go() -> list[str]:
            return [t.name for t in (await (await self._session(caller)).list_tools()).tools]

        return asyncio.run_coroutine_threadsafe(_go(), self._loop).result(timeout=self.call_timeout)

    # -------------------------------------------------------------- ToolClient
    def call(self, ctx: ServiceContext, caller: str, tool: str, args: dict) -> dict:
        self.calls += 1
        try:
            return asyncio.run_coroutine_threadsafe(self._call(ctx, caller, tool, args), self._loop).result(
                timeout=self.call_timeout)
        except TimeoutError:
            raise ToolError("timeout", f"MCP call to {tool} timed out") from None

    async def _call(self, ctx: ServiceContext, caller: str, tool: str, args: dict) -> dict:
        if tool not in CALLER_TOOLS.get(caller, frozenset()):
            raise ToolError("forbidden", f"{caller} may not call {tool}")  # same answer the server would give
        try:
            session = await self._session(caller)
        except Exception as e:  # server could not start: transient, safe to retry/escalate
            raise ToolError("unavailable", f"MCP server for {caller} is unavailable ({type(e).__name__})") from None
        args = {k: v for k, v in args.items() if v is not None}
        res = await session.call_tool(tool, args, meta={META_KEY: ctx.to_json()})
        text = "".join(getattr(c, "text", "") for c in res.content)
        if res.is_error:
            raise _parse_error(text)
        if getattr(res, "structured_content", None):
            sc = res.structured_content
            return dict(sc.get("result", sc)) if isinstance(sc, dict) and set(sc) == {"result"} else dict(sc)
        return json.loads(text)


def _parse_error(text: str) -> ToolError:
    try:
        d = json.loads(text[text.index("{"):])  # the SDK prefixes "Error executing tool X: "
        if d.get("code") in ERROR_CODES:
            return ToolError(d["code"], d.get("message", ""), d.get("request_id", ""), d.get("retryable"))
    except (ValueError, AttributeError):  # includes a missing "{"
        pass
    # SDK-level failure (bad arguments, crash): never leak details, never treat as retryable
    return ToolError("invalid_argument", "the tool call was rejected")
