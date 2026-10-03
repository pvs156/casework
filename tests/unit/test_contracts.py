import pytest
from pydantic import ValidationError

from casework.contracts.errors import RETRYABLE_CODES, ToolError
from casework.contracts.ids import new_id
from casework.contracts.models import Decision, ProposedAction, payload_hash
from casework.contracts.money import Money


def test_money_rejects_float():
    with pytest.raises(ValidationError):
        Money(amount_cents=10.5, currency="USD")  # type: ignore[arg-type]


def test_money_accepts_int():
    assert Money(amount_cents=1000, currency="USD").amount_cents == 1000


def test_payload_hash_ignores_key_order():
    assert payload_hash({"a": 1, "b": 2}) == payload_hash({"b": 2, "a": 1})
    assert payload_hash({"a": 1}).startswith("sha256:")


def test_unknown_error_code_rejected():
    with pytest.raises(ValueError):
        ToolError("kaboom", "x")


def test_retryable_only_for_three_codes():
    assert RETRYABLE_CODES == {"timeout", "unavailable", "rate_limited"}
    assert ToolError("timeout", "x").retryable
    assert not ToolError("forbidden", "x").retryable


def test_decision_route_enum():
    with pytest.raises(ValidationError):
        Decision(route="maybe")  # type: ignore[arg-type]


def test_new_id_prefix():
    assert new_id("ord").startswith("ord_")
    with pytest.raises(ValueError):
        new_id("zzz")


def test_action_finalize_sets_hash_and_approval():
    a = ProposedAction(
        type="issue_credit", payload={"order_id": "ord_1", "amount_cents": 1000, "currency": "USD"}
    ).finalize("act_1")
    assert a.approval_required and a.payload_hash.startswith("sha256:")
    n = ProposedAction(type="create_ticket_note", payload={"ticket_id": "t", "text": "x"}).finalize("act_2")
    assert not n.approval_required
