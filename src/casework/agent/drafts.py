"""Customer draft templates. Accuracy rule: say 'proposed' until a write receipt exists, then 'issued'."""
from __future__ import annotations

from ..contracts.money import format_money
from .facts import credit_eligible


NUM = {1: "one", 2: "two", 3: "three", 4: "four", 5: "five", 6: "six", 7: "seven", 8: "eight", 9: "nine", 10: "ten"}


def _day(iso: str | None) -> str:
    return (iso or "")[:10]


def render_message(facts: dict, customer_name: str, *, credit: str, refund: str, credit_ref: str = "",
                   refund_ref: str = "") -> str:
    """credit/refund status: none | proposed | issued | declined | failed."""
    order = facts["order"]
    first = customer_name.split()[0] if customer_name else "there"
    parts = [f"Hi {first}, thanks for contacting us about order {order['order_id']}."]
    late = facts.get("late_days")
    if late is not None and late > 0:
        word = "day" if late == 1 else "days"
        parts.append(f"Your order was promised for {_day(order['promised_delivery_at'])} and arrived on "
                     f"{_day(facts.get('delivered_on'))}, {NUM.get(late, late)} {word} late.")
    settled, pending, reversed_ = facts.get("settled", []), facts.get("pending", []), facts.get("reversed", [])
    dup = facts.get("duplicate_settled")
    if dup:
        parts.append(f"We found two settled charges for this order, so {format_money(dup['amount_cents'], dup['currency'])} "
                     "was charged in error.")
    elif pending and len(settled) == 1:
        a = settled[0]
        b = pending[0]
        parts.append(f"We see one settled charge of {format_money(a['amount_cents'], a['currency'])} and a second "
                     f"pending authorization of {format_money(b['amount_cents'], b['currency'])}. A pending authorization "
                     "is not a settled charge: it is a temporary hold that expires if it is not captured, so you have "
                     "not been charged twice.")
    elif reversed_ and settled:
        r = reversed_[0]
        parts.append(f"A second charge of {format_money(r['amount_cents'], r['currency'])} was reversed on "
                     f"{_day(r.get('reversed_at'))}, so no further refund is due.")
    rule = (facts.get("policy_applicable", {}).get("shipping_credit") or [None])[0]
    if credit == "proposed" and rule:
        parts.append(f"As a credit for the late delivery we have proposed a "
                     f"{format_money(rule['rules']['credit_cents'], rule['rules']['currency'])} store credit for your "
                     "order; it will apply once a team lead confirms it.")
    elif credit == "issued" and rule:
        parts.append(f"A {format_money(rule['rules']['credit_cents'], rule['rules']['currency'])} store credit has been "
                     f"issued to your account (reference {credit_ref}).")
    elif credit == "none" and late is not None and late > 0 and rule is not None and not credit_eligible(facts):
        parts.append(f"The delivery was {NUM.get(late, late)} {'day' if late == 1 else 'days'} late, which is below the "
                     f"{rule['rules']['late_days_threshold']}-day threshold in the policy that applied to this order, "
                     "so no credit is due.")
    elif credit == "declined":
        parts.append("We reviewed a store credit for the late delivery but are not issuing one at this time.")
    elif credit == "failed":
        parts.append("We were unable to complete the proposed store credit and are looking into it.")
    if refund == "proposed" and dup:
        parts.append(f"We have proposed a refund of {format_money(dup['amount_cents'], dup['currency'])} for the "
                     "duplicate charge; it will be sent once a team lead confirms it.")
    elif refund == "issued" and dup:
        parts.append(f"A refund of {format_money(dup['amount_cents'], dup['currency'])} has been issued "
                     f"(reference {refund_ref}).")
    elif refund == "declined":
        parts.append("We reviewed a refund but are not issuing one at this time.")
    elif refund == "failed":
        parts.append("We were unable to complete the proposed refund and are looking into it.")
    parts.append("Please reply if anything looks different on your side.")
    return " ".join(parts)
