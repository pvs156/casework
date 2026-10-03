"""LangGraph wiring for the three workflow variants.

multi             : triage -> (investigate || policy_research) -> reconcile -> [skeptic] -> resolve -> verify -> approvals
multi_no_skeptic  : same, skeptic always skipped (ablation)
single            : one agent reads everything and decides in one call (baseline); same verifier and approvals
"""
from __future__ import annotations

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph

from ..contracts.state import RunState
from .nodes import is_terminal, make_nodes
from .runtime import Deps

VARIANTS = ("multi", "multi_no_skeptic", "single")


def next_step(state: dict) -> str:
    pending = state.get("pending_actions") or []
    cur = state.get("action_cursor", 0)
    if cur >= len(pending):
        return "complete"
    return "prepare_approval" if pending[cur]["approval_required"] else "execute"


def build_graph(deps: Deps, checkpointer: BaseCheckpointSaver):
    nodes = make_nodes(deps)
    g = StateGraph(RunState)
    for name, fn in nodes.items():
        g.add_node(name, fn)
    g.add_edge(START, "intake")

    def or_complete(target: str):
        return lambda state: "complete" if is_terminal(state) else target

    if deps.variant == "single":
        g.add_edge("intake", "single_agent")
        g.add_conditional_edges("single_agent", or_complete("verify"), ["verify", "complete"])
    else:
        g.add_edge("intake", "triage")
        g.add_conditional_edges(
            "triage", lambda st: "complete" if is_terminal(st) else ["investigate", "policy_research"],
            ["investigate", "policy_research", "complete"])
        g.add_edge(["investigate", "policy_research"], "reconcile")

        def after_reconcile(state: dict):
            if is_terminal(state):
                return "complete"
            return "skeptic" if str(state.get("skeptic_plan", "")).startswith("run:") else "resolve"

        g.add_conditional_edges("reconcile", after_reconcile, ["skeptic", "resolve", "complete"])
        g.add_conditional_edges("skeptic", or_complete("resolve"), ["resolve", "complete"])
        g.add_conditional_edges("resolve", or_complete("verify"), ["verify", "complete"])

    def after_verify(state: dict) -> str:
        if is_terminal(state):
            return "complete"
        if state.get("verify_failures"):
            return "single_agent" if deps.variant == "single" else "resolve"
        return next_step(state)

    g.add_conditional_edges("verify", after_verify,
                            ["single_agent", "resolve", "prepare_approval", "execute", "complete"])
    g.add_conditional_edges("prepare_approval", or_complete("await_approval"), ["await_approval", "complete"])

    def after_await(state: dict) -> str:
        if is_terminal(state):
            return "complete"
        if state.get("approval") and state["approval"].get("decision") == "approve":
            return "execute"
        return next_step(state)

    g.add_conditional_edges("await_approval", after_await, ["execute", "prepare_approval", "complete"])
    g.add_conditional_edges("execute", lambda st: "complete" if is_terminal(st) else next_step(st),
                            ["prepare_approval", "execute", "complete"])
    g.add_edge("complete", END)
    return g.compile(checkpointer=checkpointer)
