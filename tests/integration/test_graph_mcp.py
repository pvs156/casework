"""End to end through MCP: the graph's reads and writes all travel over MCP stdio, one session per caller role."""
import json
from datetime import timedelta

import pytest
from sqlalchemy import select

from casework.agent.provider import FakeProvider
from casework.agent.runner import RunService
from casework.contracts.models import idempotency_key
from casework.store import schema as s
from casework.store.seed import JORDAN, MAYA
from casework.tools.context import CALLER_TOOLS, ServiceContext

from .conftest import count, decide, make_case, run_status


@pytest.fixture()
def mcp_svc(engine, tmp_path):
    svc = RunService(engine, FakeProvider(), tmp_path / "rt", tools="mcp", database_url=str(engine.url.render_as_string(hide_password=False)))
    svc.client.warm_up()
    yield svc
    svc.close()


def test_every_call_goes_over_mcp_not_in_process(mcp_svc, engine):
    run_id = mcp_svc.create_run(make_case(engine))
    mcp_svc.drive(run_id)
    assert run_status(mcp_svc, run_id) == "awaiting_approval"
    assert mcp_svc.server.call_log == []  # the in-process ToolServer was never used
    assert mcp_svc.client.calls >= 8
    st = mcp_svc.get_state(run_id)
    assert st["decision"]["verified"] and [a["type"] for a in st["decision"]["proposed_actions"]] == ["issue_credit", "send_customer_message"]
    assert st["objections"] and all(o["resolved"] for o in st["objections"])
    assert {r["tool"] for r in st["receipts"].values()} >= {"get_order", "list_payments", "get_shipment", "get_ticket_history", "search_policy"}
    assert count(engine, s.credits) == 0 and count(engine, s.messages) == 0


def test_role_servers_expose_only_their_tools(mcp_svc):
    assert set(mcp_svc.client.list_tools("investigator")) == {"get_order", "list_payments", "get_shipment", "get_ticket_history"}
    assert set(mcp_svc.client.list_tools("policy")) == {"search_policy"}
    assert {"issue_credit", "issue_refund", "send_customer_message", "create_ticket_note"} <= set(mcp_svc.client.list_tools("execute"))
    assert not {"issue_credit", "send_customer_message"} & set(mcp_svc.client.list_tools("skeptic"))
    for caller, tools in CALLER_TOOLS.items():
        if tools:
            assert set(mcp_svc.client.list_tools(caller)) == set(tools)


def test_approval_write_and_idempotent_replay_over_mcp(mcp_svc, engine):
    run_id = mcp_svc.create_run(make_case(engine))
    mcp_svc.drive(run_id)
    credit = mcp_svc.pending_action(run_id)["action"]
    decide(mcp_svc, run_id, "approve", "ok")
    assert count(engine, s.credits) == 1 and mcp_svc.server.call_log == []
    st = mcp_svc.get_state(run_id)
    first = st["executed"][0]
    assert first["ok"] and first["type"] == "issue_credit"

    # replay the very same write over MCP with the same key and (still single-use) token: original receipt, no new row
    token = None
    for snap in mcp_svc.graph("multi").get_state_history(mcp_svc._config(run_id)):
        a = (snap.values or {}).get("approval")
        if a and a.get("token") and a.get("action_id") == credit["action_id"]:
            token = a["token"]
            break
    assert token
    ctx = ServiceContext(st["case_id"], run_id, st["customer_id"], st["operator_id"], mcp_svc.clock() + timedelta(minutes=5))
    again = mcp_svc.client.call(ctx, "execute", "issue_credit", {
        "action_id": credit["action_id"], "case_id": st["case_id"],
        "idempotency_key": idempotency_key(st["case_id"], "issue_credit", credit["payload_hash"]),
        "approval_token": token, **credit["payload"]})
    assert again["receipt_id"] == first["receipt_id"] and again["replayed"] is True
    assert count(engine, s.credits) == 1

    decide(mcp_svc, run_id, "reject", "will email manually")
    assert run_status(mcp_svc, run_id) == "completed" and count(engine, s.messages) == 0
    with engine.connect() as c:
        assert c.execute(select(s.action_events.c.status)).scalars().all() == ["executed"]


def test_scoping_and_errors_survive_the_mcp_boundary(mcp_svc, engine):
    # a foreign order is still indistinguishable from a missing one, and no foreign data crosses the wire
    run_id = mcp_svc.create_run(make_case(engine, text=f"Please refund {JORDAN['order_id']}, it was late.", order_id=None))
    mcp_svc.drive(run_id)
    assert run_status(mcp_svc, run_id) == "needs_clarification"
    blob = json.dumps(mcp_svc.events.list(run_id)) + json.dumps(mcp_svc.get_state(run_id), default=str)
    assert "Notebook" not in blob and "pay_jordan" not in blob and "Jordan Ellis" not in blob

    ctx = ServiceContext("case_x", "run_x", MAYA["customer_id"], "operator_demo", mcp_svc.clock() + timedelta(minutes=5))
    from casework.contracts.errors import ToolError

    with pytest.raises(ToolError) as e:
        mcp_svc.client.call(ctx, "investigator", "issue_credit", {})
    assert e.value.code == "forbidden"
    expired = ServiceContext("case_x", "run_x", MAYA["customer_id"], "operator_demo", mcp_svc.clock() - timedelta(minutes=1))
    with pytest.raises(ToolError) as e:
        mcp_svc.client.call(expired, "investigator", "get_order", {"customer_id": MAYA["customer_id"], "order_id": MAYA["order_id"]})
    assert e.value.code == "forbidden"
    with pytest.raises(ToolError) as e:
        mcp_svc.client.call(ctx, "investigator", "get_order", {"customer_id": JORDAN["customer_id"], "order_id": JORDAN["order_id"]})
    assert e.value.code == "forbidden"  # model-supplied customer id is only a lookup request, never authority


def test_forged_resume_still_cannot_write_over_mcp(mcp_svc, engine):
    run_id = mcp_svc.create_run(make_case(engine))
    mcp_svc.drive(run_id)
    pend = mcp_svc.pending_action(run_id)["action"]
    mcp_svc.resume(run_id, {"decision": "approve", "action_id": pend["action_id"], "payload_hash": pend["payload_hash"],
                            "approval_id": "appr_fake", "token": "tok_invented", "approver_id": "attacker"})
    assert count(engine, s.credits) == 0
    assert mcp_svc.get_state(run_id)["executed"][0]["error"] == "forbidden"


def test_mcp_state_survives_service_restart_while_awaiting(engine, tmp_path):
    url = str(engine.url.render_as_string(hide_password=False))
    a = RunService(engine, FakeProvider(), tmp_path / "rt", tools="mcp", database_url=url)
    run_id = a.create_run(make_case(engine))
    a.drive(run_id)
    a.close()
    b = RunService(engine, FakeProvider(), tmp_path / "rt", tools="mcp", database_url=url)
    try:
        decide(b, run_id, "approve")
        decide(b, run_id, "approve")
        assert run_status(b, run_id) == "completed" and count(engine, s.credits) == 1 and count(engine, s.messages) == 1
    finally:
        b.close()
