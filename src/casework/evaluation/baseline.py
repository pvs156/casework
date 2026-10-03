"""Deterministic rules baseline: reads every tool, applies the same record/policy rules, no LLM, no graph.

It never uses a model even when --provider anthropic is selected, so it bounds what plain rules can do on the set.
It does not simulate approvals or writes, so completion/write metrics are not applicable to it.
"""
from __future__ import annotations

import re
from datetime import timedelta
from typing import Callable

from sqlalchemy.engine import Engine

from ..agent.facts import build_facts
from ..agent.provider import FakeProvider
from ..agent.runtime import budget_total  # noqa: F401  (kept for symmetry with graph metrics)
from ..agent.verifier import passages_from_receipts, verify
from ..contracts.errors import ToolError
from ..contracts.models import Decision, Route
from ..tools.client import InProcessClient, RetryingClient
from ..tools.context import ServiceContext
from ..tools.server import FaultConfig, ToolServer

POLICY_QUERY = {
    "shipping_credit": "late delivery credit after promised delivery date",
    "authorization_hold": "pending authorization is not a settled charge",
    "refund": "refund settled transaction within window remaining balance",
}


def rules_case(engine: Engine, case: dict, faults: list[FaultConfig], clock: Callable, customer_name: str) -> dict:
    run_id = f"run_rules_{case['case_id']}"
    server = ToolServer(engine, clock=clock, faults=faults)
    ctx = ServiceContext(case["case_id"], run_id, case["customer_id"], "operator_demo", clock() + timedelta(minutes=10))
    client = RetryingClient(InProcessClient(server), sleep=lambda _: None)
    oid = case.get("order_id") or (m.group(0) if (m := re.search(r"\bord_[a-z0-9_]+\b", case["case_text"], re.I)) else None)
    receipts: dict = {}
    base = {"decision": None, "calls": server.call_log, "receipts": receipts, "run_id": run_id, "errors": []}
    if not oid:
        base["decision"] = Decision(route=Route.clarify, unresolved_questions=["Which order is this about?"])
        return base

    def rec(tool: str, args: dict, caller: str = "single_agent") -> dict | None:
        try:
            out = client.call(ctx, caller, tool, args)
        except ToolError as e:
            base["errors"].append({"tool": tool, "code": e.code})
            return None if not (tool == "get_order" and e.code == "not_found") else {"_not_found": True}
        receipts[out["receipt_id"]] = {"tool": tool, "request": args, "response": out}
        return out

    cust = case["customer_id"]
    first = rec("get_order", {"customer_id": cust, "order_id": oid})
    if first and first.get("_not_found"):
        base["errors"] = []
        base["decision"] = Decision(route=Route.clarify, unresolved_questions=["Order not found for this customer."])
        return base
    for tool in ("list_payments", "get_shipment"):
        rec(tool, {"customer_id": cust, "order_id": oid})
    rec("get_ticket_history", {"customer_id": cust, "limit": 20})
    for cat, q in POLICY_QUERY.items():
        rec("search_policy", {"query": q, "policy_category": cat, "order_id": oid})
    if base["errors"]:
        base["decision"] = Decision(route=Route.escalate, unresolved_questions=["A required record could not be read."])
        return base
    facts = build_facts(receipts, passages_from_receipts(receipts), case.get("created_at"))
    _, _, decision, _ = FakeProvider().single_agent(case["case_text"], oid, facts, customer_name, cust)
    decision = decision.model_copy(update={"approval_required": any(a.type != "create_ticket_note" for a in decision.proposed_actions)})
    decision.proposed_actions = [a.finalize(f"act_rules_{i}") for i, a in enumerate(decision.proposed_actions)]
    v = verify(decision, receipts, cust, None, case.get("created_at"))
    if not v.ok:
        decision = Decision(route=Route.escalate, unresolved_questions=[f.code for f in v.failures])
    base["decision"] = decision
    return base
