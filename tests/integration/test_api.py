import json

import pytest
from fastapi.testclient import TestClient

from casework.agent.provider import FakeProvider
from casework.agent.runner import RunService
from casework.api.app import create_app
from casework.config import Settings
from casework.store import schema as s
from casework.store.db import make_engine
from casework.store.seed import JORDAN, MAYA, seed_demo

from .conftest import count


@pytest.fixture()
def api(tmp_path):
    engine = make_engine(f"sqlite:///{(tmp_path / 'demo.db').as_posix()}")
    creds = tmp_path / "creds.json"
    seed_demo(engine, credentials_file=creds)
    settings = Settings(database_url=str(engine.url), runtime_dir=tmp_path / "runtime", credentials_file=creds)
    svc = RunService(engine, FakeProvider(), tmp_path / "runtime", sleep=lambda _: None)
    app = create_app(settings, svc)
    client = TestClient(app)
    yield client, app, engine
    app.state.bg.wait_idle()
    svc.close()


def login(client, role):
    r = client.post("/api/demo/login", json={"role": role})
    assert r.status_code == 200
    return {"Authorization": f"Bearer {r.json()['token']}"}


def wait(app):
    app.state.bg.wait_idle()


def run_maya(client, app, h):
    r = client.post("/api/cases/case_maya_001/runs", headers=h)
    assert r.status_code == 202
    run_id = r.json()["run_id"]
    wait(app)
    return run_id


def test_health_open_and_everything_else_requires_auth(api):
    client, *_ = api
    assert client.get("/api/health").json()["status"] == "ok"
    assert client.get("/api/cases").status_code == 401
    assert client.get("/api/cases", headers={"Authorization": "Bearer nope"}).status_code == 401


def test_inbox_lists_seeded_cases(api):
    client, *_ = api
    h = login(client, "support_operator")
    cases = client.get("/api/cases", headers=h).json()["cases"]
    assert {c["case_id"] for c in cases} == {"case_maya_001", "case_jordan_001"}
    assert next(c for c in cases if c["case_id"] == "case_maya_001")["customer_name"] == "Maya Chen"


def test_create_case_validates_order_ownership_without_leak(api):
    client, *_ = api
    h = login(client, "support_operator")
    bad = client.post("/api/cases", headers=h, json={"customer_id": MAYA["customer_id"], "order_id": JORDAN["order_id"],
                                                     "case_text": "Where is my parcel?"})
    missing = client.post("/api/cases", headers=h, json={"customer_id": MAYA["customer_id"], "order_id": "ord_nope",
                                                         "case_text": "Where is my parcel?"})
    assert bad.status_code == 400 and bad.json()["message"] == missing.json()["message"]
    assert JORDAN["order_id"] not in bad.text
    ok = client.post("/api/cases", headers={**h, "Idempotency-Key": "k1"},
                     json={"customer_id": MAYA["customer_id"], "case_text": "Where is my parcel?"})
    again = client.post("/api/cases", headers={**h, "Idempotency-Key": "k1"},
                        json={"customer_id": MAYA["customer_id"], "case_text": "Where is my parcel?"})
    assert ok.status_code == 201 and again.json()["case_id"] == ok.json()["case_id"]


def test_full_maya_flow_over_http(api):
    client, app, engine = api
    op, lead = login(client, "support_operator"), login(client, "support_lead")
    run_id = run_maya(client, app, op)
    base = f"/api/cases/case_maya_001/runs/{run_id}"
    run = client.get(base, headers=op).json()
    assert run["status"] == "awaiting_approval" and run["pending"]["action"]["type"] == "issue_credit"
    assert run["decision"]["verified"] is True and run["passages"]["pol_ship_v1_p2"]["applicability"] == "applicable"
    assert run["budget"]["tool_calls"] >= 6 and run["plan"][0]["why"]
    # a second run while one is active is refused
    assert client.post("/api/cases/case_maya_001/runs", headers=op).status_code == 409

    act = run["pending"]["action"]
    body = {"action_id": act["action_id"], "decision": "approve", "payload_hash": act["payload_hash"], "comment": "ok"}
    assert client.post(f"{base}/approvals", headers=op, json=body).status_code == 403  # operators cannot approve
    assert client.post(f"{base}/approvals", headers=lead, json={**body, "payload_hash": "sha256:forged"}).status_code == 409
    assert count(engine, s.credits) == 0

    first = client.post(f"{base}/approvals", headers=lead, json=body)
    assert first.status_code == 202
    wait(app)
    replay = client.post(f"{base}/approvals", headers=lead, json=body)  # refresh / double click
    assert replay.status_code == 202 and replay.json()["approval_id"] == first.json()["approval_id"]
    wait(app)
    assert count(engine, s.credits) == 1

    run = client.get(base, headers=lead).json()
    msg = run["pending"]["action"]
    assert msg["type"] == "send_customer_message" and "has been issued" in msg["payload"]["text"]
    rej = client.post(f"{base}/approvals", headers=lead, json={
        "action_id": msg["action_id"], "decision": "reject", "payload_hash": msg["payload_hash"], "comment": "manual email"})
    assert rej.status_code == 202
    wait(app)
    final = client.get(base, headers=op).json()
    assert final["status"] == "completed" and [e["type"] for e in final["executed"]] == ["issue_credit"]
    assert [r["type"] for r in final["rejected"]] == ["send_customer_message"]
    assert count(engine, s.credits) == 1 and count(engine, s.messages) == 0
    # stale action id after completion: replaying an old decision never executes anything
    assert client.post(f"{base}/approvals", headers=lead, json=body).status_code == 202
    wait(app)
    assert count(engine, s.credits) == 1
    # an unknown action is a conflict
    assert client.post(f"{base}/approvals", headers=lead, json={**body, "action_id": "act_unknown"}).status_code == 409


def test_sse_stream_and_resume_with_last_event_id(api):
    client, app, _ = api
    h = login(client, "support_operator")
    run_id = run_maya(client, app, h)
    url = f"/api/cases/case_maya_001/runs/{run_id}/events"
    # run is awaiting approval: finish it so the stream terminates
    lead = login(client, "support_lead")
    base = f"/api/cases/case_maya_001/runs/{run_id}"
    for _ in range(2):
        act = client.get(base, headers=lead).json()["pending"]["action"]
        client.post(f"{base}/approvals", headers=lead, json={"action_id": act["action_id"], "decision": "reject",
                                                             "payload_hash": act["payload_hash"]})
        wait(app)
    with client.stream("GET", url, headers=h) as r:
        assert r.headers["content-type"].startswith("text/event-stream")
        text = "".join(r.iter_text())
    ids = [int(line.split(": ")[1]) for line in text.splitlines() if line.startswith("id: ")]
    assert ids == sorted(ids) and ids[0] == 1 and "event: run_completed" in text and "event: end" in text
    cut = ids[len(ids) // 2]
    with client.stream("GET", url, headers={**h, "Last-Event-ID": str(cut)}) as r:
        text2 = "".join(r.iter_text())
    ids2 = [int(line.split(": ")[1]) for line in text2.splitlines() if line.startswith("id: ")]
    assert ids2 == [i for i in ids if i > cut]


def test_trace_is_redacted_and_complete(api):
    client, app, _ = api
    op, lead = login(client, "support_operator"), login(client, "support_lead")
    run_id = run_maya(client, app, op)
    base = f"/api/cases/case_maya_001/runs/{run_id}"
    act = client.get(base, headers=lead).json()["pending"]["action"]
    client.post(f"{base}/approvals", headers=lead, json={"action_id": act["action_id"], "decision": "approve",
                                                         "payload_hash": act["payload_hash"]})
    wait(app)
    r = client.get(f"{base}/trace", headers=op)
    assert r.status_code == 200 and "attachment" in r.headers["content-disposition"]
    assert "tok_" not in r.text.replace("tok_REDACTED", "")
    data = r.json()
    assert data["approvals"][0]["decision"] == "approve" and data["actions"][0]["type"] == "issue_credit"
    assert data["events"] and data["receipts"] and data["schema_version"] == "1"


def test_clarification_case_over_http(api):
    client, app, _ = api
    h = login(client, "support_operator")
    r = client.post("/api/cases/case_jordan_001/runs", headers=h)
    wait(app)
    run = client.get(f"/api/cases/case_jordan_001/runs/{r.json()['run_id']}", headers=h).json()
    assert run["status"] == "needs_clarification" and run["decision"]["route"] == "clarify"
    assert run["receipts"] == []


def test_evaluations_404_for_unknown(api):
    client, *_ = api
    h = login(client, "support_operator")
    assert client.get("/api/evaluations/does-not-exist", headers=h).status_code == 404
    assert client.get("/api/evaluations/..%2Fsecret", headers=h).status_code in (404, 422)


def test_cross_case_run_access_is_404(api):
    client, app, _ = api
    h = login(client, "support_operator")
    run_id = run_maya(client, app, h)
    assert client.get(f"/api/cases/case_jordan_001/runs/{run_id}", headers=h).status_code == 404
