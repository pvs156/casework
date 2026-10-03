import json
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import func, select

from casework.agent.provider import FakeProvider
from casework.agent.runner import RunService
from casework.config import Limits
from casework.contracts.ids import new_id
from casework.store import schema as s
from casework.store.db import iso, make_engine
from casework.store.seed import MAYA, seed_demo


class Clock:
    def __init__(self):
        self.t = datetime(2026, 10, 2, 12, 0, tzinfo=timezone.utc)

    def __call__(self):
        return self.t

    def advance(self, **kw):
        self.t += timedelta(**kw)


@pytest.fixture()
def clock():
    return Clock()


@pytest.fixture()
def engine(tmp_path):
    e = make_engine(f"sqlite:///{(tmp_path / 'demo.db').as_posix()}")
    seed_demo(e)
    return e


@pytest.fixture()
def make_service(engine, tmp_path, clock):
    created = []

    def _make(**kw):
        svc = RunService(engine, kw.pop("provider", FakeProvider()), tmp_path / "runtime", clock=clock,
                         sleep=lambda _: None, **kw)
        created.append(svc)
        return svc

    yield _make
    for svc in created:
        svc.close()


@pytest.fixture()
def svc(make_service):
    return make_service()


def make_case(engine, text=None, customer_id=MAYA["customer_id"], order_id=MAYA["order_id"]):
    case_id = new_id("case")
    with engine.begin() as c:
        c.execute(s.cases.insert().values(
            case_id=case_id, customer_id=customer_id, order_id=order_id, operator_id="operator_demo",
            case_text=text or MAYA["case_text"], status="investigating", created_at=iso(datetime(2026, 6, 20, 12, tzinfo=timezone.utc)),
            updated_at=iso(datetime(2026, 6, 20, 12, tzinfo=timezone.utc))))
    return case_id


def decide(svc, run_id, decision, comment="", payload_hash=None, role="support_lead", **kw):
    pend = svc.pending_action(run_id)["action"]
    payload = svc.prepare_decision(run_id, approver_id="lead_demo", role=role, action_id=pend["action_id"],
                                   payload_hash=payload_hash or pend["payload_hash"], decision=decision,
                                   comment=comment, **kw)
    if not payload.get("replayed"):
        svc.resume(run_id, payload)
    return payload


def count(engine, table):
    with engine.connect() as c:
        return c.execute(select(func.count()).select_from(table)).scalar_one()


def event_types(svc, run_id):
    return [e["type"] for e in svc.events.list(run_id)]


def run_status(svc, run_id):
    return svc.run_row(run_id).status
