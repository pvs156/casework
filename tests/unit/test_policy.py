from datetime import datetime, timezone

import pytest

from casework.contracts.errors import ToolError
from casework.policy.corpus import text_hash
from casework.policy.retrieval import applicability, search_policy
from casework.store.db import make_engine
from casework.store.seed import seed_demo


@pytest.fixture()
def conn(tmp_path):
    e = make_engine(f"sqlite:///{(tmp_path / 'demo.db').as_posix()}")
    seed_demo(e)
    with e.connect() as c:
        yield c


def d(y, m, dd):
    return datetime(y, m, dd, 10, tzinfo=timezone.utc)


def test_maya_order_date_selects_v1(conn):
    res = search_policy(conn, "late delivery credit", "shipping_credit", d(2026, 6, 10))
    applicable = [p for p in res if p["applicability"] == "applicable"]
    assert applicable and all(p["version"] == 1 for p in applicable)
    assert applicable[0]["passage_id"] == "pol_ship_v1_p2"
    assert any(p["version"] == 2 and p["applicability"] == "future" for p in res)


def test_later_date_selects_v2_and_expires_v1(conn):
    res = search_policy(conn, "late delivery credit", "shipping_credit", d(2026, 6, 19))
    assert {p["version"] for p in res if p["applicability"] == "applicable"} == {2}
    assert all(p["applicability"] == "expired" for p in res if p["version"] == 1)


def test_boundary_is_half_open():
    assert applicability("1970-01-01T00:00:00Z", "2026-06-18T00:00:00Z", "2026-06-17T23:59:59Z") == "applicable"
    assert applicability("2026-06-18T00:00:00Z", None, "2026-06-18T00:00:00Z") == "applicable"
    assert applicability("1970-01-01T00:00:00Z", "2026-06-18T00:00:00Z", "2026-06-18T00:00:00Z") == "expired"


def test_limit_capped_at_five(conn):
    assert len(search_policy(conn, "credit", "shipping_credit", d(2026, 6, 10), limit=50)) <= 5


def test_unknown_category_invalid(conn):
    with pytest.raises(ToolError) as e:
        search_policy(conn, "x", "nope", d(2026, 6, 10))
    assert e.value.code == "invalid_argument"


def test_text_hash_changes_on_edit():
    assert text_hash("a") != text_hash("b")


def test_rules_returned_for_cap_checks(conn):
    top = search_policy(conn, "late delivery credit", "shipping_credit", d(2026, 6, 10))[0]
    assert top["rules"]["credit_cents"] == 1000 and top["rules"]["late_days_threshold"] == 3
