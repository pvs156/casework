"""Integrity checks for the synthetic store. Returns a list of problems (empty = ok)."""
from __future__ import annotations

import json
import re

from sqlalchemy import select
from sqlalchemy.engine import Engine

from ..policy.corpus import text_hash
from . import schema as s

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@([A-Za-z0-9.-]+\.[A-Za-z]{2,})")
CARD_RE = re.compile(r"\b(?:\d[ -]?){13,16}\b")


def verify_seed(engine: Engine) -> list[str]:
    problems: list[str] = []
    with engine.connect() as c:
        orders = {r.order_id: r for r in c.execute(select(s.orders)).all()}
        for o in orders.values():
            items = json.loads(o.items_json)
            if sum(i["price_cents"] * i["qty"] for i in items) != o.subtotal_cents:
                problems.append(f"{o.order_id}: items do not sum to subtotal")
            if o.subtotal_cents + o.shipping_cents != o.total_cents:
                problems.append(f"{o.order_id}: totals do not reconcile")
        settled: dict[str, int] = {}
        for p in c.execute(select(s.payments)).all():
            o = orders.get(p.order_id)
            if o is None:
                problems.append(f"{p.payment_id}: unknown order {p.order_id}")
            elif o.customer_id != p.customer_id:
                problems.append(f"{p.payment_id}: customer does not own order {p.order_id}")
            if p.status not in ("pending_authorization", "settled", "reversed", "refunded", "failed"):
                problems.append(f"{p.payment_id}: invalid status {p.status}")
            if p.status == "settled" and not p.settled_at:
                problems.append(f"{p.payment_id}: settled without settled_at")
            if p.status == "pending_authorization" and p.settled_at:
                problems.append(f"{p.payment_id}: pending authorization with settled_at")
            if p.status == "reversed" and not p.reversed_at:
                problems.append(f"{p.payment_id}: reversed without reversed_at")
            if p.status == "settled":
                settled[p.payment_id] = p.amount_cents
        refunded: dict[str, int] = {}
        for r in c.execute(select(s.refunds)).all():
            refunded[r.payment_id] = refunded.get(r.payment_id, 0) + r.amount_cents
        for pid, amt in refunded.items():
            if amt > settled.get(pid, 0):
                problems.append(f"{pid}: refunds exceed settled balance")
        for sh in c.execute(select(s.shipments)).all():
            if sh.order_id not in orders:
                problems.append(f"{sh.shipment_id}: unknown order")
            evs = c.execute(select(s.shipment_events).where(s.shipment_events.c.shipment_id == sh.shipment_id)
                            .order_by(s.shipment_events.c.id)).all()
            times = [e.occurred_at for e in evs]
            if times != sorted(times):
                problems.append(f"{sh.shipment_id}: events out of order")
            delivered = [e.occurred_at for e in evs if e.kind == "delivered"]
            if (delivered[0] if delivered else None) != sh.delivered_at:
                problems.append(f"{sh.shipment_id}: delivered_at not derived from events")
        for t in c.execute(select(s.tickets)).all():
            if t.order_id and (t.order_id not in orders or orders[t.order_id].customer_id != t.customer_id):
                problems.append(f"{t.ticket_id}: order does not belong to ticket customer")
        # policies: no overlapping intervals within a category, hashes intact
        pols = c.execute(select(s.policies).order_by(s.policies.c.category, s.policies.c.effective_from)).all()
        by_cat: dict[str, list] = {}
        for p in pols:
            by_cat.setdefault(p.category, []).append(p)
        for cat, plist in by_cat.items():
            if len(plist) < 2:
                problems.append(f"{cat}: needs at least two versions")
            for a, b in zip(plist, plist[1:]):
                if a.effective_until is None or a.effective_until > b.effective_from:
                    problems.append(f"{cat}: overlapping versions {a.policy_id}/{b.policy_id}")
        for ps in c.execute(select(s.policy_passages)).all():
            if ps.text_hash != text_hash(ps.text):
                problems.append(f"{ps.passage_id}: text hash mismatch")
        # PII hygiene: only example.test emails, no card-like numbers
        texts = [r.email_alias for r in c.execute(select(s.customers)).all()]
        texts += [r.text for r in c.execute(select(s.ticket_messages)).all()]
        texts += [r.summary for r in c.execute(select(s.tickets)).all()]
        for t in texts:
            for m in EMAIL_RE.finditer(t):
                if m.group(1) != "example.test":
                    problems.append(f"non-synthetic email domain: {m.group(1)}")
            if CARD_RE.search(t):
                problems.append("card-like number in fixture text")
    return problems
