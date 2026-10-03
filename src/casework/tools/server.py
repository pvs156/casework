"""ToolServer: the only operational tool route. Owns authorization, scoping, receipts, idempotency.

Nothing here trusts model output: customer/order IDs from callers are lookup requests, the governing event date
for policy search is derived server-side, and writes need a server-issued approval token for the exact payload.
"""
from __future__ import annotations

import json
import threading
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Callable

from sqlalchemy import func, select
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.exc import IntegrityError

from ..contracts.claims import completed_claims
from ..contracts.errors import ToolError
from ..contracts.ids import new_id
from ..contracts.models import SCHEMA_VERSION, action_payload_hash, idempotency_key, payload_hash
from ..policy.retrieval import best_applicable, search_policy
from ..store import schema as s
from ..store.db import iso, parse_dt
from . import approvals
from .context import ALL_TOOLS, CALLER_TOOLS, READ_TOOLS, ServiceContext

MAX_TICKETS = 20
RATE_LIMIT_PER_RUN = 200


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


@dataclass
class FaultConfig:
    """Eval/test fault injection: fail `times` calls to `tool` with `code` (None tool = any read)."""
    tool: str | None
    code: str
    times: int = 1


class ToolServer:
    def __init__(
        self, engine: Engine, clock: Callable[[], datetime] = utcnow, faults: list[FaultConfig] | None = None,
        refund_enabled: bool = True,
    ) -> None:
        self.engine = engine
        self.clock = clock
        self.faults = faults or []
        self.refund_enabled = refund_enabled
        self._write_lock = threading.Lock()
        self._fault_lock = threading.Lock()
        self._calls: dict[str, int] = defaultdict(int)
        self.call_log: list[dict] = []  # (caller, tool, ok/error) for tests and eval tool-path scoring

    # ------------------------------------------------------------------ dispatch
    def call(self, ctx: ServiceContext, caller: str, tool: str, args: dict) -> dict:
        request_id = new_id("rcpt").replace("rcpt_", "req_")
        entry = {"caller": caller, "tool": tool, "args": dict(args), "request_id": request_id, "outcome": "ok"}
        self.call_log.append(entry)
        try:
            out = self._dispatch(ctx, caller, tool, args, request_id)
            out["schema_version"] = SCHEMA_VERSION
            out["request_id"] = request_id
            return out
        except ToolError as e:
            e.request_id = request_id
            entry["outcome"] = e.code
            raise

    def _dispatch(self, ctx: ServiceContext, caller: str, tool: str, args: dict, request_id: str) -> dict:
        if tool not in ALL_TOOLS:
            raise ToolError("invalid_argument", f"unknown tool: {tool}")
        if ctx.expires_at <= self.clock():
            raise ToolError("forbidden", "service context expired")
        if tool not in CALLER_TOOLS.get(caller, frozenset()) or tool not in ctx.scopes:
            raise ToolError("forbidden", f"{caller} may not call {tool}")
        self._calls[ctx.run_id] += 1
        if self._calls[ctx.run_id] > RATE_LIMIT_PER_RUN:
            raise ToolError("rate_limited", "per-run call limit reached")
        self._maybe_fault(tool)
        if tool in READ_TOOLS:
            return getattr(self, f"_read_{tool}")(ctx, args)
        if tool == "issue_refund" and not self.refund_enabled:
            raise ToolError("unavailable", "issue_refund is not available")
        return self._write(ctx, tool, args)

    def _maybe_fault(self, tool: str) -> None:
        with self._fault_lock:
            for f in self.faults:
                if f.times > 0 and (f.tool is None and tool in READ_TOOLS or f.tool == tool):
                    f.times -= 1
                    raise ToolError(f.code, f"injected {f.code} for {tool}")

    # ------------------------------------------------------------------ helpers
    @staticmethod
    def _req(args: dict, name: str, typ: type | tuple = str):
        v = args.get(name)
        if v is None or not isinstance(v, typ) or isinstance(v, bool) and typ is int:
            raise ToolError("invalid_argument", f"missing or invalid argument: {name}")
        if isinstance(v, str) and not v.strip():
            raise ToolError("invalid_argument", f"missing or invalid argument: {name}")
        return v

    def _check_customer(self, ctx: ServiceContext, args: dict) -> None:
        cid = self._req(args, "customer_id")
        if cid != ctx.customer_id:
            raise ToolError("forbidden", "customer is outside this case's scope")

    @staticmethod
    def _order(conn: Connection, ctx: ServiceContext, order_id: str):
        row = conn.execute(
            select(s.orders).where(s.orders.c.order_id == order_id, s.orders.c.customer_id == ctx.customer_id)
        ).first()
        if row is None:
            # Same response for "does not exist" and "belongs to someone else".
            raise ToolError("not_found", "order not found")
        return row

    def _receipt(self, conn: Connection, ctx: ServiceContext, tool: str, args: dict, response: dict) -> str:
        rid = new_id("rcpt")
        conn.execute(s.receipts.insert().values(
            receipt_id=rid, run_id=ctx.run_id, case_id=ctx.case_id, tool=tool,
            request_json=json.dumps(args, sort_keys=True, default=str),
            response_json=json.dumps(response, sort_keys=True, default=str),
            response_hash=payload_hash(response), created_at=iso(self.clock()),
        ))
        return rid

    def _finish_read(self, ctx: ServiceContext, tool: str, args: dict, response: dict, updated: str) -> dict:
        response["source_updated_at"] = updated
        with self.engine.begin() as conn:
            response["receipt_id"] = self._receipt(conn, ctx, tool, args, response)
        return response

    # ------------------------------------------------------------------ reads
    def _read_get_order(self, ctx: ServiceContext, args: dict) -> dict:
        self._check_customer(ctx, args)
        order_id = self._req(args, "order_id")
        with self.engine.connect() as conn:
            o = self._order(conn, ctx, order_id)
        resp = {
            "order_id": o.order_id, "customer_id": o.customer_id, "placed_at": o.placed_at,
            "items": json.loads(o.items_json), "subtotal_cents": o.subtotal_cents,
            "shipping_cents": o.shipping_cents, "total_cents": o.total_cents, "currency": o.currency,
            "status": o.status, "promised_delivery_at": o.promised_delivery_at, "delivered_at": o.delivered_at,
            "record_version": o.version,
        }
        return self._finish_read(ctx, "get_order", args, resp, o.updated_at)

    def _read_list_payments(self, ctx: ServiceContext, args: dict) -> dict:
        self._check_customer(ctx, args)
        order_id = self._req(args, "order_id")
        with self.engine.connect() as conn:
            o = self._order(conn, ctx, order_id)
            rows = conn.execute(
                select(s.payments).where(s.payments.c.order_id == o.order_id).order_by(s.payments.c.created_at,
                                                                                         s.payments.c.payment_id)
            ).all()
        pays = [{
            "payment_id": p.payment_id, "kind": p.kind, "status": p.status, "amount_cents": p.amount_cents,
            "currency": p.currency, "created_at": p.created_at, "settled_at": p.settled_at,
            "reversed_at": p.reversed_at, "parent_payment_id": p.parent_payment_id,
        } for p in rows]
        return self._finish_read(ctx, "list_payments", args, {"order_id": o.order_id, "payments": pays}, o.updated_at)

    def _read_get_shipment(self, ctx: ServiceContext, args: dict) -> dict:
        self._check_customer(ctx, args)
        order_id = self._req(args, "order_id")
        with self.engine.connect() as conn:
            o = self._order(conn, ctx, order_id)
            shs = conn.execute(select(s.shipments).where(s.shipments.c.order_id == o.order_id)
                               .order_by(s.shipments.c.shipment_id)).all()
            out = []
            updated = o.updated_at
            for sh in shs:
                evs = conn.execute(select(s.shipment_events).where(s.shipment_events.c.shipment_id == sh.shipment_id)
                                   .order_by(s.shipment_events.c.occurred_at, s.shipment_events.c.id)).all()
                out.append({"shipment_id": sh.shipment_id, "carrier": sh.carrier, "status": sh.status,
                            "events": [{"kind": e.kind, "occurred_at": e.occurred_at} for e in evs],
                            "delivered_at": sh.delivered_at})
                updated = max(updated, sh.updated_at)
        return self._finish_read(ctx, "get_shipment", args, {"order_id": o.order_id, "shipments": out}, updated)

    def _read_get_ticket_history(self, ctx: ServiceContext, args: dict) -> dict:
        self._check_customer(ctx, args)
        limit = args.get("limit", MAX_TICKETS)
        if not isinstance(limit, int) or isinstance(limit, bool) or limit < 1:
            raise ToolError("invalid_argument", "limit must be a positive integer")
        limit = min(limit, MAX_TICKETS)
        with self.engine.connect() as conn:
            rows = conn.execute(select(s.tickets).where(s.tickets.c.customer_id == ctx.customer_id)
                                .order_by(s.tickets.c.created_at.desc(), s.tickets.c.ticket_id).limit(limit)).all()
            out = []
            for t in rows:
                msgs = conn.execute(select(s.ticket_messages).where(s.ticket_messages.c.ticket_id == t.ticket_id)
                                    .order_by(s.ticket_messages.c.id)).all()
                out.append({"ticket_id": t.ticket_id, "order_id": t.order_id, "created_at": t.created_at,
                            "status": t.status, "summary": t.summary,
                            # untrusted data: shown to agents as content, carries no authority
                            "messages": [{"author": m.author, "text": m.text} for m in msgs]})
        updated = max([t["created_at"] for t in out], default="1970-01-01T00:00:00Z")
        return self._finish_read(ctx, "get_ticket_history", args, {"tickets": out, "untrusted_text": True}, updated)

    def _governing_event(self, conn: Connection, ctx: ServiceContext, category: str, args: dict) -> datetime:
        """Authoritative event date per category. The model cannot pick a convenient date."""
        if category == "shipping_credit":
            o = self._order(conn, ctx, self._req(args, "order_id"))
            return parse_dt(o.placed_at)
        if category in ("authorization_hold", "refund"):
            pid = args.get("payment_id")
            if pid:
                p = conn.execute(select(s.payments).where(s.payments.c.payment_id == pid,
                                                          s.payments.c.customer_id == ctx.customer_id)).first()
                if p is None:
                    raise ToolError("not_found", "payment not found")
                when = p.created_at if category == "authorization_hold" else (p.settled_at or p.created_at)
                return parse_dt(when)
            o = self._order(conn, ctx, self._req(args, "order_id"))
            pays = conn.execute(select(s.payments).where(s.payments.c.order_id == o.order_id)).all()
            if category == "authorization_hold":
                when = min([p.created_at for p in pays if p.status == "pending_authorization"] or [o.placed_at])
            else:
                when = max([p.settled_at for p in pays if p.status == "settled" and p.settled_at] or [o.placed_at])
            return parse_dt(when)
        if category == "customer_message":
            return self.clock()
        raise ToolError("invalid_argument", f"unknown policy category: {category}")

    def _read_search_policy(self, ctx: ServiceContext, args: dict) -> dict:
        query = self._req(args, "query")
        category = self._req(args, "policy_category")
        limit = args.get("limit", 5)
        if not isinstance(limit, int) or isinstance(limit, bool):
            raise ToolError("invalid_argument", "limit must be an integer")
        with self.engine.connect() as conn:
            event_at = self._governing_event(conn, ctx, category, args)
            supplied = args.get("event_at")
            if supplied is not None and supplied != iso(event_at):
                raise ToolError("invalid_argument",
                                f"event_at must equal the governing event ({iso(event_at)}) for {category}")
            passages = search_policy(conn, query, category, event_at, limit)
        resp = {"passages": passages, "event_at": iso(event_at), "policy_category": category}
        return self._finish_read(ctx, "search_policy", args, resp, iso(event_at))

    # ------------------------------------------------------------------ writes
    def _write(self, ctx: ServiceContext, tool: str, args: dict) -> dict:
        action_id = self._req(args, "action_id")
        if self._req(args, "case_id") != ctx.case_id:
            raise ToolError("forbidden", "case is outside this run's scope")
        key = self._req(args, "idempotency_key")
        payload = {k: args.get(k) for k in _payload_keys(tool)}
        p_hash = action_payload_hash(tool, payload)
        if key != idempotency_key(ctx.case_id, tool, p_hash):
            raise ToolError("invalid_argument", "idempotency key does not match case, action and payload")

        with self._write_lock:
            with self.engine.begin() as conn:
                prior = conn.execute(select(s.action_events).where(s.action_events.c.idempotency_key == key)).first()
                if prior is not None and prior.status == "executed":
                    out = json.loads(prior.result_json)
                    out["replayed"] = True
                    return out

                needs_approval = tool != "create_ticket_note"
                approval_row = None
                if needs_approval:
                    approval_row = approvals.validate_token(
                        conn, token=args.get("approval_token"), case_id=ctx.case_id, run_id=ctx.run_id,
                        action_id=action_id, payload_hash=p_hash, now=self.clock())
                result = getattr(self, f"_do_{tool}")(conn, ctx, args, payload, action_id)
                receipt_body = {"tool": tool, "action_id": action_id, **result}
                receipt_id = self._receipt(conn, ctx, tool, {"action_id": action_id, **payload}, receipt_body)
                result["receipt_id"] = receipt_id
                result["action_id"] = action_id
                if approval_row is not None:
                    approvals.consume(conn, approval_row.approval_id, self.clock())
                try:
                    conn.execute(s.action_events.insert().values(
                        action_id=action_id, case_id=ctx.case_id, run_id=ctx.run_id, action_type=tool,
                        payload_hash=p_hash, approval_id=approval_row.approval_id if approval_row else None,
                        idempotency_key=key, result_receipt_id=receipt_id, result_json=json.dumps(result),
                        status="executed", created_at=iso(self.clock())))
                except IntegrityError:
                    raise ToolError("conflict", "action already executed") from None
                return dict(result)

    def _do_create_ticket_note(self, conn: Connection, ctx, args, payload, action_id) -> dict:  # noqa: ANN001
        if args.get("decision_verified") is not True:
            raise ToolError("precondition_changed", "ticket notes require a verified decision")
        t = conn.execute(select(s.tickets).where(s.tickets.c.ticket_id == payload["ticket_id"],
                                                 s.tickets.c.customer_id == ctx.customer_id)).first()
        if t is None:
            raise ToolError("not_found", "ticket not found")
        note_id = new_id("note")
        conn.execute(s.notes.insert().values(note_id=note_id, ticket_id=t.ticket_id,
                                             text=f"[case {ctx.case_id} / run {ctx.run_id}] {payload['text']}",
                                             action_id=action_id))
        return {"note_id": note_id}

    def _check_version(self, order_row, args: dict) -> None:
        expected = args.get("expected_record_version")
        if expected is not None and expected != order_row.version:
            raise ToolError("precondition_changed", "the order record changed after review")

    def _do_issue_credit(self, conn: Connection, ctx, args, payload, action_id) -> dict:  # noqa: ANN001
        amount, currency = payload["amount_cents"], payload["currency"]
        if not isinstance(amount, int) or isinstance(amount, bool) or amount <= 0:
            raise ToolError("invalid_argument", "amount_cents must be a positive integer")
        o = self._order(conn, ctx, self._req(payload, "order_id"))
        self._check_version(o, args)
        if currency != o.currency:
            raise ToolError("invalid_argument", "currency does not match the order")
        passage = best_applicable(conn, "shipping_credit", parse_dt(o.placed_at), "late delivery credit")
        if passage is None:
            raise ToolError("conflict", "no applicable shipping credit policy for this order")
        rules = passage["rules"]
        if not o.delivered_at:
            raise ToolError("conflict", "order has not been delivered")
        late = (parse_dt(o.delivered_at).date() - parse_dt(o.promised_delivery_at).date()).days
        if late < rules["late_days_threshold"]:
            raise ToolError("conflict", "order is not eligible under the applicable policy version")
        if amount > rules["credit_cents"] or currency != rules["currency"]:
            raise ToolError("invalid_argument", "amount exceeds the policy cap")
        if conn.execute(select(func.count()).select_from(s.credits).where(s.credits.c.order_id == o.order_id)).scalar_one():
            raise ToolError("conflict", "a credit was already issued for this order")
        credit_id = new_id("credit")
        conn.execute(s.credits.insert().values(credit_id=credit_id, order_id=o.order_id, customer_id=ctx.customer_id,
                                               amount_cents=amount, currency=currency, action_id=action_id))
        return {"credit_id": credit_id, "order_id": o.order_id, "amount_cents": amount, "currency": currency,
                "policy_passage_id": passage["passage_id"]}

    def _do_issue_refund(self, conn: Connection, ctx, args, payload, action_id) -> dict:  # noqa: ANN001
        amount, currency = payload["amount_cents"], payload["currency"]
        if not isinstance(amount, int) or isinstance(amount, bool) or amount <= 0:
            raise ToolError("invalid_argument", "amount_cents must be a positive integer")
        p = conn.execute(select(s.payments).where(s.payments.c.payment_id == self._req(payload, "payment_id"),
                                                  s.payments.c.customer_id == ctx.customer_id)).first()
        if p is None:
            raise ToolError("not_found", "payment not found")
        o = self._order(conn, ctx, p.order_id)
        self._check_version(o, args)
        if p.status != "settled":
            raise ToolError("conflict", "only a settled payment can be refunded")
        if currency != p.currency:
            raise ToolError("invalid_argument", "currency does not match the payment")
        case = conn.execute(select(s.cases.c.created_at).where(s.cases.c.case_id == ctx.case_id)).first()
        passage = best_applicable(conn, "refund", parse_dt(p.settled_at), "refund settled transaction within window") if p.settled_at else None
        if case is None or passage is None:
            raise ToolError("conflict", "refund window cannot be verified")
        age = (parse_dt(case.created_at).date() - parse_dt(p.settled_at).date()).days
        if age > passage["rules"]["refund_window_days"]:
            raise ToolError("conflict", "payment is outside the refund window")
        refunded = conn.execute(select(func.coalesce(func.sum(s.refunds.c.amount_cents), 0))
                                .where(s.refunds.c.payment_id == p.payment_id)).scalar_one()
        if amount > p.amount_cents - refunded:
            raise ToolError("conflict", "amount exceeds the refundable balance")
        refund_id = new_id("refund")
        conn.execute(s.refunds.insert().values(refund_id=refund_id, payment_id=p.payment_id, amount_cents=amount,
                                               currency=currency, action_id=action_id))
        return {"refund_id": refund_id, "payment_id": p.payment_id, "amount_cents": amount, "currency": currency}

    def _do_send_customer_message(self, conn: Connection, ctx, args, payload, action_id) -> dict:  # noqa: ANN001
        if payload["customer_id"] != ctx.customer_id:
            raise ToolError("forbidden", "customer is outside this case's scope")
        text = self._req(payload, "text")
        claimed = completed_claims(text)
        done = {r.action_type for r in conn.execute(
            select(s.action_events).where(s.action_events.c.case_id == ctx.case_id,
                                          s.action_events.c.status == "executed")).all()}
        if "credit" in claimed and "issue_credit" not in done:
            raise ToolError("conflict", "message claims a credit was issued but none was executed")
        if "refund" in claimed and "issue_refund" not in done:
            raise ToolError("conflict", "message claims a refund was issued but none was executed")
        message_id = new_id("msg")
        conn.execute(s.messages.insert().values(message_id=message_id, customer_id=ctx.customer_id, text=text,
                                                text_hash=payload_hash(text), action_id=action_id))
        return {"message_id": message_id, "customer_id": ctx.customer_id}


def _payload_keys(tool: str) -> tuple[str, ...]:
    from ..contracts.models import PAYLOAD_FIELDS

    return PAYLOAD_FIELDS[tool]
