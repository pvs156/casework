"""Graph node functions. Each returns state *updates* (no shared mutation); parallel nodes write disjoint keys.

Hard rules live in code (verifier, tool server). Models only propose typed output through the provider.
"""
from __future__ import annotations

import json
import time
from typing import Callable

from langgraph.types import interrupt

from ..contracts.errors import ToolError
from ..contracts.ids import new_id
from ..contracts.models import (
    Claim, Decision, Finding, ProposedAction, Route, SENSITIVE_ACTIONS, canonical_payload,
    idempotency_key,
)
from ..store import schema as s
from ..store.db import iso
from .drafts import render_message
from .facts import build_facts, credit_eligible
from .llm import ProviderUnavailable
from .provider import PLAN_STEPS, PLAN_WHY, ProviderError, confidence_signal
from .runtime import BudgetExhausted, Deps, NodeBudget, call_tool
from .verifier import passages_from_receipts, verify, verify_action_approval

READ_STEPS = ("get_order", "list_payments", "get_shipment", "get_ticket_history")
POLICY_QUERY = {
    "shipping_credit": "late delivery credit after promised delivery date",
    "authorization_hold": "pending authorization is not a settled charge",
    "refund": "refund settled transaction within window remaining balance",
    "customer_message": "messages about monetary actions require approval proposed or completed",
}
ACTION_ORDER = {"issue_credit": 0, "issue_refund": 1, "create_ticket_note": 2, "send_customer_message": 3}
STATUS_FOR_ROUTE = {Route.answer: "completed", Route.clarify: "needs_clarification", Route.escalate: "escalated"}
TERMINAL_STATUSES = ("needs_clarification", "escalated", "failed")


def is_terminal(state: dict) -> bool:
    return bool(state.get("terminal_reason")) or state.get("status") in TERMINAL_STATUSES


def make_nodes(deps: Deps) -> dict[str, Callable]:
    ev = deps.events.emit

    # ------------------------------------------------------------------ helpers
    def persist(state: dict, **fields) -> None:
        now = iso(deps.clock())
        run_vals = {"updated_at": now}
        for k in ("status", "decision_json", "pending_json", "terminal_reason"):
            if k in fields:
                run_vals[k] = fields[k]
        with deps.engine.begin() as c:
            c.execute(s.runs.update().where(s.runs.c.run_id == state["run_id"]).values(**run_vals))
            if "status" in fields:
                c.execute(s.cases.update().where(s.cases.c.case_id == state["case_id"])
                          .values(status=fields["status"], updated_at=now))

    def claims_of(state: dict) -> list[Claim]:
        raw = state.get("findings") or (state.get("investigator_claims", []) + state.get("policy_claims", []))
        return [Claim.model_validate(c) for c in raw]

    def end_update(state: dict, route: Route, reason: str, question: str = "", nb: NodeBudget | None = None,
                   extra: dict | None = None) -> dict:
        """Terminal clarify/escalate: keep every gathered claim as evidence; never invent an outcome."""
        claims = claims_of(state)
        dec = Decision(
            route=route, findings=[Finding(claim_id=c.claim_id, text=c.text, source_ids=c.source_ids) for c in claims],
            unresolved_questions=[question or reason], summary=question or reason,
            evidence=sorted({sid for c in claims for sid in c.source_ids}))
        out = {"decision": dec.model_dump(mode="json"), "status": STATUS_FOR_ROUTE[route] if route != Route.answer else "completed",
               "terminal_reason": reason}
        if nb is not None:
            out["budget"] = nb.out()
            if nb.receipts:
                out["receipts"] = nb.receipts
        out.update(extra or {})
        return out

    def review_update(state: dict, reason: str, question: str, nb: NodeBudget | None = None) -> dict:
        """Execution-time stop: keep the verified decision and its evidence, mark the case escalated for fresh review."""
        dec = dict(state.get("decision") or {})
        dec["unresolved_questions"] = list(dec.get("unresolved_questions", [])) + [question]
        out = {"decision": dec, "status": "escalated", "terminal_reason": reason}
        if nb is not None:
            out["budget"] = nb.out()
            if nb.receipts:
                out["receipts"] = nb.receipts
        return out

    def traced(name: str, fn: Callable) -> Callable:
        def wrapper(state: dict) -> dict:
            if name == "intake":  # the run's first event
                ev(state["run_id"], "intake", "run_started", {"case_id": state["case_id"], "variant": state.get("variant", deps.variant)})
            ev(state["run_id"], name, "node_started", {})
            t0 = time.perf_counter()
            out = fn(state)
            payload = {"duration_ms": round((time.perf_counter() - t0) * 1000, 2)}
            usage = (out.get("budget") or {}).get(name)
            if usage:
                payload["usage"] = usage
            if out.get("terminal_reason"):
                payload["terminal_reason"] = out["terminal_reason"]
            if name != "complete":  # run_completed (emitted by the node itself) is the run's last event
                ev(state["run_id"], name, "node_completed", payload)
            return out

        return wrapper

    def model_guard(state: dict, nb: NodeBudget, fn: Callable):
        """Run a provider call under budgets; returns (result, None) or (None, escalate_update)."""
        try:
            nb.before_model()
            result = fn()
            nb.after_model(result[-1])
            return result, None
        except BudgetExhausted as e:
            return None, end_update(state, Route.escalate, f"budget_exhausted:{e.kind}",
                                    "A run limit was reached; evidence gathered so far is attached.", nb)
        except ProviderUnavailable as e:
            return None, end_update(state, Route.escalate, "provider_unavailable",
                                    f"The model service was unavailable ({e}); evidence gathered so far is attached.", nb)
        except ProviderError as e:
            return None, end_update(state, Route.escalate, "schema_failure",
                                    f"The model returned an unusable answer ({e}).", nb)

    # ------------------------------------------------------------------ nodes
    def intake(state: dict) -> dict:
        persist(state, status="investigating")
        return {"status": "investigating", "issues": [], "plan": [], "receipts": {}, "policy_passages": {}, "budget": {},
                "repairs": 0, "action_cursor": 0, "executed": [], "rejected": [], "tool_errors": [], "objections": [],
                "findings": [], "conflicts": [], "investigator_claims": [], "policy_claims": [], "verify_failures": [],
                "pending_actions": [], "approval": None, "decision": None}

    def triage(state: dict) -> dict:
        nb = NodeBudget(deps, state, "triage")
        res, esc = model_guard(state, nb, lambda: deps.provider.triage(state["case_text"], state.get("order_id")))
        if esc:
            return esc
        out, _ = res
        if out.clarification:
            return end_update(state, Route.clarify, "missing_order", out.clarification, nb,
                              {"issues": [i.value for i in out.issues], "plan": []})
        plan = [p for p in out.plan if p in PLAN_STEPS]  # a plan is bounded steps, never free-form tool calls
        return {"issues": [i.value for i in out.issues], "plan": plan, "order_id": out.order_id, "budget": nb.out()}

    def investigate(state: dict) -> dict:
        nb = NodeBudget(deps, state, "investigate")
        errors: list[dict] = []
        out: dict = {}
        oid, cid = state["order_id"], state["customer_id"]
        try:
            for step in [p for p in state["plan"] if p in READ_STEPS]:
                args = {"customer_id": cid, "limit": 20} if step == "get_ticket_history" else {"customer_id": cid, "order_id": oid}
                try:
                    call_tool(deps, state, nb, "investigator", step, args, PLAN_WHY[step])
                except ToolError as e:
                    if step == "get_order" and e.code == "not_found":
                        out["clarification"] = ("We could not find that order for this customer. "
                                                "Please confirm the order ID with the customer.")
                        break
                    errors.append({"node": "investigate", "tool": step, "code": e.code})
        except BudgetExhausted as e:
            errors.append({"node": "investigate", "tool": "-", "code": f"budget_exhausted:{e.kind}"})
        claims: list[Claim] = []
        if nb.receipts and not out.get("clarification"):
            facts = build_facts(nb.receipts, {})
            res, esc = model_guard(state, nb, lambda: deps.provider.investigator_claims(facts))
            if esc:
                errors.append({"node": "investigate", "tool": "-", "code": esc["terminal_reason"]})
            else:
                claims = res[0]
        for c in claims:
            ev(state["run_id"], "investigate", "claim_added", c.model_dump())
        out.update({"investigator_claims": [c.model_dump() for c in claims], "receipts": nb.receipts,
                    "tool_errors": errors, "budget": nb.out()})
        return out

    def policy_research(state: dict) -> dict:
        nb = NodeBudget(deps, state, "policy_research")
        errors: list[dict] = []
        passages: dict = {}
        try:
            for step in [p for p in state["plan"] if p.startswith("search_policy:")]:
                cat = step.split(":", 1)[1]
                args = {"query": POLICY_QUERY[cat], "policy_category": cat, "order_id": state["order_id"]}
                try:
                    r = call_tool(deps, state, nb, "policy", "search_policy", args, PLAN_WHY[step])
                    passages.update({p["passage_id"]: p for p in r["passages"]})
                except ToolError as e:
                    errors.append({"node": "policy_research", "tool": step, "code": e.code})
        except BudgetExhausted as e:
            errors.append({"node": "policy_research", "tool": "-", "code": f"budget_exhausted:{e.kind}"})
        claims: list[Claim] = []
        if nb.receipts:
            facts = build_facts(nb.receipts, passages)
            res, esc = model_guard(state, nb, lambda: deps.provider.policy_claims(facts))
            if esc:
                errors.append({"node": "policy_research", "tool": "-", "code": esc["terminal_reason"]})
            else:
                claims = res[0]
        for c in claims:
            ev(state["run_id"], "policy_research", "claim_added", c.model_dump())
        return {"policy_claims": [c.model_dump() for c in claims], "policy_passages": passages,
                "receipts": nb.receipts, "tool_errors": errors, "budget": nb.out()}

    def reconcile(state: dict) -> dict:
        seen, claims = set(), []
        for c in state.get("investigator_claims", []) + state.get("policy_claims", []):
            if c["claim_id"] not in seen:
                seen.add(c["claim_id"])
                claims.append(c)
        base = {"findings": claims}
        if state.get("clarification"):
            return {**base, **end_update({**state, **base}, Route.clarify, "order_not_found", state["clarification"])}
        if state.get("tool_errors"):
            codes = sorted({f"{e['tool']}:{e['code']}" for e in state["tool_errors"]})
            return {**base, **end_update({**state, **base}, Route.escalate, "tool_failure",
                                         "A required record could not be read (" + ", ".join(codes) + "); a lead should review.")}
        facts = build_facts(state["receipts"], passages_from_receipts(state["receipts"]), state.get("submitted_at"))
        conflicts = list(facts["conflicts"])
        monetary = credit_eligible(facts) or bool(facts.get("duplicate_settled")) \
            or any(i in state["issues"] for i in ("refund_request", "duplicate_charge"))
        missing = [p for p in state["plan"] if not _has_receipt(state, p)]
        if deps.variant == "multi_no_skeptic":
            plan = "skip:ablation (skeptic disabled)"
        elif monetary:
            plan = "run:monetary action possible"
        elif conflicts:
            plan = "run:conflicting evidence"
        elif missing:
            plan = "run:missing tool results"
        else:
            plan = "skip:informational case with consistent evidence"
        return {**base, "conflicts": conflicts, "skeptic_plan": plan}

    def _has_receipt(state: dict, step: str) -> bool:
        tool = "search_policy" if step.startswith("search_policy") else step
        return any(r["tool"] == tool for r in state["receipts"].values())

    def skeptic(state: dict) -> dict:
        nb = NodeBudget(deps, state, "skeptic")
        facts = build_facts(state["receipts"], passages_from_receipts(state["receipts"]), state.get("submitted_at"))
        claims = claims_of(state)
        res, esc = model_guard(state, nb, lambda: deps.provider.skeptic(facts, claims, state["issues"], None))
        if esc:
            return esc
        first = res[0]
        objections = first.objections
        for o in objections:
            ev(state["run_id"], "skeptic", "objection_added", o.model_dump())
        # at most one targeted follow-up read round
        try:
            for step in [r for r in first.follow_up_reads if r in READ_STEPS][: deps.limits.max_skeptic_rounds * 4]:
                args = {"customer_id": state["customer_id"], "order_id": state["order_id"]}
                if step == "get_ticket_history":
                    args = {"customer_id": state["customer_id"], "limit": 20}
                call_tool(deps, state, nb, "skeptic", step, args, "Skeptic follow-up: re-check the challenged claim.")
        except ToolError as e:
            return end_update({**state}, Route.escalate, "tool_failure", f"Skeptic follow-up read failed ({e.code}).", nb)
        except BudgetExhausted as e:
            return end_update(state, Route.escalate, f"budget_exhausted:{e.kind}",
                              "A run limit was reached during the skeptic's follow-up.", nb)
        if objections:
            merged = {**state["receipts"], **nb.receipts}
            facts2 = build_facts(merged, passages_from_receipts(merged), state.get("submitted_at"))
            res2, esc2 = model_guard(state, nb, lambda: deps.provider.skeptic(facts2, claims, state["issues"], objections))
            if esc2:
                return esc2
            objections = res2[0].objections
            for o in objections:
                ev(state["run_id"], "skeptic", "objection_added", {**o.model_dump(), "round": 2})
        return {"objections": [o.model_dump() for o in objections], "receipts": nb.receipts, "budget": nb.out()}

    def resolve(state: dict) -> dict:
        nb = NodeBudget(deps, state, "resolve")
        facts = build_facts(state["receipts"], passages_from_receipts(state["receipts"]), state.get("submitted_at"))
        view = {"facts": facts, "issues": state["issues"], "claims": state["findings"], "objections": state.get("objections", []),
                "case_text": state["case_text"], "customer_name": state.get("customer_name", ""),
                "customer_id": state["customer_id"], "verify_failures": state.get("verify_failures", [])}
        res, esc = model_guard(state, nb, lambda: deps.provider.resolve(view))
        if esc:
            return esc
        return _decision_update(res[0], nb, state)

    def _decision_update(decision: Decision, nb: NodeBudget, state: dict) -> dict:
        actions = [a.finalize(new_id("act")) for a in decision.proposed_actions]
        actions.sort(key=lambda a: ACTION_ORDER.get(a.type, 9))
        decision = decision.model_copy(update={
            "proposed_actions": actions, "verified": False,
            "approval_required": any(a.type in SENSITIVE_ACTIONS for a in actions)})
        return {"decision": decision.model_dump(mode="json"), "budget": nb.out()}

    def single_agent(state: dict) -> dict:
        """Baseline: one agent reads every tool, then makes one model call for claims + decision. No skeptic."""
        nb = NodeBudget(deps, state, "single_agent")
        oid = state.get("order_id")
        import re as _re

        if not oid and (m := _re.search(r"\bord_[a-z0-9_]+\b", state["case_text"], _re.I)):
            oid = m.group(0)
        if not oid:
            return end_update(state, Route.clarify, "missing_order",
                              "Which order is this about? Please share the order ID so we can look it up.", nb)
        errors: list[dict] = []
        cid = state["customer_id"]
        passages: dict = {}
        try:
            for tool in READ_STEPS:
                args = {"customer_id": cid, "limit": 20} if tool == "get_ticket_history" else {"customer_id": cid, "order_id": oid}
                try:
                    call_tool(deps, state, nb, "single_agent", tool, args, "single-agent fixed read set")
                except ToolError as e:
                    if tool == "get_order" and e.code == "not_found":
                        return end_update(state, Route.clarify, "order_not_found",
                                          "We could not find that order for this customer. Please confirm the order ID.", nb)
                    errors.append({"tool": tool, "code": e.code})
            for cat in ("shipping_credit", "authorization_hold", "refund"):
                try:
                    r = call_tool(deps, state, nb, "single_agent", "search_policy",
                                  {"query": POLICY_QUERY[cat], "policy_category": cat, "order_id": oid}, "single-agent policy read")
                    passages.update({p["passage_id"]: p for p in r["passages"]})
                except ToolError as e:
                    errors.append({"tool": f"search_policy:{cat}", "code": e.code})
        except BudgetExhausted as e:
            return end_update(state, Route.escalate, f"budget_exhausted:{e.kind}", "A run limit was reached.", nb)
        if errors:
            return end_update(state, Route.escalate, "tool_failure",
                              "A required record could not be read; a lead should review.", nb, {"tool_errors": errors})
        facts = build_facts(nb.receipts, passages)
        res, esc = model_guard(state, nb, lambda: deps.provider.single_agent(
            state["case_text"], oid, facts, state.get("customer_name", ""), cid))
        if esc:
            return esc
        tri, claims, decision, _ = res
        for c in claims:
            ev(state["run_id"], "single_agent", "claim_added", c.model_dump())
        upd = _decision_update(decision, nb, state)
        upd.update({"issues": [i.value for i in tri.issues], "order_id": oid, "receipts": nb.receipts,
                    "policy_passages": passages, "findings": [c.model_dump() for c in claims]})
        return upd

    def verify_node(state: dict) -> dict:
        decision = Decision.model_validate(state["decision"])
        executed_types = {e["type"] for e in state.get("executed", []) if e.get("ok")}
        res = verify(decision, state["receipts"], state["customer_id"], executed_types, state.get("submitted_at"))
        if not res.ok:
            failures = [f.to_dict() for f in res.failures]
            ev(state["run_id"], "verify", "verification_failed", {"failures": failures, "repair": state.get("repairs", 0)})
            if state.get("repairs", 0) < deps.limits.max_repairs:
                return {"repairs": state.get("repairs", 0) + 1, "verify_failures": failures}
            route = Route.escalate
            rules = ", ".join(sorted({f"rule {f['rule']}: {f['code']}" for f in failures}))
            upd = end_update(state, route, "verification_failed",
                             f"The proposed decision failed deterministic checks ({rules}).")
            d = upd["decision"]
            d["draft_unverified"] = decision.customer_draft  # readable but labeled unverified in the UI
            d["verify_failures"] = failures
            persist(state, status="escalated", decision_json=json.dumps(d), terminal_reason="verification_failed")
            return {**upd, "verify_failures": []}
        facts = build_facts(state["receipts"], passages_from_receipts(state["receipts"]), state.get("submitted_at"))
        signal = confidence_signal(facts, state.get("objections", []), True, len(decision.findings))
        decision = decision.model_copy(update={"verified": True, "confidence_signal": signal})
        pending = [a.model_dump() for a in decision.proposed_actions]
        ev(state["run_id"], "verify", "decision_verified", {"route": decision.route.value, "confidence_signal": signal.value,
                                                            "actions": [a["type"] for a in pending]})
        upd: dict = {"decision": decision.model_dump(mode="json"), "verify_failures": [], "pending_actions": pending}
        if decision.route != Route.answer:
            upd["status"] = STATUS_FOR_ROUTE[decision.route]
            upd["terminal_reason"] = f"route_{decision.route.value}"
        return upd

    def _outcome(state: dict, action_type: str) -> tuple[str, str]:
        for e in state.get("executed", []):
            if e["type"] == action_type:
                return ("issued", e.get("result", {}).get("credit_id") or e.get("result", {}).get("refund_id", "")) \
                    if e["ok"] else ("failed", "")
        for r in state.get("rejected", []):
            if r["type"] == action_type:
                return "declined", ""
        pend = any(a["type"] == action_type for a in state.get("pending_actions", []))
        return ("proposed" if pend else "none"), ""

    def prepare_approval(state: dict) -> dict:
        pending = [dict(a) for a in state["pending_actions"]]
        cur = state["action_cursor"]
        a = pending[cur]
        if a["type"] == "send_customer_message" and not a.get("edited"):
            facts = build_facts(state["receipts"], passages_from_receipts(state["receipts"]), state.get("submitted_at"))
            credit, cref = _outcome(state, "issue_credit")
            refund, rref = _outcome(state, "issue_refund")
            text = render_message(facts, state.get("customer_name", ""), credit=credit, refund=refund,
                                  credit_ref=cref, refund_ref=rref)
            if text != a["payload"]["text"]:
                new = ProposedAction(type=a["type"], payload={"customer_id": a["payload"]["customer_id"], "text": text},
                                     basis=a.get("basis", "")).finalize(new_id("act"))
                pending[cur] = new.model_dump()
                a = pending[cur]
            dec = Decision.model_validate(state["decision"])
            dec = dec.model_copy(update={"customer_draft": a["payload"]["text"],
                                         "proposed_actions": [ProposedAction.model_validate(x) for x in pending]})
            executed_types = {e["type"] for e in state.get("executed", []) if e.get("ok")}
            res = verify(dec, state["receipts"], state["customer_id"], executed_types, state.get("submitted_at"))
            if not res.ok:
                failures = [f.to_dict() for f in res.failures]
                ev(state["run_id"], "approval", "verification_failed", {"failures": failures, "stage": "message_finalization"})
                return end_update(state, Route.escalate, "verification_failed",
                                  "The final message failed deterministic checks.")
        total = len([x for x in pending if x["approval_required"]])
        position = len([x for x in pending[:cur] if x["approval_required"]]) + 1
        persist(state, status="awaiting_approval",
                pending_json=json.dumps({"action": a, "position": position, "total": total}))
        ev(state["run_id"], "approval", "approval_requested", {"action": a, "position": position, "total": total})
        return {"pending_actions": pending, "approval": None, "status": "awaiting_approval"}

    def await_approval(state: dict) -> dict:
        cur = state["action_cursor"]
        a = state["pending_actions"][cur]
        resume = interrupt({"action_id": a["action_id"], "payload_hash": a["payload_hash"]})
        if resume.get("action_id") != a["action_id"]:
            # stale or replayed resume for a different action: ignore it and ask again
            ev(state["run_id"], "approval", "approval_recorded",
               {"action_id": a["action_id"], "decision": "ignored_stale_resume", "approval_id": resume.get("approval_id")})
            return {"approval": None}
        decision = resume.get("decision")
        ev(state["run_id"], "approval", "approval_recorded", {
            "action_id": a["action_id"], "decision": decision, "approval_id": resume.get("approval_id"),
            "approver_id": resume.get("approver_id"), "comment": resume.get("comment", "")})
        if decision == "approve":
            persist(state, status="investigating", pending_json=None)
            return {"approval": resume, "status": "investigating"}
        if decision == "revise":
            return _revise(state, a, resume)
        rejected = list(state.get("rejected", [])) + [{
            "action_id": a["action_id"], "type": a["type"], "comment": resume.get("comment", ""),
            "approval_id": resume.get("approval_id")}]
        persist(state, status="investigating", pending_json=None)
        return {"rejected": rejected, "action_cursor": state["action_cursor"] + 1, "approval": None,
                "status": "investigating"}

    def _revise(state: dict, a: dict, resume: dict) -> dict:
        """Operator edits the payload: new action ID + hash, full re-verification, fresh approval needed."""
        pending = [dict(x) for x in state["pending_actions"]]
        cur = state["action_cursor"]
        new_payload = canonical_payload(a["type"], {**a["payload"], **(resume.get("payload") or {})})
        new = ProposedAction(type=a["type"], payload=new_payload, basis=a.get("basis", "") + " (edited by lead)",
                             expected_record_version=a.get("expected_record_version"), edited=True).finalize(new_id("act"))
        pending[cur] = new.model_dump()
        dec = Decision.model_validate(state["decision"])
        dec = dec.model_copy(update={
            "proposed_actions": [ProposedAction.model_validate(x) for x in pending],
            "customer_draft": new_payload["text"] if a["type"] == "send_customer_message" else dec.customer_draft})
        executed_types = {e["type"] for e in state.get("executed", []) if e.get("ok")}
        res = verify(dec, state["receipts"], state["customer_id"], executed_types, state.get("submitted_at"))
        if not res.ok:
            ev(state["run_id"], "approval", "verification_failed",
               {"failures": [f.to_dict() for f in res.failures], "stage": "revision", "kept_original": True})
            return {"approval": None}  # keep the original action; review it again
        return {"pending_actions": pending, "approval": None}

    def execute(state: dict) -> dict:
        nb = NodeBudget(deps, state, "execute")
        cur = state["action_cursor"]
        a = state["pending_actions"][cur]
        appr = state.get("approval")
        if a["approval_required"]:
            fail = verify_action_approval(a, appr, deps.clock())
            if fail:
                return review_update(state, fail.code,
                                  f"Approval could not be used ({fail.detail}); a fresh review is needed.", nb)
        # refresh preconditions before any write
        try:
            if a["type"] in ("issue_credit", "issue_refund"):
                fresh = call_tool(deps, state, nb, "execute", "get_order",
                                  {"customer_id": state["customer_id"], "order_id": state["order_id"]}, "Refresh before write")
                ev_ = a.get("expected_record_version")
                if ev_ is not None and fresh["record_version"] != ev_:
                    return review_update(state, "precondition_changed",
                                      "The order changed after review; the action needs a fresh review.", nb)
                pays = call_tool(deps, state, nb, "execute", "list_payments",
                                 {"customer_id": state["customer_id"], "order_id": state["order_id"]}, "Refresh before write")
                if a["type"] == "issue_refund":
                    pay = next((p for p in pays["payments"] if p["payment_id"] == a["payload"]["payment_id"]), None)
                    if not pay or pay["status"] != "settled":
                        return review_update(state, "precondition_changed",
                                          "The payment is no longer a settled charge; the action needs a fresh review.", nb)
        except ToolError as e:
            return review_update(state, "tool_failure", f"Could not refresh records before the write ({e.code}).", nb)
        except BudgetExhausted as e:
            return review_update(state, f"budget_exhausted:{e.kind}", "A run limit was reached.", nb)

        args = {"action_id": a["action_id"], "case_id": state["case_id"],
                "idempotency_key": idempotency_key(state["case_id"], a["type"], a["payload_hash"]),
                "expected_record_version": a.get("expected_record_version"), **a["payload"]}
        if appr and appr.get("token"):
            args["approval_token"] = appr["token"]
        if a["type"] == "create_ticket_note":
            args["decision_verified"] = bool(state["decision"].get("verified"))
        executed = list(state.get("executed", []))
        try:
            result = call_tool(deps, state, nb, "execute", a["type"], args, "Approved action")
            entry = {"action_id": a["action_id"], "type": a["type"], "ok": True, "receipt_id": result["receipt_id"],
                     "result": {k: v for k, v in result.items() if k not in ("schema_version", "request_id")},
                     "idempotency_key": args["idempotency_key"]}
            ev(state["run_id"], "execute", "action_executed", {k: entry[k] for k in ("action_id", "type", "ok", "receipt_id", "result", "idempotency_key")})
        except ToolError as e:
            if e.code in ("precondition_changed", "approval_expired"):
                return review_update(state, e.code, "The action could not run and needs a fresh review.", nb)
            entry = {"action_id": a["action_id"], "type": a["type"], "ok": False, "error": e.code,
                     "message": e.message, "idempotency_key": args["idempotency_key"]}
            ev(state["run_id"], "execute", "action_executed", {k: entry[k] for k in ("action_id", "type", "ok", "error", "message")})
        except BudgetExhausted as e:
            return review_update(state, f"budget_exhausted:{e.kind}", "A run limit was reached.", nb)
        executed.append(entry)
        return {"executed": executed, "action_cursor": cur + 1, "approval": None, "budget": nb.out(),
                "receipts": nb.receipts}

    def complete(state: dict) -> dict:
        dec = state.get("decision") or {}
        if state.get("terminal_reason") and state.get("status") in TERMINAL_STATUSES:
            status = state["status"]
        else:
            route = (dec.get("route") or "answer")
            status = STATUS_FOR_ROUTE[Route(route)]
        persist(state, status=status, decision_json=json.dumps(dec, default=str), pending_json=None,
                terminal_reason=state.get("terminal_reason"))
        ev(state["run_id"], "complete", "run_completed", {
            "status": status, "route": dec.get("route"), "terminal_reason": state.get("terminal_reason"),
            "executed": [{"type": e["type"], "ok": e["ok"], "receipt_id": e.get("receipt_id")} for e in state.get("executed", [])],
            "rejected": [{"type": r["type"]} for r in state.get("rejected", [])]})
        return {"status": status}

    nodes = {
        "intake": intake, "triage": triage, "investigate": investigate, "policy_research": policy_research,
        "reconcile": reconcile, "skeptic": skeptic, "resolve": resolve, "single_agent": single_agent,
        "verify": verify_node, "prepare_approval": prepare_approval, "execute": execute, "complete": complete,
    }
    traced_nodes = {k: traced(k, f) for k, f in nodes.items()}
    traced_nodes["await_approval"] = await_approval  # not traced: node re-enters on resume
    return traced_nodes
