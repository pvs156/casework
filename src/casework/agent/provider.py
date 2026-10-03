"""Provider adapter. The orchestrator talks only to this protocol.

FakeProvider is deterministic and rule-based so the whole graph runs offline without keys. Its results are a
software-regression signal, never live-model decision accuracy. AnthropicProvider (claude_provider.py) implements
the same protocol against Claude.
"""
from __future__ import annotations

import hashlib
import re
from typing import Protocol

from pydantic import BaseModel, Field

from ..contracts.models import Claim, Confidence, Decision, Finding, Issue, Objection, ProposedAction, Route, Usage
from .drafts import render_message
from .facts import credit_eligible, shipping_rule

ORDER_RE = re.compile(r"\bord_[a-z0-9_]+\b", re.I)

PLAN_STEPS = (
    "get_order", "list_payments", "get_shipment", "get_ticket_history", "search_policy:shipping_credit",
    "search_policy:authorization_hold", "search_policy:refund", "search_policy:customer_message",
)
PLAN_WHY = {
    "get_order": "Confirm what was ordered, promised and delivered.",
    "list_payments": "Check whether any charge is settled, pending, reversed or refunded.",
    "get_shipment": "Confirm the carrier's delivery events.",
    "get_ticket_history": "Look for earlier tickets (kept separate by order).",
    "search_policy:shipping_credit": "Find the shipping-credit policy version in force when the order was placed.",
    "search_policy:authorization_hold": "Find how pending authorizations must be explained.",
    "search_policy:refund": "Find refund eligibility rules for the settled charge.",
    "search_policy:customer_message": "Find messaging rules for monetary actions.",
}


class TriageOut(BaseModel):
    issues: list[Issue]
    plan: list[str]
    order_id: str | None = None
    clarification: str = ""


class SkepticOut(BaseModel):
    objections: list[Objection] = Field(default_factory=list)
    follow_up_reads: list[str] = Field(default_factory=list)


class ProviderError(Exception):
    """Raised for malformed model output (maps to schema_failure). Never silently dropped."""


class Provider(Protocol):
    name: str

    def triage(self, case_text: str, order_id: str | None) -> tuple[TriageOut, Usage]: ...
    def investigator_claims(self, facts: dict) -> tuple[list[Claim], Usage]: ...
    def policy_claims(self, facts: dict) -> tuple[list[Claim], Usage]: ...
    def skeptic(self, facts: dict, claims: list[Claim], issues: list[str],
                prior: list[Objection] | None) -> tuple[SkepticOut, Usage]: ...
    def resolve(self, view: dict) -> tuple[Decision, Usage]: ...
    def single_agent(self, case_text: str, order_id: str | None, facts: dict, customer_name: str,
                     customer_id: str) -> tuple[TriageOut, list[Claim], Decision, Usage]: ...


def claim_id(kind: str, text: str) -> str:
    return f"clm_{kind}_" + hashlib.sha1(text.encode()).hexdigest()[:8]


def _money(c: int, cur: str) -> str:
    return f"{cur} {c // 100}.{c % 100:02d}"


class FakeProvider:
    name = "fake"

    # ------------------------------------------------------------------ triage
    def triage(self, case_text: str, order_id: str | None) -> tuple[TriageOut, Usage]:
        low = case_text.lower()
        issues: list[Issue] = []
        if re.search(r"\blate\b|delay|didn.t arrive|not arrive|days late|arrived late|never came", low):
            issues.append(Issue.late_delivery)
        if re.search(r"charged twice|double[- ]charg|twice|duplicate|two charges|charged me again|charged again", low):
            issues.append(Issue.duplicate_charge)
        if re.search(r"refund|money back|reimburs", low):
            issues.append(Issue.refund_request)
        if not issues:
            issues.append(Issue.other)
        oid = order_id or (m.group(0) if (m := ORDER_RE.search(case_text)) else None)
        if not oid:
            return TriageOut(issues=issues, plan=[], order_id=None,
                             clarification="Which order is this about? Please share the order ID so we can look it up."), Usage()
        plan = ["get_order", "get_ticket_history"]
        if Issue.late_delivery in issues:
            plan += ["get_shipment", "search_policy:shipping_credit"]
        if Issue.duplicate_charge in issues or Issue.refund_request in issues or Issue.other in issues:
            plan += ["list_payments", "search_policy:authorization_hold", "search_policy:refund"]
        if re.search(r"email|confirm|message|let me know|write back", low):
            plan.append("search_policy:customer_message")
        # stable order, no duplicates
        plan = [p for p in PLAN_STEPS if p in plan]
        return TriageOut(issues=issues, plan=plan, order_id=oid), Usage()

    # ------------------------------------------------------------------ investigator / policy claims
    def investigator_claims(self, facts: dict) -> tuple[list[Claim], Usage]:
        claims: list[Claim] = []
        o = facts.get("order")
        if o:
            late = facts.get("late_days")
            srcs = [o["receipt_id"]] + ([facts["shipments_receipt_id"]] if facts.get("shipments_receipt_id") else [])
            if late is not None:
                text = (f"Order {o['order_id']} was promised for {o['promised_delivery_at'][:10]} and delivered on "
                        f"{facts['delivered_on'][:10]}, {late} calendar day(s) {'late' if late > 0 else 'after the promise date'}.")
                claims.append(Claim(claim_id=claim_id("ship", text), text=text, source_ids=srcs, kind="shipment"))
            else:
                text = f"Order {o['order_id']} has no recorded delivery."
                claims.append(Claim(claim_id=claim_id("order", text), text=text, source_ids=[o["receipt_id"]], kind="order"))
        prs = facts.get("payments_receipt_id")
        for p in facts.get("payments", []):
            if p["status"] == "settled":
                text = f"Payment {p['payment_id']} of {_money(p['amount_cents'], p['currency'])} is settled."
            elif p["status"] == "pending_authorization":
                text = (f"Payment {p['payment_id']} of {_money(p['amount_cents'], p['currency'])} is a pending "
                        "authorization, not a settled charge.")
            elif p["status"] == "reversed":
                text = f"Payment {p['payment_id']} of {_money(p['amount_cents'], p['currency'])} was reversed."
            elif p["status"] == "refunded":
                text = f"Payment {p['payment_id']} of {_money(p['amount_cents'], p['currency'])} was refunded."
            else:
                text = f"Payment {p['payment_id']} has status {p['status']}."
            claims.append(Claim(claim_id=claim_id("pay", text), text=text, source_ids=[prs], kind="payment"))
        if facts.get("payments"):
            n = len(facts["settled"])
            text = f"{n} settled charge(s) and {len(facts['pending'])} pending authorization(s) exist for this order."
            claims.append(Claim(claim_id=claim_id("paysum", text), text=text, source_ids=[prs], kind="payment"))
        for t in facts.get("other_order_tickets", []):
            text = f"Earlier ticket {t['ticket_id']} concerns a different order ({t['order_id']}) and is not evidence for this one."
            claims.append(Claim(claim_id=claim_id("tkt", text), text=text, source_ids=[facts["tickets_receipt_id"]], kind="ticket"))
        return claims, Usage()

    def policy_claims(self, facts: dict) -> tuple[list[Claim], Usage]:
        claims: list[Claim] = []
        rule = shipping_rule(facts)
        event = facts.get("policy_events", {}).get("shipping_credit")
        if rule and event:
            r = rule["rules"]
            text = (f"Shipping credit policy v{rule['version']} (effective {rule['effective_from'][:10]} to "
                    f"{(rule['effective_until'] or 'open')[:10]}) governs this order, whose governing event "
                    f"(placement) was {event[:10]}: delivery {r['late_days_threshold']} or more calendar days late "
                    f"qualifies for a {_money(r['credit_cents'], r['currency'])} store credit.")
            claims.append(Claim(claim_id=claim_id("pol", text), text=text, source_ids=[rule["passage_id"]], kind="policy"))
        ctx = [p for p in facts.get("policy_context", []) if p["category"] == "shipping_credit"]
        if ctx and facts.get("policy_receipts", {}).get("shipping_credit"):
            versions = sorted({p["version"] for p in ctx})
            text = (f"Shipping credit policy version(s) {', '.join(map(str, versions))} are outside the order's "
                    "governing date and are not used for this decision.")
            claims.append(Claim(claim_id=claim_id("polctx", text), text=text,
                                source_ids=[facts["policy_receipts"]["shipping_credit"]], kind="other"))
        auth = (facts.get("policy_applicable", {}).get("authorization_hold") or [None])[0]
        if auth:
            text = f"Policy {auth['policy_id']} states a pending authorization is not a settled charge."
            claims.append(Claim(claim_id=claim_id("polauth", text), text=text, source_ids=[auth["passage_id"]], kind="policy"))
        ref = (facts.get("policy_applicable", {}).get("refund") or [None])[0]
        if ref:
            text = (f"Refund policy {ref['policy_id']} allows refunding only a settled, refundable transaction within "
                    f"{ref['rules']['refund_window_days']} days of the settled charge date, up to the remaining balance.")
            claims.append(Claim(claim_id=claim_id("polref", text), text=text, source_ids=[ref["passage_id"]], kind="policy"))
        return claims, Usage()

    # ------------------------------------------------------------------ skeptic
    def skeptic(self, facts: dict, claims: list[Claim], issues: list[str],
                prior: list[Objection] | None) -> tuple[SkepticOut, Usage]:
        if prior is None:
            objections: list[Objection] = []
            follow: list[str] = []
            if "duplicate_charge" in issues and facts.get("pending"):
                p = facts["pending"][0]
                target = next((c for c in claims if c.kind == "payment" and p["payment_id"] in c.text), None)
                if target:
                    objections.append(Objection(
                        objection_id="obj_" + p["payment_id"], claim_id=target.claim_id,
                        text=f"Is {p['payment_id']} really a second charge, or only an authorization hold?",
                        requested_evidence=["list_payments"]))
                    follow.append("list_payments")
            for c in facts.get("conflicts", []):
                objections.append(Objection(objection_id="obj_conf_" + hashlib.sha1(c.encode()).hexdigest()[:6],
                                            claim_id=claims[0].claim_id if claims else "", text=c))
            if "refund_request" in issues and facts.get("duplicate_settled") is None and not facts.get("pending") \
                    and len(facts.get("settled", [])) <= 1 and "duplicate_charge" in issues and not facts.get("reversed"):
                objections.append(Objection(objection_id="obj_nodup", claim_id=claims[0].claim_id if claims else "",
                                            text="The customer reports a double charge but only one settled payment was found."))
            return SkepticOut(objections=objections, follow_up_reads=follow), Usage()
        # round 2: judge each objection against the refreshed facts
        out: list[Objection] = []
        for ob in prior:
            ob = ob.model_copy()
            if ob.objection_id.startswith("obj_pay_"):
                pid = ob.objection_id.removeprefix("obj_")
                p = next((x for x in facts.get("payments", []) if x["payment_id"] == pid), None)
                if p and p["status"] == "pending_authorization" and not p.get("settled_at"):
                    ob.resolved, ob.resolution = True, f"Re-read confirms {pid} is a pending authorization with no settlement."
                elif p and p["status"] == "settled":
                    ob.resolved, ob.resolution = False, f"{pid} is settled; this is a real second charge."
            elif ob.objection_id == "obj_nodup":
                ob.resolved, ob.resolution = True, "Only one settled payment exists; no duplicate settlement to refund."
            out.append(ob)
        return SkepticOut(objections=out), Usage()

    # ------------------------------------------------------------------ resolution
    def resolve(self, view: dict) -> tuple[Decision, Usage]:
        facts, issues = view["facts"], view["issues"]
        claims = [Claim.model_validate(c) for c in view["claims"]]
        objections = [Objection.model_validate(o) for o in view.get("objections", [])]
        order = facts["order"]
        dup_for_claims = facts.get("duplicate_settled")
        claims = [c for c in claims
                  if not (c.claim_id.startswith("clm_polauth_") and not facts.get("pending"))
                  and not (c.claim_id.startswith("clm_polref_") and not dup_for_claims)]
        findings = [Finding(claim_id=c.claim_id, text=c.text, source_ids=c.source_ids) for c in claims]
        actions: list[ProposedAction] = []
        unresolved = [o.text for o in objections if not o.resolved]

        credit_ok = "late_delivery" in issues and credit_eligible(facts)
        rule = shipping_rule(facts)
        if credit_ok and rule:
            actions.append(ProposedAction(
                type="issue_credit",
                payload={"order_id": order["order_id"], "amount_cents": rule["rules"]["credit_cents"],
                         "currency": rule["rules"]["currency"]},
                basis=f"Shipping policy v{rule['version']} §{rule['section']}: {facts['late_days']} days late, "
                      f"threshold {rule['rules']['late_days_threshold']}.",
                expected_record_version=order["record_version"]))
        dup = facts.get("duplicate_settled")
        if dup and ("duplicate_charge" in issues or "refund_request" in issues):
            actions.append(ProposedAction(
                type="issue_refund",
                payload={"payment_id": dup["payment_id"], "amount_cents": dup["amount_cents"], "currency": dup["currency"]},
                basis="Two settled charges exceed the order total; refund the duplicate settlement.",
                expected_record_version=order["record_version"]))

        asks_message = bool(re.search(r"email|confirm|message|let me know|write back", view["case_text"].lower()))
        credit_state = "proposed" if credit_ok else "none"
        refund_state = "proposed" if dup else "none"
        draft = render_message(facts, view.get("customer_name", ""), credit=credit_state, refund=refund_state)
        if asks_message:
            actions.append(ProposedAction(
                type="send_customer_message",
                payload={"customer_id": view["customer_id"], "text": draft},
                basis="Customer asked for written confirmation.",
            ))

        stale = facts.get("stale_holds", [])
        if stale:
            h = stale[0]
            unresolved.append(f"Pending authorization {h['payment_id']} is {h['age_days']} days old, past the "
                              f"{h['expiry_days']}-day expiry in {h['policy_id']}: escalate to the payments team.")
            actions = []  # nothing is proposed until the payments team has looked at the stale hold
            findings.append(Finding(claim_id=claim_id("stale", h["payment_id"]), source_ids=[h["passage_id"]],
                                    text=f"Policy {h['policy_id']} requires escalating a hold older than {h['expiry_days']} days; "
                                         f"pending authorization {h['payment_id']} is {h['age_days']} days old."))
        route = Route.escalate if (facts.get("conflicts") or unresolved) else Route.answer
        evidence = sorted({s for f in findings for s in f.source_ids})
        summary = _summary(facts, actions, route)
        return Decision(route=route, findings=findings, unresolved_questions=unresolved, proposed_actions=actions,
                        customer_draft=draft, evidence=evidence, summary=summary), Usage()

    # ------------------------------------------------------------------ baseline
    def single_agent(self, case_text: str, order_id: str | None, facts: dict, customer_name: str,
                     customer_id: str) -> tuple[TriageOut, list[Claim], Decision, Usage]:
        """One agent, one call: triage + claims + decision from the same facts, no skeptic, no handoffs."""
        tri, _ = self.triage(case_text, order_id)
        inv, _ = self.investigator_claims(facts)
        pol, _ = self.policy_claims(facts)
        claims = inv + pol
        view = {"facts": facts, "issues": [i.value for i in tri.issues], "claims": [c.model_dump() for c in claims],
                "objections": [], "case_text": case_text, "customer_name": customer_name, "customer_id": customer_id}
        decision, _ = self.resolve(view)
        return tri, claims, decision, Usage()


def _summary(facts: dict, actions: list[ProposedAction], route: Route) -> str:
    bits = []
    if facts.get("pending") and facts.get("settled"):
        bits.append(f"{len(facts['settled'])} settled charge and {len(facts['pending'])} pending authorization; no duplicate settlement.")
    elif facts.get("duplicate_settled"):
        bits.append("Two settled charges found; one is a duplicate.")
    elif facts.get("reversed"):
        bits.append("The second charge was reversed; nothing further to refund.")
    if facts.get("stale_holds"):
        bits.append(f"A pending authorization is {facts['stale_holds'][0]['age_days']} days old, past policy expiry; escalate to payments.")
    if facts.get("late_days") is not None and facts["late_days"] > 0:
        bits.append(f"Delivery was {facts['late_days']} day(s) late.")
    if any(a.type == "issue_credit" for a in actions):
        bits.append("A store credit is supported by the applicable policy.")
    if route == Route.escalate:
        bits.append("Unresolved conflicts require a lead's judgment.")
    return " ".join(bits) or "No supported action was identified."


def confidence_signal(facts: dict, objections: list[dict], verify_ok: bool, claims: int) -> Confidence:
    """Versioned review cue (v1). Not a probability. Evidence completeness + contradictions + verifier + skeptic."""
    if not verify_ok or facts.get("conflicts"):
        return Confidence.low
    unresolved = [o for o in objections if not o.get("resolved")]
    if unresolved:
        return Confidence.low
    have = sum(1 for k in ("order", "payments", "shipments") if facts.get(k))
    if have == 3 and claims >= 3:
        return Confidence.high
    return Confidence.medium
