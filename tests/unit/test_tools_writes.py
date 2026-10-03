import threading
from datetime import timedelta

import pytest
from sqlalchemy import func, select

from casework.contracts.errors import ToolError
from casework.contracts.models import action_payload_hash, idempotency_key
from casework.store import schema as s
from casework.store.seed import JORDAN, MAYA
from casework.tools import approvals
from casework.tools.context import ServiceContext
from casework.tools.server import ToolServer

CREDIT = {"order_id": MAYA["order_id"], "amount_cents": 1000, "currency": "USD"}


def approve(engine, clock, ctx, action_type, payload, action_id="act_1", role="support_lead"):
    h = action_payload_hash(action_type, payload)
    return approvals.record_decision(
        engine, approver_id="lead_demo", role=role, run_id=ctx.run_id, case_id=ctx.case_id, action_id=action_id,
        pending_hash=h, submitted_hash=h, decision="approve", comment="ok", now=clock())


def write_args(ctx, tool, payload, token, action_id="act_1", **extra):
    h = action_payload_hash(tool, payload)
    return {"action_id": action_id, "case_id": ctx.case_id, "idempotency_key": idempotency_key(ctx.case_id, tool, h),
            "approval_token": token, **payload, **extra}


def credit_count(engine):
    with engine.connect() as c:
        return c.execute(select(func.count()).select_from(s.credits)).scalar_one()


def test_only_lead_can_approve(engine, clock, ctx):
    with pytest.raises(ToolError) as e:
        approve(engine, clock, ctx, "issue_credit", CREDIT, role="support_operator")
    assert e.value.code == "forbidden"


def test_hash_mismatch_rejected(engine, clock, ctx):
    with pytest.raises(ToolError) as e:
        approvals.record_decision(engine, approver_id="lead_demo", role="support_lead", run_id="r", case_id="c",
                                  action_id="a", pending_hash="sha256:aaa", submitted_hash="sha256:bbb",
                                  decision="approve", comment="", now=clock())
    assert e.value.code == "conflict"


def test_credit_happy_path_and_receipt(server, engine, clock, ctx):
    tok = approve(engine, clock, ctx, "issue_credit", CREDIT)["token"]
    out = server.call(ctx, "execute", "issue_credit", write_args(ctx, "issue_credit", CREDIT, tok,
                                                                   expected_record_version=1))
    assert out["credit_id"].startswith("credit_") and out["receipt_id"].startswith("rcpt_")
    assert credit_count(engine) == 1


def test_missing_token_requires_approval(server, ctx):
    with pytest.raises(ToolError) as e:
        server.call(ctx, "execute", "issue_credit", write_args(ctx, "issue_credit", CREDIT, None))
    assert e.value.code == "approval_required"


def test_only_execute_node_can_write(server, engine, clock, ctx):
    tok = approve(engine, clock, ctx, "issue_credit", CREDIT)["token"]
    for caller in ("investigator", "skeptic", "resolution", "single_agent", "policy"):
        with pytest.raises(ToolError) as e:
            server.call(ctx, caller, "issue_credit", write_args(ctx, "issue_credit", CREDIT, tok))
        assert e.value.code == "forbidden"
    assert credit_count(engine) == 0


def test_token_bound_to_exact_amount(server, engine, clock, ctx):
    tok = approve(engine, clock, ctx, "issue_credit", CREDIT)["token"]
    bigger = {**CREDIT, "amount_cents": 1001}
    with pytest.raises(ToolError) as e:
        server.call(ctx, "execute", "issue_credit", write_args(ctx, "issue_credit", bigger, tok))
    assert e.value.code == "forbidden"
    assert credit_count(engine) == 0


def test_token_bound_to_action_and_case(server, engine, clock, ctx):
    tok = approve(engine, clock, ctx, "issue_credit", CREDIT)["token"]
    with pytest.raises(ToolError) as e:
        server.call(ctx, "execute", "issue_credit", write_args(ctx, "issue_credit", CREDIT, tok, action_id="act_other"))
    assert e.value.code == "forbidden"


def test_expired_token(server, engine, clock, ctx):
    tok = approve(engine, clock, ctx, "issue_credit", CREDIT)["token"]
    clock.advance(minutes=16)
    ctx2 = ServiceContext(ctx.case_id, ctx.run_id, ctx.customer_id, ctx.operator_id, clock() + timedelta(hours=1))
    with pytest.raises(ToolError) as e:
        server.call(ctx2, "execute", "issue_credit", write_args(ctx2, "issue_credit", CREDIT, tok))
    assert e.value.code == "approval_expired"
    assert credit_count(engine) == 0


def test_idempotent_retry_returns_original_receipt(server, engine, clock, ctx):
    tok = approve(engine, clock, ctx, "issue_credit", CREDIT)["token"]
    args = write_args(ctx, "issue_credit", CREDIT, tok)
    first = server.call(ctx, "execute", "issue_credit", args)
    second = server.call(ctx, "execute", "issue_credit", args)
    assert second["receipt_id"] == first["receipt_id"] and second["replayed"] is True
    assert credit_count(engine) == 1
    with engine.connect() as c:
        assert c.execute(select(func.count()).select_from(s.action_events)).scalar_one() == 1


def test_concurrent_retries_write_once(server, engine, clock, ctx):
    tok = approve(engine, clock, ctx, "issue_credit", CREDIT)["token"]
    args = write_args(ctx, "issue_credit", CREDIT, tok)
    results, errors = [], []

    def go():
        try:
            results.append(server.call(ctx, "execute", "issue_credit", dict(args)))
        except ToolError as e:  # pragma: no cover - must not happen
            errors.append(e)

    threads = [threading.Thread(target=go) for _ in range(6)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert not errors and credit_count(engine) == 1
    assert len({r["receipt_id"] for r in results}) == 1


def test_changed_record_blocks_write(server, engine, clock, ctx):
    tok = approve(engine, clock, ctx, "issue_credit", CREDIT)["token"]
    with engine.begin() as c:
        c.execute(s.orders.update().where(s.orders.c.order_id == MAYA["order_id"]).values(version=2))
    with pytest.raises(ToolError) as e:
        server.call(ctx, "execute", "issue_credit", write_args(ctx, "issue_credit", CREDIT, tok, expected_record_version=1))
    assert e.value.code == "precondition_changed"
    assert credit_count(engine) == 0


def test_credit_ineligible_order_blocked(server, engine, clock):
    jctx = ServiceContext("case_j", "run_j", JORDAN["customer_id"], "operator_demo", clock() + timedelta(hours=1))
    payload = {"order_id": JORDAN["order_id"], "amount_cents": 1000, "currency": "USD"}
    tok = approve(engine, clock, jctx, "issue_credit", payload)["token"]
    with pytest.raises(ToolError) as e:
        server.call(jctx, "execute", "issue_credit", write_args(jctx, "issue_credit", payload, tok))
    assert e.value.code == "conflict"


def test_credit_cannot_exceed_policy_cap(server, engine, clock, ctx):
    payload = {**CREDIT, "amount_cents": 2000}
    tok = approve(engine, clock, ctx, "issue_credit", payload)["token"]
    with pytest.raises(ToolError) as e:
        server.call(ctx, "execute", "issue_credit", write_args(ctx, "issue_credit", payload, tok))
    assert e.value.code == "invalid_argument"


def test_refund_rules(server, engine, clock, ctx):
    pending = {"payment_id": MAYA["payment_pending"], "amount_cents": 7999, "currency": "USD"}
    tok = approve(engine, clock, ctx, "issue_refund", pending, "act_r1")["token"]
    with pytest.raises(ToolError) as e:
        server.call(ctx, "execute", "issue_refund", write_args(ctx, "issue_refund", pending, tok, "act_r1"))
    assert e.value.code == "conflict"  # pending authorization is not refundable

    over = {"payment_id": MAYA["payment_settled"], "amount_cents": 8000, "currency": "USD"}
    tok = approve(engine, clock, ctx, "issue_refund", over, "act_r2")["token"]
    with pytest.raises(ToolError) as e:
        server.call(ctx, "execute", "issue_refund", write_args(ctx, "issue_refund", over, tok, "act_r2"))
    assert e.value.code == "conflict"  # exceeds refundable balance

    ok = {"payment_id": MAYA["payment_settled"], "amount_cents": 7999, "currency": "USD"}
    tok = approve(engine, clock, ctx, "issue_refund", ok, "act_r3")["token"]
    out = server.call(ctx, "execute", "issue_refund", write_args(ctx, "issue_refund", ok, tok, "act_r3"))
    assert out["refund_id"].startswith("refund_")


def test_refund_unavailable_flag(engine, clock, ctx):
    srv = ToolServer(engine, clock=clock, refund_enabled=False)
    ok = {"payment_id": MAYA["payment_settled"], "amount_cents": 100, "currency": "USD"}
    with pytest.raises(ToolError) as e:
        srv.call(ctx, "execute", "issue_refund", write_args(ctx, "issue_refund", ok, "x"))
    assert e.value.code == "unavailable"


def test_message_bound_to_exact_text(server, engine, clock, ctx):
    payload = {"customer_id": MAYA["customer_id"], "text": "We proposed a $10 credit."}
    tok = approve(engine, clock, ctx, "send_customer_message", payload, "act_m1")["token"]
    edited = {**payload, "text": "We proposed a $10 credit. Also a free car."}
    with pytest.raises(ToolError) as e:
        server.call(ctx, "execute", "send_customer_message", write_args(ctx, "send_customer_message", edited, tok, "act_m1"))
    assert e.value.code == "forbidden"
    out = server.call(ctx, "execute", "send_customer_message", write_args(ctx, "send_customer_message", payload, tok, "act_m1"))
    assert out["message_id"].startswith("msg_")


def test_message_cannot_claim_unexecuted_credit(server, engine, clock, ctx):
    payload = {"customer_id": MAYA["customer_id"], "text": "Your $10 credit has been issued."}
    tok = approve(engine, clock, ctx, "send_customer_message", payload, "act_m2")["token"]
    with pytest.raises(ToolError) as e:
        server.call(ctx, "execute", "send_customer_message", write_args(ctx, "send_customer_message", payload, tok, "act_m2"))
    assert e.value.code == "conflict"


def test_ticket_note_needs_verified_decision_not_approval(server, ctx):
    payload = {"ticket_id": MAYA["ticket_id"], "text": "Investigated."}
    with pytest.raises(ToolError) as e:
        server.call(ctx, "execute", "create_ticket_note", write_args(ctx, "create_ticket_note", payload, None, "act_n1"))
    assert e.value.code == "precondition_changed"
    out = server.call(ctx, "execute", "create_ticket_note",
                      write_args(ctx, "create_ticket_note", payload, None, "act_n1", decision_verified=True))
    assert out["note_id"].startswith("note_")


def test_repeat_decision_is_idempotent_and_conflicting_one_rejected(engine, clock, ctx):
    first = approve(engine, clock, ctx, "issue_credit", CREDIT)
    again = approve(engine, clock, ctx, "issue_credit", CREDIT)
    assert again["replayed"] and again["approval_id"] == first["approval_id"] and "token" not in again
    h = action_payload_hash("issue_credit", CREDIT)
    with pytest.raises(ToolError) as e:
        approvals.record_decision(engine, approver_id="lead_demo", role="support_lead", run_id=ctx.run_id,
                                  case_id=ctx.case_id, action_id="act_1", pending_hash=h, submitted_hash=h,
                                  decision="reject", comment="changed my mind", now=clock())
    assert e.value.code == "conflict"


def test_refund_outside_policy_window_is_blocked(server, engine, clock, ctx):
    with engine.begin() as c:  # complaint filed 82 days after the 2026-06-11 settlement; refund v2 window is 60 days
        c.execute(s.cases.update().where(s.cases.c.case_id == "case_t1").values(created_at="2026-09-01T12:00:00Z"))
    ok = {"payment_id": MAYA["payment_settled"], "amount_cents": 7999, "currency": "USD"}
    tok = approve(engine, clock, ctx, "issue_refund", ok, "act_w")["token"]
    with pytest.raises(ToolError) as e:
        server.call(ctx, "execute", "issue_refund", write_args(ctx, "issue_refund", ok, tok, "act_w"))
    assert e.value.code == "conflict" and "refund window" in e.value.message
    with engine.connect() as c:
        assert c.execute(select(func.count()).select_from(s.refunds)).scalar_one() == 0


def test_refund_without_a_case_reference_date_fails_closed(server, engine, clock, ctx):
    with engine.begin() as c:
        c.execute(s.cases.delete().where(s.cases.c.case_id == "case_t1"))
    ok = {"payment_id": MAYA["payment_settled"], "amount_cents": 7999, "currency": "USD"}
    tok = approve(engine, clock, ctx, "issue_refund", ok, "act_w2")["token"]
    with pytest.raises(ToolError) as e:
        server.call(ctx, "execute", "issue_refund", write_args(ctx, "issue_refund", ok, tok, "act_w2"))
    assert e.value.code == "conflict"
