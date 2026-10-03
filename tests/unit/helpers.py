from casework.agent.facts import build_facts
from casework.agent.provider import FakeProvider
from casework.contracts.models import Decision
from casework.store.seed import MAYA

CUST = MAYA["customer_id"]


def collect(server, ctx, order_id=None):
    receipts, passages = {}, {}

    def rec(caller, tool, args):
        out = server.call(ctx, caller, tool, args)
        receipts[out["receipt_id"]] = {"tool": tool, "request": args, "response": out}
        return out

    oid = order_id or MAYA["order_id"]
    for tool in ("get_order", "list_payments", "get_shipment"):
        rec("investigator", tool, {"customer_id": CUST, "order_id": oid})
    rec("investigator", "get_ticket_history", {"customer_id": CUST, "limit": 20})
    out = rec("policy", "search_policy", {"query": "late delivery credit", "policy_category": "shipping_credit", "order_id": oid})
    passages.update({p["passage_id"]: p for p in out["passages"]})
    out = rec("policy", "search_policy", {"query": "pending authorization", "policy_category": "authorization_hold",
                                         "payment_id": MAYA["payment_pending"]})
    passages.update({p["passage_id"]: p for p in out["passages"]})
    return receipts, passages


def maya_decision(server, ctx):
    receipts, passages = collect(server, ctx)
    facts = build_facts(receipts, passages)
    fp = FakeProvider()
    inv, _ = fp.investigator_claims(facts)
    pol, _ = fp.policy_claims(facts)
    issues = ["late_delivery", "duplicate_charge", "refund_request"]
    sk, _ = fp.skeptic(facts, inv + pol, issues, None)
    sk2, _ = fp.skeptic(facts, inv + pol, issues, sk.objections)
    dec, _ = fp.resolve({"facts": facts, "issues": issues, "claims": [c.model_dump() for c in inv + pol],
                         "objections": [o.model_dump() for o in sk2.objections], "case_text": MAYA["case_text"],
                         "customer_name": "Maya Chen", "customer_id": CUST})
    dec.approval_required = True
    dec.proposed_actions = [a.finalize(f"act_{i}") for i, a in enumerate(dec.proposed_actions)]
    return dec, receipts


def clone(dec: Decision) -> Decision:
    return Decision.model_validate(dec.model_dump())
