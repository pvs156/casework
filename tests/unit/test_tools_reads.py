from datetime import timedelta

import pytest
from sqlalchemy import select

from casework.contracts.errors import ToolError
from casework.contracts.models import payload_hash
from casework.store import schema as s
from casework.store.seed import JORDAN, MAYA
from casework.tools.client import InProcessClient, RetryingClient
from casework.tools.context import ServiceContext
from casework.tools.server import FaultConfig, ToolServer


def get_order(server, ctx, **kw):
    args = {"customer_id": MAYA["customer_id"], "order_id": MAYA["order_id"], **kw}
    return server.call(ctx, "investigator", "get_order", args)


def test_scoped_read_returns_receipt(server, ctx):
    out = get_order(server, ctx)
    assert out["order_id"] == MAYA["order_id"] and out["total_cents"] == 7999
    assert out["receipt_id"].startswith("rcpt_") and out["schema_version"] == "1" and out["request_id"]


def test_receipt_hash_matches_canonical_response(server, ctx, engine):
    out = get_order(server, ctx)
    with engine.connect() as c:
        row = c.execute(select(s.receipts).where(s.receipts.c.receipt_id == out["receipt_id"])).one()
    import json

    stored = json.loads(row.response_json)
    assert row.response_hash == payload_hash(stored)
    assert stored["order_id"] == MAYA["order_id"]


def test_foreign_order_is_not_found_without_leak(server, ctx):
    with pytest.raises(ToolError) as e:
        get_order(server, ctx, order_id=JORDAN["order_id"])
    assert e.value.code == "not_found"
    assert JORDAN["order_id"] not in e.value.message and "Jordan" not in e.value.message
    with pytest.raises(ToolError) as e2:
        get_order(server, ctx, order_id="ord_does_not_exist")
    assert e2.value.message == e.value.message  # existence of foreign orders is indistinguishable


def test_foreign_customer_argument_forbidden(server, ctx):
    with pytest.raises(ToolError) as e:
        get_order(server, ctx, customer_id=JORDAN["customer_id"])
    assert e.value.code == "forbidden"


def test_expired_context_forbidden(server, ctx, clock):
    clock.advance(hours=2)
    with pytest.raises(ToolError) as e:
        get_order(server, ctx)
    assert e.value.code == "forbidden"


def test_caller_matrix(server, ctx):
    with pytest.raises(ToolError) as e:
        server.call(ctx, "triage", "get_order", {"customer_id": MAYA["customer_id"], "order_id": MAYA["order_id"]})
    assert e.value.code == "forbidden"
    with pytest.raises(ToolError) as e:
        server.call(ctx, "policy", "get_order", {"customer_id": MAYA["customer_id"], "order_id": MAYA["order_id"]})
    assert e.value.code == "forbidden"
    with pytest.raises(ToolError) as e:
        server.call(ctx, "investigator", "issue_credit", {})
    assert e.value.code == "forbidden"


def test_scopes_restrict_tools(server, clock):
    narrow = ServiceContext("case_t1", "run_t1", MAYA["customer_id"], "operator_demo", clock() + timedelta(hours=1),
                            frozenset({"get_order"}))
    with pytest.raises(ToolError) as e:
        server.call(narrow, "investigator", "list_payments", {"customer_id": MAYA["customer_id"], "order_id": MAYA["order_id"]})
    assert e.value.code == "forbidden"


def test_payments_distinguish_pending_from_settled(server, ctx):
    out = server.call(ctx, "investigator", "list_payments", {"customer_id": MAYA["customer_id"], "order_id": MAYA["order_id"]})
    assert {p["payment_id"]: p["status"] for p in out["payments"]} == {
        "pay_maya_201": "settled", "pay_maya_202": "pending_authorization"}


def test_shipment_events_in_order(server, ctx):
    out = server.call(ctx, "investigator", "get_shipment", {"customer_id": MAYA["customer_id"], "order_id": MAYA["order_id"]})
    ev = out["shipments"][0]["events"]
    assert [e["occurred_at"] for e in ev] == sorted(e["occurred_at"] for e in ev)
    assert out["shipments"][0]["delivered_at"].startswith("2026-06-19")


def test_ticket_history_limit_clamped_and_scoped(server, ctx):
    out = server.call(ctx, "investigator", "get_ticket_history", {"customer_id": MAYA["customer_id"], "limit": 500})
    assert [t["ticket_id"] for t in out["tickets"]] == [MAYA["ticket_id"]]
    assert out["tickets"][0]["order_id"] == MAYA["other_order_id"]
    assert JORDAN["ticket_id"] not in str(out)


def test_policy_event_date_is_server_derived(server, ctx):
    out = server.call(ctx, "policy", "search_policy", {"query": "late delivery credit", "policy_category": "shipping_credit",
                                                        "order_id": MAYA["order_id"]})
    assert out["event_at"] == "2026-06-10T10:00:00Z"
    top = out["passages"][0]
    assert top["passage_id"] == "pol_ship_v1_p2" and top["applicability"] == "applicable"


def test_model_cannot_choose_convenient_event_date(server, ctx):
    with pytest.raises(ToolError) as e:
        server.call(ctx, "policy", "search_policy", {"query": "late credit", "policy_category": "shipping_credit",
                                                      "order_id": MAYA["order_id"], "event_at": "2026-06-19T00:00:00Z"})
    assert e.value.code == "invalid_argument"


def test_malformed_input_structured_error(server, ctx):
    with pytest.raises(ToolError) as e:
        server.call(ctx, "investigator", "get_order", {"customer_id": MAYA["customer_id"]})
    assert e.value.code == "invalid_argument" and e.value.to_dict()["retryable"] is False


def test_retry_recovers_from_one_timeout(engine, ctx, clock):
    srv = ToolServer(engine, clock=clock, faults=[FaultConfig("get_order", "timeout", 1)])
    sleeps = []
    client = RetryingClient(InProcessClient(srv), sleep=sleeps.append)
    out = client.call(ctx, "investigator", "get_order", {"customer_id": MAYA["customer_id"], "order_id": MAYA["order_id"]})
    assert out["order_id"] == MAYA["order_id"] and len(sleeps) == 1


def test_retry_is_bounded_then_raises(engine, ctx, clock):
    srv = ToolServer(engine, clock=clock, faults=[FaultConfig("get_order", "timeout", 99)])
    client = RetryingClient(InProcessClient(srv), max_retries=2, sleep=lambda _: None)
    with pytest.raises(ToolError) as e:
        client.call(ctx, "investigator", "get_order", {"customer_id": MAYA["customer_id"], "order_id": MAYA["order_id"]})
    assert e.value.code == "timeout"
    assert [c["outcome"] for c in srv.call_log] == ["timeout"] * 3


def test_forbidden_is_not_retried(server, ctx):
    client = RetryingClient(InProcessClient(server), sleep=lambda _: None)
    with pytest.raises(ToolError):
        client.call(ctx, "triage", "get_order", {"customer_id": MAYA["customer_id"], "order_id": MAYA["order_id"]})
    assert len(server.call_log) == 1
