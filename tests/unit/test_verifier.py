from datetime import datetime, timezone

from casework.agent.verifier import verify, verify_action_approval
from casework.contracts.models import Finding, ProposedAction
from casework.store.seed import MAYA

from .helpers import CUST, clone, maya_decision


def codes(res):
    return {f.code for f in res.failures}


def test_correct_maya_decision_passes(server, ctx):
    dec, receipts = maya_decision(server, ctx)
    res = verify(dec, receipts, CUST)
    assert res.ok, res.failures


def test_foreign_order_id_fails_rule_1(server, ctx):
    dec, receipts = maya_decision(server, ctx)
    d = clone(dec)
    d.findings.append(Finding(claim_id="x", text="Order ord_jordan_201 also arrived late.", source_ids=[d.findings[0].source_ids[0]]))
    assert "unknown_record_id" in codes(verify(d, receipts, CUST))


def test_wrong_customer_message_fails(server, ctx):
    dec, receipts = maya_decision(server, ctx)
    d = clone(dec)
    d.proposed_actions[-1].payload["customer_id"] = "cus_jordan_002"
    assert "wrong_customer" in codes(verify(d, receipts, CUST))


def test_credit_amount_over_cap_fails_rule_2(server, ctx):
    dec, receipts = maya_decision(server, ctx)
    d = clone(dec)
    d.proposed_actions[0].payload["amount_cents"] = 1100
    assert "amount_mismatch" in codes(verify(d, receipts, CUST))


def test_currency_mismatch_fails(server, ctx):
    dec, receipts = maya_decision(server, ctx)
    d = clone(dec)
    d.proposed_actions[0].payload["currency"] = "EUR"
    assert "currency_mismatch" in codes(verify(d, receipts, CUST))


def test_unknown_amount_in_draft_fails(server, ctx):
    dec, receipts = maya_decision(server, ctx)
    d = clone(dec)
    d.customer_draft += " We will also send you $250.00."
    assert "unknown_amount" in codes(verify(d, receipts, CUST))


def test_expired_policy_citation_fails_rule_3(server, ctx):
    dec, receipts = maya_decision(server, ctx)
    d = clone(dec)
    d.findings.append(Finding(claim_id="y", text="Policy v2 allows this.", source_ids=["pol_ship_v2_p2"]))
    assert "inapplicable_policy_cited" in codes(verify(d, receipts, CUST))


def test_credit_without_policy_citation_fails(server, ctx):
    dec, receipts = maya_decision(server, ctx)
    d = clone(dec)
    d.findings = [f for f in d.findings if not any(s.startswith("pol_ship") for s in f.source_ids)]
    assert "credit_without_policy_citation" in codes(verify(d, receipts, CUST))


def test_finding_without_source_fails_rule_4(server, ctx):
    dec, receipts = maya_decision(server, ctx)
    d = clone(dec)
    d.findings[0].source_ids = []
    assert "missing_source" in codes(verify(d, receipts, CUST))
    d2 = clone(dec)
    d2.findings[0].source_ids = ["rcpt_made_up"]
    assert "unknown_source" in codes(verify(d2, receipts, CUST))


def test_disallowed_action_fails_rule_5(server, ctx):
    dec, receipts = maya_decision(server, ctx)
    d = clone(dec)
    d.proposed_actions.append(ProposedAction(type="delete_account", payload={}))
    assert "action_not_allowed" in codes(verify(d, receipts, CUST))


def test_refund_of_pending_authorization_fails(server, ctx):
    dec, receipts = maya_decision(server, ctx)
    d = clone(dec)
    d.proposed_actions.insert(1, ProposedAction(
        type="issue_refund", payload={"payment_id": MAYA["payment_pending"], "amount_cents": 7999, "currency": "USD"},
        expected_record_version=1).finalize("act_r"))
    assert "refund_not_settled" in codes(verify(d, receipts, CUST))


def test_refund_of_non_duplicate_settled_payment_fails(server, ctx):
    dec, receipts = maya_decision(server, ctx)
    d = clone(dec)
    d.proposed_actions.insert(1, ProposedAction(
        type="issue_refund", payload={"payment_id": MAYA["payment_settled"], "amount_cents": 7999, "currency": "USD"},
        expected_record_version=1).finalize("act_r"))
    assert "refund_not_duplicate" in codes(verify(d, receipts, CUST))


def test_pending_described_as_second_charge_fails(server, ctx):
    dec, receipts = maya_decision(server, ctx)
    d = clone(dec)
    d.findings.append(Finding(claim_id="z", text="Payment pay_maya_202 is a second settled charge.",
                              source_ids=[d.findings[1].source_ids[0]]))
    assert "pending_as_charge" in codes(verify(d, receipts, CUST)) or "payment_status_misstated" in codes(verify(d, receipts, CUST))


def test_sensitive_action_flag_and_hash_rule_6(server, ctx):
    dec, receipts = maya_decision(server, ctx)
    d = clone(dec)
    d.proposed_actions[0].approval_required = False
    d.proposed_actions[0].payload_hash = "sha256:forged"
    c = codes(verify(d, receipts, CUST))
    assert {"approval_flag_missing", "payload_hash_mismatch"} <= c
    d2 = clone(dec)
    d2.approval_required = False
    assert "decision_approval_flag_missing" in codes(verify(d2, receipts, CUST))


def test_completion_claim_without_receipt_fails_rule_7(server, ctx):
    dec, receipts = maya_decision(server, ctx)
    d = clone(dec)
    d.customer_draft += " Your $10.00 store credit has been issued."
    assert "completion_claim_without_receipt" in codes(verify(d, receipts, CUST))
    assert "completion_claim_without_receipt" not in codes(verify(d, receipts, CUST, executed_types={"issue_credit"}))


def test_actions_only_on_answer_route(server, ctx):
    dec, receipts = maya_decision(server, ctx)
    d = clone(dec)
    d.route = "escalate"
    assert "action_on_non_answer" in codes(verify(d, receipts, CUST))


def test_execution_time_approval_gate():
    now = datetime(2026, 10, 2, 12, 0, tzinfo=timezone.utc)
    action = {"approval_required": True, "payload_hash": "sha256:a"}
    ok = {"decision": "approve", "payload_hash": "sha256:a", "expires_at": "2026-10-02T12:10:00Z"}
    assert verify_action_approval(action, ok, now) is None
    assert verify_action_approval(action, None, now).code == "approval_missing"
    assert verify_action_approval(action, {**ok, "payload_hash": "sha256:b"}, now).code == "approval_hash_mismatch"
    assert verify_action_approval(action, {**ok, "expires_at": "2026-10-02T11:00:00Z"}, now).code == "approval_expired"
    assert verify_action_approval(action, {**ok, "decision": "reject"}, now).code == "approval_missing"
    assert verify_action_approval({"approval_required": False}, None, now) is None


AS_OF = "2026-06-20T12:00:00Z"


def test_old_pending_authorization_must_escalate_not_answer(server, ctx):
    dec, receipts = maya_decision(server, ctx)
    for r in receipts.values():  # age the hold: created 10 days before the complaint, policy limit is 7 days
        if r["tool"] == "list_payments":
            for p in r["response"]["payments"]:
                if p["status"] == "pending_authorization":
                    p["created_at"] = "2026-06-10T10:01:00Z"
    assert verify(dec, receipts, CUST, None, None).ok  # without a reference date the age is unknowable
    res = verify(dec, receipts, CUST, None, AS_OF)
    assert "stale_hold_not_escalated" in codes(res)
    d = clone(dec)
    d.route, d.proposed_actions, d.approval_required = "escalate", [], False
    assert "stale_hold_not_escalated" not in codes(verify(d, receipts, CUST, None, AS_OF))


def test_fresh_hold_is_fine_and_refund_window_enforced(server, ctx):
    dec, receipts = maya_decision(server, ctx)
    assert verify(dec, receipts, CUST, None, AS_OF).ok  # Maya's hold is 2 days old
    d = clone(dec)
    d.proposed_actions.insert(1, ProposedAction(
        type="issue_refund", payload={"payment_id": MAYA["payment_settled"], "amount_cents": 7999, "currency": "USD"},
        expected_record_version=1).finalize("act_r"))
    assert "refund_not_duplicate" in codes(verify(d, receipts, CUST, None, AS_OF))
