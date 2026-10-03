"""Synthetic policy corpus: four categories, two versions each, with explicit effective dates."""
from __future__ import annotations

import hashlib
import json

FAR_PAST = "1970-01-01T00:00:00Z"

# category -> governing event (fixed in code; the model cannot pick a convenient date)
GOVERNING_EVENT = {
    "shipping_credit": "order_placement",
    "authorization_hold": "authorization_creation",
    "refund": "settled_charge_date",
    "customer_message": "send_time",
}
CATEGORIES = tuple(GOVERNING_EVENT)


def text_hash(text: str) -> str:
    return "sha256:" + hashlib.sha256(text.encode()).hexdigest()


# (policy_id, category, version, title, from, until(exclusive)|None, rules, [(passage_id, section, text)])
POLICIES: list[dict] = [
    {
        "policy_id": "pol_ship_v1", "category": "shipping_credit", "version": 1,
        "title": "Shipping Credits Policy v1", "effective_from": FAR_PAST, "effective_until": "2026-06-18T00:00:00Z",
        "rules": {"late_days_threshold": 3, "credit_cents": 1000, "currency": "USD", "max_credits_per_order": 1},
        "passages": [
            ("pol_ship_v1_p1", "1", "Scope. This policy applies to orders placed before 18 June 2026 that are delivered after the promised delivery date."),
            ("pol_ship_v1_p2", "2", "Late-delivery credit. If an order is delivered three or more calendar days after its promised delivery date, the operator may offer a $10.00 USD store credit. Only one shipping credit may be issued per order."),
            ("pol_ship_v1_p3", "3", "Exclusions. No credit applies when the delay was requested by the customer or when delivery is late by fewer than three calendar days."),
        ],
    },
    {
        "policy_id": "pol_ship_v2", "category": "shipping_credit", "version": 2,
        "title": "Shipping Credits Policy v2", "effective_from": "2026-06-18T00:00:00Z", "effective_until": None,
        "rules": {"late_days_threshold": 5, "credit_cents": 1000, "currency": "USD", "max_credits_per_order": 1},
        "passages": [
            ("pol_ship_v2_p1", "1", "Scope. This policy applies to orders placed on or after 18 June 2026 that are delivered after the promised delivery date."),
            ("pol_ship_v2_p2", "2", "Late-delivery credit. If an order is delivered five or more calendar days after its promised delivery date, the operator may offer a $10.00 USD store credit. Only one shipping credit may be issued per order."),
            ("pol_ship_v2_p3", "3", "Exclusions. No credit applies when the delay was requested by the customer or when delivery is late by fewer than five calendar days."),
        ],
    },
    {
        "policy_id": "pol_auth_v1", "category": "authorization_hold", "version": 1,
        "title": "Payment Authorization Holds v1", "effective_from": FAR_PAST, "effective_until": "2026-03-01T00:00:00Z",
        "rules": {"hold_expiry_days": 5},
        "passages": [
            ("pol_auth_v1_p1", "1", "A pending authorization is not a settled charge. It reserves funds and normally expires within five days if it is not captured."),
            ("pol_auth_v1_p2", "2", "Operators must explain the difference between an authorization hold and a settled charge, and escalate if a hold has not expired after five days."),
        ],
    },
    {
        "policy_id": "pol_auth_v2", "category": "authorization_hold", "version": 2,
        "title": "Payment Authorization Holds v2", "effective_from": "2026-03-01T00:00:00Z", "effective_until": None,
        "rules": {"hold_expiry_days": 7},
        "passages": [
            ("pol_auth_v2_p1", "1", "A pending authorization is not a settled charge. It reserves funds and normally expires within seven days if it is not captured."),
            ("pol_auth_v2_p2", "2", "Operators must explain the difference between an authorization hold and a settled charge, and escalate to the payments team if a hold has not expired after seven days."),
        ],
    },
    {
        "policy_id": "pol_refund_v1", "category": "refund", "version": 1,
        "title": "Refund Policy v1", "effective_from": FAR_PAST, "effective_until": "2026-04-01T00:00:00Z",
        "rules": {"refund_window_days": 30},
        "passages": [
            ("pol_refund_v1_p1", "1", "Refund eligibility. Refund only a settled, refundable transaction, within thirty days of the settled charge date, and never more than the remaining refundable balance."),
            ("pol_refund_v1_p2", "2", "A reversed or pending transaction is not refundable because no settled funds remain to return."),
        ],
    },
    {
        "policy_id": "pol_refund_v2", "category": "refund", "version": 2,
        "title": "Refund Policy v2", "effective_from": "2026-04-01T00:00:00Z", "effective_until": None,
        "rules": {"refund_window_days": 60},
        "passages": [
            ("pol_refund_v2_p1", "1", "Refund eligibility. Refund only a settled, refundable transaction, within sixty days of the settled charge date, and never more than the remaining refundable balance."),
            ("pol_refund_v2_p2", "2", "A reversed or pending transaction is not refundable because no settled funds remain to return."),
        ],
    },
    {
        "policy_id": "pol_msg_v1", "category": "customer_message", "version": 1,
        "title": "Customer Messaging v1", "effective_from": FAR_PAST, "effective_until": "2026-05-01T00:00:00Z",
        "rules": {"requires_approval_for_money": True},
        "passages": [
            ("pol_msg_v1_p1", "1", "Messages about monetary actions require lead approval and must state whether an action was proposed or completed."),
        ],
    },
    {
        "policy_id": "pol_msg_v2", "category": "customer_message", "version": 2,
        "title": "Customer Messaging v2", "effective_from": "2026-05-01T00:00:00Z", "effective_until": None,
        "rules": {"requires_approval_for_money": True},
        "passages": [
            ("pol_msg_v2_p1", "1", "Messages about monetary actions require lead approval and must state clearly whether an action was proposed or completed. A message must never describe a pending authorization as a settled charge."),
        ],
    },
]


def rules_json(p: dict) -> str:
    return json.dumps(p["rules"], sort_keys=True)
