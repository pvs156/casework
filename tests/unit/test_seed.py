import pytest
from sqlalchemy import select, text

from casework.store import schema as s
from casework.store.db import RefusedNonDemoDatabase, assert_demo_url, fixture_hash, make_engine
from casework.store.seed import MAYA, seed_demo
from casework.store.verify_seed import verify_seed


@pytest.fixture()
def engine(tmp_path):
    e = make_engine(f"sqlite:///{(tmp_path / 'demo.db').as_posix()}")
    seed_demo(e, credentials_file=tmp_path / "creds.json")
    return e


def test_seed_is_deterministic(tmp_path):
    e1 = make_engine(f"sqlite:///{(tmp_path / 'a.db').as_posix()}")
    e2 = make_engine(f"sqlite:///{(tmp_path / 'b.db').as_posix()}")
    seed_demo(e1)
    seed_demo(e2)
    assert fixture_hash(e1) == fixture_hash(e2)
    seed_demo(e1)  # reseed in place is stable
    assert fixture_hash(e1) == fixture_hash(e2)


def test_verify_seed_clean(engine):
    assert verify_seed(engine) == []


def test_maya_fixture_matches_spec(engine):
    with engine.connect() as c:
        o = c.execute(select(s.orders).where(s.orders.c.order_id == MAYA["order_id"])).one()
        assert (o.total_cents, o.currency) == (7999, "USD")
        assert o.placed_at.startswith("2026-06-10") and o.delivered_at.startswith("2026-06-19")
        pay = {p.payment_id: p.status for p in c.execute(select(s.payments).where(s.payments.c.order_id == MAYA["order_id"]))}
        assert pay == {"pay_maya_201": "settled", "pay_maya_202": "pending_authorization"}
        t = c.execute(select(s.tickets).where(s.tickets.c.ticket_id == MAYA["ticket_id"])).one()
        assert t.order_id == "ord_maya_099"


def test_verify_detects_bad_total(engine):
    with engine.begin() as c:
        c.execute(s.orders.update().where(s.orders.c.order_id == MAYA["order_id"]).values(total_cents=1))
    assert any("totals do not reconcile" in p for p in verify_seed(engine))


def test_verify_detects_overlapping_policy(engine):
    with engine.begin() as c:
        c.execute(s.policies.update().where(s.policies.c.policy_id == "pol_ship_v1").values(effective_until="2026-07-01T00:00:00Z"))
    assert any("overlapping" in p for p in verify_seed(engine))


def test_verify_detects_non_synthetic_email(engine):
    with engine.begin() as c:
        c.execute(text("UPDATE customers SET email_alias='real.person@gmail.com' WHERE customer_id='cus_maya_001'"))
    assert any("non-synthetic" in p for p in verify_seed(engine))


def test_refuses_non_demo_database():
    with pytest.raises(RefusedNonDemoDatabase):
        assert_demo_url("postgresql://user:pw@db.internal/production")
    assert_demo_url("postgresql://u:p@localhost/casework_demo")


def test_credentials_file_written_and_hashed(tmp_path):
    e = make_engine(f"sqlite:///{(tmp_path / 'c.db').as_posix()}")
    seed_demo(e, credentials_file=tmp_path / "creds.json")
    import json

    creds = json.loads((tmp_path / "creds.json").read_text())
    assert set(creds) == {"operator_demo", "lead_demo"}
    with e.connect() as c:
        rows = c.execute(select(s.operators)).all()
    assert all(r.token_hash != creds[r.operator_id] for r in rows)
