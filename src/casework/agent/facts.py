"""Deterministic reconciliation of tool receipts into structured facts.

Providers (fake or Claude) receive these facts; the verifier re-derives from the same receipts. Pure code.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any


def _date(s: str | None):
    if not s:
        return None
    return datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).date()


def latest(receipts: dict[str, Any], tool: str) -> dict | None:
    """Most recent successful receipt for a tool (receipt IDs are inserted in call order)."""
    found = None
    for rid, r in receipts.items():
        if r.get("tool") == tool:
            found = {"receipt_id": rid, **r}
    return found


def all_receipts(receipts: dict[str, Any], tool: str) -> list[dict]:
    return [{"receipt_id": rid, **r} for rid, r in receipts.items() if r.get("tool") == tool]


def build_facts(receipts: dict[str, Any], passages: dict[str, Any], as_of: str | None = None) -> dict:
    facts: dict[str, Any] = {"as_of": as_of, "stale_holds": [], "order": None, "payments": [], "shipments": [], "tickets": [], "conflicts": []}
    o = latest(receipts, "get_order")
    if o:
        r = o["response"]
        facts["order"] = {**{k: r[k] for k in (
            "order_id", "placed_at", "promised_delivery_at", "delivered_at", "total_cents", "currency", "status",
            "record_version")}, "receipt_id": o["receipt_id"]}
    p = latest(receipts, "list_payments")
    if p:
        facts["payments_receipt_id"] = p["receipt_id"]
        facts["payments"] = p["response"]["payments"]
    sh = latest(receipts, "get_shipment")
    if sh:
        facts["shipments_receipt_id"] = sh["receipt_id"]
        facts["shipments"] = sh["response"]["shipments"]
    t = latest(receipts, "get_ticket_history")
    if t:
        facts["tickets_receipt_id"] = t["receipt_id"]
        facts["tickets"] = t["response"]["tickets"]

    pays = facts["payments"]
    facts["settled"] = [x for x in pays if x["status"] == "settled"]
    facts["pending"] = [x for x in pays if x["status"] == "pending_authorization"]
    facts["reversed"] = [x for x in pays if x["status"] == "reversed"]
    facts["refunded"] = [x for x in pays if x["status"] == "refunded"]

    # lateness: prefer carrier delivery event, fall back to the order record; flag disagreement
    late_days = None
    order = facts["order"]
    if order:
        delivered = order["delivered_at"]
        ship_delivered = next((s["delivered_at"] for s in facts["shipments"] if s.get("delivered_at")), None)
        if ship_delivered and delivered and _date(ship_delivered) != _date(delivered):
            facts["conflicts"].append("Order record and carrier events disagree on the delivery date.")
        d = ship_delivered or delivered
        if d:
            late_days = (_date(d) - _date(order["promised_delivery_at"])).days
        facts["delivered_on"] = d
    facts["late_days"] = late_days

    # money coherence
    if order and pays:
        if any(x["currency"] != order["currency"] for x in pays):
            facts["conflicts"].append("A payment currency does not match the order currency.")
        settled_total = sum(x["amount_cents"] for x in facts["settled"])
        if len(facts["settled"]) > 1 and settled_total > order["total_cents"]:
            later = sorted(facts["settled"], key=lambda x: (x["created_at"], x["payment_id"]))[-1]
            facts["duplicate_settled"] = {
                "payment_id": later["payment_id"],
                "amount_cents": min(later["amount_cents"], settled_total - order["total_cents"]),
                "currency": later["currency"],
            }
        for x in facts["settled"]:
            if len(facts["settled"]) == 1 and x["amount_cents"] != order["total_cents"]:
                facts["conflicts"].append("The settled charge amount does not match the order total.")

    # tickets that concern a different order keep their own provenance
    if order:
        facts["other_order_tickets"] = [t for t in facts["tickets"] if t.get("order_id") and t["order_id"] != order["order_id"]]
    else:
        facts["other_order_tickets"] = []

    # policy: applicability comes from the tool; the passage set is whatever search_policy returned
    applicable = {}
    context = []
    for pid, ps in passages.items():
        if ps["applicability"] == "applicable":
            applicable.setdefault(ps["category"], []).append(ps)
        else:
            context.append(ps)
    facts["policy_receipts"] = {r["response"]["policy_category"]: r["receipt_id"] for r in all_receipts(receipts, "search_policy")}
    facts["policy_events"] = {r["response"]["policy_category"]: r["response"]["event_at"] for r in all_receipts(receipts, "search_policy")}
    facts["policy_applicable"] = {k: sorted(v, key=lambda x: -x["retrieval_score"]) for k, v in applicable.items()}
    facts["policy_context"] = context
    # a pending authorization older than the policy's expiry must be escalated, not explained away
    hold = (facts["policy_applicable"].get("authorization_hold") or [None])[0]
    if hold and as_of:
        limit = hold["rules"]["hold_expiry_days"]
        for pay in facts["pending"]:
            age = (_date(as_of) - _date(pay["created_at"])).days
            if age > limit:
                facts["stale_holds"].append({"payment_id": pay["payment_id"], "age_days": age, "expiry_days": limit,
                                             "policy_id": hold["policy_id"], "passage_id": hold["passage_id"]})
    return facts


def shipping_rule(facts: dict) -> dict | None:
    ps = facts.get("policy_applicable", {}).get("shipping_credit")
    return ps[0] if ps else None


def credit_eligible(facts: dict) -> bool:
    rule = shipping_rule(facts)
    return bool(rule and facts.get("late_days") is not None
                and facts["late_days"] >= rule["rules"]["late_days_threshold"])
