from __future__ import annotations

from typing import Annotated, Any, TypedDict


def _merge_dict(a: dict | None, b: dict | None) -> dict:
    out = dict(a or {})
    out.update(b or {})
    return out


def _append(a: list | None, b: list | None) -> list:
    return list(a or []) + list(b or [])


class RunState(TypedDict, total=False):
    # identity (set by the API; immutable within a run)
    case_id: str
    run_id: str
    customer_id: str
    operator_id: str
    case_text: str
    submitted_at: str
    order_id: str | None
    status: str
    issues: list[str]
    plan: list[str]
    clarification: str
    # evidence: parallel branches write separate keys; reconcile merges
    investigator_claims: list[dict]
    policy_claims: list[dict]
    findings: list[dict]
    receipts: Annotated[dict[str, Any], _merge_dict]
    policy_passages: Annotated[dict[str, Any], _merge_dict]
    conflicts: list[str]
    objections: list[dict]
    skeptic_skipped: str
    decision: dict | None
    verify_failures: list[dict]
    repairs: int
    pending_actions: list[dict]
    action_cursor: int
    executed: list[dict]
    rejected: list[dict]
    approval: dict | None
    budget: Annotated[dict[str, Any], _merge_dict]
    terminal_reason: str
    tool_errors: Annotated[list[dict], _append]
    skeptic_plan: str
    customer_name: str
    variant: str
