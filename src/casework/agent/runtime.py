"""Run-time plumbing shared by graph nodes: dependencies, event store, budgets, traced tool calls."""
from __future__ import annotations

import json
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Callable

from sqlalchemy import func, select
from sqlalchemy.engine import Engine

from ..config import Limits
from ..contracts.models import SCHEMA_VERSION, Usage
from ..store import schema as s
from ..store.db import iso
from ..tools.client import RetryingClient, ToolClient
from ..tools.context import ServiceContext
from ..tools.server import ToolServer
from .provider import Provider


SECRET_ARGS = ("approval_token", "token", "api_key", "authorization")


def redact_args(args: dict) -> dict:
    """Events are persisted and streamed to clients: secrets must never be in them (single-use tokens included)."""
    return {k: ("[redacted]" if k in SECRET_ARGS else v) for k, v in args.items()}


class BudgetExhausted(Exception):
    def __init__(self, kind: str):
        super().__init__(kind)
        self.kind = kind


class EventStore:
    """Append-only run events with a monotonically increasing per-run sequence."""

    def __init__(self, engine: Engine, clock: Callable[[], datetime]) -> None:
        self.engine = engine
        self.clock = clock
        self._lock = threading.Lock()

    def emit(self, run_id: str, node: str, type_: str, payload: dict) -> int:
        with self._lock, self.engine.begin() as conn:
            seq = (conn.execute(select(func.coalesce(func.max(s.events.c.sequence), 0))
                                .where(s.events.c.run_id == run_id)).scalar_one()) + 1
            conn.execute(s.events.insert().values(
                run_id=run_id, sequence=seq, node=node, type=type_, ts=iso(self.clock()),
                trace_id=f"trace_{run_id}", schema_version=SCHEMA_VERSION,
                payload_json=json.dumps(payload, default=str)))
        return seq

    def list(self, run_id: str, after: int = 0) -> list[dict]:
        with self.engine.connect() as conn:
            rows = conn.execute(select(s.events).where(s.events.c.run_id == run_id, s.events.c.sequence > after)
                                .order_by(s.events.c.sequence)).all()
        return [{"run_id": r.run_id, "sequence": r.sequence, "node": r.node, "type": r.type, "timestamp": r.ts,
                 "trace_id": r.trace_id, "schema_version": r.schema_version, "payload": json.loads(r.payload_json)}
                for r in rows]


@dataclass
class Deps:
    engine: Engine
    provider: Provider
    server: ToolServer
    limits: Limits
    clock: Callable[[], datetime]
    variant: str
    events: EventStore
    client: ToolClient | None = None  # InProcessClient or McpToolClient; None falls back to in-process
    sleep: Callable[[float], None] = time.sleep
    max_retries: int = 2
    extra: dict = field(default_factory=dict)

    def ctx(self, state: dict) -> ServiceContext:
        """Short-lived service context minted from API-set identity in state; never from model output."""
        return ServiceContext(case_id=state["case_id"], run_id=state["run_id"], customer_id=state["customer_id"],
                              operator_id=state["operator_id"], expires_at=self.clock() + timedelta(minutes=5))


def budget_total(state: dict, key: str) -> float:
    return sum(v.get(key, 0) for v in (state.get("budget") or {}).values())


class NodeBudget:
    """Counts one node's model/tool calls and enforces the run-wide limits against prior + own usage."""

    def __init__(self, deps: Deps, state: dict, node: str) -> None:
        self.deps, self.state, self.node = deps, state, node
        prior = dict((state.get("budget") or {}).get(node, {}))
        self.own = {"model_calls": prior.get("model_calls", 0), "tool_calls": prior.get("tool_calls", 0),
                    "cost_usd": prior.get("cost_usd", 0.0), "elapsed_s": prior.get("elapsed_s", 0.0),
                    "model_ms": prior.get("model_ms", 0.0), "wait_s": prior.get("wait_s", 0.0),
                    "input_tokens": prior.get("input_tokens", 0), "output_tokens": prior.get("output_tokens", 0)}
        self.base = {k: budget_total(state, k) - self.own[k] for k in self.own}
        self.started = time.monotonic()
        self.receipts: dict[str, Any] = {}

    def _total(self, key: str) -> float:
        return self.base[key] + self.own[key]

    def check_wall_and_spend(self) -> None:
        # time spent waiting on provider rate limits is a quota-compliance cost, not run time: it must not trip the budget
        elapsed = self._total("elapsed_s") + (time.monotonic() - self.started) - self._total("wait_s")
        if elapsed > self.deps.limits.max_wall_seconds:
            raise BudgetExhausted("wall_time")
        if self._total("cost_usd") > self.deps.limits.max_spend_usd:
            raise BudgetExhausted("spend")

    def before_model(self) -> None:
        self.check_wall_and_spend()
        if self._total("model_calls") >= self.deps.limits.max_model_calls:
            raise BudgetExhausted("model_calls")

    def after_model(self, usage: Usage) -> None:
        self.own["model_calls"] += 1
        self.own["cost_usd"] += usage.cost_usd
        self.own["input_tokens"] += usage.input_tokens
        self.own["output_tokens"] += usage.output_tokens
        self.own["model_ms"] += usage.latency_ms
        self.own["wait_s"] += usage.wait_ms / 1000

    def before_tool(self) -> None:
        self.check_wall_and_spend()
        if self._total("tool_calls") >= self.deps.limits.max_tool_calls:
            raise BudgetExhausted("tool_calls")

    def out(self) -> dict:
        self.own["elapsed_s"] = round(self.own["elapsed_s"] + (time.monotonic() - self.started), 4)
        return {self.node: dict(self.own)}


def call_tool(deps: Deps, state: dict, nb: NodeBudget, caller: str, tool: str, args: dict, why: str = "") -> dict:
    """One traced tool call with bounded retry. Stores the receipt in nb.receipts. Raises ToolError."""
    nb.before_tool()
    nb.own["tool_calls"] += 1
    run_id, node = state["run_id"], nb.node
    deps.events.emit(run_id, node, "tool_requested", {"caller": caller, "tool": tool, "args": redact_args(args), "why": why})

    def on_attempt(a: dict) -> None:
        deps.events.emit(run_id, node, "tool_returned", {"caller": caller, **a})

    from ..tools.client import InProcessClient

    base = deps.client or InProcessClient(deps.server)
    client = RetryingClient(base, max_retries=deps.max_retries, sleep=deps.sleep, on_attempt=on_attempt)
    out = client.call(deps.ctx(state), caller, tool, args)
    nb.receipts[out["receipt_id"]] = {"tool": tool, "request": args, "response": out}
    return out
