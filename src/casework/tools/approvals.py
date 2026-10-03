"""Server-issued, single-use approval tokens bound to an exact action payload hash."""
from __future__ import annotations

import hashlib
import secrets
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.exc import IntegrityError

from ..contracts.errors import ToolError
from ..contracts.ids import new_id
from ..store import schema as s
from ..store.db import iso, parse_dt

APPROVAL_TTL = timedelta(minutes=15)


def _h(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def record_decision(
    engine: Engine, *, approver_id: str, role: str, run_id: str, case_id: str, action_id: str,
    pending_hash: str, submitted_hash: str, decision: str, comment: str, now: datetime,
) -> dict:
    """Record one approve/reject for one pending action. Only support_lead may decide.

    Returns {approval_id, decision, token?, expires_at?, replayed}. The plaintext token is returned exactly once.
    A repeated identical decision returns the stored approval_id without a token (idempotent).
    """
    if role != "support_lead":
        raise ToolError("forbidden", "only a support lead can approve or reject sensitive actions")
    if decision not in ("approve", "reject"):
        raise ToolError("invalid_argument", "decision must be approve or reject")
    if submitted_hash != pending_hash:
        raise ToolError("conflict", "payload hash does not match the pending action")
    with engine.begin() as conn:
        existing = conn.execute(
            select(s.approvals).where(s.approvals.c.run_id == run_id, s.approvals.c.action_id == action_id)
        ).first()
        if existing is not None:
            if existing.decision == decision and existing.payload_hash == submitted_hash:
                return {"approval_id": existing.approval_id, "decision": decision, "replayed": True}
            raise ToolError("conflict", "this action already has a recorded decision")
        approval_id = new_id("appr")
        values = dict(
            approval_id=approval_id, run_id=run_id, case_id=case_id, action_id=action_id, approver_id=approver_id,
            decision=decision, payload_hash=submitted_hash, comment=comment, created_at=iso(now),
        )
        out: dict = {"approval_id": approval_id, "decision": decision, "replayed": False}
        if decision == "approve":
            token = "tok_" + secrets.token_urlsafe(24)
            expires = now + APPROVAL_TTL
            values.update(token_hash=_h(token), expires_at=iso(expires))
            out.update(token=token, expires_at=iso(expires))
        try:
            conn.execute(s.approvals.insert().values(**values))
        except IntegrityError:
            raise ToolError("conflict", "this action already has a recorded decision") from None
    return out


def validate_token(
    conn: Connection, *, token: str | None, case_id: str, run_id: str, action_id: str, payload_hash: str,
    now: datetime,
):
    """Validate (without consuming) a token for an exact action. Returns the approval row."""
    if not token:
        raise ToolError("approval_required", "an approval token is required for this action")
    row = conn.execute(select(s.approvals).where(s.approvals.c.token_hash == _h(token))).first()
    if row is None or row.decision != "approve":
        raise ToolError("forbidden", "approval token is not valid")
    if row.case_id != case_id or row.run_id != run_id or row.action_id != action_id:
        raise ToolError("forbidden", "approval token is bound to a different action")
    if row.payload_hash != payload_hash:
        raise ToolError("forbidden", "approval token is bound to a different payload")
    if row.used_at is not None:
        raise ToolError("conflict", "approval token was already used")
    if parse_dt(row.expires_at) <= now:
        raise ToolError("approval_expired", "approval token has expired")
    return row


def consume(conn: Connection, approval_id: str, now: datetime) -> None:
    res = conn.execute(
        s.approvals.update().where(s.approvals.c.approval_id == approval_id, s.approvals.c.used_at.is_(None))
        .values(used_at=iso(now))
    )
    if res.rowcount != 1:
        raise ToolError("conflict", "approval token was already used")
