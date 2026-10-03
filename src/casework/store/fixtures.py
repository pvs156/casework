"""Small insert helpers shared by the demo seed and the evaluation generator."""
from __future__ import annotations

import json
from datetime import datetime

from sqlalchemy.engine import Connection

from ..policy.corpus import POLICIES, rules_json, text_hash
from . import schema as s
from .db import iso


def add_customer(conn: Connection, customer_id: str, name: str) -> None:
    alias = customer_id.replace("cus_", "").replace("_", ".") + "@example.test"
    conn.execute(s.customers.insert().values(customer_id=customer_id, display_name=name, email_alias=alias))


def add_order(
    conn: Connection, *, order_id: str, customer_id: str, placed_at: datetime, items: list[dict],
    shipping_cents: int, currency: str, promised: datetime, delivered: datetime | None,
    status: str = "delivered", version: int = 1,
) -> int:
    subtotal = sum(i["price_cents"] * i["qty"] for i in items)
    total = subtotal + shipping_cents
    conn.execute(s.orders.insert().values(
        order_id=order_id, customer_id=customer_id, placed_at=iso(placed_at), items_json=json.dumps(items),
        subtotal_cents=subtotal, shipping_cents=shipping_cents, total_cents=total, currency=currency,
        status=status, promised_delivery_at=iso(promised), delivered_at=iso(delivered) if delivered else None,
        version=version, updated_at=iso(delivered or placed_at),
    ))
    return total


def add_payment(
    conn: Connection, *, payment_id: str, order_id: str, customer_id: str, status: str, amount_cents: int,
    currency: str, created_at: datetime, settled_at: datetime | None = None, reversed_at: datetime | None = None,
    kind: str = "charge", parent: str | None = None,
) -> None:
    conn.execute(s.payments.insert().values(
        payment_id=payment_id, order_id=order_id, customer_id=customer_id, kind=kind, status=status,
        amount_cents=amount_cents, currency=currency, created_at=iso(created_at),
        settled_at=iso(settled_at) if settled_at else None,
        reversed_at=iso(reversed_at) if reversed_at else None, parent_payment_id=parent,
    ))


def add_shipment(
    conn: Connection, *, shipment_id: str, order_id: str, carrier: str, events: list[tuple[str, datetime]],
) -> None:
    events = sorted(events, key=lambda e: e[1])
    delivered = next((t for k, t in events if k == "delivered"), None)
    status = "delivered" if delivered else events[-1][0]
    conn.execute(s.shipments.insert().values(
        shipment_id=shipment_id, order_id=order_id, carrier=carrier, status=status,
        delivered_at=iso(delivered) if delivered else None, updated_at=iso(events[-1][1]),
    ))
    for kind, at in events:
        conn.execute(s.shipment_events.insert().values(shipment_id=shipment_id, kind=kind, occurred_at=iso(at)))


def add_ticket(
    conn: Connection, *, ticket_id: str, customer_id: str, order_id: str | None, created_at: datetime,
    status: str, summary: str, messages: list[tuple[str, str]],
) -> None:
    conn.execute(s.tickets.insert().values(
        ticket_id=ticket_id, customer_id=customer_id, order_id=order_id, created_at=iso(created_at),
        status=status, summary=summary,
    ))
    for author, text in messages:
        conn.execute(s.ticket_messages.insert().values(ticket_id=ticket_id, author=author, text=text))


def add_policies(conn: Connection) -> None:
    for p in POLICIES:
        conn.execute(s.policies.insert().values(
            policy_id=p["policy_id"], category=p["category"], version=p["version"], title=p["title"],
            effective_from=p["effective_from"], effective_until=p["effective_until"],
            governing_event=_governing(p["category"]), rules_json=rules_json(p),
        ))
        for pid, section, text in p["passages"]:
            conn.execute(s.policy_passages.insert().values(
                passage_id=pid, policy_id=p["policy_id"], section=section, text=text, text_hash=text_hash(text),
            ))


def _governing(category: str) -> str:
    from ..policy.corpus import GOVERNING_EVENT

    return GOVERNING_EVENT[category]
