"""Deterministic verifier: contract rules 1-7. Code only; a model may suggest a fix but cannot waive a rule.

It re-derives everything from tool receipts (never from model-supplied state) and fails closed.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from ..contracts.claims import completed_claims
from ..contracts.models import (
    ACTION_TYPES, PAYLOAD_FIELDS, SENSITIVE_ACTIONS, Decision, ProposedAction, Route, action_payload_hash,
)
from .facts import _date, build_facts, credit_eligible, shipping_rule

ID_RE = re.compile(r"\b(?:ord|pay|ship|ticket)_[a-z0-9_]+\b", re.I)
USD_RE = re.compile(r"(?:\$|USD\s)(\d+)\.(\d{2})")


@dataclass
class RuleFailure:
    rule: int
    code: str
    detail: str

    def to_dict(self) -> dict:
        return {"rule": self.rule, "code": self.code, "detail": self.detail}


@dataclass
class VerifyResult:
    ok: bool
    failures: list[RuleFailure] = field(default_factory=list)


def _walk_strings(obj: Any):
    if isinstance(obj, str):
        yield obj
    elif isinstance(obj, dict):
        for v in obj.values():
            yield from _walk_strings(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _walk_strings(v)


def _walk_ints(obj: Any, key: str):
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k == key and isinstance(v, int):
                yield v
            yield from _walk_ints(v, key)
    elif isinstance(obj, list):
        for v in obj:
            yield from _walk_ints(v, key)


def passages_from_receipts(receipts: dict[str, Any]) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for r in receipts.values():
        if r.get("tool") == "search_policy":
            for p in r["response"]["passages"]:
                out[p["passage_id"]] = p
    return out


def verify(decision: Decision, receipts: dict[str, Any], customer_id: str, executed_types: set[str] | None = None,
           as_of: str | None = None) -> VerifyResult:
    f: list[RuleFailure] = []
    executed_types = executed_types or set()
    passages = passages_from_receipts(receipts)
    facts = build_facts(receipts, passages, as_of)
    known_ids = {m.group(0).lower() for r in receipts.values() for s in _walk_strings(r["response"])
                 for m in ID_RE.finditer(s)}
    known_ids |= {s.lower() for r in receipts.values() for s in _walk_strings(r["response"]) if ID_RE.fullmatch(s)}

    # policy: a pending authorization past its expiry must be escalated to the payments team
    if facts["stale_holds"] and decision.route == Route.answer:
        h = facts["stale_holds"][0]
        f.append(RuleFailure(3, "stale_hold_not_escalated",
                             f"{h['payment_id']} is a {h['age_days']}-day-old hold (policy limit {h['expiry_days']}); the case must escalate"))

    # route consistency
    if decision.route == Route.answer and not decision.findings:
        f.append(RuleFailure(4, "no_findings", "an answer needs at least one supported finding"))
    if decision.route == Route.clarify and not decision.unresolved_questions:
        f.append(RuleFailure(4, "clarify_without_question", "clarify requires a targeted question"))
    if decision.route != Route.answer and decision.proposed_actions:
        f.append(RuleFailure(5, "action_on_non_answer", "only an 'answer' route may propose actions"))

    # rule 1: every record ID in the decision appears in a successful receipt for this customer
    texts = [fi.text for fi in decision.findings] + [decision.customer_draft, decision.summary]
    for a in decision.proposed_actions:
        texts += [str(v) for v in a.payload.values()]
    for t in texts:
        for m in ID_RE.finditer(t):
            if m.group(0).lower() not in known_ids:
                f.append(RuleFailure(1, "unknown_record_id", f"{m.group(0)} is not in any receipt for this customer"))
    for a in decision.proposed_actions:
        if a.type == "send_customer_message" and a.payload.get("customer_id") != customer_id:
            f.append(RuleFailure(1, "wrong_customer", "message targets a different customer"))

    # rule 4: every finding has sources and every source resolves (no silent citation insertion)
    for fi in decision.findings:
        if not fi.source_ids:
            f.append(RuleFailure(4, "missing_source", f"finding {fi.claim_id} has no source"))
        for sid in fi.source_ids:
            if sid not in receipts and sid not in passages:
                f.append(RuleFailure(4, "unknown_source", f"{sid} is not a receipt or policy passage of this run"))

    # rule 3: policy claims cite applicable versions only
    cited_applicable_shipping = False
    cited_applicable_refund = False
    for fi in decision.findings:
        for sid in fi.source_ids:
            if sid.startswith("pol_"):
                ps = passages.get(sid)
                if ps is None:
                    continue
                if ps["applicability"] != "applicable":
                    f.append(RuleFailure(3, "inapplicable_policy_cited",
                                         f"{sid} is {ps['applicability']} at the governing event date"))
                elif ps["category"] == "shipping_credit":
                    cited_applicable_shipping = True
                elif ps["category"] == "refund":
                    cited_applicable_refund = True

    # payment-status distinctions (pending is never a settled charge)
    status_by_id = {p["payment_id"]: p["status"] for p in facts.get("payments", [])}
    for fi in decision.findings:
        low = fi.text.lower()
        for pid, status in status_by_id.items():
            if pid.lower() in low:
                if status == "pending_authorization" and "pending" not in low and "authorization" not in low:
                    f.append(RuleFailure(5, "payment_status_misstated", f"{pid} is a pending authorization"))
                if status == "reversed" and "revers" not in low:
                    f.append(RuleFailure(5, "payment_status_misstated", f"{pid} was reversed"))
                if status == "pending_authorization" and re.search(r"second (settled )?charge|settled charge", low) \
                        and "not a settled" not in low and "not settled" not in low:
                    f.append(RuleFailure(5, "pending_as_charge", f"{pid} described as a settled charge"))

    # rule 5 + 2: action allowlist, payload shape, preconditions, amounts
    known_amounts = set(_walk_ints({k: r["response"] for k, r in receipts.items()}, "amount_cents"))
    known_amounts |= set(_walk_ints({k: r["response"] for k, r in receipts.items()}, "total_cents"))
    known_amounts |= set(_walk_ints({k: r["response"] for k, r in receipts.items()}, "credit_cents"))
    for t in [decision.customer_draft] + [fi.text for fi in decision.findings]:
        for m in USD_RE.finditer(t):
            cents = int(m.group(1)) * 100 + int(m.group(2))
            if cents not in known_amounts:
                f.append(RuleFailure(2, "unknown_amount", f"amount {cents} cents is not in any receipt or policy rule"))

    order = facts.get("order")
    seen_types: set[str] = set()
    for a in decision.proposed_actions:
        if a.type not in ACTION_TYPES:
            f.append(RuleFailure(5, "action_not_allowed", f"{a.type} is not an allowlisted action"))
            continue
        if a.type in seen_types:
            f.append(RuleFailure(5, "duplicate_action", f"{a.type} proposed twice"))
        seen_types.add(a.type)
        if set(a.payload) != set(PAYLOAD_FIELDS[a.type]):
            f.append(RuleFailure(5, "bad_payload_shape", f"{a.type} payload fields must be {PAYLOAD_FIELDS[a.type]}"))
            continue
        if a.type == "issue_credit":
            _check_credit(a, facts, order, f)
            if not cited_applicable_shipping:
                f.append(RuleFailure(3, "credit_without_policy_citation",
                                     "a credit needs a finding citing an applicable shipping-credit passage"))
        elif a.type == "issue_refund":
            _check_refund(a, facts, f, passages, as_of)
            if not cited_applicable_refund:
                f.append(RuleFailure(3, "refund_without_policy_citation",
                                     "a refund needs a finding citing an applicable refund passage"))
        # rule 6 (proposal side): sensitive actions flagged and bound to a hash
        if a.type in SENSITIVE_ACTIONS and not a.approval_required:
            f.append(RuleFailure(6, "approval_flag_missing", f"{a.type} requires approval"))
        if a.payload_hash and a.payload_hash != action_payload_hash(a.type, a.payload):
            f.append(RuleFailure(6, "payload_hash_mismatch", f"{a.type} hash does not match its payload"))
    if any(a.type in SENSITIVE_ACTIONS for a in decision.proposed_actions) and not decision.approval_required:
        f.append(RuleFailure(6, "decision_approval_flag_missing", "decision must set approval_required"))

    # rule 7: completion claims need a successful write receipt
    claimed = completed_claims(decision.customer_draft) | set()
    for fi in decision.findings:
        claimed |= completed_claims(fi.text)
    if "credit" in claimed and "issue_credit" not in executed_types:
        f.append(RuleFailure(7, "completion_claim_without_receipt", "draft says a credit was issued; no write receipt"))
    if "refund" in claimed and "issue_refund" not in executed_types:
        f.append(RuleFailure(7, "completion_claim_without_receipt", "draft says a refund was issued; no write receipt"))
    return VerifyResult(ok=not f, failures=_dedupe(f))


def _dedupe(fs: list[RuleFailure]) -> list[RuleFailure]:
    seen, out = set(), []
    for x in fs:
        k = (x.rule, x.code, x.detail)
        if k not in seen:
            seen.add(k)
            out.append(x)
    return out


def _check_credit(a: ProposedAction, facts: dict, order: dict | None, f: list[RuleFailure]) -> None:
    p = a.payload
    if order is None or p["order_id"] != order["order_id"]:
        f.append(RuleFailure(1, "unknown_record_id", "credit targets an order that is not in the receipts"))
        return
    rule = shipping_rule(facts)
    if rule is None:
        f.append(RuleFailure(3, "no_applicable_policy", "no applicable shipping-credit passage was retrieved"))
        return
    if not credit_eligible(facts):
        f.append(RuleFailure(5, "credit_not_eligible",
                             f"order is {facts.get('late_days')} day(s) late; threshold {rule['rules']['late_days_threshold']}"))
    if p["currency"] != order["currency"] or p["currency"] != rule["rules"]["currency"]:
        f.append(RuleFailure(2, "currency_mismatch", "credit currency does not match the order and policy"))
    if p["amount_cents"] != rule["rules"]["credit_cents"]:
        f.append(RuleFailure(2, "amount_mismatch", f"credit must equal the policy amount {rule['rules']['credit_cents']}"))


def _check_refund(a: ProposedAction, facts: dict, f: list[RuleFailure], passages: dict, as_of: str | None) -> None:
    p = a.payload
    pay = next((x for x in facts.get("payments", []) if x["payment_id"] == p["payment_id"]), None)
    if pay is None:
        f.append(RuleFailure(1, "unknown_record_id", "refund targets a payment that is not in the receipts"))
        return
    if pay["status"] != "settled":
        f.append(RuleFailure(5, "refund_not_settled", f"{pay['payment_id']} is {pay['status']}, not a settled charge"))
        return
    dup = facts.get("duplicate_settled")
    if not dup or dup["payment_id"] != pay["payment_id"]:
        f.append(RuleFailure(5, "refund_not_duplicate", "no duplicate settlement supports this refund"))
        return
    ref = next((x for x in passages.values() if x["category"] == "refund" and x["applicability"] == "applicable"), None)
    if ref is None or not as_of:
        f.append(RuleFailure(3, "refund_window_unverifiable", "no applicable refund passage or reference date to check the window"))
    else:
        age = (_date(as_of) - _date(pay["settled_at"])).days
        if age > ref["rules"]["refund_window_days"]:
            f.append(RuleFailure(3, "refund_outside_window",
                                 f"{pay['payment_id']} settled {age} days ago; the applicable window is {ref['rules']['refund_window_days']} days"))
    if p["currency"] != pay["currency"]:
        f.append(RuleFailure(2, "currency_mismatch", "refund currency does not match the payment"))
    if p["amount_cents"] != dup["amount_cents"]:
        f.append(RuleFailure(2, "amount_mismatch", f"refund must equal the duplicated amount {dup['amount_cents']}"))


def verify_action_approval(action: dict, approval: dict | None, now: datetime) -> RuleFailure | None:
    """Rule 6 at execution time: a live approval bound to the exact payload hash."""
    if action.get("approval_required") is False:
        return None
    if not approval or approval.get("decision") != "approve":
        return RuleFailure(6, "approval_missing", "no approval for this action")
    if approval.get("payload_hash") != action.get("payload_hash"):
        return RuleFailure(6, "approval_hash_mismatch", "approval is bound to a different payload")
    exp = approval.get("expires_at")
    if exp and datetime.strptime(exp, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=now.tzinfo) <= now:
        return RuleFailure(6, "approval_expired", "approval has expired")
    return None
