import json


from sqlalchemy import select

from casework.store import schema as s

from .conftest import count, decide, event_types, make_case, run_status


def start_maya(svc, engine):
    case_id = make_case(engine)
    run_id = svc.create_run(case_id)
    svc.drive(run_id)
    return case_id, run_id


def test_maya_reaches_approval_with_no_writes(svc, engine):
    case_id, run_id = start_maya(svc, engine)
    assert run_status(svc, run_id) == "awaiting_approval"
    # no operational write before approval
    assert count(engine, s.credits) == 0 and count(engine, s.messages) == 0 and count(engine, s.refunds) == 0
    st = svc.get_state(run_id)
    dec = st["decision"]
    assert dec["route"] == "answer" and dec["verified"] is True and dec["approval_required"] is True
    assert [a["type"] for a in dec["proposed_actions"]] == ["issue_credit", "send_customer_message"]
    assert dec["confidence_signal"] == "high"
    # skeptic challenged the double-charge claim and was satisfied
    assert st["objections"] and all(o["resolved"] for o in st["objections"])
    assert st["skeptic_plan"].startswith("run:")
    # policy v1 is cited as the supporting passage; v2 only as non-supporting context
    cited = {sid for f in dec["findings"] for sid in f["source_ids"] if sid.startswith("pol_")}
    assert "pol_ship_v1_p2" in cited and not any(c.startswith("pol_ship_v2") for c in cited)
    types = event_types(svc, run_id)
    for needed in ("run_started", "tool_requested", "tool_returned", "claim_added", "objection_added",
                   "decision_verified", "approval_requested"):
        assert needed in types
    seqs = [e["sequence"] for e in svc.events.list(run_id)]
    assert seqs == list(range(1, len(seqs) + 1))


def test_approve_credit_reject_message(svc, engine):
    case_id, run_id = start_maya(svc, engine)
    pend1 = svc.pending_action(run_id)
    assert pend1["action"]["type"] == "issue_credit" and pend1["position"] == 1 and pend1["total"] == 2
    decide(svc, run_id, "approve", "Reviewed policy and amount")
    # credit executed once; second action (message) is now pending with credit stated as issued
    assert count(engine, s.credits) == 1 and count(engine, s.messages) == 0
    assert run_status(svc, run_id) == "awaiting_approval"
    pend2 = svc.pending_action(run_id)["action"]
    assert pend2["type"] == "send_customer_message"
    text = pend2["payload"]["text"]
    assert "store credit has been issued" in text and "pending authorization is not a settled charge" in text.lower()
    decide(svc, run_id, "reject", "Will email manually")
    assert run_status(svc, run_id) == "completed"
    assert count(engine, s.credits) == 1 and count(engine, s.messages) == 0
    st = svc.get_state(run_id)
    assert [e["type"] for e in st["executed"]] == ["issue_credit"] and st["executed"][0]["ok"]
    assert [r["type"] for r in st["rejected"]] == ["send_customer_message"]
    done = [e for e in svc.events.list(run_id) if e["type"] == "action_executed"]
    assert len(done) == 1 and done[0]["payload"]["receipt_id"].startswith("rcpt_")
    final = [e for e in svc.events.list(run_id) if e["type"] == "run_completed"][0]["payload"]
    assert final["status"] == "completed" and final["rejected"] == [{"type": "send_customer_message"}]
    with engine.connect() as c:
        assert c.execute(select(s.cases.c.status).where(s.cases.c.case_id == case_id)).scalar_one() == "completed"


def test_approve_both_sends_message_stating_credit_issued(svc, engine):
    case_id, run_id = start_maya(svc, engine)
    decide(svc, run_id, "approve")
    decide(svc, run_id, "approve")
    assert run_status(svc, run_id) == "completed"
    with engine.connect() as c:
        msg = c.execute(select(s.messages)).one()
        credit = c.execute(select(s.credits)).one()
    assert credit.amount_cents == 1000 and credit.currency == "USD" and credit.order_id == "ord_maya_101"
    assert credit.credit_id in msg.text


def test_reject_credit_message_says_declined(svc, engine):
    case_id, run_id = start_maya(svc, engine)
    decide(svc, run_id, "reject", "Not warranted")
    assert count(engine, s.credits) == 0
    pend = svc.pending_action(run_id)["action"]
    assert "not issuing one" in pend["payload"]["text"] and "has been issued" not in pend["payload"]["text"]
    decide(svc, run_id, "approve")
    assert count(engine, s.credits) == 0 and count(engine, s.messages) == 1


def test_revise_message_requires_fresh_approval(svc, engine):
    case_id, run_id = start_maya(svc, engine)
    decide(svc, run_id, "approve")
    old = svc.pending_action(run_id)["action"]
    new_text = old["payload"]["text"] + " Reply any time."
    decide(svc, run_id, "revise", revised_payload={"text": new_text})
    new = svc.pending_action(run_id)["action"]
    assert new["action_id"] != old["action_id"] and new["payload_hash"] != old["payload_hash"]
    assert new["payload"]["text"] == new_text
    decide(svc, run_id, "approve")
    with engine.connect() as c:
        assert c.execute(select(s.messages.c.text)).scalar_one() == new_text


def test_revise_that_breaks_a_rule_keeps_original(svc, engine):
    case_id, run_id = start_maya(svc, engine)
    decide(svc, run_id, "approve")
    old = svc.pending_action(run_id)["action"]
    decide(svc, run_id, "revise", revised_payload={"text": old["payload"]["text"] + " We also refunded $79.99 (refund has been issued)."})
    assert svc.pending_action(run_id)["action"]["action_id"] == old["action_id"]
    assert "verification_failed" in event_types(svc, run_id)


def test_trace_replay_is_read_only(svc, engine):
    case_id, run_id = start_maya(svc, engine)
    decide(svc, run_id, "approve")
    decide(svc, run_id, "reject", "x")
    calls = len(svc.server.call_log)
    writes_before = (count(engine, s.credits), count(engine, s.messages), count(engine, s.action_events))
    rep = svc.replay(run_id)
    assert rep["status"] == "completed" and rep["events"] and rep["receipts"]
    assert len(svc.server.call_log) == calls
    assert (count(engine, s.credits), count(engine, s.messages), count(engine, s.action_events)) == writes_before


def test_single_agent_baseline_runs_same_case(make_service, engine):
    svc = make_service(variant="single")
    case_id = make_case(engine)
    run_id = svc.create_run(case_id)
    svc.drive(run_id)
    assert run_status(svc, run_id) == "awaiting_approval"
    st = svc.get_state(run_id)
    assert [a["type"] for a in st["decision"]["proposed_actions"]] == ["issue_credit", "send_customer_message"]
    assert "skeptic" not in {k for k in st["budget"]}
    assert count(engine, s.credits) == 0


def test_multi_no_skeptic_ablation_skips_with_reason(make_service, engine):
    svc = make_service(variant="multi_no_skeptic")
    run_id = svc.create_run(make_case(engine))
    svc.drive(run_id)
    st = svc.get_state(run_id)
    assert st["skeptic_plan"].startswith("skip:ablation") and not st["objections"]


def test_events_and_state_exports_never_contain_an_approval_token(svc, engine):
    case_id, run_id = start_maya(svc, engine)
    decide(svc, run_id, "approve")
    decide(svc, run_id, "reject", "x")
    blob = json.dumps(svc.events.list(run_id)) + json.dumps(svc.replay(run_id), default=str)
    assert "tok_" not in blob and "approval_token" not in blob.replace('"approval_token": "[redacted]"', "")
    write_req = [e for e in svc.events.list(run_id) if e["type"] == "tool_requested" and e["payload"]["tool"] == "issue_credit"][0]
    assert write_req["payload"]["args"]["approval_token"] == "[redacted]"
