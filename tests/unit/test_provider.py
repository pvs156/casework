import json
from types import SimpleNamespace

import pytest

from casework.agent.claude_provider import AnthropicProvider
from casework.agent.facts import build_facts
from casework.agent.provider import FakeProvider, ProviderError
from casework.contracts.models import Claim, Objection
from casework.store.seed import MAYA
from casework.tools.context import ServiceContext

CUST = MAYA["customer_id"]


def collect(server, ctx):
    """Run the standard Maya reads and return (receipts, passages) in the shape the graph keeps."""
    receipts, passages = {}, {}

    def rec(caller, tool, args):
        out = server.call(ctx, caller, tool, args)
        receipts[out["receipt_id"]] = {"tool": tool, "request": args, "response": out}
        return out

    oid = MAYA["order_id"]
    for tool in ("get_order", "list_payments", "get_shipment"):
        rec("investigator", tool, {"customer_id": CUST, "order_id": oid})
    rec("investigator", "get_ticket_history", {"customer_id": CUST, "limit": 20})
    for cat, extra in (("shipping_credit", {"order_id": oid}),):
        out = rec("policy", "search_policy", {"query": "late delivery credit", "policy_category": cat, **extra})
        passages.update({p["passage_id"]: p for p in out["passages"]})
    out = rec("policy", "search_policy", {"query": "pending authorization", "policy_category": "authorization_hold",
                                         "payment_id": MAYA["payment_pending"]})
    passages.update({p["passage_id"]: p for p in out["passages"]})
    return receipts, passages


def test_triage_maya():
    tri, _ = FakeProvider().triage(MAYA["case_text"] + " Order " + MAYA["order_id"], None)
    assert {i.value for i in tri.issues} == {"late_delivery", "duplicate_charge", "refund_request"}
    assert tri.order_id == MAYA["order_id"] and "search_policy:shipping_credit" in tri.plan
    assert tri.clarification == ""


def test_triage_missing_order_clarifies():
    tri, _ = FakeProvider().triage("My parcel was late.", None)
    assert tri.order_id is None and tri.plan == [] and "order" in tri.clarification.lower()


def test_maya_claims_and_decision(server, ctx):
    receipts, passages = collect(server, ctx)
    facts = build_facts(receipts, passages)
    assert facts["late_days"] == 4 and len(facts["settled"]) == 1 and len(facts["pending"]) == 1
    assert facts.get("duplicate_settled") is None
    fp = FakeProvider()
    inv, _ = fp.investigator_claims(facts)
    pol, _ = fp.policy_claims(facts)
    texts = " ".join(c.text for c in inv + pol)
    assert "4 calendar day" in texts and "pending authorization, not a settled charge" in texts
    assert "policy v1" in texts and "v2" not in texts.split("policy v1")[0]
    assert all(c.source_ids for c in inv + pol)

    sk, _ = fp.skeptic(facts, inv + pol, ["late_delivery", "duplicate_charge", "refund_request"], None)
    assert sk.objections and sk.follow_up_reads == ["list_payments"]
    sk2, _ = fp.skeptic(facts, inv + pol, [], sk.objections)
    assert all(o.resolved for o in sk2.objections)

    view = {"facts": facts, "issues": ["late_delivery", "duplicate_charge", "refund_request"],
            "claims": [c.model_dump() for c in inv + pol], "objections": [o.model_dump() for o in sk2.objections],
            "case_text": MAYA["case_text"], "customer_name": "Maya Chen", "customer_id": CUST}
    dec, _ = fp.resolve(view)
    types = [a.type for a in dec.proposed_actions]
    assert types == ["issue_credit", "send_customer_message"] and "issue_refund" not in types
    credit = dec.proposed_actions[0]
    assert credit.payload == {"order_id": MAYA["order_id"], "amount_cents": 1000, "currency": "USD"}
    assert credit.expected_record_version == 1
    assert "pending authorization is not a settled charge" in dec.customer_draft.lower()
    assert "four days late" in dec.customer_draft and "has been issued" not in dec.customer_draft
    assert dec.route.value == "answer"


def test_unresolved_objection_escalates(server, ctx):
    receipts, passages = collect(server, ctx)
    facts = build_facts(receipts, passages)
    fp = FakeProvider()
    inv, _ = fp.investigator_claims(facts)
    ob = Objection(objection_id="obj_x", claim_id=inv[0].claim_id, text="Still unsure?", resolved=False)
    dec, _ = fp.resolve({"facts": facts, "issues": ["late_delivery"], "claims": [c.model_dump() for c in inv],
                         "objections": [ob.model_dump()], "case_text": "late", "customer_name": "Maya", "customer_id": CUST})
    assert dec.route.value == "escalate" and dec.unresolved_questions == ["Still unsure?"]


class StubClient:
    def __init__(self, text):
        self.text = text
        self.messages = SimpleNamespace(create=self._create)

    def _create(self, **kw):
        return SimpleNamespace(content=[SimpleNamespace(text=self.text)], usage=SimpleNamespace(input_tokens=100, output_tokens=50))


def test_anthropic_rejects_malformed_json():
    p = AnthropicProvider(client=StubClient("sorry I cannot"), model="m")
    with pytest.raises(ProviderError):
        p.triage("late", None)
    p2 = AnthropicProvider(client=StubClient('{"issues": ["nonsense"], "plan": []}'), model="m")
    with pytest.raises(ProviderError):
        p2.triage("late", None)


def test_anthropic_parses_valid_json_and_tracks_usage():
    p = AnthropicProvider(client=StubClient('noise {"issues": ["late_delivery"], "plan": ["get_order"], "order_id": "ord_1"} tail'),
                          model="m")
    out, usage = p.triage("late", "ord_1")
    assert out.issues[0].value == "late_delivery" and usage.input_tokens == 100 and usage.cost_usd > 0
