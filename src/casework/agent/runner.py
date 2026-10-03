"""RunService: creates runs, drives the graph, resumes after approval, replays from saved events.

LangGraph uses run_id as the checkpoint thread. Checkpoints live in SQLite next to the runtime dir (the swap
point for PostgresSaver is `make_saver`). Nothing here trusts model output for identity or approval.
"""
from __future__ import annotations

import json
import logging
import sqlite3
import time
import traceback
from datetime import datetime
from pathlib import Path
from typing import Callable

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.types import Command
from sqlalchemy import select
from sqlalchemy.engine import Engine

from ..config import Limits
from ..contracts.errors import ToolError
from ..contracts.ids import new_id
from ..contracts.models import CaseStatus
from ..store import schema as s
from ..store.db import iso
from ..tools import approvals
from ..tools.client import ToolClient
from ..tools.server import FaultConfig, ToolServer, utcnow
from .graph import VARIANTS, build_graph
from .provider import Provider
from .runtime import Deps, EventStore

log = logging.getLogger("casework.run")


def make_saver(runtime_dir: Path) -> tuple[SqliteSaver, sqlite3.Connection]:
    runtime_dir.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(runtime_dir / "checkpoints.db"), check_same_thread=False)
    return SqliteSaver(conn), conn


class RunService:
    def __init__(
        self, engine: Engine, provider: Provider, runtime_dir: Path, *, variant: str = "multi",
        clock: Callable[[], datetime] = utcnow, limits: Limits | None = None, faults: list[FaultConfig] | None = None,
        refund_enabled: bool = True, sleep: Callable[[float], None] = time.sleep, tools: str = "inprocess",
        database_url: str | None = None,
    ) -> None:
        self.engine, self.provider, self.clock = engine, provider, clock
        self.default_variant = variant
        self.limits = limits or Limits()
        self.server = ToolServer(engine, clock=clock, faults=faults, refund_enabled=refund_enabled)
        self.events = EventStore(engine, clock)
        self.saver, self._conn = make_saver(runtime_dir)
        self.sleep = sleep
        self._graphs: dict[str, object] = {}
        self.tools_mode = tools
        self.client: ToolClient | None = None
        if tools == "mcp":
            # Demo path: every tool call goes over MCP stdio, one persistent session per caller role. Fault injection
            # and the in-process call_log live only in the in-process mode (used by unit tests and the eval harness).
            if faults or not refund_enabled:
                raise ValueError("fault injection / flags are only supported with tools='inprocess'")
            from ..tools.mcp_client import McpToolClient

            self.client = McpToolClient(database_url or str(engine.url.render_as_string(hide_password=False)))
        elif tools != "inprocess":
            raise ValueError(f"unknown tools mode: {tools}")

    def close(self) -> None:
        if self.client is not None and hasattr(self.client, "close"):
            self.client.close()
        self._conn.close()

    # ------------------------------------------------------------------ graphs / config
    def graph(self, variant: str):
        if variant not in VARIANTS:
            raise ValueError(f"unknown variant: {variant}")
        if variant not in self._graphs:
            deps = Deps(engine=self.engine, provider=self.provider, server=self.server, limits=self.limits,
                        clock=self.clock, variant=variant, events=self.events, sleep=self.sleep, client=self.client)
            self._graphs[variant] = build_graph(deps, self.saver)
        return self._graphs[variant]

    @staticmethod
    def _config(run_id: str) -> dict:
        return {"configurable": {"thread_id": run_id}, "recursion_limit": 80}

    # ------------------------------------------------------------------ lifecycle
    def create_run(self, case_id: str, variant: str | None = None) -> str:
        variant = variant or self.default_variant
        with self.engine.begin() as c:
            case = c.execute(select(s.cases).where(s.cases.c.case_id == case_id)).first()
            if case is None:
                raise ToolError("not_found", "case not found")
            run_id = new_id("run")
            now = iso(self.clock())
            c.execute(s.runs.insert().values(run_id=run_id, case_id=case_id, variant=variant, status="investigating",
                                             created_at=now, updated_at=now))
            c.execute(s.cases.update().where(s.cases.c.case_id == case_id).values(status="investigating", updated_at=now))
        return run_id

    def _initial_state(self, run_id: str) -> dict:
        with self.engine.connect() as c:
            run = c.execute(select(s.runs).where(s.runs.c.run_id == run_id)).one()
            case = c.execute(select(s.cases).where(s.cases.c.case_id == run.case_id)).one()
            cust = c.execute(select(s.customers).where(s.customers.c.customer_id == case.customer_id)).one()
        return {"case_id": case.case_id, "run_id": run_id, "customer_id": case.customer_id,
                "operator_id": case.operator_id, "case_text": case.case_text, "submitted_at": case.created_at,
                "order_id": case.order_id, "customer_name": cust.display_name, "variant": run.variant}

    def _variant(self, run_id: str) -> str:
        with self.engine.connect() as c:
            return c.execute(select(s.runs.c.variant).where(s.runs.c.run_id == run_id)).scalar_one()

    def drive(self, run_id: str) -> None:
        """Run from the start until a terminal state or the approval interrupt."""
        self._invoke(run_id, self._initial_state(run_id))

    def resume(self, run_id: str, approval: dict) -> None:
        """Resume the checkpointed run with an API-validated approval/rejection record."""
        self._invoke(run_id, Command(resume=approval))

    def _invoke(self, run_id: str, payload) -> None:
        graph = self.graph(self._variant(run_id))
        try:
            graph.invoke(payload, self._config(run_id))
        except Exception as e:  # unexpected system error: fail safe, no hidden action
            error_id = "err_" + new_id("rcpt").split("_")[1]
            log.error("run %s failed (%s): %s\n%s", run_id, error_id, e, traceback.format_exc())
            self.events.emit(run_id, "system", "run_failed", {"error_id": error_id, "error_type": type(e).__name__})
            now = iso(self.clock())
            with self.engine.begin() as c:
                run = c.execute(select(s.runs).where(s.runs.c.run_id == run_id)).one()
                c.execute(s.runs.update().where(s.runs.c.run_id == run_id)
                          .values(status=CaseStatus.failed.value, updated_at=now, terminal_reason=f"system_error:{error_id}"))
                c.execute(s.cases.update().where(s.cases.c.case_id == run.case_id)
                          .values(status=CaseStatus.failed.value, updated_at=now))

    def prepare_decision(self, run_id: str, *, approver_id: str, role: str, action_id: str, payload_hash: str,
                         decision: str, comment: str = "", revised_payload: dict | None = None) -> dict:
        """Validate and record a lead's decision against the exact pending action; return the resume payload.

        The API calls this, then resumes the run. A replayed identical request returns {'replayed': True} and must
        not resume again. Models never reach this path.
        """
        run = self.run_row(run_id)
        if run is None:
            raise ToolError("not_found", "run not found")
        pend = self.pending_action(run_id)
        if run.status != "awaiting_approval" or not pend:
            existing = self._existing_decision(run_id, action_id, decision)
            if existing:
                return existing
            raise ToolError("conflict", "this run is not waiting for an approval")
        action = pend["action"]
        if action["action_id"] != action_id:
            existing = self._existing_decision(run_id, action_id, decision)
            if existing:
                return existing
            raise ToolError("conflict", "that action is not the pending action")
        if decision == "revise":
            if role != "support_lead":
                raise ToolError("forbidden", "only a support lead can revise a sensitive action")
            return {"decision": "revise", "payload": revised_payload or {}, "approver_id": approver_id, "comment": comment,
                    "action_id": action_id}
        rec = approvals.record_decision(
            self.engine, approver_id=approver_id, role=role, run_id=run_id, case_id=run.case_id, action_id=action_id,
            pending_hash=action["payload_hash"], submitted_hash=payload_hash, decision=decision, comment=comment,
            now=self.clock())
        return {**rec, "approver_id": approver_id, "action_id": action_id, "payload_hash": payload_hash, "comment": comment}

    def _existing_decision(self, run_id: str, action_id: str, decision: str) -> dict | None:
        with self.engine.connect() as c:
            row = c.execute(select(s.approvals).where(s.approvals.c.run_id == run_id,
                                                      s.approvals.c.action_id == action_id)).first()
        if row is not None and row.decision == decision:
            return {"approval_id": row.approval_id, "decision": decision, "replayed": True}
        return None

    # ------------------------------------------------------------------ reads
    def get_state(self, run_id: str) -> dict:
        snap = self.graph(self._variant(run_id)).get_state(self._config(run_id))
        return dict(snap.values or {})

    def pending_action(self, run_id: str) -> dict | None:
        with self.engine.connect() as c:
            raw = c.execute(select(s.runs.c.pending_json).where(s.runs.c.run_id == run_id)).scalar_one_or_none()
        return json.loads(raw) if raw else None

    def run_row(self, run_id: str):
        with self.engine.connect() as c:
            return c.execute(select(s.runs).where(s.runs.c.run_id == run_id)).first()

    def replay(self, run_id: str) -> dict:
        """Read-only replay from saved events/receipts/decision. Never calls a tool, never writes operationally."""
        with self.engine.connect() as c:
            run = c.execute(select(s.runs).where(s.runs.c.run_id == run_id)).one()
            rcpts = c.execute(select(s.receipts).where(s.receipts.c.run_id == run_id)
                              .order_by(s.receipts.c.created_at)).all()
        return {"run_id": run_id, "status": run.status, "variant": run.variant,
                "decision": json.loads(run.decision_json) if run.decision_json else None,
                "events": self.events.list(run_id),
                "receipts": [{"receipt_id": r.receipt_id, "tool": r.tool, "response_hash": r.response_hash} for r in rcpts]}
